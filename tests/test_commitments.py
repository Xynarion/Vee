"""manage_commitments writes recurrence rules and their occurrences into Progress Memory."""

from __future__ import annotations

import os
import uuid
from datetime import date, datetime, time, timezone

import pytest
from dotenv import load_dotenv
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

load_dotenv()

from memory.db import open_db_session
from memory.models import Item, ItemHistory, RecurrenceRule
from memory.repository.ingress import run_ingress_turn
from memory.repository.recurrence import generate_occurrences, list_rules_for_plate
from memory.domain.snapshots import Turn
from tools import ManageCommitmentsArgs, ManageCommitmentsCall
from tools.execute import execute_plan
from tools.manage_commitments import run as run_manage

needs_db = pytest.mark.skipif(
    not (os.getenv("DATABASE_URL") or "").strip(),
    reason="DATABASE_URL is required for commitment write tests",
)

# Wednesday 9 December 2026, 10:00 UTC (also 10:00 in London in winter)
NOW = datetime(2026, 12, 9, 10, 0, tzinfo=timezone.utc)


def make_founder(prefix: str = "cmt") -> Turn:
    return run_ingress_turn(
        platform="telegram",
        platform_user_id=f"{prefix}_{uuid.uuid4().hex[:12]}",
        role="user",
        text="record this",
    )


def build_args(**payload) -> ManageCommitmentsArgs:
    return ManageCommitmentsArgs.model_validate(payload)


def make(turn: Turn, now: datetime = NOW, **payload) -> str:
    with open_db_session() as db:
        rule_id, _ = run_manage(
            db, build_args(action="create", **payload), user_id=turn.user_id,
            message_id=turn.message_id, now=now,
        )
    return rule_id


def change(turn: Turn, rule_id: str, now: datetime = NOW, **payload) -> dict:
    with open_db_session() as db:
        _, written = run_manage(
            db, build_args(action="update", id=rule_id, **payload), user_id=turn.user_id,
            message_id=turn.message_id, now=now,
        )
    return written


def build_occurrences(rule_id: str) -> list[Item]:
    with open_db_session() as db:
        rows = db.scalars(
            select(Item).where(Item.recurrence_rule_id == rule_id).order_by(Item.occurrence_key)
        ).all()
        db.expunge_all()
    return list(rows)


def load_rule(rule_id: str) -> RecurrenceRule:
    with open_db_session() as db:
        rule = db.get(RecurrenceRule, rule_id)
        db.expunge(rule)
    return rule


# --- the contract ---------------------------------------------------------------


def test_create_needs_title_type_and_pattern() -> None:
    for missing in ("title", "type", "pattern"):
        payload = {"action": "create", "title": "Gym", "type": "task", "pattern": "daily"}
        payload.pop(missing)
        with pytest.raises(ValidationError):
            build_args(**payload)


def test_create_takes_no_id_and_no_status() -> None:
    base = {"action": "create", "title": "Gym", "type": "task", "pattern": "daily"}
    with pytest.raises(ValidationError):
        build_args(**base, id="rec_" + "a" * 16)
    with pytest.raises(ValidationError):
        build_args(**base, status="paused")


def test_update_needs_an_id_and_a_change() -> None:
    with pytest.raises(ValidationError):
        build_args(action="update", title="Gym")
    with pytest.raises(ValidationError):
        build_args(action="update", id="rec_" + "a" * 16)
    with pytest.raises(ValidationError):
        build_args(action="update", id="itm_" + "a" * 16, title="Gym")


def test_a_pattern_must_come_with_its_own_detail() -> None:
    base = {"action": "create", "title": "Gym", "type": "task"}
    with pytest.raises(ValidationError):
        build_args(**base, pattern="weekly_days")
    with pytest.raises(ValidationError):
        build_args(**base, pattern="weekly_count")
    with pytest.raises(ValidationError):
        build_args(**base, pattern="monthly_day")
    with pytest.raises(ValidationError):
        build_args(**base, pattern="daily", times_per_week=3)
    with pytest.raises(ValidationError):
        build_args(**base, pattern="weekly_days", weekdays=["mon"], times_per_week=2)
    build_args(**base, pattern="weekly_days", weekdays=["MON", " thu "])


