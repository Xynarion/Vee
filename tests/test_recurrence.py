"""Recurrence date math: which occurrences a rule owes. No database."""

from __future__ import annotations

from datetime import date, time
from types import SimpleNamespace

from memory.domain.recurrence import (
    find_first_due_on_or_after,
    find_next_due_after,
    get_key_day,
    get_monday_of,
    parse_key,
    check_slot_fits,
    find_slot_for_key,
    list_slots_for_due_day,
    list_slots_in_window,
)

TZ = "Europe/London"


def build_rule(**overrides):
    base = dict(
        pattern="daily",
        item_type="task",
        times_per_week=None,
        weekdays=None,
        month_day=None,
        start_time=None,
        duration_minutes=None,
        start_date=date(2026, 12, 1),
        end_date=None,
        next_due=None,
    )
    base.update(overrides)
    return SimpleNamespace(**base)


def collect_keys(slots):
    return [slot.key for slot in slots]


def test_daily_fills_every_day_in_the_window() -> None:
    slots = list_slots_in_window(build_rule(), date(2026, 12, 7), date(2026, 12, 9), TZ)
    assert collect_keys(slots) == ["2026-12-07", "2026-12-08", "2026-12-09"]


def test_daily_task_is_due_at_the_end_of_that_day_in_the_users_timezone() -> None:
    (slot,) = list_slots_in_window(build_rule(), date(2026, 12, 7), date(2026, 12, 7), TZ)
    assert slot.due_at.isoformat() == "2026-12-07T23:59:59+00:00"
    assert slot.start_at is None


def test_summer_time_follows_the_users_timezone() -> None:
    (slot,) = list_slots_in_window(
        build_rule(start_date=date(2026, 7, 1), start_time=time(9, 0)),
        date(2026, 7, 6),
        date(2026, 7, 6),
        TZ,
    )
    assert slot.due_at.isoformat() == "2026-07-06T09:00:00+01:00"


def test_weekly_days_picks_only_the_chosen_weekdays() -> None:
    thursday_standup = build_rule(
        pattern="weekly_days",
        item_type="event",
        weekdays=["mon", "thu"],
        start_time=time(11, 0),
        duration_minutes=30,
    )
    slots = list_slots_in_window(thursday_standup, date(2026, 12, 7), date(2026, 12, 13), TZ)
    assert collect_keys(slots) == ["2026-12-07", "2026-12-10"]
    first = slots[1]
    assert first.start_at.isoformat() == "2026-12-10T11:00:00+00:00"
    assert first.end_at.isoformat() == "2026-12-10T11:30:00+00:00"
    assert first.due_at is None


def test_monthly_day_uses_the_last_day_of_a_short_month() -> None:
    on_the_31st = build_rule(pattern="monthly_day", month_day=31)
    slots = list_slots_in_window(on_the_31st, date(2027, 1, 1), date(2027, 3, 31), TZ)
    assert collect_keys(slots) == ["2027-01-31", "2027-02-28", "2027-03-31"]


def test_weekly_count_makes_that_many_slots_per_week_due_on_sunday() -> None:
    gym = build_rule(pattern="weekly_count", times_per_week=3)
    slots = list_slots_in_window(gym, date(2026, 12, 9), date(2026, 12, 9), TZ)
    assert collect_keys(slots) == ["2026-W50-1", "2026-W50-2", "2026-W50-3"]
    assert {slot.day for slot in slots} == {date(2026, 12, 13)}


def test_weekly_count_covers_each_week_the_window_touches() -> None:
    gym = build_rule(pattern="weekly_count", times_per_week=2)
    slots = list_slots_in_window(gym, date(2026, 12, 9), date(2026, 12, 22), TZ)
    assert collect_keys(slots) == [
        "2026-W50-1", "2026-W50-2",
        "2026-W51-1", "2026-W51-2",
        "2026-W52-1", "2026-W52-2",
    ]


def test_nothing_is_owed_after_the_end_date() -> None:
    until = build_rule(end_date=date(2026, 12, 8))
    slots = list_slots_in_window(until, date(2026, 12, 7), date(2026, 12, 20), TZ)
    assert collect_keys(slots) == ["2026-12-07", "2026-12-08"]


