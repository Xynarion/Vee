"""Recurring commitments: recurrence_rules, and the occurrence link on items.

Revision ID: 20261202_0002
Revises: 20261017_0001
Create Date: 2026-12-02

"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "20261202_0002"
down_revision: Union[str, None] = "20261017_0001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # A new enum value cannot be used in the transaction that adds it, so add it on its own.
    with op.get_context().autocommit_block():
        op.execute("ALTER TYPE item_history_source_enum ADD VALUE IF NOT EXISTS 'recurrence_rule'")

    op.create_table(
        "recurrence_rules",
        sa.Column("id", sa.String(length=64), primary_key=True),
        sa.Column("user_id", sa.String(length=64), sa.ForeignKey("users.id"), nullable=False),
        sa.Column(
            "item_type",
            postgresql.ENUM("task", "event", name="item_type_enum", create_type=False),
            nullable=False,
        ),
        sa.Column("title", sa.String(length=255), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column(
            "work_mode",
            postgresql.ENUM(
                "research", "building", "marketing", "personal",
                name="item_work_mode_enum",
                create_type=False,
            ),
            nullable=True,
        ),
        sa.Column(
            "pattern",
            sa.Enum(
                "daily", "weekly_count", "weekly_days", "monthly_day",
                name="recurrence_pattern_enum",
            ),
            nullable=False,
        ),
        sa.Column("times_per_week", sa.Integer(), nullable=True),
        sa.Column("weekdays", sa.JSON(), nullable=True),
        sa.Column("month_day", sa.Integer(), nullable=True),
        sa.Column("start_time", sa.Time(), nullable=True),
        sa.Column("duration_minutes", sa.Integer(), nullable=True),
        sa.Column("start_date", sa.Date(), nullable=False),
        sa.Column("end_date", sa.Date(), nullable=True),
        sa.Column(
            "status",
            sa.Enum("active", "paused", "ended", name="recurrence_status_enum"),
            nullable=False,
        ),
        sa.Column("generated_through", sa.Date(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint(
            "end_date IS NULL OR end_date >= start_date",
            name="ck_recurrence_end_after_start",
        ),
        sa.CheckConstraint(
            "(pattern <> 'weekly_count') OR (times_per_week BETWEEN 1 AND 7)",
            name="ck_recurrence_weekly_count",
        ),
        sa.CheckConstraint(
            "(pattern <> 'weekly_days') OR (weekdays IS NOT NULL)",
            name="ck_recurrence_weekly_days",
        ),
        sa.CheckConstraint(
            "(pattern <> 'monthly_day') OR (month_day BETWEEN 1 AND 31)",
            name="ck_recurrence_monthly_day",
        ),
        sa.CheckConstraint(
            "duration_minutes IS NULL OR duration_minutes > 0",
            name="ck_recurrence_duration",
        ),
        sa.CheckConstraint(
            "item_type <> 'event' OR start_time IS NOT NULL",
            name="ck_recurrence_event_has_time",
        ),
    )
    op.create_index("ix_recurrence_rules_user_id", "recurrence_rules", ["user_id"])
    op.create_index("idx_recurrence_user_status", "recurrence_rules", ["user_id", "status"])

    op.add_column(
        "items",
        sa.Column("recurrence_rule_id", sa.String(length=64), sa.ForeignKey("recurrence_rules.id"), nullable=True),
    )
    op.add_column("items", sa.Column("occurrence_key", sa.String(length=32), nullable=True))
    op.create_index("ix_items_recurrence_rule_id", "items", ["recurrence_rule_id"])
    op.create_index(
        "uq_items_rule_occurrence",
        "items",
        ["recurrence_rule_id", "occurrence_key"],
        unique=True,
        postgresql_where=sa.text("recurrence_rule_id IS NOT NULL"),
    )
    op.create_check_constraint(
        "ck_items_occurrence_key",
        "items",
        "recurrence_rule_id IS NULL OR occurrence_key IS NOT NULL",
    )


def downgrade() -> None:
    op.drop_constraint("ck_items_occurrence_key", "items", type_="check")
    op.drop_index("uq_items_rule_occurrence", table_name="items")
    op.drop_index("ix_items_recurrence_rule_id", table_name="items")
    op.drop_column("items", "occurrence_key")
    op.drop_column("items", "recurrence_rule_id")
    op.drop_table("recurrence_rules")
    op.execute("DROP TYPE IF EXISTS recurrence_pattern_enum")
    op.execute("DROP TYPE IF EXISTS recurrence_status_enum")
    # PostgreSQL cannot drop a single enum value; 'recurrence_rule' stays on
    # item_history_source_enum after a downgrade. It is harmless.
