"""Lab Memory: acting user's Progress Memory list and detail."""

from __future__ import annotations

import asyncio
import os
import uuid
from typing import Dict

import pytest
from fastapi.testclient import TestClient

from lab import auth
from lab.app import create_app
from memory.db import open_db_session
from memory.repository.ingress import run_ingress_turn
from memory.repository.users import set_roles
from datetime import datetime, timezone

from tools.add_item import AddItemArgs
from tools.add_item import run as run_add_item
from tools.manage_commitments import ManageCommitmentsArgs
from tools.manage_commitments import run as run_manage
from tools.update_item import UpdateItemArgs
from tools.update_item import run as run_update_item

NOW = datetime(2026, 12, 9, 10, 0, tzinfo=timezone.utc)

pytestmark = pytest.mark.skipif(
    not (os.getenv("DATABASE_URL") or "").strip(),
    reason="DATABASE_URL is required for Lab Memory tests",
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


def make_actor(user_id: str) -> Dict[str, str]:
    return {**BEARER, "X-Lab-User-Id": user_id}


def write_add(user_id: str, message_id: str, **payload) -> str:
    with open_db_session() as db:
        item_id, _ = run_add_item(
            db,
            AddItemArgs.model_validate(payload),
            user_id=user_id,
            message_id=message_id,
        )
    return item_id


def write_update(user_id: str, message_id: str, payload: dict) -> None:
    with open_db_session() as db:
        run_update_item(
            db,
            UpdateItemArgs.model_validate(payload),
            user_id=user_id,
            message_id=message_id,
        )


def open_turn():
    return run_ingress_turn(
        platform="telegram",
        platform_user_id=f"mem_{uuid.uuid4().hex[:12]}",
        role="user",
        text="record this",
    )


def seed_owned_items(user_id: str, message_id: str) -> dict:
    parent = write_add(user_id, message_id, title="Parent Alpha", type="task")
    child = write_add(
        user_id, message_id, title="Child Beta", type="task", parent_id=parent
    )
    other = write_add(user_id, message_id, title="Solo Gamma SearchHit", type="task")
    write_update(user_id, message_id, {"id": child, "status": "in_progress"})
    return {"parent": parent, "child": child, "other": other}


# --- auth gates -----------------------------------------------------------------


def test_memory_list_needs_token(client: TestClient) -> None:
    assert client.get("/api/memory/items").status_code == 401
    assert client.get("/api/memory/items", headers={"Authorization": "Bearer nope"}).status_code == 401


def test_memory_list_needs_actor(client: TestClient) -> None:
    assert client.get("/api/memory/items", headers=BEARER).status_code == 400


def test_memory_detail_needs_token_and_actor(client: TestClient) -> None:
    assert client.get("/api/memory/items/itm_missing").status_code == 401
    assert client.get("/api/memory/items/itm_missing", headers=BEARER).status_code == 400


# --- list + search --------------------------------------------------------------


def test_memory_list_pages_and_searches_actor_items(client: TestClient) -> None:
    turn = open_turn()
    user_id = turn.user_id
    with open_db_session() as db:
        set_roles(db, user_id, ["founder"])
    ids = seed_owned_items(user_id, turn.message_id)
    headers = make_actor(user_id)

    listed = client.get("/api/memory/items?limit=25&offset=0", headers=headers)
    assert listed.status_code == 200, listed.text
    body = listed.json()
    assert body["limit"] == 25
    assert body["offset"] == 0
    assert body["total"] >= 3
    row_ids = {row["id"] for row in body["items"]}
    assert ids["parent"] in row_ids and ids["child"] in row_ids and ids["other"] in row_ids
    sample = next(row for row in body["items"] if row["id"] == ids["parent"])
    assert sample["id"].startswith("itm_")
    assert sample["title"] == "Parent Alpha"
    assert "history" not in sample
    assert "children" not in sample

    found = client.get("/api/memory/items?search=SearchHit", headers=headers).json()
    assert found["total"] >= 1
    assert all("SearchHit" in (row["title"] or "") or "SearchHit" in row["id"] for row in found["items"])
    assert ids["other"] in {row["id"] for row in found["items"]}

    by_id = client.get(f"/api/memory/items?search={ids['parent']}", headers=headers).json()
    assert ids["parent"] in {row["id"] for row in by_id["items"]}


def test_memory_list_hides_other_users_items(client: TestClient) -> None:
    mine = open_turn()
    theirs = open_turn()
    with open_db_session() as db:
        set_roles(db, mine.user_id, ["founder"])
        set_roles(db, theirs.user_id, ["founder"])
    foreign = write_add(theirs.user_id, theirs.message_id, title="Secret Other", type="task")
    write_add(mine.user_id, mine.message_id, title="Mine Visible", type="task")

    body = client.get("/api/memory/items", headers=make_actor(mine.user_id)).json()
    ids = {row["id"] for row in body["items"]}
    assert foreign not in ids
    assert any(row["title"] == "Mine Visible" for row in body["items"])


# --- detail ---------------------------------------------------------------------


def test_memory_detail_returns_id_history_parent_and_children(client: TestClient) -> None:
    turn = open_turn()
    with open_db_session() as db:
        set_roles(db, turn.user_id, ["founder"])
    ids = seed_owned_items(turn.user_id, turn.message_id)
    headers = make_actor(turn.user_id)

    parent = client.get(f"/api/memory/items/{ids['parent']}", headers=headers)
    assert parent.status_code == 200, parent.text
    parent_body = parent.json()
    assert parent_body["item"]["id"] == ids["parent"]
    assert parent_body["item"]["title"] == "Parent Alpha"
    assert parent_body["parent"] is None
    assert {c["id"] for c in parent_body["children"]} == {ids["child"]}
    assert parent_body["children"][0]["title"] == "Child Beta"
    assert parent_body["history"]
    assert parent_body["history"][0]["kind"] == "created"

    child = client.get(f"/api/memory/items/{ids['child']}", headers=headers).json()
    assert child["item"]["id"] == ids["child"]
    assert child["parent"] == {
        "id": ids["parent"],
        "title": "Parent Alpha",
        "status": "todo",
    }
    assert child["children"] == []
    kinds = [row["kind"] for row in child["history"]]
    assert kinds[0] == "created"
    assert "updated" in kinds or "completed" in kinds or len(kinds) >= 2


def test_memory_detail_404_for_other_users_item(client: TestClient) -> None:
    mine = open_turn()
    theirs = open_turn()
    with open_db_session() as db:
        set_roles(db, mine.user_id, ["founder"])
        set_roles(db, theirs.user_id, ["founder"])
    foreign = write_add(theirs.user_id, theirs.message_id, title="Not yours", type="task")

    response = client.get(f"/api/memory/items/{foreign}", headers=make_actor(mine.user_id))
    assert response.status_code == 404


def test_memory_detail_404_for_missing_id(client: TestClient) -> None:
    turn = open_turn()
    with open_db_session() as db:
        set_roles(db, turn.user_id, ["founder"])
    response = client.get(
        "/api/memory/items/itm_does_not_exist_zzzz",
        headers=make_actor(turn.user_id),
    )
    assert response.status_code == 404


# --- commitments ----------------------------------------------------------------


def write_commitment(user_id: str, message_id: str, **payload) -> str:
    with open_db_session() as db:
        rule_id, _ = run_manage(
            db,
            ManageCommitmentsArgs.model_validate({"action": "create", **payload}),
            user_id=user_id,
            message_id=message_id,
            now=NOW,
        )
    return rule_id


def test_memory_commitments_list_needs_token_and_actor(client: TestClient) -> None:
    assert client.get("/api/memory/commitments").status_code == 401
    assert client.get("/api/memory/commitments", headers=BEARER).status_code == 400


def test_memory_commitments_pages_and_searches(client: TestClient) -> None:
    turn = open_turn()
    with open_db_session() as db:
        set_roles(db, turn.user_id, ["founder"])
    rule_id = write_commitment(
        turn.user_id,
        turn.message_id,
        title="Gym SearchHit",
        type="task",
        pattern="weekly_count",
        times_per_week=3,
    )
    write_commitment(
        turn.user_id,
        turn.message_id,
        title="Daily stretch",
        type="task",
        pattern="daily",
    )
    headers = make_actor(turn.user_id)

    listed = client.get("/api/memory/commitments?limit=25&offset=0", headers=headers)
    assert listed.status_code == 200, listed.text
    body = listed.json()
    assert body["total"] >= 2
    ids = {row["id"] for row in body["commitments"]}
    assert rule_id in ids
    sample = next(row for row in body["commitments"] if row["id"] == rule_id)
    assert sample["id"].startswith("rec_")
    assert sample["title"] == "Gym SearchHit"
    assert sample["pattern"] == "weekly_count"
    assert sample["times_per_week"] == 3
    assert sample["next_due"]

    found = client.get("/api/memory/commitments?search=SearchHit", headers=headers).json()
    assert rule_id in {row["id"] for row in found["commitments"]}

    detail = client.get(f"/api/memory/commitments/{rule_id}", headers=headers)
    assert detail.status_code == 200, detail.text
    assert detail.json()["commitment"]["id"] == rule_id


def test_memory_commitments_hide_other_users_and_404(client: TestClient) -> None:
    mine = open_turn()
    theirs = open_turn()
    with open_db_session() as db:
        set_roles(db, mine.user_id, ["founder"])
        set_roles(db, theirs.user_id, ["founder"])
    foreign = write_commitment(
        theirs.user_id,
        theirs.message_id,
        title="Not yours",
        type="task",
        pattern="daily",
    )
    body = client.get("/api/memory/commitments", headers=make_actor(mine.user_id)).json()
    assert foreign not in {row["id"] for row in body["commitments"]}
    assert (
        client.get(
            f"/api/memory/commitments/{foreign}", headers=make_actor(mine.user_id)
        ).status_code
        == 404
    )
