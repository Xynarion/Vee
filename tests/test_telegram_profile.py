"""Telegram names are read live, shown in the Lab, and never saved."""

from __future__ import annotations

import asyncio
import os
import uuid
from pathlib import Path

import pytest
from dotenv import load_dotenv
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select

load_dotenv()

from api.telegram import profile  # noqa: E402
from api.telegram.profile import fetch_display_name, format_display_name  # noqa: E402
from lab.app import create_app  # noqa: E402
from memory.db import open_db_session  # noqa: E402
from memory.models import User, UserChannel  # noqa: E402
from memory.repository.ingress import run_ingress_turn  # noqa: E402

needs_db = pytest.mark.skipif(
    not (os.getenv("DATABASE_URL") or "").strip(),
    reason="DATABASE_URL is required for the Lab and Inspector reads",
)

LAB_TOKEN = "profile-lab-token"


@pytest.fixture(autouse=True)
def clear_name_cache(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(profile, "_cache", {})


def make_fresh_chat_id() -> str:
    return f"tg_profile_{uuid.uuid4().hex[:12]}"


def stub_telegram_names(monkeypatch: pytest.MonkeyPatch, name, calls: list) -> None:
    async def ask(chat_id: str):
        calls.append(chat_id)
        return name

    monkeypatch.setattr(profile, "ask_telegram_for_name", ask)


def count_rows() -> dict:
    with open_db_session() as db:
        return {
            "users": db.scalar(select(func.count()).select_from(User)),
            "channels": db.scalar(select(func.count()).select_from(UserChannel)),
            "names_saved": db.scalar(select(func.count()).select_from(User).where(User.name.is_not(None))),
        }


@pytest.mark.parametrize(
    ("chat", "expected"),
    [
        ({"first_name": "Sam", "last_name": "Lee"}, "Sam Lee"),
        ({"first_name": "Sam"}, "Sam"),
        ({"username": "samlee"}, "@samlee"),
        ({"first_name": "  ", "username": ""}, None),
        ({}, None),
    ],
)
def test_format_display_name_prefers_the_real_name(chat: dict, expected) -> None:
    assert format_display_name(chat) == expected


def test_a_name_is_reused_while_it_is_fresh(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list = []
    stub_telegram_names(monkeypatch, "Sam Lee", calls)

    async def run() -> tuple:
        return await fetch_display_name("42"), await fetch_display_name("42")

    assert asyncio.run(run()) == ("Sam Lee", "Sam Lee")
    assert calls == ["42"]


def test_a_name_is_asked_again_once_the_window_passes(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list = []
    stub_telegram_names(monkeypatch, "Sam Lee", calls)
    monkeypatch.setattr(profile, "CACHE_SECONDS", 0.0)

    async def run() -> None:
        await fetch_display_name("42")
        await fetch_display_name("42")

    asyncio.run(run())
    assert calls == ["42", "42"]


def test_a_failed_lookup_gives_no_name_and_no_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("TELEGRAM_BOT_TOKEN", raising=False)  # no token: the call cannot be made
    assert asyncio.run(profile.ask_telegram_for_name("42")) is None


@needs_db
def test_access_bay_shows_the_name_and_saves_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LAB_ACCESS_TOKEN", LAB_TOKEN)
    chat = make_fresh_chat_id()
    founder = run_ingress_turn(platform="telegram", platform_user_id=chat, role="user", text="hello")
    calls: list = []
    stub_telegram_names(monkeypatch, "Sam Lee", calls)
    before = count_rows()

    async def fetch_crew():
        app = create_app()
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test",
            headers={"Authorization": f"Bearer {LAB_TOKEN}", "X-Lab-User-Id": founder.user_id},
        ) as client:
            return (await client.get(f"/api/crew?search={founder.user_id}")).json()

    crew = asyncio.run(fetch_crew())
    row = next(r for r in crew["items"] if r["user_id"] == founder.user_id)
    assert row["channels"][0]["display_name"] == "Sam Lee"
    assert chat in calls  # the test database holds other users too; only ours matters here

    assert count_rows() == before, "reading a name must not add or change rows"
    with open_db_session() as db:
        assert db.get(User, founder.user_id).name is None


@needs_db
def test_access_bay_still_works_when_telegram_does_not_answer(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LAB_ACCESS_TOKEN", LAB_TOKEN)
    founder = run_ingress_turn(
        platform="telegram", platform_user_id=make_fresh_chat_id(), role="user", text="hello"
    )
    stub_telegram_names(monkeypatch, None, [])

    async def fetch_crew():
        app = create_app()
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test",
            headers={"Authorization": f"Bearer {LAB_TOKEN}", "X-Lab-User-Id": founder.user_id},
        ) as client:
            return await client.get(f"/api/crew?search={founder.user_id}")

    response = asyncio.run(fetch_crew())
    assert response.status_code == 200
    row = next(r for r in response.json()["items"] if r["user_id"] == founder.user_id)
    assert row["channels"][0]["display_name"] is None


def test_no_name_is_written_to_the_source() -> None:
    """Guard: only the Telegram profile lookup and Mini App initData parse names."""
    root = Path(__file__).resolve().parents[1]
    offenders = []
    for path in root.rglob("*.py"):
        if ".venv" in path.parts or "tests" in path.parts:
            continue
        text = path.read_text()
        if "first_name" in text or "last_name" in text:
            offenders.append(str(path.relative_to(root)))
    assert set(offenders) == {"api/telegram/profile.py", "api/telegram/init_data.py"}
