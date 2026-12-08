from __future__ import annotations

from sqlalchemy import Column, DateTime, ForeignKey, String
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.sql import func

from .base import Base


class RoleChange(Base):
    """Who changed whose roles, and from what to what. Ids and roles only; no names or chat ids."""

    __tablename__ = "role_changes"

    id = Column(String(64), primary_key=True)
    actor_user_id = Column(String(64), ForeignKey("users.id"), nullable=False, index=True)
    target_user_id = Column(String(64), ForeignKey("users.id"), nullable=False, index=True)
    old_roles = Column(ARRAY(String), nullable=False)
    new_roles = Column(ARRAY(String), nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now(), index=True)