def test_values_are_checked() -> None:
    base = {"action": "create", "title": "Gym", "type": "task"}
    with pytest.raises(ValidationError):
        build_args(**base, pattern="weekly_count", times_per_week=8)
    with pytest.raises(ValidationError):
        build_args(**base, pattern="monthly_day", month_day=32)
    with pytest.raises(ValidationError):
        build_args(**base, pattern="weekly_days", weekdays=["monday"])
    with pytest.raises(ValidationError):
        build_args(**base, pattern="weekly_days", weekdays=["mon", "mon"])
    with pytest.raises(ValidationError):
        build_args(**base, pattern="daily", duration_minutes=0)
    with pytest.raises(ValidationError):
        build_args(**base, pattern="daily", nonsense=True)


def test_an_event_needs_a_start_time() -> None:
    with pytest.raises(ValidationError):
        build_args(action="create", title="Standup", type="event", pattern="weekly_days", weekdays=["thu"])
    build_args(
        action="create", title="Standup", type="event", pattern="weekly_days",
        weekdays=["thu"], start_time="11:00",
    )


def test_end_date_cannot_precede_start_date() -> None:
    with pytest.raises(ValidationError):
        build_args(
            action="create", title="Gym", type="task", pattern="daily",
            start_date="2026-12-10", end_date="2026-12-01",
        )


def test_the_call_is_in_the_allowlist() -> None:
    call = ManageCommitmentsCall.model_validate(
        {"name": "manage_commitments", "args": {"action": "create", "title": "Gym", "type": "task", "pattern": "daily"}}
    )
    assert call.args.pattern == "daily"


def test_a_commitment_type_cannot_change_and_ids_cannot_be_cleared() -> None:
    with pytest.raises(ValidationError):
        build_args(action="update", id="rec_" + "a" * 16, type="event")
    with pytest.raises(ValidationError):
        build_args(action="update", id="rec_" + "a" * 16, title=None)


# --- creating -------------------------------------------------------------------


@needs_db
def test_gym_three_times_a_week_waits_for_sunday_then_makes_three() -> None:
    turn = make_founder()
    rule_id = make(turn, title="Hit the gym", type="task", pattern="weekly_count", times_per_week=3)

    rule = load_rule(rule_id)
    assert rule.status == "active"
    assert rule.start_date == date(2026, 12, 9)
    assert rule.next_due == date(2026, 12, 13)
    assert build_occurrences(rule_id) == []

    sunday = datetime(2026, 12, 13, 10, 0, tzinfo=timezone.utc)
    with open_db_session() as db:
        generate_occurrences(db, db.get(RecurrenceRule, rule_id), now=sunday, message_id=turn.message_id)

    rows = build_occurrences(rule_id)
    keys = [row.occurrence_key for row in rows]
    assert keys == ["2026-W50-1", "2026-W50-2", "2026-W50-3"]
    first = rows[0]
    assert first.title == "Hit the gym" and first.type == "task" and first.status == "todo"
    assert first.due_at.isoformat() == "2026-12-13T23:59:59+00:00"
    assert first.recurrence_rule_id == rule_id
    assert load_rule(rule_id).next_due == date(2026, 12, 20)


@needs_db
def test_every_occurrence_has_its_own_created_history_from_the_rule() -> None:
    turn = make_founder()
    rule_id = make(turn, title="Daily note", type="task", pattern="daily")
    rows = build_occurrences(rule_id)
    assert [row.occurrence_key for row in rows] == ["2026-12-09"]
    with open_db_session() as db:
        for row in rows:
            history = db.scalars(select(ItemHistory).where(ItemHistory.item_id == row.id)).all()
            assert [(h.kind, h.source) for h in history] == [("created", "recurrence_rule")]
            assert history[0].message_id == turn.message_id
            assert history[0].changes["occurrence_key"] == row.occurrence_key


