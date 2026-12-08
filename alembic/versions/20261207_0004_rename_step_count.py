"""Rename trace_turns.step_count to operation_count.

Revision ID: 20261207_0004
Revises: 20261202_0003
Create Date: 2026-12-07

"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op

revision: str = "20261207_0004"
down_revision: Union[str, None] = "20261202_0003"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.alter_column("trace_turns", "step_count", new_column_name="operation_count")


def downgrade() -> None:
    op.alter_column("trace_turns", "operation_count", new_column_name="step_count")
