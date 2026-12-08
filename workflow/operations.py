"""The operations of one turn. Each is a function tagged with its kind.

Only infer_decision is intelligence. Every other operation is mechanics.
An operation reports what it did; the runner in turn.py times it and records it.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from types import SimpleNamespace
from typing import Any, Awaitable, Callable, Dict, List, Optional

from api.telegram.reply import compose_message_text, format_reply, read_testimony_ids
from llm.infer import InferenceResult, build_messages, infer_decision
from llm.schema import Decision
from llm.validate import DecisionValidationError, parse_and_validate
from memory.db import open_db_session
from memory.repository.ingress import run_ingress_turn as save_turn
from memory.repository.items import load_testimony_items
from memory.repository.state import assemble_interaction_state
from memory.domain.snapshots import InteractionState, Turn
from tools.execute import ToolResult, execute_plan as run_plan
from workflow.records import INTELLIGENCE, MECHANICS

# Operation names, in the order a normal turn runs them.
INGRESS_TURN = "ingress_turn"
ASSEMBLE_STATE = "assemble_state"
INFER_DECISION = "infer_decision"
VALIDATE_DECISION = "validate_decision"
EXECUTE_PLAN = "execute_plan"
FORMAT_REPLY = "format_reply"
SEND_REPLY = "send_reply"
RECORD_REPLY = "record_reply"

KINDS: Dict[str, str] = {
    INGRESS_TURN: MECHANICS,
    ASSEMBLE_STATE: MECHANICS,
    INFER_DECISION: INTELLIGENCE,
    VALIDATE_DECISION: MECHANICS,
    EXECUTE_PLAN: MECHANICS,
    FORMAT_REPLY: MECHANICS,
    SEND_REPLY: MECHANICS,
    RECORD_REPLY: MECHANICS,
}

Send = Callable[..., Awaitable[None]]


@dataclass
class TurnContext:
    platform: str
    platform_user_id: str
    text: str
    send: Send
    turn: Optional[Turn] = None
    state: Optional[InteractionState] = None
    inference: Optional[InferenceResult] = None
    decision: Optional[Decision] = None
    results: List[ToolResult] = field(default_factory=list)
    reply: Optional[str] = None
    stored_text: Optional[str] = None


@dataclass
class OperationReport:
    """What one operation did. failed=True means the operation ran but did not succeed."""

    input: Any = None
    output: Any = None
    logs: List[str] = field(default_factory=list)
    failed: bool = False
    error: Optional[str] = None
    exception: Optional[BaseException] = None
    input_tokens: Optional[int] = None
    output_tokens: Optional[int] = None


def run_ingress_turn_operation(ctx: TurnContext) -> OperationReport:
    """Save the founder's message and find or create the user."""
    ctx.turn = save_turn(
        platform=ctx.platform,
        platform_user_id=ctx.platform_user_id,
        role="user",
        text=ctx.text,
    )
    return OperationReport(
        input={"platform": ctx.platform, "platform_user_id": ctx.platform_user_id, "text": ctx.text},
        output={"user_id": ctx.turn.user_id, "message_id": ctx.turn.message_id},
    )


def assemble_state_operation(ctx: TurnContext) -> OperationReport:
    """Build the Interaction State: message, recent turns, Progress Memory, commitments, clock.

    Input is the rendered prompt (system prompt, then the Interaction State), so the Tracer shows
    the full plate the model will see, not only the state string.
    """
    assert ctx.turn is not None
    ctx.state = assemble_interaction_state(ctx.turn)
    state = ctx.state
    return OperationReport(
        input=build_messages(state.prompt),
        output={
            "interaction_state": state.prompt,
            "recent_turns": len(state.recent_turns),
            "current_items": len(state.current_items),
            "current_rules": len(state.current_rules),
        },
        logs=[f"prompt_chars={len(state.prompt)}"],
    )