@needs_db
def test_weekly_event_gets_start_and_end_on_the_chosen_days() -> None:
    turn = make_founder()
    rule_id = make(
        turn, title="Weekly standup", type="event", pattern="weekly_days",
        weekdays=["mon", "thu"], start_time="11:00", duration_minutes=30,
    )
    assert load_rule(rule_id).next_due == date(2026, 12, 10)
    assert build_occurrences(rule_id) == []

    thursday = datetime(2026, 12, 10, 10, 0, tzinfo=timezone.utc)
    with open_db_session() as db:
        generate_occurrences(db, db.get(RecurrenceRule, rule_id), now=thursday, message_id=turn.message_id)

    rows = build_occurrences(rule_id)
    assert [row.occurrence_key for row in rows] == ["2026-12-10"]
    assert rows[0].start_at.isoformat() == "2026-12-10T11:00:00+00:00"
    assert rows[0].end_at.isoformat() == "2026-12-10T11:30:00+00:00"
    assert rows[0].due_at is None
    assert load_rule(rule_id).next_due == date(2026, 12, 14)


@needs_db
def test_commitment_with_an_end_date_stops_there_and_ends() -> None:
    turn = make_founder()
    rule_id = make(
        turn, title="Sprint review", type="task", pattern="daily", end_date="2026-12-11",
    )
    assert [row.occurrence_key for row in build_occurrences(rule_id)] == ["2026-12-09"]
    assert load_rule(rule_id).status == "active"
    assert load_rule(rule_id).next_due == date(2026, 12, 10)

    later = datetime(2026, 12, 12, 10, 0, tzinfo=timezone.utc)
    with open_db_session() as db:
        rule = db.get(RecurrenceRule, rule_id)
        created = generate_occurrences(db, rule, now=later)
        assert len(created) == 2  # Dec 10 and Dec 11
        assert rule.status == "ended"
        assert rule.next_due is None
    assert [row.occurrence_key for row in build_occurrences(rule_id)] == [
        "2026-12-09",
        "2026-12-10",
        "2026-12-11",
    ]


@needs_db
def test_the_same_slot_cannot_exist_twice() -> None:
    turn = make_founder()
    rule_id = make(turn, title="Daily note", type="task", pattern="daily")
    rows = build_occurrences(rule_id)

    with open_db_session() as db:
        rule = db.get(RecurrenceRule, rule_id)
        rule.next_due = date(2026, 12, 9)
        assert generate_occurrences(db, rule, now=NOW) == []  # repeat run adds nothing
    assert len(build_occurrences(rule_id)) == len(rows)

    with pytest.raises(IntegrityError):
        with open_db_session() as db:
            db.add(
                Item(
                    id="itm_" + uuid.uuid4().hex[:16], user_id=turn.user_id, type="task",
                    title="Duplicate", status="todo", flags=[],
                    recurrence_rule_id=rule_id, occurrence_key=rows[0].occurrence_key,
                )
            )


@needs_db
def test_one_off_items_are_not_affected_by_the_unique_pair() -> None:
    turn = make_founder()
    with open_db_session() as db:
        for n in range(2):
            db.add(
                Item(
                    id="itm_" + uuid.uuid4().hex[:16], user_id=turn.user_id, type="task",
                    title=f"One-off {n}", status="todo", flags=[],
                )
            )


@needs_db
def test_an_occurrence_needs_its_key() -> None:
    turn = make_founder()
    rule_id = make(turn, title="Daily note", type="task", pattern="daily")
    with pytest.raises(IntegrityError):
        with open_db_session() as db:
            db.add(
                Item(
                    id="itm_" + uuid.uuid4().hex[:16], user_id=turn.user_id, type="task",
                    title="No key", status="todo", flags=[], recurrence_rule_id=rule_id,
                )
            )


# --- updating -------------------------------------------------------------------


@needs_db
def test_changing_the_days_cancels_today_when_it_no_longer_fits_and_sets_next_due() -> None:
    turn = make_founder()
    rule_id = make(
        turn, title="Review", type="task", pattern="weekly_days", weekdays=["mon", "wed"],
    )
    before = {row.occurrence_key: row for row in build_occurrences(rule_id)}
    assert list(before) == ["2026-12-09"]  # Wednesday today
    assert load_rule(rule_id).next_due == date(2026, 12, 14)

    written = change(turn, rule_id, weekdays=["mon", "fri"])
    assert written["occurrences_cancelled"] == 1
    after = {row.occurrence_key: row for row in build_occurrences(rule_id)}
    assert after["2026-12-09"].status == "cancelled"
    assert load_rule(rule_id).next_due == date(2026, 12, 11)


