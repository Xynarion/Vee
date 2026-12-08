"""Save one finished turn as a trace_turn plus its trace_operations, in one transaction."""

from __future__ import annotations

from decimal import Decimal
from typing import Optional

from lab.domain.tracer_cost import calculate_cost_usd
from lab.models.tracer import TraceOperation, TraceTurn
from lab.domain.tracer_safety import prepare, scrub_text
from memory.db import open_db_session, create_id
from workflow.records import INTELLIGENCE, TurnRecord


class PostgresRecorder:
    """The real recorder. A failure here is the caller's to swallow; chat never waits on it."""

    def save(self, record: TurnRecord) -> Optional[str]:
        turn_id = create_id("trc")
        total_in: Optional[int] = None
        total_out: Optional[int] = None
        total_cost: Optional[Decimal] = None

        with open_db_session() as db:
            for operation in record.operations:
                truncated = False
                payloads = {}
                for field in ("input", "logs", "output"):
                    value, was_cut = prepare(getattr(operation, field))
                    payloads[field] = value
                    truncated = truncated or was_cut
                error = scrub_text(operation.error)[:4000] if operation.error else None

                tokens_in = tokens_out = cost = None
                if operation.kind == INTELLIGENCE:
                    tokens_in, tokens_out = operation.input_tokens, operation.output_tokens
                    cost = calculate_cost_usd(tokens_in, tokens_out)
                    if tokens_in is not None or tokens_out is not None:
                        total_in = (total_in or 0) + (tokens_in or 0)
                        total_out = (total_out or 0) + (tokens_out or 0)
                    if cost is not None:
                        total_cost = (total_cost or Decimal(0)) + cost

                db.add(
                    TraceOperation(
                        id=create_id("top"),
                        turn_id=turn_id,
                        seq=operation.seq,
                        kind=operation.kind,
                        name=operation.name,
                        status=operation.status,
                        edge_in=operation.edge_in,
                        started_at=operation.started_at,
                        duration_ms=operation.duration_ms,
                        input=payloads["input"],
                        logs=payloads["logs"],
                        output=payloads["output"],
                        error=error,
                        truncated=truncated,
                        input_tokens=tokens_in,
                        output_tokens=tokens_out,
                        cost_usd=cost,
                    )
                )

            # The turn row goes in first so the operations' foreign key is satisfied on flush.
            db.add(
                TraceTurn(
                    id=turn_id,
                    user_id=record.user_id,
                    message_id=record.message_id,
                    platform=record.platform,
                    preview=scrub_text(record.preview)[:160],
                    status=record.status,
                    path=list(record.path),
                    started_at=record.started_at,
                    finished_at=record.finished_at,
                    duration_ms=record.duration_ms,
                    input_tokens=total_in,
                    output_tokens=total_out,
                    cost_usd=total_cost,
                    operation_count=len(record.operations),
                )
            )
            db.flush()
        return turn_id
