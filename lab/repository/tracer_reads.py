"""Read traces for the Tracer. Who may see what is decided here, not in the screen."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Sequence

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from lab.models.tracer import TraceOperation, TraceTurn


@dataclass(frozen=True)
class Viewer:
    """The actor looking at traces."""

    user_id: str
    roles: Sequence[str]

    @property
    def is_founder(self) -> bool:
        return "founder" in self.roles


def _format_iso(value: Any) -> Optional[str]:
    return value.isoformat() if value is not None else None


def _convert_to_number(value: Any) -> Optional[float]:
    return float(value) if value is not None else None


def build_turn_summary(turn: TraceTurn) -> Dict[str, Any]:
    return {
        "id": turn.id,
        "user_id": turn.user_id,
        "message_id": turn.message_id,
        "platform": turn.platform,
        "preview": turn.preview,
        "status": turn.status,
        "path": list(turn.path or []),
        "started_at": _format_iso(turn.started_at),
        "finished_at": _format_iso(turn.finished_at),
        "duration_ms": turn.duration_ms,
        "input_tokens": turn.input_tokens,
        "output_tokens": turn.output_tokens,
        "cost_usd": _convert_to_number(turn.cost_usd),
        "operation_count": turn.operation_count,
    }


def describe_operation(op: TraceOperation) -> Dict[str, Any]:
    return {
        "id": op.id,
        "seq": op.seq,
        "kind": op.kind,
        "name": op.name,
        "status": op.status,
        "edge_in": op.edge_in,
        "started_at": _format_iso(op.started_at),
        "duration_ms": op.duration_ms,
        "input": op.input,
        "logs": op.logs,
        "output": op.output,
        "error": op.error,
        "truncated": bool(op.truncated),
        "input_tokens": op.input_tokens,
        "output_tokens": op.output_tokens,
        "cost_usd": _convert_to_number(op.cost_usd),
    }


DEFAULT_PAGE_SIZE = 30
MAX_PAGE_SIZE = 100


def escape_like(text: str) -> str:
    """Make `%`, `_` and the escape character itself match as plain letters in a LIKE pattern."""
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def build_visible_filters(viewer: Viewer, search: Optional[str]) -> List[Any]:
    """The conditions every read of the turn list shares, so the page and its total always agree.
    A founder sees every turn; anyone else sees only their own."""
    filters: List[Any] = []
    if not viewer.is_founder:
        filters.append(TraceTurn.user_id == viewer.user_id)
    needle = (search or "").strip()
    if needle:
        like = f"%{escape_like(needle)}%"
        filters.append(
            or_(
                TraceTurn.preview.ilike(like, escape="\\"),
                TraceTurn.id.ilike(like, escape="\\"),
                TraceTurn.status.ilike(like, escape="\\"),
                TraceTurn.user_id.ilike(like, escape="\\"),
            )
        )
    return filters


def list_turns(
    db: Session,
    viewer: Viewer,
    *,
    search: Optional[str] = None,
    limit: int = DEFAULT_PAGE_SIZE,
    offset: int = 0,
) -> List[Dict[str, Any]]:
    """One page, newest first."""
    query = (
        select(TraceTurn)
        .where(*build_visible_filters(viewer, search))
        .order_by(TraceTurn.started_at.desc(), TraceTurn.id.desc())
        .offset(max(0, offset))
        .limit(max(1, min(limit, MAX_PAGE_SIZE)))
    )
    return [build_turn_summary(row) for row in db.scalars(query).all()]


def count_turns(db: Session, viewer: Viewer, *, search: Optional[str] = None) -> int:
    """How many turns the viewer can see for this search. Counts only what the viewer may see."""
    query = select(func.count()).select_from(TraceTurn).where(*build_visible_filters(viewer, search))
    return int(db.scalar(query) or 0)


def get_turn(db: Session, viewer: Viewer, turn_id: str) -> Optional[Dict[str, Any]]:
    """One turn with every operation. None when it does not exist or is not the viewer's to see."""
    turn = db.get(TraceTurn, turn_id)
    if turn is None:
        return None
    if not viewer.is_founder and turn.user_id != viewer.user_id:
        return None
    detail = build_turn_summary(turn)
    detail["operations"] = [describe_operation(op) for op in turn.operations]
    return detail
