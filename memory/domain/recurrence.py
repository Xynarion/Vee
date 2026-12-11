"""Which occurrences a recurrence rule owes. Pure date math, no database.

A slot is one occurrence of a commitment. Its key is unique within a rule:
  - dated patterns (daily, weekly_days, monthly_day): the date, e.g. "2026-12-10"
  - weekly_count: the ISO week and slot number, e.g. "2026-W50-2"

All dates and clock times are in the user's own timezone.
"""

from __future__ import annotations

import calendar
import re
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Any, List, Optional, Tuple, Union
from zoneinfo import ZoneInfo

from constants import WEEKDAY_NAMES
from settings import DEFAULT_TIMEZONE

_WEEK_KEY_RE = re.compile(r"^(\d{4})-W(\d{2})-(\d)$")
_END_OF_DAY = time(23, 59, 59)


@dataclass(frozen=True)
class Slot:
    key: str
    day: date
    start_at: Optional[datetime] = None
    end_at: Optional[datetime] = None
    due_at: Optional[datetime] = None


DateKey = Tuple[str, date]
WeekKey = Tuple[str, date, int]
ParsedKey = Union[DateKey, WeekKey]


def build_week_key(monday: date, slot: int) -> str:
    iso = monday.isocalendar()
    return f"{iso[0]}-W{iso[1]:02d}-{slot}"


def parse_key(key: str) -> Optional[ParsedKey]:
    """("date", day) or ("week", monday, slot). None when the key is not recognised."""
    match = _WEEK_KEY_RE.match(key or "")
    if match:
        try:
            monday = date.fromisocalendar(int(match.group(1)), int(match.group(2)), 1)
        except ValueError:
            return None
        return ("week", monday, int(match.group(3)))
    try:
        return ("date", date.fromisoformat(key))
    except (TypeError, ValueError):
        return None


def get_key_day(key: str) -> Optional[date]:
    """The day a slot falls on. A week slot counts as its Sunday."""
    parsed = parse_key(key)
    if parsed is None:
        return None
    if parsed[0] == "week":
        return parsed[1] + timedelta(days=6)
    return parsed[1]


def get_monday_of(day: date) -> date:
    return day - timedelta(days=day.weekday())


def _make_local_datetime(day: date, at: time, tz_name: str) -> datetime:
    return datetime.combine(day, at, tzinfo=ZoneInfo(tz_name))


def _build_timing(rule: Any, day: date, tz_name: str) -> Tuple[Optional[datetime], Optional[datetime], Optional[datetime]]:
    """(start_at, end_at, due_at) for a slot on `day`. Events get a start; tasks get a due time."""
    at = getattr(rule, "start_time", None)
    if rule.item_type == "event":
        if at is None:
            return None, None, None
        start_at = _make_local_datetime(day, at, tz_name)
        duration = getattr(rule, "duration_minutes", None)
        end_at = start_at + timedelta(minutes=duration) if duration else None
        return start_at, end_at, None
    return None, None, _make_local_datetime(day, at or _END_OF_DAY, tz_name)


def _is_monthly_hit(month_day: int, day: date) -> bool:
    target = min(month_day, calendar.monthrange(day.year, day.month)[1])
    return day.day == target


def _is_dated_hit(rule: Any, day: date) -> bool:
    if rule.pattern == "daily":
        return True
    if rule.pattern == "weekly_days":
        return WEEKDAY_NAMES[day.weekday()] in set(rule.weekdays or [])
    if rule.pattern == "monthly_day":
        return _is_monthly_hit(int(rule.month_day), day)
    return False


def _is_within_range(rule: Any, day: date) -> bool:
    if day < rule.start_date:
        return False
    return rule.end_date is None or day <= rule.end_date


def _get_week_due_day(rule: Any, monday: date) -> date:
    due = monday + timedelta(days=6)
    if rule.end_date is not None:
        due = min(due, rule.end_date)
    return due


