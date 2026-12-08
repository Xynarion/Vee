"""What a turn leaves behind for the Tracer: plain data, no database."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, List, Optional, Protocol

MECHANICS = "mechanics"
INTELLIGENCE = "intelligence"


@dataclass
class OperationRecord:
    seq: int
    kind: str
    name: str
    status: str  # ok | error
    started_at: datetime
    duration_ms: int
    edge_in: Optional[str] = None
    input: Any = None
    logs: Optional[List[str]] = None
    output: Any = None
    error: Optional[str] = None
    input_tokens: Optional[int] = None
    output_tokens: Optional[int] = None


@dataclass
class TurnRecord:
    user_id: str
    message_id: Optional[str]
    platform: str
    preview: str
    status: str
    path: List[str]
    started_at: datetime
    finished_at: datetime
    duration_ms: int
    operations: List[OperationRecord] = field(default_factory=list)


class Recorder(Protocol):
    """Saves one finished turn. Must never be needed for chat to work."""

    def save(self, record: TurnRecord) -> Optional[str]:
        """Return the trace id, or None when nothing was saved."""
        ...
