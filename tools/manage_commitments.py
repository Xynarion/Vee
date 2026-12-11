"""manage_commitments — create or update a recurring commitment (a recurrence rule).

Vee uses this for an ongoing commitment ("gym 3 times a week"), not a one-off task.
A rule is stored once; its occurrences are ordinary items made from it, right away for
the first ones and by the Clerk after that.
"""

from __future__ import annotations

from datetime import date, datetime, time, timezone
from typing import List, Literal, Optional

from pydantic import BaseModel, ConfigDict, field_validator, model_validator
from sqlalchemy.orm import Session

from constants import (
    ITEM_TYPES,
    ITEM_WORK_MODES,
    RECURRENCE_PATTERNS,
    RECURRENCE_STATUSES,
    RULE_ID_RE,
    WEEKDAY_NAMES,
)
from memory.db import create_id
from memory.models import RecurrenceRule
from memory.repository.recurrence import (
    ensure_next_due,
    find_owned_rule,
    generate_occurrences,
    reconcile_future_occurrences,
    rewind_generation,
    read_user_timezone,
)
from memory.domain.recurrence import get_today_in
from tools import _fields
from tools.write import ToolWriteError

NAME = "manage_commitments"

_SCHEDULE_FIELDS = frozenset(
    {
        "pattern",
        "weekdays",
        "times_per_week",
        "month_day",
        "start_date",
        "end_date",
        "start_time",
        "duration_minutes",
    }
)
_PATTERN_DETAIL = {
    "daily": frozenset(),
    "weekly_count": frozenset({"times_per_week"}),
    "weekly_days": frozenset({"weekdays"}),
    "monthly_day": frozenset({"month_day"}),
}
_ALL_DETAILS = frozenset({"times_per_week", "weekdays", "month_day"})
_NOT_CLEARABLE = ("title", "pattern", "start_date", "status")


def _read_rule_id(value: Optional[str], *, field_name: str) -> Optional[str]:
    if value is not None and not RULE_ID_RE.match(value):
        raise ValueError(
            f"{field_name} must be a commitment id matching rec_[0-9a-f]{{16}}; got {value!r}"
        )
    return value


