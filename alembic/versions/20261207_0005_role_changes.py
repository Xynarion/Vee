"""Add role_changes audit table for Access Bay role edits.

Revision ID: 20261207_0005
Revises: 20261207_0004
Create Date: 2026-12-07

"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "20261207_0005"
down_revision: Union[str, None] = "20261207_0004"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "role_changes",
        sa.Column("id", sa.String(length=64), primary_key=True),
        sa.Column("actor_user_id", sa.String(length=64), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("target_user_id", sa.String(length=64), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("old_roles", postgresql.ARRAY(sa.String()), nullable=False),
        sa.Column("new_roles", postgresql.ARRAY(sa.String()), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
    )
    op.create_index("ix_role_changes_actor_user_id", "role_changes", ["actor_user_id"])
    op.create_index("ix_role_changes_target_user_id", "role_changes", ["target_user_id"])
    op.create_index("ix_role_changes_created_at", "role_changes", ["created_at"])


def downgrade() -> None:
    op.drop_index("ix_role_changes_created_at", table_name="role_changes")
    op.drop_index("ix_role_changes_target_user_id", table_name="role_changes")
    op.drop_index("ix_role_changes_actor_user_id", table_name="role_changes")
    op.drop_table("role_changes")
