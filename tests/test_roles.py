"""Company roles: founder by default, one row per (user, role)."""

from __future__ import annotations

import os

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from memory.db import open_db_session, create_id
from memory.models import User, UserRole
from memory.repository.users import get_or_create_user, get_roles, set_roles
from tests.users import make_fresh_platform_user_id, test_turn

pytestmark = pytest.mark.skipif(
    not (os.getenv("DATABASE_URL") or "").strip(),
    reason="DATABASE_URL is required for role tests",
)


def create_user() -> str:
    return test_turn("hello", platform_user_id=make_fresh_platform_user_id()).user_id


def test_a_new_telegram_user_is_a_founder() -> None:
    user_id = create_user()
    with open_db_session() as db:
        assert get_roles(db, user_id) == ["founder"]


def test_the_same_person_messaging_again_keeps_one_founder_row() -> None:
    platform_user_id = make_fresh_platform_user_id()
    first = test_turn("one", platform_user_id=platform_user_id)
    second = test_turn("two", platform_user_id=platform_user_id)
    assert first.user_id == second.user_id
    with open_db_session() as db:
        rows = db.scalars(select(UserRole).where(UserRole.user_id == first.user_id)).all()
        assert [row.role for row in rows] == ["founder"]
        assert rows[0].id.startswith("rol_")


def test_user_and_role_are_created_together() -> None:
    with open_db_session() as db:
        user, _ = get_or_create_user(
            db, platform="telegram", platform_user_id=make_fresh_platform_user_id()
        )
        assert [role.role for role in user.roles] == ["founder"]


def test_a_person_can_hold_both_roles_but_each_only_once() -> None:
    user_id = create_user()
    with open_db_session() as db:
        assert set_roles(db, user_id, ["developer", "founder"]) == ["founder", "developer"]
    with pytest.raises(IntegrityError):
        with open_db_session() as db:
            db.add(UserRole(id=create_id("rol"), user_id=user_id, role="founder"))


def test_roles_can_be_switched_to_developer_only() -> None:
    user_id = create_user()
    with open_db_session() as db:
        assert set_roles(db, user_id, ["developer"]) == ["developer"]
    with open_db_session() as db:
        assert get_roles(db, user_id) == ["developer"]


def test_a_user_must_keep_at_least_one_valid_role() -> None:
    user_id = create_user()
    with open_db_session() as db:
        with pytest.raises(ValueError):
            set_roles(db, user_id, [])
        with pytest.raises(ValueError):
            set_roles(db, user_id, ["admin"])
        with pytest.raises(LookupError):
            set_roles(db, "usr_missing", ["founder"])


def test_every_existing_user_has_a_role() -> None:
    """The migration backfilled founders, and new users get one on creation."""
    with open_db_session() as db:
        without = db.scalars(
            select(User.id).where(~select(UserRole.id).where(UserRole.user_id == User.id).exists())
        ).all()
        assert without == []
