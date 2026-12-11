"""Item reads for interaction state (writes land in M5)."""

from __future__ import annotations

from datetime import datetime
from typing import Optional, Sequence, Tuple

from sqlalchemy import and_, case, func, nulls_last, or_, select
from sqlalchemy.orm import Session, aliased, selectinload
from sqlalchemy.sql import ColumnElement

from constants import ACTIVE_STATUSES
from memory.models import Item, ItemHistory

# Unresolved work on the Company glance (includes blocked).
OPEN_STATUSES = ("blocked", "in_progress", "todo")
COMPLETED_STATUS = "completed"


def build_next_moment(start_at, due_at) -> ColumnElement:
    """Soonest of start_at and due_at. `end_at` is only a window end, never a sort key."""
    return case(
        (
            and_(start_at.is_not(None), due_at.is_not(None)),
            func.least(start_at, due_at),
        ),
        (start_at.is_not(None), start_at),
        else_=due_at,
    )


def build_own_next_moment() -> ColumnElement:
    return build_next_moment(Item.start_at, Item.due_at)


def build_attention_next_moment(*, user_id: str, roots_only: bool) -> ColumnElement:
    """Sort key after status: this item's next moment, or soonest open child when undated."""
    own = build_own_next_moment()
    if not roots_only:
        return own

    child = aliased(Item)
    child_next = build_next_moment(child.start_at, child.due_at)
    soonest_child = (
        select(func.min(child_next))
        .where(
            child.user_id == user_id,
            child.parent_id == Item.id,
            child.status.in_(OPEN_STATUSES),
        )
        .correlate(Item)
        .scalar_subquery()
    )
    return case(
        (
            and_(own.is_not(None), soonest_child.is_not(None)),
            func.least(own, soonest_child),
        ),
        (own.is_not(None), own),
        else_=soonest_child,
    )


def list_recorded_items(
    db: Session,
    user_id: str,
    *,
    limit: int,
    before: Optional[Tuple[datetime, str]] = None,
) -> list[Item]:
    """One page of this user's items, newest first. `before` is the last (created_at, id) seen."""
    query = select(Item).where(Item.user_id == user_id)
    if before is not None:
        created_at, item_id = before
        query = query.where(
            or_(
                Item.created_at < created_at,
                and_(Item.created_at == created_at, Item.id < item_id),
            )
        )
    rows = db.scalars(
        query.order_by(Item.created_at.desc(), Item.id.desc()).limit(limit)
    ).all()
    return list(rows)


def count_recorded_items(db: Session, user_id: str) -> int:
    return db.scalar(select(func.count()).select_from(Item).where(Item.user_id == user_id)) or 0


def count_items_with_status(db: Session, user_id: str, statuses: Sequence[str]) -> int:
    """How many of this user's items sit in any of the given statuses."""
    if not statuses:
        return 0
    return (
        db.scalar(
            select(func.count())
            .select_from(Item)
            .where(Item.user_id == user_id, Item.status.in_(tuple(statuses)))
        )
        or 0
    )


def count_completed_since(db: Session, user_id: str, *, since: datetime) -> int:
    """Completed items updated at or after `since` (recently finished)."""
    return (
        db.scalar(
            select(func.count())
            .select_from(Item)
            .where(
                Item.user_id == user_id,
                Item.status == COMPLETED_STATUS,
                Item.updated_at >= since,
            )
        )
        or 0
    )


def count_child_items(
    db: Session,
    user_id: str,
    parent_id: str,
    *,
    statuses: Optional[Sequence[str]] = None,
) -> int:
    """How many direct children this parent has (optionally limited to statuses)."""
    query = select(func.count()).select_from(Item).where(
        Item.user_id == user_id,
        Item.parent_id == parent_id,
    )
    if statuses:
        query = query.where(Item.status.in_(tuple(statuses)))
    return db.scalar(query) or 0


def build_blocked_first() -> ColumnElement:
    """Only blocked jumps the queue; time decides the rest."""
    return case((Item.status == "blocked", 0), else_=1)


def build_status_tiebreak() -> ColumnElement:
    """After time: in progress before plain todo."""
    return case(
        (Item.status == "in_progress", 0),
        (Item.status == "todo", 1),
        else_=2,
    )


def list_child_items(db: Session, user_id: str, parent_id: str) -> list[Item]:
    """Direct children: blocked first, then next moment, then status, then title."""
    rows = db.scalars(
        select(Item)
        .where(Item.user_id == user_id, Item.parent_id == parent_id)
        .order_by(
            build_blocked_first(),
            nulls_last(build_own_next_moment().asc()),
            build_status_tiebreak(),
            Item.title.asc(),
            Item.id.asc(),
        )
    ).all()
    return list(rows)


