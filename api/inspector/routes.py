"""GET /inspector — Company Mini App: private progress glance for the signed-in Telegram user."""

from __future__ import annotations

import os
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional

from fastapi import APIRouter, Header, HTTPException, Query
from fastapi.responses import FileResponse

from api.telegram.init_data import build_display_name, verify_webapp_init_data
from memory.db import open_db_session
from memory.models import Item, ItemHistory, Message, RecurrenceRule
from memory.repository.items import (
    OPEN_STATUSES,
    count_child_items,
    count_completed_roots_since,
    count_completed_since,
    count_items_with_status,
    count_open_roots,
    find_owned_item,
    list_child_items,
    list_item_history,
    list_open_items_by_attention,
    list_recent_completed,
)
from memory.repository.messages import load_messages
from memory.repository.recurrence import count_rules_for_plate, list_rules_for_plate
from memory.repository.users import find_user_id

PAGE = Path(__file__).parent / "index.html"
# Dial loads a capped set of top-level parents; section height stays fixed in the UI.
DIAL_CAP = 40
DONE_RECENT_DAYS = 14
INIT_DATA_MAX_AGE = 86400

router = APIRouter(tags=["inspector"])


def read_bot_token() -> str:
    token = (os.getenv("TELEGRAM_BOT_TOKEN") or "").strip()
    if not token:
        raise HTTPException(status_code=503, detail="TELEGRAM_BOT_TOKEN is not set")
    return token


def resolve_viewer(init_data: Optional[str]) -> tuple[Optional[str], Optional[str], str]:
    """Map signed Mini App initData → (user_id or None, display_name, telegram chat id)."""
    try:
        verified = verify_webapp_init_data(
            init_data or "",
            read_bot_token(),
            max_age_seconds=INIT_DATA_MAX_AGE,
        )
    except ValueError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc

    user = verified["user"]
    chat_id = str(user["id"])
    display_name = build_display_name(user)
    with open_db_session() as db:
        user_id = find_user_id(db, platform="telegram", platform_user_id=chat_id)
    return user_id, display_name, chat_id


def format_time(value: Optional[Any]) -> Optional[str]:
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if hasattr(value, "strftime") and not isinstance(value, (datetime, date)):
        # time objects from recurrence rules
        return value.strftime("%H:%M")
    return None


def summarize_commitment(rule: RecurrenceRule) -> dict:
    return {
        "id": rule.id,
        "title": rule.title,
        "type": str(rule.item_type),
        "status": str(rule.status),
        "pattern": str(rule.pattern),
        "times_per_week": rule.times_per_week,
        "weekdays": list(rule.weekdays or []),
        "month_day": rule.month_day,
        "start_time": format_time(rule.start_time),
        "duration_minutes": rule.duration_minutes,
        "start_date": format_time(rule.start_date),
        "end_date": format_time(rule.end_date),
        "next_due": format_time(rule.next_due),
    }


def summarize_item(item: Item, *, child_open: int = 0, child_total: int = 0) -> dict:
    return {
        "id": item.id,
        "type": str(item.type),
        "title": item.title,
        "status": str(item.status),
        "start_at": format_time(item.start_at),
        "end_at": format_time(item.end_at),
        "due_at": format_time(item.due_at),
        "created_at": format_time(item.created_at),
        "updated_at": format_time(item.updated_at),
        "child_open": child_open,
        "child_total": child_total,
    }


def summarize_root(db, user_id: str, item: Item) -> dict:
    """Top-level row with how much work sits under it."""
    return summarize_item(
        item,
        child_open=count_child_items(db, user_id, item.id, statuses=OPEN_STATUSES),
        child_total=count_child_items(db, user_id, item.id),
    )


def describe_item(item: Item) -> dict:
    return {
        **summarize_item(item),
        "description": item.description,
        "parent_id": item.parent_id,
        "work_mode": str(item.work_mode) if item.work_mode is not None else None,
        "flags": list(item.flags or []),
        "carried_since": format_time(item.carried_since),
    }


def describe_history(row: ItemHistory) -> dict:
    return {
        "id": row.id,
        "kind": str(row.kind),
        "source": str(row.source),
        "changes": row.changes if isinstance(row.changes, dict) else {},
        "message_id": row.message_id,
        "created_at": format_time(row.created_at),
    }


def describe_message(row: Message) -> dict:
    return {
        "id": row.id,
        "role": str(row.role),
        "text": row.text,
        "created_at": format_time(row.created_at),
    }


def recent_done_since() -> datetime:
    return datetime.now(timezone.utc) - timedelta(days=DONE_RECENT_DAYS)


def build_pulse(db, user_id: str) -> dict[str, int]:
    since = recent_done_since()
    open_count = count_items_with_status(db, user_id, OPEN_STATUSES)
    blocked = count_items_with_status(db, user_id, ("blocked",))
    done_lately = count_completed_since(db, user_id, since=since)
    return {"open": open_count, "blocked": blocked, "done_lately": done_lately}


