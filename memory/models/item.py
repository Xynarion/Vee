from __future__ import annotations

from sqlalchemy import (
    CheckConstraint,
    Column,
    Date,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    JSON,
    String,
    Text,
    text,
)
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func

from .base import Base


class Item(Base):
    __tablename__ = "items"

    # --- core ---
    id = Column(String(64), primary_key=True)

    user_id = Column(String(64), ForeignKey("users.id"), nullable=False, index=True)

    type = Column(
        Enum("task", "event", name="item_type_enum"),
        nullable=False,
    )

    title = Column(String(255), nullable=False)
    description = Column(Text, nullable=True)

    parent_id = Column(String(64), ForeignKey("items.id"), nullable=True, index=True)

    start_at = Column(DateTime(timezone=True), nullable=True)
    end_at = Column(DateTime(timezone=True), nullable=True)
    due_at = Column(DateTime(timezone=True), nullable=True)

    status = Column(
        Enum(
            "todo",
            "in_progress",
            "blocked",
            "completed",
            "dropped",
            "cancelled",
            name="item_status_enum",
        ),
        nullable=False,
        default="todo",
    )

    work_mode = Column(
        Enum(
            "research",
            "building",
            "marketing",
            "personal",
            name="item_work_mode_enum",
        ),
        nullable=True,
        index=True,
    )

    flags = Column(JSON, nullable=False, default=list)
    carried_since = Column(Date, nullable=True)

    # --- recurring commitments ---
    # Empty for one-off items. For an occurrence: the rule it came from and its slot
    # (a date such as 2026-12-10, or a week slot such as 2026-W50-2).
    recurrence_rule_id = Column(
        String(64), ForeignKey("recurrence_rules.id"), nullable=True, index=True
    )
    occurrence_key = Column(String(32), nullable=True)

    # --- meta ---
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at = Column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )

    user = relationship("User", back_populates="items")
    history = relationship("ItemHistory", back_populates="item")
    parent = relationship("Item", remote_side=[id])
    recurrence_rule = relationship("RecurrenceRule", back_populates="occurrences")

    __table_args__ = (
        # One rule + one slot = at most one item. One-off items are not covered.
        Index(
            "uq_items_rule_occurrence",
            "recurrence_rule_id",
            "occurrence_key",
            unique=True,
            postgresql_where=text("recurrence_rule_id IS NOT NULL"),
        ),
        CheckConstraint(
            "recurrence_rule_id IS NULL OR occurrence_key IS NOT NULL",
            name="ck_items_occurrence_key",
        ),
        Index("idx_items_status", "user_id", "status"),
        Index("idx_items_user_due", "user_id", "due_at"),
        Index("idx_items_user_start", "user_id", "start_at"),
        Index("idx_items_user_carried", "user_id", "carried_since"),
        Index("idx_items_parent", "parent_id"),
    )