def list_open_items_by_attention(
    db: Session,
    user_id: str,
    *,
    limit: int,
    offset: int = 0,
    roots_only: bool = False,
) -> list[Item]:
    """Unresolved items: blocked first, then soonest next moment, then status.

    Next moment = sooner of `start_at` and `due_at` (`end_at` is never a sort key).
    `in_progress` does not beat a sooner todo — only time (and blocked) does.
    When `roots_only`, parents also compete on the soonest open child's next moment.
    """
    next_moment = build_attention_next_moment(user_id=user_id, roots_only=roots_only)
    query = select(Item).where(Item.user_id == user_id, Item.status.in_(OPEN_STATUSES))
    if roots_only:
        query = query.where(Item.parent_id.is_(None))
    rows = db.scalars(
        query.order_by(
            build_blocked_first(),
            nulls_last(next_moment.asc()),
            build_status_tiebreak(),
            Item.updated_at.desc(),
            Item.id.desc(),
        )
        .offset(offset)
        .limit(limit)
    ).all()
    return list(rows)


def count_open_roots(db: Session, user_id: str) -> int:
    """Unresolved top-level parents only."""
    return (
        db.scalar(
            select(func.count())
            .select_from(Item)
            .where(
                Item.user_id == user_id,
                Item.status.in_(OPEN_STATUSES),
                Item.parent_id.is_(None),
            )
        )
        or 0
    )


def list_recent_completed(
    db: Session,
    user_id: str,
    *,
    since: datetime,
    limit: int,
    offset: int = 0,
    roots_only: bool = False,
) -> list[Item]:
    """Recently completed items only (not cancelled/dropped), newest update first."""
    query = select(Item).where(
        Item.user_id == user_id,
        Item.status == COMPLETED_STATUS,
        Item.updated_at >= since,
    )
    if roots_only:
        query = query.where(Item.parent_id.is_(None))
    rows = db.scalars(
        query.order_by(Item.updated_at.desc(), Item.id.desc())
        .offset(offset)
        .limit(limit)
    ).all()
    return list(rows)


def count_completed_roots_since(db: Session, user_id: str, *, since: datetime) -> int:
    """Recently completed top-level parents only."""
    return (
        db.scalar(
            select(func.count())
            .select_from(Item)
            .where(
                Item.user_id == user_id,
                Item.status == COMPLETED_STATUS,
                Item.updated_at >= since,
                Item.parent_id.is_(None),
            )
        )
        or 0
    )


def find_owned_item(db: Session, user_id: str, item_id: str) -> Optional[Item]:
    """The item when this user owns it; None for a missing or foreign id."""
    return db.scalar(select(Item).where(Item.id == item_id, Item.user_id == user_id))


def escape_item_search(text: str) -> str:
    """Escape LIKE wildcards so a search string is matched literally."""
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _build_item_search_filter(user_id: str, search: Optional[str]):
    query = select(Item).where(Item.user_id == user_id)
    needle = (search or "").strip()
    if needle:
        pattern = f"%{escape_item_search(needle)}%"
        query = query.where(
            or_(Item.id.ilike(pattern, escape="\\"), Item.title.ilike(pattern, escape="\\"))
        )
    return query


def list_items_page(
    db: Session,
    user_id: str,
    *,
    search: Optional[str] = None,
    limit: int = 25,
    offset: int = 0,
) -> list[Item]:
    """One page of this user's items for Lab Memory, newest update first."""
    query = _build_item_search_filter(user_id, search).order_by(
        Item.updated_at.desc(), Item.id.desc()
    )
    rows = db.scalars(query.offset(offset).limit(limit)).all()
    return list(rows)


def count_items_matching(
    db: Session,
    user_id: str,
    *,
    search: Optional[str] = None,
) -> int:
    """How many of this user's items match the Memory search."""
    needle = (search or "").strip()
    query = select(func.count()).select_from(Item).where(Item.user_id == user_id)
    if needle:
        pattern = f"%{escape_item_search(needle)}%"
        query = query.where(
            or_(Item.id.ilike(pattern, escape="\\"), Item.title.ilike(pattern, escape="\\"))
        )
    return db.scalar(query) or 0


def list_item_history(db: Session, item_id: str) -> list[ItemHistory]:
    """History rows for one item, oldest first."""
    rows = db.scalars(
        select(ItemHistory)
        .where(ItemHistory.item_id == item_id)
        .order_by(ItemHistory.created_at, ItemHistory.id)
    ).all()
    return list(rows)


def load_testimony_items(db: Session, user_id: str, item_ids: Sequence[str]) -> list[Item]:
    """Items this user owns among the testimony ids. Order is applied by the reply."""
    if not item_ids:
        return []
    rows = db.scalars(
        select(Item).where(Item.user_id == user_id, Item.id.in_(tuple(item_ids)))
    ).all()
    return list(rows)


def list_current_items(db: Session, user_id: str) -> list[Item]:
    """Active progress items for a user (todo / in_progress), newest first."""
    rows = db.scalars(
        select(Item)
        .where(Item.user_id == user_id, Item.status.in_(tuple(ACTIVE_STATUSES)))
        .order_by(Item.updated_at.desc())
    ).all()
    return list(rows)


def list_progress_items(db: Session, user_id: str) -> list[Item]:
    """All Progress Memory items for a user, oldest first, with history loaded."""
    rows = db.scalars(
        select(Item)
        .where(Item.user_id == user_id)
        .options(selectinload(Item.history))
        .order_by(Item.created_at.asc())
    ).all()
    return list(rows)
