"""Recurring commitments in Progress Memory: rules, their occurrences, and reconciliation.

Occurrences are ordinary rows in `items`. The pair (recurrence_rule_id, occurrence_key)
is unique, so a slot can never exist twice, however many times generation runs.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any, Optional, Sequence

from sqlalchemy import select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from memory.db import create_id
from memory.models import Item, ItemHistory, RecurrenceRule, User
from memory.domain.recurrence import (
    Slot,
    get_generation_window,
    get_key_day,
    find_slot_for_key,
    list_slots_in_window,
    get_today_in,
)
from settings import (
    DEFAULT_TIMEZONE,
    get_recurrence_catchup_days,
    get_recurrence_horizon_days,
)

_ITEM_TABLE = Item.__table__


def read_user_timezone(db: Session, user_id: str) -> str:
    user = db.get(User, user_id)
    return (user.timezone if user is not None and user.timezone else DEFAULT_TIMEZONE)


def find_owned_rule(db: Session, user_id: str, rule_id: str) -> Optional[RecurrenceRule]:
    """The rule when this user owns it; None for a missing or foreign id."""
    return db.scalar(
        select(RecurrenceRule).where(
            RecurrenceRule.id == rule_id, RecurrenceRule.user_id == user_id
        )
    )


def list_rules_for_plate(db: Session, user_id: str) -> list[RecurrenceRule]:
    """Rules Vee should see: active and paused. Ended rules stay in the database only."""
    rows = db.scalars(
        select(RecurrenceRule)
        .where(
            RecurrenceRule.user_id == user_id,
            RecurrenceRule.status.in_(("active", "paused")),
        )
        .order_by(RecurrenceRule.created_at.asc(), RecurrenceRule.id.asc())
    ).all()
    return list(rows)


def list_active_rule_ids(db: Session) -> list[str]:
    rows = db.scalars(
        select(RecurrenceRule.id)
        .where(RecurrenceRule.status == "active")
        .order_by(RecurrenceRule.created_at.asc(), RecurrenceRule.id.asc())
    ).all()
    return list(rows)


def _format_stamp(value: Any) -> Any:
    if isinstance(value, datetime):
        return value.isoformat()
    return value


def _count_written(changes: dict) -> dict:
    return {key: _format_stamp(value) for key, value in changes.items()}


def _add_history(
    db: Session,
    *,
    item_id: str,
    message_id: Optional[str],
    kind: str,
    changes: dict,
) -> None:
    db.add(
        ItemHistory(
            id=create_id("hst"),
            item_id=item_id,
            message_id=message_id,
            kind=kind,
            source="recurrence_rule",
            changes=_count_written(changes),
        )
    )


def _insert_slot(
    db: Session,
    rule: RecurrenceRule,
    slot: Slot,
    *,
    message_id: Optional[str],
) -> Optional[str]:
    """Insert one occurrence. None when the database already holds this slot."""
    item_id = create_id("itm")
    statement = (
        pg_insert(_ITEM_TABLE)
        .values(
            id=item_id,
            user_id=rule.user_id,
            type=rule.item_type,
            title=rule.title,
            description=rule.description,
            start_at=slot.start_at,
            end_at=slot.end_at,
            due_at=slot.due_at,
            status="todo",
            work_mode=rule.work_mode,
            flags=[],
            recurrence_rule_id=rule.id,
            occurrence_key=slot.key,
        )
        .on_conflict_do_nothing(
            index_elements=["recurrence_rule_id", "occurrence_key"],
            index_where=text("recurrence_rule_id IS NOT NULL"),
        )
        .returning(_ITEM_TABLE.c.id)
    )
    created = db.execute(statement).scalar_one_or_none()
    if created is None:
        return None
    written = {
        "title": rule.title,
        "type": rule.item_type,
        "status": "todo",
        "recurrence_rule_id": rule.id,
        "occurrence_key": slot.key,
    }
    for name in ("start_at", "end_at", "due_at"):
        value = getattr(slot, name)
        if value is not None:
            written[name] = value
    if rule.work_mode is not None:
        written["work_mode"] = rule.work_mode
    _add_history(db, item_id=created, message_id=message_id, kind="created", changes=written)
    return created


def generate_occurrences(
    db: Session,
    rule: RecurrenceRule,
    *,
    now: datetime,
    message_id: Optional[str] = None,
    horizon_days: Optional[int] = None,
    catchup_days: Optional[int] = None,
) -> list[str]:
    """Fill in the occurrences a rule owes. Safe to repeat. Returns the new item ids."""
    tz_name = read_user_timezone(db, rule.user_id)
    today = get_today_in(now, tz_name)
    window = get_generation_window(
        rule,
        today,
        horizon_days=horizon_days if horizon_days is not None else get_recurrence_horizon_days(),
        catchup_days=catchup_days if catchup_days is not None else get_recurrence_catchup_days(),
    )
    created: list[str] = []
    if window is not None:
        start, end = window
        for slot in list_slots_in_window(rule, start, end, tz_name):
            item_id = _insert_slot(db, rule, slot, message_id=message_id)
            if item_id is not None:
                created.append(item_id)
        rule.generated_through = end
    if rule.end_date is not None and today > rule.end_date and rule.status != "ended":
        rule.status = "ended"
    db.flush()
    return created


def rewind_generation(rule: RecurrenceRule, today: date, *, skip_gap: bool = False) -> None:
    """After a schedule change, start filling in again from today. Existing slots are kept.

    With skip_gap (a resume), the days the rule was paused are never backfilled."""
    yesterday = today - timedelta(days=1)
    if skip_gap:
        rule.generated_through = yesterday
    elif rule.generated_through is None or rule.generated_through > yesterday:
        rule.generated_through = yesterday


def reconcile_future_occurrences(
    db: Session,
    rule: RecurrenceRule,
    *,
    now: datetime,
    message_id: Optional[str],
) -> dict:
    """After a rule changes: cancel upcoming, unstarted occurrences that no longer fit and
    refresh the ones that still do. Started, completed, and past occurrences are never touched."""
    tz_name = read_user_timezone(db, rule.user_id)
    today = get_today_in(now, tz_name)
    rows = db.scalars(
        select(Item).where(
            Item.recurrence_rule_id == rule.id,
            Item.status == "todo",
        )
    ).all()
    cancelled = 0
    refreshed = 0
    for item in rows:
        day = get_key_day(item.occurrence_key or "")
        if day is None or day < today:
            continue
        slot = find_slot_for_key(rule, item.occurrence_key, tz_name)
        if slot is None:
            item.status = "cancelled"
            _add_history(
                db,
                item_id=item.id,
                message_id=message_id,
                kind="cancelled",
                changes={"status": "cancelled"},
            )
            cancelled += 1
            continue
        wanted = {
            "title": rule.title,
            "description": rule.description,
            "work_mode": rule.work_mode,
            "start_at": slot.start_at,
            "end_at": slot.end_at,
            "due_at": slot.due_at,
        }
        # aware datetimes compare by instant, so a timezone label alone is not a change
        differs = {
            name: value for name, value in wanted.items() if getattr(item, name) != value
        }
        if differs:
            for name, value in differs.items():
                setattr(item, name, value)
            _add_history(
                db, item_id=item.id, message_id=message_id, kind="updated", changes=differs
            )
            refreshed += 1
    db.flush()
    return {"cancelled": cancelled, "refreshed": refreshed}


def count_occurrences(db: Session, rule_id: str, *, statuses: Optional[Sequence[str]] = None) -> int:
    query = select(Item.id).where(Item.recurrence_rule_id == rule_id)
    if statuses:
        query = query.where(Item.status.in_(tuple(statuses)))
    return len(db.scalars(query).all())
