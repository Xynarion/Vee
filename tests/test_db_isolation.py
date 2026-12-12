"""Pytest must talk to the isolated test database, never the app database."""

from __future__ import annotations

import os

import pytest
from sqlalchemy import text

from memory.db import get_engine

pytestmark = pytest.mark.skipif(
    not (os.getenv("DATABASE_URL") or "").strip(),
    reason="DATABASE_URL is required for database isolation checks",
)


def test_engine_uses_the_isolated_test_database() -> None:
    with get_engine().connect() as conn:
        name = conn.execute(text("SELECT current_database()")).scalar()
    assert str(name).endswith("_test")
    assert name != "progress_memory"
