"""Shared test helpers: one stable test identity, and a way to make turns for it."""

from __future__ import annotations

import uuid

from memory.repository.ingress import run_ingress_turn
from memory.domain.snapshots import Turn

# One platform identity reused across tests, so they all land on the same user.
TEST_PLATFORM_USER_ID = "tg_test_user_0001"


def test_turn(text: str, *, platform_user_id: str = TEST_PLATFORM_USER_ID) -> Turn:
    """Save a founder message for the test identity and return its Turn."""
    return run_ingress_turn(
        platform="telegram",
        platform_user_id=platform_user_id,
        role="user",
        text=text,
    )


def make_fresh_platform_user_id(prefix: str = "tg_fresh") -> str:
    """A platform identity nobody has used yet, for tests that need a brand-new user."""
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


# pytest would otherwise try to collect the helper above as a test.
test_turn.__test__ = False  # type: ignore[attr-defined]
