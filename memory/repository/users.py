"""Resolve platform identity → User + UserChannel."""

from __future__ import annotations

from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from memory.db import create_id
from constants import COMPANY_ROLES, DEFAULT_COMPANY_ROLE
from memory.models import User, UserChannel, UserRole
from settings import DEFAULT_TIMEZONE


def find_user_id(db: Session, *, platform: str, platform_user_id: str) -> Optional[str]:
    """User id behind a platform identity, or None. Never creates rows."""
    return db.scalar(
        select(UserChannel.user_id).where(
            UserChannel.platform == platform,
            UserChannel.platform_user_id == platform_user_id,
        )
    )


def find_first_founder_id(db: Session) -> Optional[str]:
    """The earliest user who holds the founder role, or None when nobody does."""
    return db.scalar(
        select(User.id)
        .join(UserRole, UserRole.user_id == User.id)
        .where(UserRole.role == "founder")
        .order_by(User.created_at, User.id)
        .limit(1)
    )


def get_or_create_user(
    db: Session,
    *,
    platform: str,
    platform_user_id: str,
) -> tuple[User, UserChannel]:
    """Map (platform, platform_user_id) to User; create both rows on first contact."""
    channel = db.scalar(
        select(UserChannel).where(
            UserChannel.platform == platform,
            UserChannel.platform_user_id == platform_user_id,
        )
    )
    if channel is not None:
        user = db.get(User, channel.user_id)
        if user is None:
            raise RuntimeError(f"user missing for channel {channel.id}")
        return user, channel

    user = User(id=create_id("usr"), timezone=DEFAULT_TIMEZONE)
    channel = UserChannel(
        id=create_id("chn"),
        user_id=user.id,
        platform=platform,
        platform_user_id=platform_user_id,
        is_primary=True,
    )
    db.add(user)
    db.add(channel)
    # Everyone who messages the bot starts as a founder. Access Bay can change that.
    db.add(UserRole(id=create_id("rol"), user_id=user.id, role=DEFAULT_COMPANY_ROLE))
    db.flush()
    return user, channel


def get_roles(db: Session, user_id: str) -> list[str]:
    """The roles a user holds, in a stable order (founder, developer)."""
    rows = db.scalars(select(UserRole.role).where(UserRole.user_id == user_id)).all()
    return [role for role in ("founder", "developer") if role in set(rows)]


def set_roles(db: Session, user_id: str, roles: list[str]) -> list[str]:
    """Make the user hold exactly these roles. At least one is required."""
    wanted = {role for role in roles}
    unknown = wanted - COMPANY_ROLES
    if unknown:
        raise ValueError(f"unknown role: {sorted(unknown)[0]}")
    if not wanted:
        raise ValueError("a user must hold at least one role")
    if db.get(User, user_id) is None:
        raise LookupError(f"user not found: {user_id}")
    held = {row.role: row for row in db.scalars(select(UserRole).where(UserRole.user_id == user_id))}
    for role, row in held.items():
        if role not in wanted:
            db.delete(row)
    for role in wanted - set(held):
        db.add(UserRole(id=create_id("rol"), user_id=user_id, role=role))
    db.flush()
    return get_roles(db, user_id)
