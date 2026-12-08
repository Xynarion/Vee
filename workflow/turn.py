"""handle_turn: run one founder message through the operations and say what happened.

Normal path:
  ingress_turn -> assemble_state -> infer_decision -> validate_decision
    -> execute_plan (only when there are tool calls) -> format_reply
    -> send_reply -> record_reply

Branches (the label sits on the arrow):
  validation_failed  validate_decision -> send the safe clarification, no tools run
  plan_failed        execute_plan      -> send the safe failure text, never confirm
  silent             format_reply      -> Vee chose silence, nothing is sent
  send_failed        send_reply        -> the reply is not stored, it was never delivered
  inference_failed   infer_decision    -> the AI call broke; send the safe text, change nothing
"""

from __future__ import annotations

import asyncio
import inspect
import logging
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable, List, Optional, Tuple

from settings import check_trace_enabled
from workflow import operations as ops
from workflow.gates import (
    INFERENCE_FAILED_TEXT,
    TOOL_PLAN_FAILED_TEXT,
    TURN_ERROR_TEXT,
    VALIDATION_FAILED_TEXT,
)
from workflow.records import Recorder, OperationRecord, TurnRecord

logger = logging.getLogger(__name__)

PREVIEW_CHARS = 160

# Turn statuses (also what the Tracer shows).
OK = "ok"
SILENT = "silent"
VALIDATION_FAILED = "validation_failed"
PLAN_FAILED = "plan_failed"
SEND_FAILED = "send_failed"
INFERENCE_FAILED = "inference_failed"
ERROR = "error"


@dataclass(frozen=True)
class TurnResult:
    status: str
    reply: Optional[str] = None
    path: Tuple[str, ...] = ()
    trace_id: Optional[str] = None


def build_default_recorder() -> Optional[Recorder]:
    """The Postgres recorder, unless tracing is off or cannot load. Chat never depends on it."""
    if not check_trace_enabled():
        return None
    try:
        from lab.repository.tracer_writes import PostgresRecorder

        return PostgresRecorder()
    except Exception:  # noqa: BLE001
        logger.exception("trace recorder unavailable; continuing without traces")
        return None


def _build_preview(text: str) -> str:
    flat = " ".join((text or "").split())
    return flat[:PREVIEW_CHARS]


@dataclass
class _Run:
    """Times each operation, records it, and remembers the arrows taken."""

    ctx: ops.TurnContext
    operations: List[OperationRecord] = field(default_factory=list)
    path: List[str] = field(default_factory=list)

    async def run_operation(
        self,
        name: str,
        fn: Callable[[ops.TurnContext], Any],
        *,
        edge_in: Optional[str] = None,
    ) -> ops.OperationReport:
        if edge_in:
            self.path.append(edge_in)
        started = datetime.now(timezone.utc)
        t0 = time.perf_counter()
        try:
            if inspect.iscoroutinefunction(fn):
                report = await fn(self.ctx)
            else:
                report = await asyncio.to_thread(fn, self.ctx)
        except Exception as exc:  # noqa: BLE001 — an operation crashing is a result, not a crash
            logger.exception("operation %s failed", name)
            report = ops.OperationReport(
                failed=True, error=f"{type(exc).__name__}: {exc}", exception=exc
            )
        failed = report.failed
        self.operations.append(
            OperationRecord(
                seq=len(self.operations) + 1,
                kind=ops.KINDS[name],
                name=name,
                status="error" if failed else "ok",
                started_at=started,
                duration_ms=int((time.perf_counter() - t0) * 1000),
                edge_in=edge_in,
                input=report.input,
                logs=report.logs or None,
                output=report.output,
                error=report.error,
                input_tokens=report.input_tokens,
                output_tokens=report.output_tokens,
            )
        )
        return report


async def _deliver_safe_text(run: _Run, text: str, *, status: str, edge: str) -> TurnResult:
    """Send one of the safe texts, remember it, and end the turn. Never claims a write."""
    ctx = run.ctx
    ctx.reply = text
    ctx.stored_text = text
    sent = await run.run_operation(ops.SEND_REPLY, ops.send_reply_operation, edge_in=edge)
    if sent.failed:
        run.path.append(SEND_FAILED)
        return TurnResult(status=SEND_FAILED, reply=text)
    await run.run_operation(ops.RECORD_REPLY, ops.record_reply_operation)
    return TurnResult(status=status, reply=text)


