"""Company roles, Calibration Bay on Postgres, and Tracer tables.

Revision ID: 20261202_0003
Revises: 20261202_0002
Create Date: 2026-12-02

"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "20261202_0003"
down_revision: Union[str, None] = "20261202_0002"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # --- roles -----------------------------------------------------------------
    op.create_table(
        "user_roles",
        sa.Column("id", sa.String(length=64), primary_key=True),
        sa.Column("user_id", sa.String(length=64), sa.ForeignKey("users.id"), nullable=False),
        sa.Column(
            "role",
            sa.Enum("founder", "developer", name="company_role_enum"),
            nullable=False,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("user_id", "role", name="uq_user_roles_user_role"),
    )
    op.create_index("ix_user_roles_user_id", "user_roles", ["user_id"])
    # Everyone who already exists is a founder.
    op.execute(
        """
        INSERT INTO user_roles (id, user_id, role)
        SELECT 'rol_' || substr(md5(random()::text || id), 1, 16), id, 'founder'
        FROM users
        """
    )

    # --- Calibration Bay -------------------------------------------------------
    op.create_table(
        "prompt_calibration_experiments",
        sa.Column("id", sa.String(length=64), primary_key=True),
        sa.Column("number", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.String(length=64), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("settings", postgresql.JSONB(), nullable=False),
        sa.Column("prompt_hash", sa.String(length=128), nullable=False),
        sa.Column("fixture_hash", sa.String(length=128), nullable=False),
        sa.Column("summary", postgresql.JSONB(), server_default="{}", nullable=False),
        sa.UniqueConstraint("number", name="uq_prompt_calibration_experiments_number"),
    )
    op.create_index("ix_prompt_calibration_experiments_user_id", "prompt_calibration_experiments", ["user_id"])
    op.create_table(
        "prompt_calibration_tests",
        sa.Column(
            "experiment_id",
            sa.String(length=64),
            sa.ForeignKey("prompt_calibration_experiments.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("run_number", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("raw_response", sa.Text(), nullable=True),
        sa.Column("evaluation", postgresql.JSONB(), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.PrimaryKeyConstraint("experiment_id", "run_number", name="pk_prompt_calibration_tests"),
    )
    op.create_index("idx_prompt_calibration_tests_experiment", "prompt_calibration_tests", ["experiment_id"])

    # --- Tracer ----------------------------------------------------------------
    op.create_table(
        "trace_turns",
        sa.Column("id", sa.String(length=64), primary_key=True),
        sa.Column("user_id", sa.String(length=64), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("message_id", sa.String(length=64), sa.ForeignKey("messages.id"), nullable=True),
        sa.Column("platform", sa.String(length=32), nullable=False),
        sa.Column("preview", sa.String(length=160), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("path", postgresql.JSONB(), server_default="[]", nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("duration_ms", sa.Integer(), nullable=True),
        sa.Column("input_tokens", sa.BigInteger(), nullable=True),
        sa.Column("output_tokens", sa.BigInteger(), nullable=True),
        sa.Column("cost_usd", sa.Numeric(14, 8), nullable=True),
        sa.Column("step_count", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("idx_trace_turns_user_started", "trace_turns", ["user_id", "started_at"])
    op.create_table(
        "trace_operations",
        sa.Column("id", sa.String(length=64), primary_key=True),
        sa.Column(
            "turn_id",
            sa.String(length=64),
            sa.ForeignKey("trace_turns.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("name", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("edge_in", sa.String(length=32), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("duration_ms", sa.Integer(), nullable=True),
        sa.Column("input", postgresql.JSONB(), nullable=True),
        sa.Column("logs", postgresql.JSONB(), nullable=True),
        sa.Column("output", postgresql.JSONB(), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("truncated", sa.Boolean(), nullable=False),
        sa.Column("input_tokens", sa.BigInteger(), nullable=True),
        sa.Column("output_tokens", sa.BigInteger(), nullable=True),
        sa.Column("cost_usd", sa.Numeric(14, 8), nullable=True),
        sa.UniqueConstraint("turn_id", "seq", name="uq_trace_operations_turn_seq"),
    )
    op.create_index("ix_trace_operations_turn_id", "trace_operations", ["turn_id"])


def downgrade() -> None:
    op.drop_table("trace_operations")
    op.drop_table("trace_turns")
    op.drop_table("prompt_calibration_tests")
    op.drop_table("prompt_calibration_experiments")
    op.drop_table("user_roles")
    op.execute("DROP TYPE IF EXISTS company_role_enum")
