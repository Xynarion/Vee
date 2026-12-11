"""Recurring commitments in Progress Memory: rules, their occurrences, and reconciliation.

Occurrences are ordinary rows in `items`. The pair (recurrence_rule_id, occurrence_key)
is unique, so a slot can never exist twice, however many times generation runs.

The Clerk creates an occurrence only when `next_due` is due (create-on-due), then advances
`next_due`. Prefilling a horizon is not used.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any, Optional, Sequence

from sqlalchemy import func, or_, select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from memory.db import create_id
from memory.models import Item, ItemHistory, RecurrenceRule, User
from memory.domain.recurrence import (
    Slot,
    find_first_due_on_or_after,
    find_next_due_after,
    find_slot_for_key,
    get_key_day,
    get_today_in,
    list_slots_for_due_day,
)
from memory.repository.items import escape_item_search
from settings import DEFAULT_TIMEZONE, get_recurrence_catchup_days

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


def count_rules_for_plate(db: Session, user_id: str) -> int:
    """How many active/paused commitments this user has."""
    return (
        db.scalar(
            select(func.count())
            .select_from(RecurrenceRule)
            .where(
                RecurrenceRule.user_id == user_id,
                RecurrenceRule.status.in_(("active", "paused")),
            )
        )
        or 0
    )


def _build_rule_search_filter(user_id: str, search: Optional[str]):
    query = select(RecurrenceRule).where(RecurrenceRule.user_id == user_id)
    needle = (search or "").strip()
    if needle:
        pattern = f"%{escape_item_search(needle)}%"
        query = query.where(
            or_(
                RecurrenceRule.id.ilike(pattern, escape="\\"),
                RecurrenceRule.title.ilike(pattern, escape="\\"),
            )
        )
    return query


def list_rules_page(
    db: Session,
    user_id: str,
    *,
    search: Optional[str] = None,
    limit: int = 25,
    offset: int = 0,
) -> list[RecurrenceRule]:
    """One page of this user's recurrence rules for Lab Memory, newest update first."""
    query = _build_rule_search_filter(user_id, search).order_by(
        RecurrenceRule.updated_at.desc(), RecurrenceRule.id.desc()
    )
    rows = db.scalars(query.offset(offset).limit(limit)).all()
    return list(rows)


def count_rules_matching(
    db: Session,
    user_id: str,
    *,
    search: Optional[str] = None,
) -> int:
    """How many of this user's recurrence rules match the Memory search."""
    needle = (search or "").strip()
    query = (
        select(func.count())
        .select_from(RecurrenceRule)
        .where(RecurrenceRule.user_id == user_id)
    )
    if needle:
        pattern = f"%{escape_item_search(needle)}%"
        query = query.where(
            or_(
                RecurrenceRule.id.ilike(pattern, escape="\\"),
                RecurrenceRule.title.ilike(pattern, escape="\\"),
            )
        )
    return db.scalar(query) or 0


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


def _end_rule(rule: RecurrenceRule) -> None:
    rule.status = "ended"
    rule.next_due = None


def _advance_next_due(rule: RecurrenceRule, after: date) -> None:
    """Move next_due past `after`, or end the rule when nothing remains in range."""
    following = find_next_due_after(rule, after)
    if following is None or (rule.end_date is not None and following > rule.end_date):
        _end_rule(rule)
    else:
        rule.next_due = following


def ensure_next_due(rule: RecurrenceRule, *, from_day: Optional[date] = None) -> None:
    """Set next_due when missing. Used on create and after schedule rewinds."""
    if rule.next_due is not None:
        return
    start = from_day if from_day is not None else rule.start_date
    due = find_first_due_on_or_after(rule, start)
    if due is None or (rule.end_date is not None and due > rule.end_date):
        _end_rule(rule)
    else:
        rule.next_due = due


def generate_occurrences(
    db: Session,
    rule: RecurrenceRule,
    *,
    now: datetime,
    message_id: Optional[str] = None,
    catchup_days: Optional[int] = None,
) -> list[str]:
    """Create occurrences whose next_due is due today or earlier. Safe to repeat.

    Walks one due day at a time (catch-up after outage), never prefills a horizon.
    Dates older than the catch-up window are skipped without creating items.
    """
    if rule.status != "active":
        return []

    tz_name = read_user_timezone(db, rule.user_id)
    today = get_today_in(now, tz_name)
    catchup = catchup_days if catchup_days is not None else get_recurrence_catchup_days()
    earliest = today - timedelta(days=catchup)

    ensure_next_due(rule, from_day=rule.start_date)
    created: list[str] = []

    # Bound the loop so a bad rule cannot spin forever.
    for _ in range(catchup + 2):
        if rule.status != "active" or rule.next_due is None:
            break
        if rule.next_due > today:
            break
        if rule.end_date is not None and rule.next_due > rule.end_date:
            _end_rule(rule)
            break

        due_day = rule.next_due
        if due_day < earliest:
            # Jump to the catch-up window instead of stepping day-by-day across a long outage.
            jumped = find_first_due_on_or_after(rule, earliest)
            if jumped is None or (rule.end_date is not None and jumped > rule.end_date):
                _end_rule(rule)
                break
            rule.next_due = jumped
            continue

        for slot in list_slots_for_due_day(rule, due_day, tz_name):
            item_id = _insert_slot(db, rule, slot, message_id=message_id)
            if item_id is not None:
                created.append(item_id)
        _advance_next_due(rule, due_day)

    if (
        rule.status == "active"
        and rule.end_date is not None
        and today > rule.end_date
        and (rule.next_due is None or rule.next_due > rule.end_date)
    ):
        _end_rule(rule)

    db.flush()
    return created


def rewind_generation(rule: RecurrenceRule, today: date, *, skip_gap: bool = False) -> None:
    """After a schedule change or resume, next owed day is the first due on/after today.

    `skip_gap` (resume from pause) intentionally does not backfill the paused days.
    """
    del skip_gap  # same pointer: never backfill past days on rewind
    rule.next_due = None
    ensure_next_due(rule, from_day=today)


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
