"""App defaults that may later move to env / per-user prefs.

Not domain enums — change these without changing the product schema.
"""

from __future__ import annotations

import os

DEFAULT_TIMEZONE = "Europe/London"
STATE_HISTORY_WINDOW = 10


def _read_int(name: str, default: int, *, minimum: int = 1) -> int:
    raw = (os.getenv(name) or "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        return default
    return value if value >= minimum else default


def _read_float(name: str, default: float) -> float:
    raw = (os.getenv(name) or "").strip()
    if not raw:
        return default
    try:
        value = float(raw)
    except ValueError:
        return default
    return value if value >= 0 else default


def _read_bool(name: str, default: bool) -> bool:
    raw = (os.getenv(name) or "").strip().lower()
    if not raw:
        return default
    return raw not in {"0", "false", "no", "off"}


# --- Clerk and recurring commitments (read at call time so tests can set env) ---


def read_clerk_interval_minutes() -> int:
    return _read_int("CLERK_INTERVAL_MINUTES", 10)


def get_recurrence_horizon_days() -> int:
    """Deprecated: create-on-due no longer prefills a horizon. Kept for env compatibility."""
    return _read_int("RECURRENCE_HORIZON_DAYS", 14)


def get_recurrence_catchup_days() -> int:
    """How far back create-on-due may mint missed days after an outage."""
    return _read_int("RECURRENCE_CATCHUP_DAYS", 31)


# --- Traces ---

TRACE_PAYLOAD_CAP_BYTES = 64 * 1024


def check_trace_enabled() -> bool:
    return _read_bool("TRACE_ENABLED", True)


def read_trace_retention_days() -> int:
    return _read_int("TRACE_RETENTION_DAYS", 30)


def read_trace_input_usd_per_mtok() -> float:
    return _read_float("TRACE_INPUT_USD_PER_MTOK", 0.17)


def read_trace_output_usd_per_mtok() -> float:
    return _read_float("TRACE_OUTPUT_USD_PER_MTOK", 0.25)


# --- Inference (Together cloud / Ollama local) ---

INFERENCE_PROVIDERS = frozenset({"together", "ollama"})
DEFAULT_TOGETHER_MODEL = "Qwen/Qwen3.5-9B"
DEFAULT_TOGETHER_BASE_URL = "https://api.together.xyz"
DEFAULT_OLLAMA_MODEL = "qwen3.5:9b"
DEFAULT_OLLAMA_BASE_URL = "http://127.0.0.1:11434"


def read_inference_provider() -> str:
    """together | ollama. Unknown values fall back to together."""
    raw = (os.getenv("INFERENCE_PROVIDER") or "together").strip().lower()
    return raw if raw in INFERENCE_PROVIDERS else "together"


def read_together_api_key() -> str:
    return (os.getenv("TOGETHER_API_KEY") or "").strip()


def read_together_model() -> str:
    return (os.getenv("TOGETHER_MODEL") or DEFAULT_TOGETHER_MODEL).strip() or DEFAULT_TOGETHER_MODEL


def read_together_base_url() -> str:
    raw = (os.getenv("TOGETHER_BASE_URL") or DEFAULT_TOGETHER_BASE_URL).strip()
    return (raw or DEFAULT_TOGETHER_BASE_URL).rstrip("/")


def read_ollama_base_url() -> str:
    raw = (os.getenv("OLLAMA_BASE_URL") or DEFAULT_OLLAMA_BASE_URL).strip()
    return (raw or DEFAULT_OLLAMA_BASE_URL).rstrip("/")


def read_ollama_model() -> str:
    return (os.getenv("OLLAMA_MODEL") or DEFAULT_OLLAMA_MODEL).strip() or DEFAULT_OLLAMA_MODEL


def read_inference_model() -> str:
    """Model id for the active provider."""
    if read_inference_provider() == "ollama":
        return read_ollama_model()
    return read_together_model()


def check_inference_live_ready() -> bool:
    """True when live inference can run for the configured provider."""
    if read_inference_provider() == "ollama":
        return True
    return bool(read_together_api_key())