class ManageCommitmentsArgs(BaseModel):
    """`action: "create"` makes a commitment (no id). `action: "update"` changes one (id required).

    On update: omitted field = unchanged; null = clear (description, work_mode, end_date,
    start_time, duration_minutes). `status` is update-only: active | paused | ended.
    Executors must read changes via `changes()`, never a plain model_dump().
    """

    model_config = ConfigDict(extra="forbid")

    action: Literal["create", "update"]
    id: Optional[str] = None
    title: Optional[str] = None
    description: Optional[str] = None
    type: Optional[str] = None
    pattern: Optional[str] = None
    weekdays: Optional[List[str]] = None
    times_per_week: Optional[int] = None
    month_day: Optional[int] = None
    start_time: Optional[time] = None
    duration_minutes: Optional[int] = None
    start_date: Optional[date] = None
    end_date: Optional[date] = None
    work_mode: Optional[str] = None
    status: Optional[str] = None

    @field_validator("id")
    @classmethod
    def check_id(cls, v: Optional[str]) -> Optional[str]:
        return _read_rule_id(v, field_name="id")

    @field_validator("title")
    @classmethod
    def check_title(cls, v: Optional[str]) -> Optional[str]:
        return _fields.check_non_empty(v, field_name="title")

    @field_validator("type")
    @classmethod
    def check_type(cls, v: Optional[str]) -> Optional[str]:
        return _fields.check_one_of(v, ITEM_TYPES, field_name="type")

    @field_validator("pattern")
    @classmethod
    def check_pattern(cls, v: Optional[str]) -> Optional[str]:
        return _fields.check_one_of(v, RECURRENCE_PATTERNS, field_name="pattern")

    @field_validator("status")
    @classmethod
    def check_status(cls, v: Optional[str]) -> Optional[str]:
        return _fields.check_one_of(v, RECURRENCE_STATUSES, field_name="status")

    @field_validator("work_mode")
    @classmethod
    def check_work_mode(cls, v: Optional[str]) -> Optional[str]:
        return _fields.check_one_of(v, ITEM_WORK_MODES, field_name="work_mode")

    @field_validator("weekdays", mode="before")
    @classmethod
    def coerce_weekdays(cls, v):
        return _fields.convert_to_list(v)

    @field_validator("weekdays")
    @classmethod
    def check_weekdays(cls, v: Optional[List[str]]) -> Optional[List[str]]:
        if v is None:
            return v
        if not v:
            raise ValueError("weekdays must list at least one day")
        cleaned = [day.strip().lower() for day in v]
        for day in cleaned:
            if day not in WEEKDAY_NAMES:
                raise ValueError(f"weekdays must be from {list(WEEKDAY_NAMES)}; got {day!r}")
        if len(cleaned) != len(set(cleaned)):
            raise ValueError("weekdays must not contain duplicates")
        return cleaned

    @field_validator("times_per_week")
    @classmethod
    def check_times_per_week(cls, v: Optional[int]) -> Optional[int]:
        if v is not None and not 1 <= v <= 7:
            raise ValueError("times_per_week must be between 1 and 7")
        return v

    @field_validator("month_day")
    @classmethod
    def check_month_day(cls, v: Optional[int]) -> Optional[int]:
        if v is not None and not 1 <= v <= 31:
            raise ValueError("month_day must be between 1 and 31")
        return v

    @field_validator("duration_minutes")
    @classmethod
    def check_duration(cls, v: Optional[int]) -> Optional[int]:
        if v is not None and v < 1:
            raise ValueError("duration_minutes must be positive")
        return v

    @field_validator("start_time")
    @classmethod
    def check_start_time(cls, v: Optional[time]) -> Optional[time]:
        if v is not None and v.tzinfo is not None:
            raise ValueError("start_time is a clock time in the founder's timezone, without an offset")
        return v

    @model_validator(mode="after")
    def check_shape(self) -> "ManageCommitmentsArgs":
        if self.start_date and self.end_date and self.end_date < self.start_date:
            raise ValueError("end_date must not be before start_date")
        if self.action == "create":
            self._check_create()
        else:
            self._check_update()
        return self

    def _check_create(self) -> None:
        if self.id is not None:
            raise ValueError("manage_commitments create takes no id")
        if self.status is not None:
            raise ValueError("manage_commitments create takes no status; a new commitment is active")
        for name in ("title", "type", "pattern"):
            if getattr(self, name) is None:
                raise ValueError(f"manage_commitments create needs {name}")
        _check_pattern_detail(
            self.pattern, {name: getattr(self, name) for name in _ALL_DETAILS}
        )
        if self.type == "event" and self.start_time is None:
            raise ValueError("an event commitment needs start_time; clarify if unknown")

    def _check_update(self) -> None:
        if self.id is None:
            raise ValueError("manage_commitments update needs the commitment id")
        if "type" in self.model_fields_set:
            raise ValueError("a commitment's type cannot change; end it and create a new one")
        for name in _NOT_CLEARABLE:
            if name in self.model_fields_set and getattr(self, name) is None:
                raise ValueError(
                    f"manage_commitments.{name} cannot be null; omit it to leave unchanged"
                )
        if self.pattern is not None:
            _check_pattern_detail(
                self.pattern, {name: getattr(self, name) for name in _ALL_DETAILS}
            )
        if not self.build_changes():
            raise ValueError("manage_commitments update must change at least one field")

    def build_changes(self) -> dict:
        """Fields the model actually sent, excluding action and id."""
        return self.model_dump(exclude_unset=True, exclude={"action", "id"})


def _check_pattern_detail(pattern: str, details: dict) -> None:
    needed = _PATTERN_DETAIL[pattern]
    for name in needed:
        if details.get(name) is None:
            raise ValueError(f"pattern {pattern} needs {name}")
    for name in _ALL_DETAILS - needed:
        if details.get(name) is not None:
            raise ValueError(f"{name} does not belong to pattern {pattern}")