@needs_db
def test_started_completed_and_past_occurrences_are_never_touched() -> None:
    turn = make_founder()
    rule_id = make(
        turn, title="Review", type="task", pattern="daily",
        start_date="2026-12-07",
    )
    rows = {row.occurrence_key: row for row in build_occurrences(rule_id)}
    assert set(rows) == {"2026-12-07", "2026-12-08", "2026-12-09"}
    with open_db_session() as db:
        db.get(Item, rows["2026-12-07"].id).status = "completed"
        db.get(Item, rows["2026-12-08"].id).status = "in_progress"

    change(turn, rule_id, pattern="weekly_days", weekdays=["mon"])
    after = {row.occurrence_key: row for row in build_occurrences(rule_id)}
    assert after["2026-12-07"].status == "completed"  # past: untouched
    assert after["2026-12-08"].status == "in_progress"  # past: untouched
    assert after["2026-12-09"].status == "cancelled"  # today no longer fits
    assert load_rule(rule_id).next_due == date(2026, 12, 14)  # next Monday


@needs_db
def test_changing_title_and_time_refreshes_upcoming_occurrences() -> None:
    turn = make_founder()
    rule_id = make(
        turn, title="Standup", type="event", pattern="weekly_days",
        weekdays=["thu"], start_time="11:00", duration_minutes=30,
    )
    thursday = datetime(2026, 12, 10, 10, 0, tzinfo=timezone.utc)
    with open_db_session() as db:
        generate_occurrences(db, db.get(RecurrenceRule, rule_id), now=thursday, message_id=turn.message_id)

    change(turn, rule_id, now=thursday, title="Team standup", start_time="14:00")
    rows = build_occurrences(rule_id)
    assert rows[0].title == "Team standup"
    assert rows[0].start_at.isoformat() == "2026-12-10T14:00:00+00:00"
    assert rows[0].end_at.isoformat() == "2026-12-10T14:30:00+00:00"


@needs_db
def test_ending_a_commitment_sets_the_end_date_to_today_and_stops_the_rest() -> None:
    turn = make_founder()
    rule_id = make(turn, title="Review", type="task", pattern="daily")
    written = change(turn, rule_id, status="ended")
    assert written["status"] == "ended"
    rule = load_rule(rule_id)
    assert rule.status == "ended" and rule.end_date == date(2026, 12, 9)
    rows = build_occurrences(rule_id)
    assert rows[0].occurrence_key == "2026-12-09" and rows[0].status == "todo"
    assert all(row.status == "cancelled" for row in rows[1:])

    with pytest.raises(Exception):
        change(turn, rule_id, title="Again")


@needs_db
def test_pause_and_resume_do_not_backfill_the_gap() -> None:
    turn = make_founder()
    rule_id = make(turn, title="Review", type="task", pattern="daily")
    change(turn, rule_id, status="paused")
    assert load_rule(rule_id).status == "paused"
    assert list_rules_for_plate_for(turn) == [rule_id]

    with open_db_session() as db:
        rule = db.get(RecurrenceRule, rule_id)
        assert generate_occurrences(db, rule, now=NOW) == []  # the Clerk skips paused rules itself

    much_later = datetime(2026, 12, 30, 10, 0, tzinfo=timezone.utc)
    change(turn, rule_id, now=much_later, status="active")
    keys = [row.occurrence_key for row in build_occurrences(rule_id)]
    assert "2026-12-29" not in keys  # nothing is made for the paused gap before today
    assert "2026-12-30" in keys
    assert load_rule(rule_id).next_due == date(2026, 12, 31)


def list_rules_for_plate_for(turn: Turn) -> list[str]:
    with open_db_session() as db:
        return [rule.id for rule in list_rules_for_plate(db, turn.user_id)]


@needs_db
def test_end_date_can_be_set_moved_and_cleared() -> None:
    turn = make_founder()
    rule_id = make(turn, title="Review", type="task", pattern="daily")
    change(turn, rule_id, end_date="2026-12-12")
    assert load_rule(rule_id).end_date == date(2026, 12, 12)
    assert load_rule(rule_id).next_due == date(2026, 12, 10)
    assert [row.occurrence_key for row in build_occurrences(rule_id) if row.status == "todo"] == [
        "2026-12-09"
    ]

    change(turn, rule_id, end_date=None)
    assert load_rule(rule_id).end_date is None
    assert load_rule(rule_id).status == "active"


