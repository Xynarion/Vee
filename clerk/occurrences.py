"""Clerk job: create an occurrence when each active rule's next_due is due."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime
from typing import List

from sqlalchemy import select

from memory.db import open_db_session
from memory.models import RecurrenceRule
from memory.repository.recurrence import generate_occurrences, list_active_rule_ids

logger = logging.getLogger(__name__)


@dataclass
class OccurrenceReport:
    rules_checked: int = 0
    occurrences_created: int = 0
    rules_ended: int = 0
    failed_rules: List[str] = field(default_factory=list)


def generate_for_rule(rule_id: str, now: datetime) -> tuple[int, bool]:
    """One rule, one transaction. Returns (occurrences created, rule ended this pass).

    A rule another worker holds, or one that stopped being active, is skipped."""
    with open_db_session() as db:
        rule = db.scalars(
            select(RecurrenceRule)
            .where(RecurrenceRule.id == rule_id)
            .with_for_update(skip_locked=True)
        ).one_or_none()
        if rule is None or rule.status != "active":
            return 0, False
        created = generate_occurrences(db, rule, now=now)
        return len(created), rule.status == "ended"


def run_occurrences(now: datetime) -> OccurrenceReport:
    report = OccurrenceReport()
    with open_db_session() as db:
        rule_ids = list_active_rule_ids(db)
    for rule_id in rule_ids:
        report.rules_checked += 1
        try:
            created, ended = generate_for_rule(rule_id, now)
        except Exception:
            # One broken rule must not stop the others. Its own transaction rolled back.
            logger.exception("Clerk: could not generate occurrences for %s", rule_id)
            report.failed_rules.append(rule_id)
            continue
        report.occurrences_created += created
        report.rules_ended += 1 if ended else 0
    return report