class ManageCommitmentsCall(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Literal["manage_commitments"]
    args: ManageCommitmentsArgs


def _format_stamp(value):
    if isinstance(value, (datetime, date, time)):
        return value.isoformat()
    return value


def _serialize(changes: dict) -> dict:
    return {key: _format_stamp(value) for key, value in changes.items()}


def run(
    db: Session,
    args: ManageCommitmentsArgs,
    *,
    user_id: str,
    message_id: str,
    now: Optional[datetime] = None,
) -> tuple[str, dict]:
    """Write the rule and its occurrences. Returns (rule id, what was written)."""
    moment = now or datetime.now(timezone.utc)
    if args.action == "create":
        return _create(db, args, user_id=user_id, message_id=message_id, now=moment)
    return _update(db, args, user_id=user_id, message_id=message_id, now=moment)


def _create(
    db: Session, args: ManageCommitmentsArgs, *, user_id: str, message_id: str, now: datetime
) -> tuple[str, dict]:
    today = get_today_in(now, read_user_timezone(db, user_id))
    start_date = args.start_date or today
    if args.end_date is not None and args.end_date < start_date:
        raise ToolWriteError("end_date must not be before start_date")
    rule = RecurrenceRule(
        id=create_id("rec"),
        user_id=user_id,
        item_type=args.type,
        title=args.title,
        description=args.description,
        work_mode=args.work_mode,
        pattern=args.pattern,
        times_per_week=args.times_per_week,
        weekdays=args.weekdays,
        month_day=args.month_day,
        start_time=args.start_time,
        duration_minutes=args.duration_minutes,
        start_date=start_date,
        end_date=args.end_date,
        status="active",
    )
    db.add(rule)
    db.flush()
    ensure_next_due(rule, from_day=start_date)
    created = generate_occurrences(db, rule, now=now, message_id=message_id)
    written = {
        "title": rule.title,
        "type": rule.item_type,
        "pattern": rule.pattern,
        "start_date": start_date.isoformat(),
        "status": rule.status,
        "occurrences_created": len(created),
    }
    if rule.next_due is not None:
        written["next_due"] = rule.next_due.isoformat()
    for name in ("times_per_week", "weekdays", "month_day", "start_time", "duration_minutes",
                 "end_date", "work_mode", "description"):
        value = getattr(rule, name)
        if value is not None:
            written[name] = _format_stamp(value)
    return rule.id, written


def _update(
    db: Session, args: ManageCommitmentsArgs, *, user_id: str, message_id: str, now: datetime
) -> tuple[str, dict]:
    rule = find_owned_rule(db, user_id, args.id)
    if rule is None:
        raise ToolWriteError(f"commitment {args.id} not found")
    if rule.status == "ended":
        raise ToolWriteError(f"commitment {rule.id} has ended; create a new one instead")

    applied = args.build_changes()
    today = get_today_in(now, read_user_timezone(db, user_id))
    new_status = applied.pop("status", None)
    if new_status == "ended":
        end = applied.get("end_date")
        if end is None or end > today:
            end = today
        applied["end_date"] = max(end, rule.start_date)

    if "pattern" in applied:
        # A new pattern drops the old pattern's detail, so only its own detail remains.
        rule.times_per_week = None
        rule.weekdays = None
        rule.month_day = None
    for name, value in applied.items():
        setattr(rule, name, value)
    _check_merged(rule)

    if new_status is not None:
        resumed = rule.status == "paused" and new_status == "active"
        rule.status = new_status
    else:
        resumed = False
    db.flush()

    result = reconcile_future_occurrences(db, rule, now=now, message_id=message_id)
    created: list[str] = []
    reschedule = bool(_SCHEDULE_FIELDS & set(applied)) or resumed
    if rule.status == "active" and reschedule:
        rewind_generation(rule, today, skip_gap=resumed)
        created = generate_occurrences(db, rule, now=now, message_id=message_id)
    db.flush()

    written = _serialize(applied)
    if new_status is not None:
        written["status"] = new_status
    written["occurrences_created"] = len(created)
    written["occurrences_cancelled"] = result["cancelled"]
    written["occurrences_refreshed"] = result["refreshed"]
    return rule.id, written


def _check_merged(rule: RecurrenceRule) -> None:
    """The rule as it would be after the update must still be a valid commitment."""
    try:
        _check_pattern_detail(
            rule.pattern,
            {
                "times_per_week": rule.times_per_week,
                "weekdays": rule.weekdays,
                "month_day": rule.month_day,
            },
        )
    except ValueError as exc:
        raise ToolWriteError(str(exc)) from exc
    if rule.item_type == "event" and rule.start_time is None:
        raise ToolWriteError("an event commitment needs start_time")
    if rule.end_date is not None and rule.end_date < rule.start_date:
        raise ToolWriteError("end_date must not be before start_date")