@router.get("/inspector", include_in_schema=False)
def open_inspector() -> FileResponse:
    return FileResponse(PAGE)


@router.get("/inspector/api/glance")
def read_glance(x_telegram_init_data: Optional[str] = Header(default=None)) -> dict:
    """Pulse (all work) plus top-level parents for the fixed-height dials."""
    user_id, display_name, _chat_id = resolve_viewer(x_telegram_init_data)
    if user_id is None:
        return {
            "display_name": display_name,
            "pulse": {"open": 0, "blocked": 0, "done_lately": 0},
            "open": [],
            "open_total": 0,
            "done": [],
            "done_total": 0,
            "done_days": DONE_RECENT_DAYS,
            "commitment_count": 0,
        }
    since = recent_done_since()
    with open_db_session() as db:
        open_rows = list_open_items_by_attention(
            db, user_id, limit=DIAL_CAP, offset=0, roots_only=True
        )
        done_rows = list_recent_completed(
            db, user_id, since=since, limit=DIAL_CAP, offset=0, roots_only=True
        )
        return {
            "display_name": display_name,
            "pulse": build_pulse(db, user_id),
            "open": [summarize_root(db, user_id, item) for item in open_rows],
            "open_total": count_open_roots(db, user_id),
            "done": [summarize_root(db, user_id, item) for item in done_rows],
            "done_total": count_completed_roots_since(db, user_id, since=since),
            "done_days": DONE_RECENT_DAYS,
            "commitment_count": count_rules_for_plate(db, user_id),
        }


@router.get("/inspector/api/commitments")
def list_commitments(x_telegram_init_data: Optional[str] = Header(default=None)) -> dict:
    """Active and paused recurring commitments (create-on-due rules)."""
    user_id, _display_name, _chat_id = resolve_viewer(x_telegram_init_data)
    if user_id is None:
        return {"commitments": []}
    with open_db_session() as db:
        rows = list_rules_for_plate(db, user_id)
        return {"commitments": [summarize_commitment(rule) for rule in rows]}


@router.get("/inspector/api/open")
def list_open(
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=DIAL_CAP, ge=1, le=50),
    x_telegram_init_data: Optional[str] = Header(default=None),
) -> dict:
    """Top-level unresolved parents in attention order (for the open dial)."""
    user_id, _display_name, _chat_id = resolve_viewer(x_telegram_init_data)
    if user_id is None:
        return {"items": [], "total": 0, "offset": offset}
    with open_db_session() as db:
        total = count_open_roots(db, user_id)
        rows = list_open_items_by_attention(
            db, user_id, limit=limit, offset=offset, roots_only=True
        )
        return {
            "items": [summarize_root(db, user_id, item) for item in rows],
            "total": total,
            "offset": offset,
        }


@router.get("/inspector/api/done")
def list_done(
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=DIAL_CAP, ge=1, le=50),
    x_telegram_init_data: Optional[str] = Header(default=None),
) -> dict:
    """Top-level recently completed parents (for the done dial)."""
    user_id, _display_name, _chat_id = resolve_viewer(x_telegram_init_data)
    if user_id is None:
        return {"items": [], "total": 0, "offset": offset, "days": DONE_RECENT_DAYS}
    since = recent_done_since()
    with open_db_session() as db:
        total = count_completed_roots_since(db, user_id, since=since)
        rows = list_recent_completed(
            db, user_id, since=since, limit=limit, offset=offset, roots_only=True
        )
        return {
            "items": [summarize_root(db, user_id, item) for item in rows],
            "total": total,
            "offset": offset,
            "days": DONE_RECENT_DAYS,
        }


@router.get("/inspector/api/items/{item_id}")
def read_item(
    item_id: str,
    x_telegram_init_data: Optional[str] = Header(default=None),
) -> dict:
    user_id, _display_name, _chat_id = resolve_viewer(x_telegram_init_data)
    with open_db_session() as db:
        item = find_owned_item(db, user_id, item_id) if user_id else None
        if item is None:
            raise HTTPException(status_code=404, detail="item not found")
        parent = None
        if item.parent_id:
            parent_row = find_owned_item(db, user_id, item.parent_id)
            if parent_row is not None:
                parent = {"id": parent_row.id, "title": parent_row.title}
        history = list_item_history(db, item.id)
        message_ids = [row.message_id for row in history if row.message_id]
        messages = load_messages(db, user_id, message_ids)
        children = list_child_items(db, user_id, item.id)
        return {
            "item": describe_item(item),
            "parent": parent,
            "children": [summarize_item(child) for child in children],
            "history": [describe_history(row) for row in history],
            "messages": [describe_message(row) for row in messages],
        }
