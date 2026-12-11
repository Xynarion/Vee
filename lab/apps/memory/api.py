"""Memory API: searchable Progress Memory for the acting Lab user."""

from __future__ import annotations

from datetime import date, datetime, time
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException, Query

from lab.auth import Actor, require_actor, require_token
from memory.db import open_db_session
from memory.models import Item, ItemHistory, RecurrenceRule
from memory.repository.items import (
    count_items_matching,
    find_owned_item,
    list_child_items,
    list_item_history,
    list_items_page,
)
from memory.repository.recurrence import (
    count_rules_matching,
    find_owned_rule,
    list_rules_page,
)

router = APIRouter(prefix="/api/memory", dependencies=[Depends(require_token)])

DEFAULT_PAGE_SIZE = 25
MAX_PAGE_SIZE = 50


def _format_moment(value: Optional[datetime]) -> Optional[str]:
    return value.isoformat() if value is not None else None


def _format_day(value: Optional[date]) -> Optional[str]:
    return value.isoformat() if value is not None else None


def _format_clock(value: Optional[time]) -> Optional[str]:
    return value.strftime("%H:%M") if value is not None else None


def _build_list_row(item: Item) -> Dict[str, Any]:
    return {
        "id": item.id,
        "type": item.type,
        "status": item.status,
        "title": item.title,
        "parent_id": item.parent_id,
        "start_at": _format_moment(item.start_at),
        "due_at": _format_moment(item.due_at),
        "end_at": _format_moment(item.end_at),
        "recurrence_rule_id": item.recurrence_rule_id,
        "created_at": _format_moment(item.created_at),
        "updated_at": _format_moment(item.updated_at),
    }


def _build_summary(item: Item) -> Dict[str, Any]:
    return {"id": item.id, "title": item.title, "status": item.status}


def _build_history_row(row: ItemHistory) -> Dict[str, Any]:
    return {
        "id": row.id,
        "kind": row.kind,
        "source": row.source,
        "changes": row.changes,
        "message_id": row.message_id,
        "created_at": _format_moment(row.created_at),
    }


def _build_rule_row(rule: RecurrenceRule) -> Dict[str, Any]:
    return {
        "id": rule.id,
        "type": rule.item_type,
        "status": rule.status,
        "title": rule.title,
        "pattern": rule.pattern,
        "times_per_week": rule.times_per_week,
        "weekdays": list(rule.weekdays or []),
        "month_day": rule.month_day,
        "start_time": _format_clock(rule.start_time),
        "duration_minutes": rule.duration_minutes,
        "start_date": _format_day(rule.start_date),
        "end_date": _format_day(rule.end_date),
        "next_due": _format_day(rule.next_due),
        "work_mode": rule.work_mode,
        "created_at": _format_moment(rule.created_at),
        "updated_at": _format_moment(rule.updated_at),
    }


@router.get("/items")
def read_items(
    search: Optional[str] = Query(default=None, max_length=200),
    limit: int = Query(default=DEFAULT_PAGE_SIZE, ge=1, le=MAX_PAGE_SIZE),
    offset: int = Query(default=0, ge=0),
    actor: Actor = Depends(require_actor),
) -> Dict[str, Any]:
    """One page of the acting user's items, newest update first."""
    with open_db_session() as db:
        rows = list_items_page(
            db, actor.user_id, search=search, limit=limit, offset=offset
        )
        total = count_items_matching(db, actor.user_id, search=search)
        items = [_build_list_row(item) for item in rows]
    return {
        "items": items,
        "total": total,
        "offset": offset,
        "limit": limit,
    }


@router.get("/items/{item_id}")
def read_item(item_id: str, actor: Actor = Depends(require_actor)) -> Dict[str, Any]:
    """One owned item with parent summary, children, and history."""
    with open_db_session() as db:
        item = find_owned_item(db, actor.user_id, item_id)
        if item is None:
            raise HTTPException(404, "Item not found")
        parent = None
        if item.parent_id:
            parent_row = find_owned_item(db, actor.user_id, item.parent_id)
            if parent_row is not None:
                parent = _build_summary(parent_row)
        children = [
            _build_summary(child)
            for child in list_child_items(db, actor.user_id, item.id)
        ]
        history = [
            _build_history_row(row) for row in list_item_history(db, item.id)
        ]
        payload = _build_list_row(item)
        payload["description"] = item.description
        payload["work_mode"] = item.work_mode
        payload["flags"] = list(item.flags or [])
        payload["occurrence_key"] = item.occurrence_key
    return {
        "item": payload,
        "parent": parent,
        "children": children,
        "history": history,
    }


@router.get("/commitments")
def read_commitments(
    search: Optional[str] = Query(default=None, max_length=200),
    limit: int = Query(default=DEFAULT_PAGE_SIZE, ge=1, le=MAX_PAGE_SIZE),
    offset: int = Query(default=0, ge=0),
    actor: Actor = Depends(require_actor),
) -> Dict[str, Any]:
    """One page of the acting user's recurring commitments, newest update first."""
    with open_db_session() as db:
        rows = list_rules_page(
            db, actor.user_id, search=search, limit=limit, offset=offset
        )
        total = count_rules_matching(db, actor.user_id, search=search)
        commitments = [_build_rule_row(rule) for rule in rows]
    return {
        "commitments": commitments,
        "total": total,
        "offset": offset,
        "limit": limit,
    }


@router.get("/commitments/{rule_id}")
def read_commitment(rule_id: str, actor: Actor = Depends(require_actor)) -> Dict[str, Any]:
    """One owned recurring commitment."""
    with open_db_session() as db:
        rule = find_owned_rule(db, actor.user_id, rule_id)
        if rule is None:
            raise HTTPException(404, "Commitment not found")
        payload = _build_rule_row(rule)
        payload["description"] = rule.description
    return {"commitment": payload}
