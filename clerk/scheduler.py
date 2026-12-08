"""The Clerk's clock: wakes up on an interval and runs its jobs under one advisory lock."""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Callable, Optional

from sqlalchemy import text

from clerk.occurrences import OccurrenceReport, run_occurrences
from memory.db import get_engine
from settings import read_clerk_interval_minutes

logger = logging.getLogger(__name__)

# One number every backend replica agrees on. Only one replica runs a sweep at a time.
CLERK_LOCK_KEY = 7_302_026_001


@dataclass
class ClerkReport:
    ran: bool
    occurrences: Optional[OccurrenceReport] = None
    traces_deleted: int = 0


def _sweep_traces(now: datetime) -> int:
    from clerk.retention import sweep_traces

    return sweep_traces(now)


def run_once(
    now: Optional[datetime] = None,
    *,
    sweep: Optional[Callable[[datetime], int]] = None,
) -> ClerkReport:
    """One Clerk pass. Returns ran=False when another replica already holds the lock."""
    moment = now or datetime.now(timezone.utc)
    # AUTOCOMMIT: the lock belongs to this connection, and nothing sits idle in a transaction.
    with get_engine().connect().execution_options(isolation_level="AUTOCOMMIT") as lock_conn:
        got = lock_conn.execute(
            text("SELECT pg_try_advisory_lock(:key)"), {"key": CLERK_LOCK_KEY}
        ).scalar()
        if not got:
            logger.info("Clerk: another worker is running; skipping this pass")
            return ClerkReport(ran=False)
        try:
            report = ClerkReport(ran=True, occurrences=run_occurrences(moment))
            try:
                report.traces_deleted = (sweep or _sweep_traces)(moment)
            except Exception:
                logger.exception("Clerk: trace cleanup failed")
            if report.occurrences and report.occurrences.occurrences_created:
                logger.info(
                    "Clerk: %s occurrences created across %s rules",
                    report.occurrences.occurrences_created,
                    report.occurrences.rules_checked,
                )
            return report
        finally:
            lock_conn.execute(
                text("SELECT pg_advisory_unlock(:key)"), {"key": CLERK_LOCK_KEY}
            )


async def run_clerk_loop(interval_minutes: Optional[int] = None) -> None:
    """Run immediately (so a restart catches up), then every interval, until cancelled."""
    minutes = interval_minutes if interval_minutes is not None else read_clerk_interval_minutes()
    while True:
        try:
            await asyncio.to_thread(run_once)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Clerk: pass failed; will try again next time")
        await asyncio.sleep(max(1, minutes) * 60)
