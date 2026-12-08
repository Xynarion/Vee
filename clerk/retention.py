"""Clerk job: delete traces older than TRACE_RETENTION_DAYS."""

from __future__ import annotations

import logging
from datetime import datetime, timedelta

from sqlalchemy import delete

from lab.models.tracer import TraceTurn
from memory.db import open_db_session
from settings import read_trace_retention_days

logger = logging.getLogger(__name__)


def sweep_traces(now: datetime) -> int:
    """Remove old trace turns. Their operations go with them (database cascade)."""
    cutoff = now - timedelta(days=read_trace_retention_days())
    with open_db_session() as db:
        result = db.execute(delete(TraceTurn).where(TraceTurn.started_at < cutoff))
        removed = result.rowcount or 0
    if removed:
        logger.info("Clerk: removed %s old traces", removed)
    return removed