async def _run_flow(run: _Run) -> TurnResult:
    ctx = run.ctx

    ingress = await run.run_operation(ops.INGRESS_TURN, ops.run_ingress_turn_operation)
    if ingress.failed:
        # Nothing was saved, so there is nobody to answer. Let the caller see the failure.
        raise ingress.exception or RuntimeError(ingress.error or "ingress failed")

    assembled = await run.run_operation(ops.ASSEMBLE_STATE, ops.assemble_state_operation)
    if assembled.failed:
        return await _deliver_safe_text(run, TURN_ERROR_TEXT, status=ERROR, edge=ERROR)

    inferred = await run.run_operation(ops.INFER_DECISION, ops.infer_decision_operation)
    if inferred.failed:
        return await _deliver_safe_text(
            run, INFERENCE_FAILED_TEXT, status=INFERENCE_FAILED, edge=INFERENCE_FAILED
        )

    validated = await run.run_operation(ops.VALIDATE_DECISION, ops.validate_decision_operation)
    if validated.failed:
        return await _deliver_safe_text(
            run, VALIDATION_FAILED_TEXT, status=VALIDATION_FAILED, edge=VALIDATION_FAILED
        )

    assert ctx.decision is not None
    next_edge: Optional[str] = "validation_ok"
    if ctx.decision.plan.tool_calls:
        written = await run.run_operation(ops.EXECUTE_PLAN, ops.execute_plan_operation, edge_in=next_edge)
        if written.failed:
            return await _deliver_safe_text(
                run, TOOL_PLAN_FAILED_TEXT, status=PLAN_FAILED, edge=PLAN_FAILED
            )
        next_edge = None

    formatted = await run.run_operation(ops.FORMAT_REPLY, ops.format_reply_operation, edge_in=next_edge)
    if formatted.failed or ctx.reply is None:
        if formatted.failed:
            # The say text is still safe to send when only the list could not be built.
            text = ctx.decision.say.text.strip() if ctx.decision.say.text else ""
            ctx.reply = text or None
            ctx.stored_text = ctx.stored_text or ctx.reply
        if ctx.reply is None:
            run.path.append(SILENT)
            return TurnResult(status=SILENT)

    sent = await run.run_operation(ops.SEND_REPLY, ops.send_reply_operation)
    if sent.failed:
        run.path.append(SEND_FAILED)
        return TurnResult(status=SEND_FAILED, reply=ctx.reply)

    if ctx.stored_text:
        await run.run_operation(ops.RECORD_REPLY, ops.record_reply_operation)
    return TurnResult(status=OK, reply=ctx.reply)


async def handle_turn(
    *,
    platform: str,
    platform_user_id: str,
    text: str,
    send: ops.Send,
    recorder: Optional[Recorder] = None,
) -> TurnResult:
    """Run one turn. `send` delivers a reply: send(chat_id=..., text=...)."""
    started = datetime.now(timezone.utc)
    t0 = time.perf_counter()
    run = _Run(ops.TurnContext(platform=platform, platform_user_id=platform_user_id, text=text, send=send))
    result = await _run_flow(run)
    result = TurnResult(status=result.status, reply=result.reply, path=tuple(run.path))

    sink = recorder if recorder is not None else build_default_recorder()
    turn = run.ctx.turn
    if sink is not None and turn is not None:
        record = TurnRecord(
            user_id=turn.user_id,
            message_id=turn.message_id,
            platform=platform,
            preview=_build_preview(text),
            status=result.status,
            path=list(run.path),
            started_at=started,
            finished_at=datetime.now(timezone.utc),
            duration_ms=int((time.perf_counter() - t0) * 1000),
            operations=run.operations,
        )
        try:
            trace_id = await asyncio.to_thread(sink.save, record)
            result = TurnResult(
                status=result.status, reply=result.reply, path=result.path, trace_id=trace_id
            )
        except Exception:  # noqa: BLE001 — a trace problem must never break the chat
            logger.exception("saving the trace failed; the turn itself is unaffected")
    return result
