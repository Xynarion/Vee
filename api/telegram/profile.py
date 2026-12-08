"""A Telegram user's name, read live from Telegram. Nothing here writes to the database.

A name lives only in a small in-memory cache for CACHE_SECONDS, so the Lab can show it
without a column for it. A failed lookup gives None and the Lab falls back to the id.
Names and ids are never written to the logs."""

from __future__ import annotations

import logging
import time
from typing import Any, Dict, Optional, Tuple

import httpx

from api.telegram.client import call_telegram_api

logger = logging.getLogger(__name__)

CACHE_SECONDS = 300.0
MAX_CACHE_ENTRIES = 500  # enough for a few Access Bay pages; drop the oldest when full
_cache: Dict[str, Tuple[float, Optional[str]]] = {}


def _remember(chat_id: str, name: Optional[str]) -> None:
    _cache[chat_id] = (time.monotonic() + CACHE_SECONDS, name)
    if len(_cache) <= MAX_CACHE_ENTRIES:
        return
    # Drop the entries that expire soonest so a long Lab session cannot grow without bound.
    for key, _ in sorted(_cache.items(), key=lambda item: item[1][0])[: len(_cache) - MAX_CACHE_ENTRIES]:
        _cache.pop(key, None)


def format_display_name(chat: Dict[str, Any]) -> Optional[str]:
    """First and last name when Telegram gives them, else the @username, else None."""
    parts = [str(chat.get(key) or "").strip() for key in ("first_name", "last_name")]
    name = " ".join(part for part in parts if part)
    if name:
        return name
    username = str(chat.get("username") or "").strip()
    return f"@{username}" if username else None


async def ask_telegram_for_name(chat_id: str) -> Optional[str]:
    """Ask Telegram (getChat) for this user's name. Any failure gives None."""
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await client.post(call_telegram_api("getChat"), json={"chat_id": chat_id})
            response.raise_for_status()
            payload = response.json()
    except Exception:  # noqa: BLE001 - a missing token, a timeout or a bad reply all mean "no name"
        logger.warning("could not read a name from Telegram")
        return None
    if not payload.get("ok"):
        return None
    return format_display_name(payload.get("result") or {})


async def fetch_display_name(chat_id: str) -> Optional[str]:
    """The name for this chat id: from the in-memory cache when it is fresh, else from Telegram."""
    cached = _cache.get(chat_id)
    if cached is not None and cached[0] > time.monotonic():
        return cached[1]
    name = await ask_telegram_for_name(chat_id)
    _remember(chat_id, name)
    return name
