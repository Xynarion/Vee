"""Shared types for memory ingress and later workflows."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, time
from typing import Any, Dict, Optional, Tuple


@dataclass(frozen=True)
class Turn:
    """One conversation turn after ingress — user or assistant."""

    user_id: str
    channel_id: str
    message_id: str
    platform: str
    platform_user_id: str
    role: str
    text: str


@dataclass(frozen=True)
class TurnSnapshot:
    """One prior message included in interaction state (no ORM)."""

    message_id: str
    role: str
    text: str
    created_at: datetime


@dataclass(frozen=True)
class HistorySnapshot:
    """One recorded change on an item (no ORM)."""

    kind: str
    at: datetime
    changes: Optional[Dict[str, Any]] = None


@dataclass(frozen=True)
class ItemSnapshot:
    """Progress Memory item for the prompt (no ORM)."""

    id: str
    type: str
    title: str
    status: str
    work_mode: Optional[str]
    due_at: Optional[datetime]
    start_at: Optional[datetime] = None
    end_at: Optional[datetime] = None
    history: Tuple[HistorySnapshot, ...] = field(default_factory=tuple)
    recurrence_rule_id: Optional[str] = None


@dataclass(frozen=True)
class RuleSnapshot:
    """A recurring commitment for the prompt (no ORM)."""

    id: str
    item_type: str
    title: str
    status: str
    pattern: str
    times_per_week: Optional[int] = None
    weekdays: Tuple[str, ...] = field(default_factory=tuple)
    month_day: Optional[int] = None
    start_time: Optional[time] = None
    duration_minutes: Optional[int] = None
    start_date: Optional[date] = None
    end_date: Optional[date] = None
    next_due: Optional[date] = None


@dataclass(frozen=True)
class InteractionState:
    """Prompt-ready context for one interaction (M3; LLM call is M4)."""

    turn: Turn
    recent_turns: Tuple[TurnSnapshot, ...]
    current_items: Tuple[ItemSnapshot, ...]
    prompt: str
    current_rules: Tuple[RuleSnapshot, ...] = field(default_factory=tuple)
