"""The Clerk keeps recurring commitments filled in, without duplicates, across restarts."""

from __future__ import annotations

import os
import uuid
from datetime import date, datetime, timedelta, timezone

import pytest
from dotenv import load_dotenv
from sqlalchemy import func, select, text

load_dotenv()

from clerk import run_once
from clerk import occurrences as clerk_occurrences
from clerk.scheduler import CLERK_LOCK_KEY
from memory.db import open_db_session, get_engine
from memory.models import Item, ItemHistory, RecurrenceRule
from memory.repository.ingress import run_ingress_turn
from tools import ManageCommitmentsArgs
from tools.manage_commitments import run as run_manage

needs_db = pytest.mark.skipif(
    not (os.getenv("DATABASE_URL") or "").strip(),
    reason="DATABASE_URL is required for Clerk tests",
)

NOW = datetime(2026, 12, 9, 10, 0, tzinfo=timezone.utc)  # a Wednesday


def disable_sweep(_now: datetime) -> int:
    return 0


def make_founder_turn():
    return run_ingress_turn(
        platform="telegram",
        platform_user_id=f"clerk_{uuid.uuid4().hex[:12]}",
        role="user",
        text="record this",
    )


def make_rule(turn=None, now: datetime = NOW, **payload) -> str:
    turn = turn or make_founder_turn()
    payload.setdefault("title", "Hit the gym")
    payload.setdefault("type", "task")
    with open_db_session() as db:
        rule_id, _ = run_manage(
            db,
            ManageCommitmentsArgs.model_validate({"action": "create", **payload}),
            user_id=turn.user_id,
            message_id=turn.message_id,
            now=now,
        )
    return rule_id


def collect_keys(rule_id: str) -> list[str]:
    with open_db_session() as db:
        return list(
            db.scalars(
                select(Item.occurrence_key)
                .where(Item.recurrence_rule_id == rule_id)
                .order_by(Item.occurrence_key)
            ).all()
        )


def build_rule_row(rule_id: str) -> RecurrenceRule:
    with open_db_session() as db:
        rule = db.get(RecurrenceRule, rule_id)
        db.expunge(rule)
    return rule


def test_the_clerk_wakes_every_ten_minutes_by_default(monkeypatch) -> None:
    from settings import read_clerk_interval_minutes

    monkeypatch.delenv("CLERK_INTERVAL_MINUTES", raising=False)
    assert read_clerk_interval_minutes() == 10


@needs_db
def test_a_second_pass_changes_nothing() -> None:
    rule_id = make_rule(pattern="daily")
    before = collect_keys(rule_id)
    first = run_once(NOW, sweep=disable_sweep)
    second = run_once(NOW, sweep=disable_sweep)
    assert first.ran and second.ran
    assert collect_keys(rule_id) == before
    assert len(before) == len(set(before))


@needs_db
def test_the_window_moves_forward_as_days_pass_without_duplicates() -> None:
    rule_id = make_rule(pattern="daily")
    assert build_rule_row(rule_id).generated_through == date(2026, 12, 23)

    for day in range(1, 6):
        run_once(NOW + timedelta(days=day), sweep=disable_sweep)
    got = collect_keys(rule_id)
    assert got[0] == "2026-12-09" and got[-1] == "2026-12-28"  # always 14 days ahead
    assert len(got) == len(set(got)) == 20
    assert build_rule_row(rule_id).generated_through == date(2026, 12, 28)


@needs_db
def test_the_clerk_keeps_fourteen_days_filled_for_a_weekly_count() -> None:
    rule_id = make_rule(pattern="weekly_count", times_per_week=3)
    run_once(NOW + timedelta(days=5), sweep=disable_sweep)  # Monday 14 Dec
    got = collect_keys(rule_id)
    assert got == sorted(set(got))
    assert all(f"2026-W{week}-{n}" in got for week in (50, 51, 52, 53) for n in (1, 2, 3))


@needs_db
def test_a_lost_progress_marker_cannot_create_duplicates() -> None:
    """Restart safety: even if generated_through is forgotten, the database refuses repeats."""
    rule_id = make_rule(pattern="daily")
    before = collect_keys(rule_id)
    with open_db_session() as db:
        db.get(RecurrenceRule, rule_id).generated_through = None
    run_once(NOW, sweep=disable_sweep)
    assert collect_keys(rule_id) == before


@needs_db
def test_a_long_outage_catches_up_only_a_month() -> None:
    rule_id = make_rule(pattern="daily")
    much_later = NOW + timedelta(days=90)
    run_once(much_later, sweep=disable_sweep)
    got = collect_keys(rule_id)
    assert "2026-12-09" in got  # the first batch stays
    gap = [k for k in got if "2026-12-24" <= k < "2027-02-06"]
    assert gap == []  # nothing before today minus 31 days that was not already there
    assert got[-1] == (much_later.date() + timedelta(days=14)).isoformat()
    assert len(got) == len(set(got))
    recent = [k for k in got if k >= (much_later.date() - timedelta(days=31)).isoformat()]
    assert len(recent) == 31 + 14 + 1