def infer_decision_operation(ctx: TurnContext) -> OperationReport:
    """One Qwen call. The only intelligence operation.

    Input is the rendered prompt (system prompt, then the Interaction State) and output is the
    whole result of the inference, so the Tracer shows exactly what went in and what came back.
    """
    assert ctx.state is not None
    ctx.inference = infer_decision(ctx.state.prompt)
    result = ctx.inference
    return OperationReport(
        input=build_messages(ctx.state.prompt),
        output=asdict(result),
        logs=[f"model={result.model}", f"latency_s={result.latency_s}"],
        input_tokens=result.input_tokens,
        output_tokens=result.output_tokens,
    )


def validate_decision_operation(ctx: TurnContext) -> OperationReport:
    """Check the Judge/Plan/Say format. A bad decision stops the turn before any tool runs."""
    assert ctx.inference is not None
    raw = ctx.inference.raw_text
    try:
        ctx.decision = parse_and_validate(raw)
    except DecisionValidationError as exc:
        return OperationReport(
            input={"raw_text": raw},
            output=None,
            failed=True,
            error=str(exc),
            logs=["decision rejected"],
        )
    decision = ctx.decision
    return OperationReport(
        input={"raw_text": raw},
        output={"decision": decision.model_dump(mode="json")},
        logs=[
            f"say={decision.say.types}",
            f"tool_calls={len(decision.plan.tool_calls)}",
        ],
    )


def execute_plan_operation(ctx: TurnContext) -> OperationReport:
    """Write the plan in one transaction. A failed write rolls everything back."""
    assert ctx.turn is not None and ctx.decision is not None
    calls = ctx.decision.plan.tool_calls
    ctx.results = run_plan(calls, user_id=ctx.turn.user_id, message_id=ctx.turn.message_id)
    rows = [
        {
            "name": row.name,
            "ok": row.ok,
            "item_id": row.item_id,
            "changes": row.changes,
            "error": row.error,
        }
        for row in ctx.results
    ]
    failed = any(not row.ok for row in ctx.results)
    first_error = next((row.error for row in ctx.results if row.error), None)
    return OperationReport(
        input={"tool_calls": [call.model_dump(mode="json") for call in calls]},
        output={"results": rows},
        failed=failed,
        error=first_error if failed else None,
        logs=[
            f"ok={sum(1 for row in ctx.results if row.ok)}",
            f"failed={sum(1 for row in ctx.results if not row.ok)}",
        ],
    )


def format_reply_operation(ctx: TurnContext) -> OperationReport:
    """Build the reply: the say text, or the Bullet Journal list for a testimony."""
    decision = ctx.decision
    assert decision is not None and ctx.turn is not None
    reply: Optional[str] = None
    if isinstance(decision.say.text, str) and decision.say.text.strip():
        reply = decision.say.text.strip()
    item_ids = read_testimony_ids(decision)
    logs: List[str] = []
    if item_ids:
        try:
            with open_db_session() as db:
                rows = load_testimony_items(db, ctx.turn.user_id, item_ids)
                items = [
                    SimpleNamespace(id=row.id, type=str(row.type), title=row.title)
                    for row in rows
                ]
            formatted = format_reply(decision, items)
            if formatted:
                reply = formatted
        except Exception as exc:  # noqa: BLE001 — fall back to the say text
            logs.append(f"testimony list failed, using say text: {exc}")
    ctx.reply = reply
    ctx.stored_text = compose_message_text(decision)
    return OperationReport(
        input={"say_types": decision.say.types, "testimony_item_ids": item_ids},
        output={"reply": reply, "silent": reply is None},
        logs=logs,
    )


async def send_reply_operation(ctx: TurnContext) -> OperationReport:
    """Send through Telegram."""
    assert ctx.reply is not None
    await ctx.send(chat_id=ctx.platform_user_id, text=ctx.reply)
    return OperationReport(
        input={"chat_id": ctx.platform_user_id, "text": ctx.reply},
        output={"sent": True},
    )


def record_reply_operation(ctx: TurnContext) -> OperationReport:
    """Remember Vee's words and the ids shown. The symbol list itself stays on Telegram."""
    assert ctx.stored_text is not None
    saved = save_turn(
        platform=ctx.platform,
        platform_user_id=ctx.platform_user_id,
        role="assistant",
        text=ctx.stored_text,
    )
    return OperationReport(
        input={"text": ctx.stored_text},
        output={"message_id": saved.message_id},
    )
