"""Overwatch: real Progress Memory rows as ISR contacts on a fake map."""

from __future__ import annotations

import asyncio
import os

import pytest
from fastapi.testclient import TestClient

from lab import auth
from lab.app import create_app
from lab.apps.overwatch.api import _build_target, _hash_unit
from memory.repository.users import set_roles
from memory.db import open_db_session
from tests.users import make_fresh_platform_user_id, test_turn

pytestmark = pytest.mark.skipif(
    not (os.getenv("DATABASE_URL") or "").strip(),
    reason="DATABASE_URL is required for Overwatch tests",
)

TOKEN = "test-lab-token"
BEARER = {"Authorization": f"Bearer {TOKEN}"}


@pytest.fixture(autouse=True)
def set_token_env(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("LAB_ACCESS_TOKEN", TOKEN)
    auth.reset_login_failures()
    yield
    auth.reset_login_failures()


@pytest.fixture(name="client")
def make_client() -> TestClient:
    asyncio.set_event_loop(asyncio.new_event_loop())
    return TestClient(create_app())


def test_map_seats_are_stable_for_an_id() -> None:
    a = _build_target(kind="signal", ref="abc", label="SIGNAL", detail="hello")
    b = _build_target(kind="signal", ref="abc", label="SIGNAL", detail="hello")
    assert a["x"] == b["x"] and a["y"] == b["y"]
    assert 0.08 <= a["x"] <= 0.92 and 0.12 <= a["y"] <= 0.88
    assert _hash_unit("x") != _hash_unit("y")


def test_overwatch_returns_contacts_for_the_actor(client: TestClient) -> None:
    chat = make_fresh_platform_user_id()
    turn = test_turn("overwatch contact ping", platform_user_id=chat)
    with open_db_session() as db:
        set_roles(db, turn.user_id, ["founder"])

    res = client.get("/api/overwatch/targets", headers={**BEARER, "X-Lab-User-Id": turn.user_id})
    assert res.status_code == 200
    body = res.json()
    assert body["count"] == len(body["targets"])
    assert body["count"] >= 1
    kinds = {t["kind"] for t in body["targets"]}
    assert "signal" in kinds
    sample = body["targets"][0]
    for key in ("id", "kind", "label", "detail", "x", "y"):
        assert key in sample