@needs_db
def test_another_founders_commitment_is_not_found() -> None:
    mine, theirs = make_founder(), make_founder()
    rule_id = make(theirs, title="Secret", type="task", pattern="daily")
    with pytest.raises(Exception, match="not found"):
        change(mine, rule_id, title="Mine now")


@needs_db
def test_update_that_leaves_a_pattern_without_its_detail_is_rejected() -> None:
    turn = make_founder()
    rule_id = make(turn, title="Review", type="task", pattern="daily")
    with pytest.raises(Exception):
        change(turn, rule_id, weekdays=["mon"])  # daily takes no weekdays


# --- inside a plan --------------------------------------------------------------


@needs_db
def test_a_plan_with_a_commitment_writes_in_one_transaction() -> None:
    turn = make_founder()
    call = ManageCommitmentsCall(
        name="manage_commitments",
        args=build_args(action="create", title="Hit the gym", type="task", pattern="daily"),
    )
    results = execute_plan([call], user_id=turn.user_id, message_id=turn.message_id)
    assert [r.ok for r in results] == [True]
    assert results[0].item_id.startswith("rec_")
    assert results[0].changes["occurrences_created"] == 1
    assert "next_due" in results[0].changes


@needs_db
def test_a_failed_call_rolls_the_whole_plan_back() -> None:
    turn = make_founder()
    good = ManageCommitmentsCall(
        name="manage_commitments",
        args=build_args(action="create", title="Rollback me", type="task", pattern="daily"),
    )
    bad = ManageCommitmentsCall(
        name="manage_commitments",
        args=build_args(action="update", id="rec_" + "0" * 16, title="Nope"),
    )
    results = execute_plan([good, bad], user_id=turn.user_id, message_id=turn.message_id)
    assert [r.ok for r in results] == [False, False]
    with open_db_session() as db:
        left = db.scalars(
            select(RecurrenceRule).where(RecurrenceRule.user_id == turn.user_id)
        ).all()
        assert left == []


# --- the plate and the decision contract ----------------------------------------


@needs_db
def test_the_plate_lists_commitments_and_links_occurrences() -> None:
    from memory.repository.state import assemble_interaction_state

    turn = make_founder()
    rule_id = make(turn, title="Hit the gym", type="task", pattern="daily")
    state = assemble_interaction_state(turn, now=NOW)
    plate = state.prompt if hasattr(state, "prompt") else str(state)
    assert "Recurring commitments:" in plate
    assert f"{rule_id} | task | active | Hit the gym | daily | next 2026-12-10" in plate
    assert f"| from {rule_id}" in plate


@needs_db
def test_the_plate_has_no_commitments_section_without_commitments() -> None:
    from memory.repository.state import assemble_interaction_state

    turn = make_founder()
    state = assemble_interaction_state(turn, now=NOW)
    plate = state.prompt if hasattr(state, "prompt") else str(state)
    assert "Recurring commitments:" not in plate


def test_the_decision_contract_accepts_commitment_ids() -> None:
    import json

    from lab.domain.fixtures.commitments import build_golden_decision_08
    from llm.validate import DecisionValidationError, parse_and_validate

    rule_id = "rec_" + "1" * 16
    payload = build_golden_decision_08()
    payload["judge"]["evidence"]["record_findings"][0].update(
        match_status="existing", item_id=rule_id
    )
    payload["judge"]["decision"]["required_actions"][0].update(action="update", item_id=rule_id)
    decision = parse_and_validate(json.dumps(payload))
    assert decision.judge.evidence.record_findings[0].item_id == rule_id

    payload["judge"]["evidence"]["record_findings"][0]["item_id"] = "rec_nope"
    with pytest.raises(DecisionValidationError):
        parse_and_validate(json.dumps(payload))


def test_the_decision_contract_accepts_the_commitment_tool() -> None:
    import json

    from lab.domain.fixtures.commitments import build_golden_decision_08
    from llm.validate import parse_and_validate

    decision = parse_and_validate(json.dumps(build_golden_decision_08()))
    call = decision.plan.tool_calls[0]
    assert call.name == "manage_commitments" and call.args.times_per_week == 3