@needs_db
def test_nothing_is_made_after_the_end_date_and_the_rule_ends_once() -> None:
    rule_id = make_rule(pattern="daily", end_date="2026-12-12")
    assert collect_keys(rule_id) == ["2026-12-09", "2026-12-10", "2026-12-11", "2026-12-12"]

    run_once(NOW + timedelta(days=2), sweep=disable_sweep)  # 11 Dec: end date not yet past
    assert build_rule_row(rule_id).status == "active"

    run_once(NOW + timedelta(days=4), sweep=disable_sweep)  # 13 Dec
    assert build_rule_row(rule_id).status == "ended"
    run_once(NOW + timedelta(days=30), sweep=disable_sweep)
    assert collect_keys(rule_id) == ["2026-12-09", "2026-12-10", "2026-12-11", "2026-12-12"]
    assert build_rule_row(rule_id).status == "ended"


@needs_db
def test_paused_and_ended_rules_are_left_alone() -> None:
    turn = make_founder_turn()
    paused = make_rule(turn, pattern="daily")
    with open_db_session() as db:
        db.get(RecurrenceRule, paused).status = "paused"
    before = collect_keys(paused)
    run_once(NOW + timedelta(days=10), sweep=disable_sweep)
    assert collect_keys(paused) == before


@needs_db
def test_each_occurrence_is_its_own_item_with_its_own_history() -> None:
    rule_id = make_rule(pattern="daily")
    run_once(NOW + timedelta(days=1), sweep=disable_sweep)
    with open_db_session() as db:
        items = db.scalars(select(Item).where(Item.recurrence_rule_id == rule_id)).all()
        assert len({item.id for item in items}) == len(items)
        with_history = db.scalar(
            select(func.count(func.distinct(ItemHistory.item_id))).where(
                ItemHistory.item_id.in_([item.id for item in items]),
                ItemHistory.source == "recurrence_rule",
            )
        )
        assert with_history == len(items)
        # items made by the Clerk (no message) have no message on their history
        clerk_made = db.scalars(
            select(ItemHistory)
            .join(Item, Item.id == ItemHistory.item_id)
            .where(Item.recurrence_rule_id == rule_id, Item.occurrence_key == "2026-12-24")
        ).all()
        assert len(clerk_made) == 1 and clerk_made[0].message_id is None


@needs_db
def test_one_broken_rule_does_not_stop_the_others(monkeypatch) -> None:
    broken = make_rule(pattern="daily", title="Broken")
    fine = make_rule(pattern="daily", title="Fine")
    real = clerk_occurrences.generate_occurrences

    def make_flaky(db, rule, **kwargs):
        if rule.id == broken:
            raise RuntimeError("boom")
        return real(db, rule, **kwargs)

    monkeypatch.setattr(clerk_occurrences, "generate_occurrences", make_flaky)
    report = run_once(NOW + timedelta(days=1), sweep=disable_sweep)
    assert broken in report.occurrences.failed_rules
    assert "2026-12-24" in collect_keys(fine)
    assert "2026-12-24" not in collect_keys(broken)
    assert build_rule_row(broken).generated_through == date(2026, 12, 23)  # rolled back, retried later


@needs_db
def test_only_one_clerk_runs_at_a_time() -> None:
    rule_id = make_rule(pattern="daily")
    before = collect_keys(rule_id)
    with get_engine().connect().execution_options(isolation_level="AUTOCOMMIT") as other:
        assert other.execute(text("SELECT pg_try_advisory_lock(:k)"), {"k": CLERK_LOCK_KEY}).scalar()
        try:
            skipped = run_once(NOW + timedelta(days=3), sweep=disable_sweep)
        finally:
            other.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": CLERK_LOCK_KEY})
    assert skipped.ran is False
    assert collect_keys(rule_id) == before
    assert run_once(NOW + timedelta(days=3), sweep=disable_sweep).ran is True


@needs_db
def test_the_lock_is_released_after_a_pass() -> None:
    run_once(NOW, sweep=disable_sweep)
    with get_engine().connect().execution_options(isolation_level="AUTOCOMMIT") as other:
        assert other.execute(text("SELECT pg_try_advisory_lock(:k)"), {"k": CLERK_LOCK_KEY}).scalar()
        other.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": CLERK_LOCK_KEY})


@needs_db
def test_a_failing_cleanup_does_not_fail_the_pass() -> None:
    def explode(_now: datetime) -> int:
        raise RuntimeError("cleanup broke")

    report = run_once(NOW, sweep=explode)
    assert report.ran and report.traces_deleted == 0


@needs_db
def test_the_app_starts_and_stops_the_clerk(monkeypatch) -> None:
    import asyncio

    from api import app as app_module

    started: list[str] = []

    async def idle_loop(*_a, **_k):
        started.append("started")
        try:
            await asyncio.sleep(3600)
        finally:
            started.append("stopped")

    async def do_nothing(**_kwargs):
        return None

    monkeypatch.setenv("TELEGRAM_WEBHOOK_SECRET", "s")
    monkeypatch.setenv("WEBHOOK_URL", "https://example.test")
    monkeypatch.setattr(app_module, "run_clerk_loop", idle_loop)
    monkeypatch.setattr(app_module.telegram_client, "set_webhook", do_nothing)

    async def drive():
        async with app_module.manage_lifespan(app_module.create_app()):
            await asyncio.sleep(0)

    asyncio.run(drive())
    assert started == ["started", "stopped"]
