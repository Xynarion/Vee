"""Shared test setup."""

from __future__ import annotations

import os
import re
from pathlib import Path

import pytest
from dotenv import load_dotenv
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import OperationalError

ROOT = Path(__file__).resolve().parent.parent
SAFE_DB_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")

_db_unreachable = False


def read_database_name(url: str) -> str:
    return make_url(url).database or ""


def build_test_database_url(live_url: str) -> str:
    configured = (os.getenv("TEST_DATABASE_URL") or "").strip()
    if configured:
        return configured
    return make_url(live_url).set(database="progress_memory_test").render_as_string(hide_password=False)


def refuse_live_database(live_url: str, test_url: str) -> None:
    live_name = read_database_name(live_url)
    test_name = read_database_name(test_url)
    if not test_name or not SAFE_DB_NAME.match(test_name):
        raise RuntimeError(f"Refusing to run tests: unsafe test database name {test_name!r}.")
    if test_name == live_name:
        raise RuntimeError(
            f"Refusing to run tests: test database {test_name!r} is the live database."
        )
    if not test_name.endswith("_test"):
        raise RuntimeError(
            f"Refusing to run tests: test database {test_name!r} must end with _test."
        )
    if test_name == "progress_memory" or live_name == test_name:
        raise RuntimeError(
            f"Refusing to run tests: {test_name!r} is not an isolated test database."
        )


def create_test_database(live_url: str, test_name: str) -> None:
    admin_url = make_url(live_url).set(database="postgres")
    engine = create_engine(admin_url, isolation_level="AUTOCOMMIT", pool_pre_ping=True)
    try:
        with engine.connect() as conn:
            exists = conn.execute(
                text("SELECT 1 FROM pg_database WHERE datname = :name"),
                {"name": test_name},
            ).scalar()
            if not exists:
                conn.execute(text(f'CREATE DATABASE "{test_name}"'))
    finally:
        engine.dispose()


def migrate_test_database() -> None:
    from alembic import command
    from alembic.config import Config

    cfg = Config(str(ROOT / "alembic.ini"))
    command.upgrade(cfg, "head")


def truncate_test_tables() -> None:
    from memory.db import get_engine

    engine = get_engine()
    with engine.begin() as conn:
        name = conn.execute(text("SELECT current_database()")).scalar()
        if not str(name).endswith("_test"):
            raise RuntimeError(
                f"Refusing to truncate {name!r}: only databases ending with _test may be cleared."
            )
        tables = list(
            conn.execute(
                text(
                    "SELECT tablename FROM pg_tables "
                    "WHERE schemaname = 'public' AND tablename <> 'alembic_version'"
                )
            ).scalars()
        )
        if not tables:
            return
        quoted = ", ".join(f'"{table}"' for table in tables)
        conn.execute(text(f"TRUNCATE {quoted} RESTART IDENTITY CASCADE"))


def prepare_test_database() -> None:
    """Point this process at the isolated test database before any test runs."""
    global _db_unreachable

    load_dotenv()
    live_url = (os.getenv("DATABASE_URL") or "").strip()
    if not live_url:
        return

    test_url = build_test_database_url(live_url)
    refuse_live_database(live_url, test_url)

    try:
        create_test_database(live_url, read_database_name(test_url))
    except OperationalError:
        _db_unreachable = True
        return

    os.environ["DATABASE_URL"] = test_url
    from memory.db import reset_engine

    reset_engine()
    migrate_test_database()
    truncate_test_tables()


def pytest_configure(config: pytest.Config) -> None:
    prepare_test_database()


def check_item_needs_database(item: pytest.Item) -> bool:
    if item.path.name in {"test_llm_infer_live.py", "test_db_isolation.py"}:
        return True
    for marker in item.iter_markers("skipif"):
        reason = str(marker.kwargs.get("reason") or "")
        if "DATABASE_URL" in reason:
            return True
    return False


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    if not _db_unreachable:
        return
    skip = pytest.mark.skip(reason="Postgres is not reachable")
    for item in items:
        if check_item_needs_database(item):
            item.add_marker(skip)


@pytest.fixture(autouse=True)
def stub_name_lookups(monkeypatch: pytest.MonkeyPatch) -> None:
    """Tests never call Telegram for names. A test that needs one sets its own stub."""
    from api.telegram import profile

    async def answer_with_no_name(chat_id: str):
        return None

    monkeypatch.setattr(profile, "ask_telegram_for_name", answer_with_no_name)
