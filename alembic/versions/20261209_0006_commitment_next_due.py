"""Create-on-due: add next_due to recurrence_rules.

Revision ID: 20261209_0006
Revises: 20261207_0005
Create Date: 2026-12-09

"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "20261209_0006"
down_revision: Union[str, None] = "20261207_0005"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("recurrence_rules", sa.Column("next_due", sa.Date(), nullable=True))
    # Active/paused rules: next owed day is the day after the old horizon fill, else start_date.
    op.execute(
        """
        UPDATE recurrence_rules
        SET next_due = CASE
            WHEN status = 'ended' THEN NULL
            WHEN generated_through IS NOT NULL THEN generated_through + 1
            ELSE start_date
        END
        """
    )
    op.execute(
        """
        UPDATE recurrence_rules
        SET next_due = NULL, status = 'ended'
        WHERE status <> 'ended'
          AND end_date IS NOT NULL
          AND next_due IS NOT NULL
          AND next_due > end_date
        """
    )
    op.create_index("idx_recurrence_next_due", "recurrence_rules", ["status", "next_due"])


def downgrade() -> None:
    op.drop_index("idx_recurrence_next_due", table_name="recurrence_rules")
    op.drop_column("recurrence_rules", "next_due")
