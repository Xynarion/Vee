from __future__ import annotations

from sqlalchemy import (
    CheckConstraint,
    Column,
    Date,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    Integer,
    JSON,
    String,
    Text,
    Time,
)
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func

from .base import Base


class RecurrenceRule(Base):
    """An ongoing commitment. Its occurrences are ordinary rows in `items`."""

    __tablename__ = "recurrence_rules"

    id = Column(String(64), primary_key=True)

    user_id = Column(String(64), ForeignKey("users.id"), nullable=False, index=True)

    item_type = Column(
        Enum("task", "event", name="item_type_enum"),
        nullable=False,
    )

    title = Column(String(255), nullable=False)
    description = Column(Text, nullable=True)

    work_mode = Column(
        Enum(
            "research",
            "building",
            "marketing",
            "personal",
            name="item_work_mode_enum",
        ),
        nullable=True,
    )

    pattern = Column(
        Enum(
            "daily",
            "weekly_count",
            "weekly_days",
            "monthly_day",
            name="recurrence_pattern_enum",
        ),
        nullable=False,
    )
    # weekly_count: how many times in each Monday-to-Sunday week
    times_per_week = Column(Integer, nullable=True)
    # weekly_days: ["mon", "wed", ...]
    weekdays = Column(JSON, nullable=True)
    # monthly_day: 1-31 (short months use their last day)
    month_day = Column(Integer, nullable=True)

    # Wall-clock time in the user's own timezone
    start_time = Column(Time, nullable=True)
    duration_minutes = Column(Integer, nullable=True)

    start_date = Column(Date, nullable=False)
    end_date = Column(Date, nullable=True)

    status = Column(
        Enum("active", "paused", "ended", name="recurrence_status_enum"),
        nullable=False,
        default="active",
    )

    # Next calendar day an occurrence is owed. Clerk creates then, then advances.
    next_due = Column(Date, nullable=True)
    # Legacy horizon marker; unused by create-on-due. Kept for migration compatibility.
    generated_through = Column(Date, nullable=True)

    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at = Column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )

    user = relationship("User", back_populates="recurrence_rules")
    occurrences = relationship("Item", back_populates="recurrence_rule")

    __table_args__ = (
        Index("idx_recurrence_user_status", "user_id", "status"),
        CheckConstraint(
            "end_date IS NULL OR end_date >= start_date",
            name="ck_recurrence_end_after_start",
        ),
        CheckConstraint(
            "(pattern <> 'weekly_count') OR (times_per_week BETWEEN 1 AND 7)",
            name="ck_recurrence_weekly_count",
        ),
        CheckConstraint(
            "(pattern <> 'weekly_days') OR (weekdays IS NOT NULL)",
            name="ck_recurrence_weekly_days",
        ),
        CheckConstraint(
            "(pattern <> 'monthly_day') OR (month_day BETWEEN 1 AND 31)",
            name="ck_recurrence_monthly_day",
        ),
        CheckConstraint(
            "duration_minutes IS NULL OR duration_minutes > 0",
            name="ck_recurrence_duration",
        ),
        CheckConstraint(
            "item_type <> 'event' OR start_time IS NOT NULL",
            name="ck_recurrence_event_has_time",
        ),
    )
