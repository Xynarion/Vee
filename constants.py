"""Domain invariants — shared by memory, llm, and api.

These are product/schema facts, not env knobs. Tunable defaults live in settings.py.
"""

from __future__ import annotations

import re

# --- items (matches DB enums / LLM tool args) ---

ITEM_TYPES = frozenset({"task", "event"})

ITEM_STATUSES = frozenset(
    {"todo", "in_progress", "blocked", "completed", "dropped", "cancelled"}
)

# On the plate for M3 assemble / active list queries
ACTIVE_STATUSES = frozenset({"todo", "in_progress"})

ITEM_WORK_MODES = frozenset({"research", "building", "marketing", "personal"})

# Matches memory.db.new_id("itm") → itm_ + 16 hex chars
ITEM_ID_RE = re.compile(r"^itm_[0-9a-f]{16}$")

# --- recurring commitments ---

# Matches memory.db.new_id("rec") → rec_ + 16 hex chars
RULE_ID_RE = re.compile(r"^rec_[0-9a-f]{16}$")

RECURRENCE_PATTERNS = frozenset({"daily", "weekly_count", "weekly_days", "monthly_day"})
RECURRENCE_STATUSES = frozenset({"active", "paused", "ended"})

# Monday first, so the index is datetime.weekday()
WEEKDAY_NAMES = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")

# --- company roles ---

COMPANY_ROLES = frozenset({"founder", "developer"})
DEFAULT_COMPANY_ROLE = "founder"

# --- Retrieve / testify (M6+) ---

WORKLOAD_BUCKETS = ("today", "past", "future", "unset")