def list_slots_in_window(rule: Any, start: date, end: date, tz_name: str = DEFAULT_TIMEZONE) -> List[Slot]:
    """Every slot the rule owes between start and end, oldest first."""
    slots: List[Slot] = []
    if rule.pattern == "weekly_count":
        count = int(rule.times_per_week or 0)
        monday = get_monday_of(start)
        while monday <= end:
            if rule.end_date is not None and monday > rule.end_date:
                break
            due_day = _get_week_due_day(rule, monday)
            if due_day >= start and due_day >= rule.start_date:
                start_at, end_at, due_at = _build_timing(rule, due_day, tz_name)
                for number in range(1, count + 1):
                    slots.append(
                        Slot(build_week_key(monday, number), due_day, start_at, end_at, due_at)
                    )
            monday += timedelta(days=7)
        return slots

    day = start
    while day <= end:
        if _is_within_range(rule, day) and _is_dated_hit(rule, day):
            start_at, end_at, due_at = _build_timing(rule, day, tz_name)
            slots.append(Slot(day.isoformat(), day, start_at, end_at, due_at))
        day += timedelta(days=1)
    return slots


def check_slot_fits(rule: Any, key: str) -> bool:
    """Whether a slot with this key still belongs to the rule as it is now."""
    parsed = parse_key(key)
    if parsed is None:
        return False
    if parsed[0] == "week":
        _, monday, number = parsed
        if rule.pattern != "weekly_count" or number > int(rule.times_per_week or 0):
            return False
        due_day = _get_week_due_day(rule, monday)
        return due_day >= rule.start_date and monday <= (rule.end_date or monday)
    day = parsed[1]
    return _is_within_range(rule, day) and _is_dated_hit(rule, day)


def find_slot_for_key(rule: Any, key: str, tz_name: str = DEFAULT_TIMEZONE) -> Optional[Slot]:
    """The slot a key describes under the rule as it is now, or None if it no longer fits."""
    if not check_slot_fits(rule, key):
        return None
    parsed = parse_key(key)
    if parsed[0] == "week":
        due_day = _get_week_due_day(rule, parsed[1])
    else:
        due_day = parsed[1]
    start_at, end_at, due_at = _build_timing(rule, due_day, tz_name)
    return Slot(key, due_day, start_at, end_at, due_at)


def get_today_in(now: datetime, tz_name: str = DEFAULT_TIMEZONE) -> date:
    return now.astimezone(ZoneInfo(tz_name)).date()


def find_first_due_on_or_after(rule: Any, day: date) -> Optional[date]:
    """First occurrence day on or after `day` that still falls within the rule's range."""
    start = max(day, rule.start_date)
    if rule.end_date is not None and start > rule.end_date:
        return None

    if rule.pattern == "weekly_count":
        monday = get_monday_of(start)
        for _ in range(60):
            if rule.end_date is not None and monday > rule.end_date:
                return None
            due_day = _get_week_due_day(rule, monday)
            if (
                due_day >= start
                and due_day >= rule.start_date
                and (rule.end_date is None or due_day <= rule.end_date)
            ):
                return due_day
            monday += timedelta(days=7)
        return None

    limit = rule.end_date or (start + timedelta(days=400))
    cursor = start
    while cursor <= limit:
        if _is_within_range(rule, cursor) and _is_dated_hit(rule, cursor):
            return cursor
        cursor += timedelta(days=1)
    return None


def find_next_due_after(rule: Any, day: date) -> Optional[date]:
    """First occurrence day strictly after `day`."""
    return find_first_due_on_or_after(rule, day + timedelta(days=1))


def list_slots_for_due_day(rule: Any, due_day: date, tz_name: str = DEFAULT_TIMEZONE) -> List[Slot]:
    """Every slot owed on this due day (one for dated patterns; N for weekly_count)."""
    return [
        slot
        for slot in list_slots_in_window(rule, due_day, due_day, tz_name)
        if slot.day == due_day
    ]


def describe_rule(rule: Any) -> str:
    """One short phrase for the plate, e.g. 'weekly_days mon,thu'."""
    if rule.pattern == "weekly_count":
        return f"weekly_count {rule.times_per_week} per week"
    if rule.pattern == "weekly_days":
        return "weekly_days " + ",".join(rule.weekdays or [])
    if rule.pattern == "monthly_day":
        return f"monthly_day {rule.month_day}"
    return "daily"
