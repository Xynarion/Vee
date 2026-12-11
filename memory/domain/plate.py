"""Interaction State plate — same shape as the lab scenario inputs.

No database. Lab fixtures and assemble_interaction_state both render through here.
"""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta
from typing import Any, Dict, Mapping, Optional, Sequence, Tuple
from zoneinfo import ZoneInfo

from settings import DEFAULT_TIMEZONE

_MONTHS = {
    "january": 1,
    "february": 2,
    "march": 3,
    "april": 4,
    "may": 5,
    "june": 6,
    "july": 7,
    "august": 8,
    "september": 9,
    "october": 10,
    "november": 11,
    "december": 12,
}
_CLOCK_DATE_RE = re.compile(
    r"(\d{1,2})\s+"
    r"(January|February|March|April|May|June|July|August|September|October|November|December)"
    r"\s+(\d{4})",
    re.IGNORECASE,
)
_ROLE_LABEL = {"user": "Founder", "assistant": "Vee"}


def parse_clock_date(when: str) -> date:
    match = _CLOCK_DATE_RE.search(when or "")
    if not match:
        raise ValueError(f"clock has no parseable date: {when!r}")
    day, month, year = int(match.group(1)), match.group(2).lower(), int(match.group(3))
    return date(year, _MONTHS[month], day)


def get_calendar_week(day: date) -> Tuple[date, date]:
    monday = day - timedelta(days=day.weekday())
    return monday, monday + timedelta(days=6)


def get_previous_calendar_week(day: date) -> Tuple[date, date]:
    this_monday, _ = get_calendar_week(day)
    last_sunday = this_monday - timedelta(days=1)
    return last_sunday - timedelta(days=6), last_sunday


def get_week_bounds_for_clock(when: str) -> Dict[str, Tuple[str, str]]:
    today = parse_clock_date(when)
    this_start, this_end = get_calendar_week(today)
    last_start, last_end = get_previous_calendar_week(today)
    return {
        "this_week": (this_start.isoformat(), this_end.isoformat()),
        "last_week": (last_start.isoformat(), last_end.isoformat()),
    }


def localize(moment: datetime, tz_name: str = DEFAULT_TIMEZONE) -> datetime:
    tz = ZoneInfo(tz_name)
    if moment.tzinfo is None:
        return moment.replace(tzinfo=tz)
    return moment.astimezone(tz)


def format_clock(moment: datetime, tz_name: str = DEFAULT_TIMEZONE) -> str:
    local = localize(moment, tz_name)
    weekday = local.strftime("%A")
    month = local.strftime("%B")
    return f"{local.strftime('%H:%M')}, {weekday} {local.day} {month} {local.year}, {tz_name}"


def format_recent_conversation(turns: Sequence[Any]) -> str:
    if not turns:
        return "(none)"
    lines = []
    for turn in turns:
        role = getattr(turn, "role", "")
        text = getattr(turn, "text", "")
        label = _ROLE_LABEL.get(str(role), str(role) or "Founder")
        lines.append(f"{label}: {text}")
    return "\n".join(lines)


def _format_iso(moment: Optional[datetime]) -> Optional[str]:
    if moment is None:
        return None
    return moment.isoformat()


def _format_history_stamp(moment: datetime, tz_name: str) -> str:
    return localize(moment, tz_name).strftime("%Y-%m-%d %H:%M")


def _format_history_date(moment: datetime, tz_name: str) -> str:
    return localize(moment, tz_name).date().isoformat()


def _build_changes_suffix(changes: Optional[Mapping[str, Any]]) -> str:
    if not changes:
        return ""
    parts = []
    for key, value in changes.items():
        if value is None:
            parts.append(f"{key} → null")
        else:
            parts.append(f"{key} → {value}")
    return "; ".join(parts)


