"""What may be saved in a trace: secrets removed, every snapshot capped at 64 KiB."""

from __future__ import annotations

import json
import os
import re
from typing import Any, Optional, Tuple

from settings import TRACE_PAYLOAD_CAP_BYTES

REDACTED = "[redacted]"

# Names that mean "this value is a secret", wherever they appear as a key.
_SECRET_KEY = re.compile(
    r"(api[_-]?key|secret|token|password|passwd|authorization|credential|database[_-]?url|dsn)",
    re.IGNORECASE,
)

# Shapes that look like a secret, wherever they appear inside text.
_SECRET_TEXT = [
    re.compile(r"postgres(?:ql)?(?:\+\w+)?://[^\s\"'<>]+", re.IGNORECASE),
    re.compile(r"Bearer\s+[A-Za-z0-9._~+/=\-]{8,}", re.IGNORECASE),
    re.compile(r"\b\d{6,}:[A-Za-z0-9_\-]{30,}\b"),  # Telegram bot token
    re.compile(r"\btgp_[A-Za-z0-9_\-]{8,}"),  # Together
    re.compile(r"\bsk-[A-Za-z0-9_\-]{16,}"),
]

# Environment values that must never be written, even if they appear in plain text.
_SECRET_ENV = (
    "TOGETHER_API_KEY",
    "TELEGRAM_BOT_TOKEN",
    "TELEGRAM_WEBHOOK_SECRET",
    "LAB_ACCESS_TOKEN",
    "DATABASE_URL",
)


def _is_secret_name(key: Any) -> bool:
    if not isinstance(key, str):
        return False
    # input_tokens / max_tokens count tokens; they are numbers, not credentials.
    if key.lower().endswith("tokens"):
        return False
    return bool(_SECRET_KEY.search(key))


def _read_env_secrets() -> list[str]:
    values = []
    for name in _SECRET_ENV:
        value = (os.getenv(name) or "").strip()
        if len(value) >= 6:
            values.append(value)
    # Longest first, so a URL is replaced whole before any piece of it.
    return sorted(values, key=len, reverse=True)


def scrub_text(text: str, secrets: Optional[list[str]] = None) -> str:
    out = text
    for value in secrets if secrets is not None else _read_env_secrets():
        out = out.replace(value, REDACTED)
    for pattern in _SECRET_TEXT:
        out = pattern.sub(REDACTED, out)
    return out


def scrub(value: Any, secrets: Optional[list[str]] = None) -> Any:
    """A copy of value with secrets removed. Keys that name a secret lose their value."""
    secrets = secrets if secrets is not None else _read_env_secrets()
    if isinstance(value, str):
        return scrub_text(value, secrets)
    if isinstance(value, dict):
        out = {}
        for key, item in value.items():
            if _is_secret_name(key) and item not in (None, ""):
                out[key] = REDACTED
            else:
                out[key] = scrub(item, secrets)
        return out
    if isinstance(value, (list, tuple)):
        return [scrub(item, secrets) for item in value]
    return value


def _make_jsonable(value: Any) -> Any:
    return json.loads(json.dumps(value, default=str))


def cap(value: Any, limit: int = TRACE_PAYLOAD_CAP_BYTES) -> Tuple[Any, bool]:
    """(value to store, truncated). Too large becomes a notice with the start of the data."""
    if value is None:
        return None, False
    safe = _make_jsonable(value)
    text = json.dumps(safe, ensure_ascii=False)
    size = len(text.encode("utf-8"))
    if size <= limit:
        return safe, False
    # Leave room for the notice itself; cut on a character boundary.
    budget = max(0, limit - 512)
    preview = text.encode("utf-8")[:budget].decode("utf-8", errors="ignore")
    return {"truncated": True, "original_bytes": size, "preview": preview}, True


def prepare(value: Any) -> Tuple[Any, bool]:
    """Scrub, then cap. This is the only way a payload reaches the database."""
    return cap(scrub(value))