def test_weekly_count_due_day_is_capped_at_the_end_date() -> None:
    gym = build_rule(pattern="weekly_count", times_per_week=1, end_date=date(2026, 12, 10))
    (slot,) = list_slots_in_window(gym, date(2026, 12, 7), date(2026, 12, 20), TZ)
    assert slot.day == date(2026, 12, 10)


def test_nothing_is_owed_before_the_start_date() -> None:
    later = build_rule(start_date=date(2026, 12, 10))
    slots = list_slots_in_window(later, date(2026, 12, 7), date(2026, 12, 11), TZ)
    assert collect_keys(slots) == ["2026-12-10", "2026-12-11"]


def test_first_due_on_or_after_for_daily() -> None:
    rule = build_rule(start_date=date(2026, 12, 1))
    assert find_first_due_on_or_after(rule, date(2026, 12, 8)) == date(2026, 12, 8)
    assert find_next_due_after(rule, date(2026, 12, 8)) == date(2026, 12, 9)


def test_first_due_respects_weekly_days_and_end_date() -> None:
    rule = build_rule(
        pattern="weekly_days",
        weekdays=["mon", "thu"],
        start_date=date(2026, 12, 1),
        end_date=date(2026, 12, 10),
    )
    assert find_first_due_on_or_after(rule, date(2026, 12, 8)) == date(2026, 12, 10)
    assert find_next_due_after(rule, date(2026, 12, 10)) is None


def test_weekly_count_first_due_is_that_weeks_sunday() -> None:
    rule = build_rule(pattern="weekly_count", times_per_week=3, start_date=date(2026, 12, 9))
    assert find_first_due_on_or_after(rule, date(2026, 12, 9)) == date(2026, 12, 13)
    assert find_next_due_after(rule, date(2026, 12, 13)) == date(2026, 12, 20)


def test_slots_for_due_day_are_create_on_due_sized() -> None:
    daily = build_rule()
    assert collect_keys(list_slots_for_due_day(daily, date(2026, 12, 9), TZ)) == ["2026-12-09"]
    gym = build_rule(pattern="weekly_count", times_per_week=3)
    assert collect_keys(list_slots_for_due_day(gym, date(2026, 12, 13), TZ)) == [
        "2026-W50-1",
        "2026-W50-2",
        "2026-W50-3",
    ]


def test_a_rule_that_starts_far_ahead_has_no_due_yet() -> None:
    rule = build_rule(start_date=date(2027, 3, 1))
    assert find_first_due_on_or_after(rule, date(2026, 12, 8)) == date(2027, 3, 1)
    # Relative to "today" before start, callers still set next_due to start; Clerk waits.


def test_keys_round_trip() -> None:
    assert parse_key("2026-12-10") == ("date", date(2026, 12, 10))
    assert parse_key("2026-W50-2") == ("week", date(2026, 12, 7), 2)
    assert parse_key("nonsense") is None
    assert get_key_day("2026-W50-2") == date(2026, 12, 13)
    assert get_monday_of(date(2026, 12, 9)) == date(2026, 12, 7)


def test_slot_fits_follows_the_rule_as_it_is_now() -> None:
    mon_wed = build_rule(pattern="weekly_days", weekdays=["mon", "wed"])
    assert check_slot_fits(mon_wed, "2026-12-09")  # Wednesday
    assert not check_slot_fits(mon_wed, "2026-12-10")  # Thursday
    assert not check_slot_fits(mon_wed, "2026-12-09-bad")

    two_a_week = build_rule(pattern="weekly_count", times_per_week=2)
    assert check_slot_fits(two_a_week, "2026-W50-2")
    assert not check_slot_fits(two_a_week, "2026-W50-3")
    assert not check_slot_fits(two_a_week, "2026-12-09")

    ended = build_rule(end_date=date(2026, 12, 9))
    assert check_slot_fits(ended, "2026-12-09")
    assert not check_slot_fits(ended, "2026-12-10")


def test_slot_for_key_gives_the_new_timing_for_a_slot_that_still_fits() -> None:
    standup = build_rule(
        pattern="weekly_days",
        item_type="event",
        weekdays=["thu"],
        start_time=time(14, 0),
        duration_minutes=45,
    )
    slot = find_slot_for_key(standup, "2026-12-10", TZ)
    assert slot.start_at.isoformat() == "2026-12-10T14:00:00+00:00"
    assert slot.end_at.isoformat() == "2026-12-10T14:45:00+00:00"
    assert find_slot_for_key(standup, "2026-12-11", TZ) is None
