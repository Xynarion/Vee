"""Validate Telegram Mini App initData (signed proof of who opened the page)."""

from __future__ import annotations

import hashlib
import hmac
import json
import secrets
import time
from typing import Any, Optional
from urllib.parse import parse_qsl, urlencode


def build_display_name(user: dict[str, Any]) -> Optional[str]:
    """First + last from Telegram's user object, or None when empty."""
    parts = [str(user.get("first_name") or "").strip(), str(user.get("last_name") or "").strip()]
    name = " ".join(part for part in parts if part)
    return name or None


def verify_webapp_init_data(
    init_data: str,
    bot_token: str,
    *,
    max_age_seconds: int = 86400,
) -> dict[str, Any]:
    """Check Telegram's HMAC and return parsed fields. Raises ValueError when untrusted."""
    raw = (init_data or "").strip()
    token = (bot_token or "").strip()
    if not raw or not token:
        raise ValueError("missing init data or bot token")

    pairs = dict(parse_qsl(raw, keep_blank_values=True))
    received_hash = pairs.pop("hash", None)
    if not received_hash:
        raise ValueError("missing hash")

    data_check = "\n".join(f"{key}={value}" for key, value in sorted(pairs.items()))
    secret = hmac.new(b"WebAppData", token.encode(), hashlib.sha256).digest()
    calculated = hmac.new(secret, data_check.encode(), hashlib.sha256).hexdigest()
    if not secrets.compare_digest(calculated, received_hash):
        raise ValueError("invalid signature")

    try:
        auth_date = int(pairs.get("auth_date") or "0")
    except ValueError as exc:
        raise ValueError("invalid auth_date") from exc
    if max_age_seconds > 0 and (time.time() - auth_date) > max_age_seconds:
        raise ValueError("init data expired")

    user_raw = pairs.get("user")
    if not user_raw:
        raise ValueError("missing user")
    try:
        user = json.loads(user_raw)
    except json.JSONDecodeError as exc:
        raise ValueError("invalid user") from exc
    if not isinstance(user, dict) or user.get("id") is None:
        raise ValueError("invalid user")

    return {"user": user, "auth_date": auth_date, "pairs": pairs}


def build_webapp_init_data(
    bot_token: str,
    user: dict[str, Any],
    *,
    auth_date: Optional[int] = None,
) -> str:
    """Build a signed initData string for tests."""
    stamp = int(time.time()) if auth_date is None else auth_date
    pairs = {
        "auth_date": str(stamp),
        "user": json.dumps(user, separators=(",", ":")),
    }
    data_check = "\n".join(f"{key}={value}" for key, value in sorted(pairs.items()))
    secret = hmac.new(b"WebAppData", bot_token.encode(), hashlib.sha256).digest()
    digest = hmac.new(secret, data_check.encode(), hashlib.sha256).hexdigest()
    pairs["hash"] = digest
    return urlencode(pairs)