def format_item_history(events: Sequence[Any], tz_name: str = DEFAULT_TIMEZONE) -> str:
    clauses: list[str] = []
    carried: list[str] = []

    def flush_carried() -> None:
        if not carried:
            return
        clauses.append("carried " + ", ".join(carried))
        carried.clear()

    for event in events:
        kind = str(getattr(event, "kind", "") or "updated")
        at = getattr(event, "at", None) or getattr(event, "created_at", None)
        if at is None:
            continue
        if kind == "carried":
            carried.append(_format_history_date(at, tz_name))
            continue
        flush_carried()
        stamp = _format_history_stamp(at, tz_name)
        detail = _build_changes_suffix(getattr(event, "changes", None))
        if detail:
            clauses.append(f"{kind} {stamp} ({detail})")
        else:
            clauses.append(f"{kind} {stamp}")
    flush_carried()
    return "; ".join(clauses)


def format_progress_item(item: Any, tz_name: str = DEFAULT_TIMEZONE) -> str:
    line = f"{item.id} | {item.type} | {item.status} | {item.title}"
    due = _format_iso(getattr(item, "due_at", None))
    start = _format_iso(getattr(item, "start_at", None))
    end = _format_iso(getattr(item, "end_at", None))
    if due:
        line += f" | due {due}"
    if start:
        line += f" | start {start}"
    if end:
        line += f" | end {end}"
    rule_id = getattr(item, "recurrence_rule_id", None)
    if rule_id:
        line += f" | from {rule_id}"
    history = getattr(item, "history", ()) or ()
    if history:
        rendered = format_item_history(history, tz_name)
        if rendered:
            line += f"\n  history: {rendered}"
    return line


def format_progress_memory(items: Sequence[Any], tz_name: str = DEFAULT_TIMEZONE) -> str:
    if not items:
        return "(none)"
    return "\n".join(format_progress_item(item, tz_name) for item in items)


def format_commitment(rule: Any) -> str:
    """One line per recurring commitment: id, type, status, title, pattern, next_due, dates."""
    line = f"{rule.id} | {rule.item_type} | {rule.status} | {rule.title}"
    pattern = getattr(rule, "pattern", "")
    if pattern == "weekly_count":
        line += f" | weekly_count {getattr(rule, 'times_per_week', None)} per week"
    elif pattern == "weekly_days":
        line += " | weekly_days " + ",".join(getattr(rule, "weekdays", ()) or ())
    elif pattern == "monthly_day":
        line += f" | monthly_day {getattr(rule, 'month_day', None)}"
    else:
        line += f" | {pattern or 'daily'}"
    at = getattr(rule, "start_time", None)
    if at is not None:
        line += f" | at {at.strftime('%H:%M')}"
    duration = getattr(rule, "duration_minutes", None)
    if duration:
        line += f" | {duration} min"
    next_due = getattr(rule, "next_due", None)
    if next_due is not None:
        line += f" | next {next_due.isoformat()}"
    start = getattr(rule, "start_date", None)
    if start is not None:
        line += f" | from {start.isoformat()}"
    end = getattr(rule, "end_date", None)
    if end is not None:
        line += f" | until {end.isoformat()}"
    return line


def format_commitments(rules: Sequence[Any]) -> str:
    if not rules:
        return "(none)"
    return "\n".join(format_commitment(rule) for rule in rules)


def render_interaction_state(
    message: str,
    recent: str,
    progress: str,
    when: str,
    commitments: Optional[str] = None,
) -> str:
    weeks = get_week_bounds_for_clock(when)
    this_start, this_end = weeks["this_week"]
    last_start, last_end = weeks["last_week"]
    # The section appears only when the founder has recurring commitments on record.
    commitments_block = (
        f"Recurring commitments:\n{commitments}\n\n" if commitments else ""
    )
    return f"""\
------------------------
The Interaction State
------------------------
Current message:
"{message}"

Recent conversation:
{recent}

Progress Memory:
{progress}

{commitments_block}Current date and time:
{when}

This calendar week (current week):
{this_start} → {this_end} (Monday through Sunday)

Last calendar week (previous week):
{last_start} → {last_end} (Monday through Sunday)
"""
