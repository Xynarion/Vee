"""Ingress — resolve user and persist a conversation turn (user or assistant)."""

from __future__ import annotations

from sqlalchemy.orm import Session

from memory.db import open_db_session
from memory.repository.messages import create_message
from memory.repository.users import get_or_create_user
from memory.domain.snapshots import Turn


def _run_ingress_turn(
    db: Session,
    *,
    platform: str,
    platform_user_id: str,
    role: str,
    text: str,
) -> Turn:
    user, channel = get_or_create_user(
        db,
        platform=platform,
        platform_user_id=platform_user_id,
    )
    message = create_message(
        db,
        user_id=user.id,
        user_channel_id=channel.id,
        role=role,
        text=text,
    )
    return Turn(
        user_id=user.id,
        channel_id=channel.id,
        message_id=message.id,
        platform=platform,
        platform_user_id=platform_user_id,
        role=role,
        text=text,
    )


def run_ingress_turn(
    *,
    platform: str,
    platform_user_id: str,
    role: str,
    text: str,
) -> Turn:
    """
    Resolve user, persist message, return Turn.

    Used by perceive (role=user) and later testify (role=assistant).
    Does not build state.
    """
    with open_db_session() as db:
        return _run_ingress_turn(
            db,
            platform=platform,
            platform_user_id=platform_user_id,
            role=role,
            text=text,
        )
