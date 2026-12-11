"""Lab access: token, actor, Access Bay roles, and who sees which traces."""

from __future__ import annotations

import asyncio
import json
import os
import re
import uuid
from typing import Dict, List

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from lab import auth
from lab.app import STATIC, create_app
from lab.domain.fixtures.commitments import build_golden_decision_08
from lab.repository.tracer_writes import PostgresRecorder
from llm.infer import InferenceResult
from memory.db import open_db_session
from memory.repository.users import get_roles, set_roles
from tests.users import make_fresh_platform_user_id, test_turn
from unittest.mock import patch
from workflow import handle_turn

pytestmark = pytest.mark.skipif(
    not (os.getenv("DATABASE_URL") or "").strip(),
    reason="DATABASE_URL is required for Lab auth tests",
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
    # asyncio.run() in other helpers leaves no current loop behind, and the manager
    # makes asyncio primitives when it is created (Python 3.9 binds them to a loop).
    asyncio.set_event_loop(asyncio.new_event_loop())
    return TestClient(create_app())


def create_user(roles: List[str]) -> str:
    user_id = test_turn("hello", platform_user_id=make_fresh_platform_user_id()).user_id
    with open_db_session() as db:
        set_roles(db, user_id, roles)
    return user_id


def make_actor(user_id: str) -> Dict[str, str]:
    return {**BEARER, "X-Lab-User-Id": user_id}


def find_trace_for(chat: str, text: str = "gym 3 times a week") -> str:
    class Outbox:
        async def __call__(self, *, chat_id: str, text: str) -> None:
            return None

    def stub_inference(_p: str) -> InferenceResult:
        return InferenceResult(
            raw_text=json.dumps(build_golden_decision_08()), model="m", input_tokens=10, output_tokens=5
        )

    async def go():
        with patch("workflow.operations.infer_decision", stub_inference):
            return await handle_turn(
                platform="telegram", platform_user_id=chat, text=text,
                send=Outbox(), recorder=PostgresRecorder(),
            )

    return asyncio.run(go()).trace_id


# --- the token -----------------------------------------------------------------


def test_the_lab_is_locked_until_a_token_is_configured(monkeypatch, client: TestClient) -> None:
    monkeypatch.delenv("LAB_ACCESS_TOKEN", raising=False)
    assert client.post("/api/login", json={"token": "anything"}).status_code == 503
    assert client.get("/api/meta", headers=BEARER).status_code == 503
    assert client.get("/api/actors", headers=BEARER).status_code == 503


@pytest.mark.parametrize(
    "path",
    ["/api/meta", "/api/actors", "/api/whoami", "/api/crew", "/api/tracer/turns"],
)
def test_every_data_route_needs_the_token(client: TestClient, path: str) -> None:
    assert client.get(path).status_code == 401
    assert client.get(path, headers={"Authorization": "Bearer nope"}).status_code == 401
    assert client.get(path, headers={"Authorization": f"Basic {TOKEN}"}).status_code == 401
    assert client.get(path, headers={"Authorization": "Bearer"}).status_code == 401


def test_a_start_and_a_stop_need_the_token_too(client: TestClient) -> None:
    assert client.post("/api/experiments", json={"runs": 1, "mock": True}).status_code == 401
    assert client.post("/api/experiments/abc/stop").status_code == 401
    assert client.get("/api/experiments/abc/export.csv").status_code == 401


def test_the_right_token_opens_the_calibration_bay(client: TestClient) -> None:
    response = client.get("/api/meta", headers=BEARER)
    assert response.status_code == 200
    assert TOKEN not in response.text


def test_the_shell_page_is_open_but_holds_no_data_or_token(client: TestClient) -> None:
    page = client.get("/")
    assert page.status_code == 200 and "text/html" in page.headers["content-type"]
    assert TOKEN not in page.text
    assert client.get("/health").json() == {"status": "ok"}


def test_login_says_yes_or_no_and_nothing_else(client: TestClient) -> None:
    ok = client.post("/api/login", json={"token": TOKEN})
    assert ok.status_code == 200 and ok.json() == {"ok": True}
    bad = client.post("/api/login", json={"token": "wrong"})
    assert bad.status_code == 401
    assert TOKEN not in bad.text and "wrong" not in bad.text
    assert client.post("/api/login", json={}).status_code == 401


def test_wrong_guesses_get_slower_after_a_few(monkeypatch, client: TestClient) -> None:
    waits: List[float] = []

    async def record_sleep(seconds: float) -> None:
        waits.append(seconds)

    monkeypatch.setattr(auth, "_sleep", record_sleep)
    for _ in range(6):
        assert client.post("/api/login", json={"token": "wrong"}).status_code == 401
    assert waits == [1.0, 2.0, 3.0]  # tries 4, 5 and 6; the first three are free

    assert client.post("/api/login", json={"token": TOKEN}).status_code == 200
    waits.clear()
    client.post("/api/login", json={"token": "wrong"})
    assert waits == []  # a right token resets the count


def test_the_pause_is_capped() -> None:
    assert auth.pause_for(3) == 0 and auth.pause_for(4) == 1
    assert auth.pause_for(500) == auth.MAX_PAUSE_S


# --- the actor -----------------------------------------------------------------


def test_actor_routes_need_an_actor(client: TestClient) -> None:
    for path in ("/api/whoami", "/api/crew", "/api/tracer/turns"):
        assert client.get(path, headers=BEARER).status_code == 400
    assert client.get("/api/whoami", headers=make_actor("usr_nobody")).status_code == 403


def test_whoami_reports_roles(client: TestClient) -> None:
    user_id = create_user(["developer"])
    body = client.get("/api/whoami", headers=make_actor(user_id)).json()
    assert body["user_id"] == user_id and body["roles"] == ["developer"]
    assert body["label"].startswith("telegram:")
    assert body["display_name"] is None  # Telegram was not asked here, so there is no name


def test_whoami_returns_the_live_telegram_name(client: TestClient, monkeypatch) -> None:
    chat = make_fresh_platform_user_id()
    user_id = test_turn("hello", platform_user_id=chat).user_id

    async def answer_with_name(chat_id: str) -> str:
        assert chat_id == chat
        return "Sam Lee"

    monkeypatch.setattr("api.telegram.profile.ask_telegram_for_name", answer_with_name)
    body = client.get("/api/whoami", headers=make_actor(user_id)).json()
    assert body["display_name"] == "Sam Lee" and body["label"].startswith("telegram:")


def test_the_actor_list_lets_you_pick_who_you_are(client: TestClient) -> None:
    user_id = create_user(["founder", "developer"])
    body = client.get(f"/api/actors?search={user_id}", headers=BEARER).json()
    assert body["total"] == 1
    mine = body["items"][0]
    assert mine["user_id"] == user_id and mine["roles"] == ["founder", "developer"]
    assert set(mine) == {"user_id", "label", "roles", "channels"}
    assert "platform_user_id" not in mine["channels"][0]  # lists stay masked
    assert mine["channels"][0]["masked_id"].startswith("telegram ···")


def test_a_new_telegram_user_shows_as_founder_in_access_bay(client: TestClient) -> None:
    founder = create_user(["founder"])
    chat = make_fresh_platform_user_id()
    newcomer = test_turn("first message", platform_user_id=chat).user_id
    crew = client.get(f"/api/crew?search={newcomer}", headers=make_actor(founder)).json()["items"]
    row = next(r for r in crew if r["user_id"] == newcomer)
    assert row["roles"] == ["founder"]
    assert row["channels"] == [
        {"platform": "telegram", "masked_id": f"telegram ···{chat[-4:]}", "display_name": None}
    ]
    detail = client.get(f"/api/crew/{newcomer}", headers=make_actor(founder)).json()
    assert detail["channels"][0]["platform_user_id"] == chat


# --- crew and roles ------------------------------------------------------------


def test_a_founder_sees_the_whole_crew_and_can_edit(client: TestClient) -> None:
    founder, other = create_user(["founder"]), create_user(["founder"])
    body = client.get("/api/crew", headers=make_actor(founder)).json()
    assert body["can_edit_roles"] is True
    assert body["counts"]["all"] >= 2 and body["counts"]["founder"] >= 2
    seen = {
        client.get(f"/api/crew?search={uid}", headers=make_actor(founder)).json()["items"][0]["user_id"]
        for uid in (founder, other)
    }
    assert seen == {founder, other}


def test_a_developer_sees_only_themselves(client: TestClient) -> None:
    developer = create_user(["developer"])
    create_user(["founder"])
    body = client.get("/api/crew", headers=make_actor(developer)).json()
    assert body["can_edit_roles"] is False
    assert [r["user_id"] for r in body["items"]] == [developer]
    assert body["total"] == 1 and body["counts"] == {"all": 1, "founder": 0, "developer": 1}
    assert client.get(f"/api/crew/{create_user(['founder'])}", headers=make_actor(developer)).status_code == 404


def test_a_founder_can_change_roles(client: TestClient) -> None:
    founder, target = create_user(["founder"]), create_user(["founder"])
    response = client.put(
        f"/api/crew/{target}/roles", json={"roles": ["developer", "founder"]}, headers=make_actor(founder)
    )
    assert response.status_code == 200 and response.json()["roles"] == ["founder", "developer"]
    client.put(f"/api/crew/{target}/roles", json={"roles": ["developer"]}, headers=make_actor(founder))
    with open_db_session() as db:
        assert get_roles(db, target) == ["developer"]


def test_a_developer_cannot_change_roles(client: TestClient) -> None:
    developer, target = create_user(["developer"]), create_user(["founder"])
    for who in (target, developer):
        response = client.put(
            f"/api/crew/{who}/roles", json={"roles": ["founder"]}, headers=make_actor(developer)
        )
        assert response.status_code == 403
    with open_db_session() as db:
        assert get_roles(db, developer) == ["developer"]
        assert get_roles(db, target) == ["founder"]


def test_bad_role_edits_are_refused(client: TestClient) -> None:
    founder, target = create_user(["founder"]), create_user(["founder"])
    headers = make_actor(founder)
    assert client.put(f"/api/crew/{target}/roles", json={"roles": ["admin"]}, headers=headers).status_code == 422
    assert client.put(f"/api/crew/{target}/roles", json={"roles": []}, headers=headers).status_code == 400
    assert client.put("/api/crew/usr_missing/roles", json={"roles": ["founder"]}, headers=headers).status_code == 404
    assert client.put(f"/api/crew/{target}/roles", json={"roles": ["founder"]}).status_code == 401


def test_crew_and_actors_come_in_pages_with_counts(client: TestClient) -> None:
    founder = create_user(["founder"])
    made = [create_user(["developer"]) for _ in range(3)]
    headers = make_actor(founder)

    page = client.get("/api/crew?role=developer&limit=2", headers=headers).json()
    assert page["limit"] == 2 and page["offset"] == 0 and len(page["items"]) == 2
    assert page["counts"]["developer"] >= 3
    assert "platform_user_id" not in page["items"][0]["channels"][0]

    actors = client.get("/api/actors?limit=2&offset=0", headers=BEARER).json()
    assert actors["limit"] == 2 and len(actors["items"]) == 2 and actors["total"] >= 4
    assert client.get("/api/actors?limit=51", headers=BEARER).status_code == 422
    assert client.get("/api/crew?limit=0", headers=headers).status_code == 422

    # Search matches a platform id tip without revealing every chat id in the list.
    tip = made[0]
    with open_db_session() as db:
        from memory.models import UserChannel

        chat = db.scalars(select(UserChannel.platform_user_id).where(UserChannel.user_id == tip)).first()
    found = client.get(f"/api/crew?search={chat}", headers=headers).json()
    assert tip in {r["user_id"] for r in found["items"]}


def test_bulk_role_edits_are_all_or_nothing_and_leave_an_audit_row(client: TestClient) -> None:
    founder = create_user(["founder"])
    a, b = create_user(["developer"]), create_user(["developer"])
    headers = make_actor(founder)

    # A stale expected_roles refuses the whole batch.
    stale = client.put(
        "/api/crew/roles",
        json={
            "changes": [
                {"user_id": a, "roles": ["founder"], "expected_roles": ["founder"]},
                {"user_id": b, "roles": ["founder"], "expected_roles": ["developer"]},
            ]
        },
        headers=headers,
    )
    assert stale.status_code == 409
    with open_db_session() as db:
        assert get_roles(db, a) == ["developer"] and get_roles(db, b) == ["developer"]

    ok = client.put(
        "/api/crew/roles",
        json={
            "changes": [
                {"user_id": a, "roles": ["founder", "developer"], "expected_roles": ["developer"]},
                {"user_id": b, "roles": ["founder"], "expected_roles": ["developer"]},
            ]
        },
        headers=headers,
    )
    assert ok.status_code == 200
    assert {row["user_id"]: row["roles"] for row in ok.json()["items"]} == {
        a: ["founder", "developer"],
        b: ["founder"],
    }
    changes = client.get("/api/crew/changes", headers=headers).json()
    assert changes["total"] >= 2
    latest = [c for c in changes["items"] if c["target_user_id"] in {a, b}]
    assert {c["target_user_id"] for c in latest} == {a, b}
    assert all(c["actor_user_id"] == founder for c in latest)
    assert all("platform_user_id" not in c for c in latest)
    developer = create_user(["developer"])
    assert client.get("/api/crew/changes", headers=make_actor(developer)).status_code == 403


def test_the_last_founder_cannot_be_removed(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Refuse demoting the last founder — without stripping real founders in the shared DB."""
    from lab.apps.access_bay import api as access_api

    sole = create_user(["founder"])
    monkeypatch.setattr(access_api, "list_founder_user_ids", lambda db: {sole})
    response = client.put(
        f"/api/crew/{sole}/roles", json={"roles": ["developer"]}, headers=make_actor(sole)
    )
    assert response.status_code == 409
    with open_db_session() as db:
        assert get_roles(db, sole) == ["founder"]


# --- tracer scoping ------------------------------------------------------------


def test_a_founder_sees_all_traces_and_a_developer_only_their_own(client: TestClient) -> None:
    mine_chat, theirs_chat = make_fresh_platform_user_id(), make_fresh_platform_user_id()
    mine, theirs = find_trace_for(mine_chat), find_trace_for(theirs_chat)
    with open_db_session() as db:
        from lab.models.tracer import TraceTurn

        my_user = db.get(TraceTurn, mine).user_id
        their_user = db.get(TraceTurn, theirs).user_id
        set_roles(db, my_user, ["developer"])
    founder = create_user(["founder"])

    seen = {t["id"] for t in client.get("/api/tracer/turns?limit=100", headers=make_actor(founder)).json()["turns"]}
    assert {mine, theirs} <= seen

    own = client.get("/api/tracer/turns?limit=100", headers=make_actor(my_user)).json()["turns"]
    assert [t["id"] for t in own] == [mine]

    assert client.get(f"/api/tracer/turns/{theirs}", headers=make_actor(my_user)).status_code == 404
    assert client.get(f"/api/tracer/turns/{theirs}", headers=make_actor(founder)).status_code == 200
    assert their_user != my_user


def test_a_turn_comes_with_every_operation(client: TestClient) -> None:
    trace_id = find_trace_for(make_fresh_platform_user_id())
    founder = create_user(["founder"])
    detail = client.get(f"/api/tracer/turns/{trace_id}", headers=make_actor(founder)).json()
    assert detail["status"] == "ok" and detail["operation_count"] == 8
    assert [op["seq"] for op in detail["operations"]] == list(range(1, 9))
    infer = next(op for op in detail["operations"] if op["kind"] == "intelligence")
    assert infer["name"] == "infer_decision" and infer["cost_usd"] is not None
    assert client.get("/api/tracer/turns/trc_missing", headers=make_actor(founder)).status_code == 404


def test_trace_search_and_limit(client: TestClient) -> None:
    founder = create_user(["founder"])
    find_trace_for(make_fresh_platform_user_id())
    rows = client.get("/api/tracer/turns?limit=1", headers=make_actor(founder)).json()["turns"]
    assert len(rows) == 1
    none = client.get(f"/api/tracer/turns?search=zz{uuid.uuid4().hex}", headers=make_actor(founder)).json()
    assert none["turns"] == []
    assert client.get("/api/tracer/turns?limit=0", headers=make_actor(founder)).status_code == 422


def test_turns_come_in_pages_with_a_total(client: TestClient) -> None:
    founder = create_user(["founder"])
    marker = f"pg{uuid.uuid4().hex[:10]}"
    made = [find_trace_for(make_fresh_platform_user_id(), text=f"{marker} number {i}") for i in range(5)]
    headers = make_actor(founder)

    first = client.get(f"/api/tracer/turns?search={marker}&limit=2", headers=headers).json()
    assert first["total"] == 5 and first["offset"] == 0 and first["limit"] == 2
    assert [t["id"] for t in first["turns"]] == made[::-1][:2]  # newest first

    last = client.get(f"/api/tracer/turns?search={marker}&limit=2&offset=4", headers=headers).json()
    assert last["total"] == 5 and [t["id"] for t in last["turns"]] == [made[0]]
    past_the_end = client.get(f"/api/tracer/turns?search={marker}&limit=2&offset=50", headers=headers).json()
    assert past_the_end["turns"] == [] and past_the_end["total"] == 5

    # Default 30 per page, at most 100, and a negative offset is refused.
    assert client.get("/api/tracer/turns", headers=headers).json()["limit"] == 30
    assert client.get("/api/tracer/turns?limit=101", headers=headers).status_code == 422
    assert client.get("/api/tracer/turns?offset=-1", headers=headers).status_code == 422


def test_search_treats_percent_underscore_and_backslash_as_plain_letters(client: TestClient) -> None:
    founder = create_user(["founder"])
    marker = f"wc{uuid.uuid4().hex[:8]}"
    literal = find_trace_for(make_fresh_platform_user_id(), text=f"{marker} 100% done")
    plain = find_trace_for(make_fresh_platform_user_id(), text=f"{marker} 100 percent done")
    under = find_trace_for(make_fresh_platform_user_id(), text=f"{marker} a_b")
    other = find_trace_for(make_fresh_platform_user_id(), text=f"{marker} axb")
    slash = find_trace_for(make_fresh_platform_user_id(), text=f"{marker} c:\\temp")
    headers = make_actor(founder)

    def find_ids(term: str) -> set:
        body = client.get("/api/tracer/turns", params={"search": term}, headers=headers).json()
        return {t["id"] for t in body["turns"]}

    assert find_ids(f"{marker} 100%") == {literal}      # `%` is not "anything"
    assert find_ids(f"{marker} a_b") == {under}         # `_` is not "any one letter"
    assert find_ids("c:\\temp") >= {slash} and other not in find_ids("c:\\temp")
    assert find_ids("%") >= {literal} and plain not in find_ids("%")
    assert client.get("/api/tracer/turns", params={"search": "x" * 201}, headers=headers).status_code == 422


def test_the_total_counts_only_what_the_viewer_may_see(client: TestClient) -> None:
    marker = f"vis{uuid.uuid4().hex[:8]}"
    mine_chat = make_fresh_platform_user_id()
    mine = find_trace_for(mine_chat, text=f"{marker} mine")
    find_trace_for(make_fresh_platform_user_id(), text=f"{marker} theirs")
    with open_db_session() as db:
        from lab.models.tracer import TraceTurn

        my_user = db.get(TraceTurn, mine).user_id
        set_roles(db, my_user, ["developer"])
    founder = create_user(["founder"])

    developer_view = client.get(f"/api/tracer/turns?search={marker}", headers=make_actor(my_user)).json()
    assert developer_view["total"] == 1 and [t["id"] for t in developer_view["turns"]] == [mine]
    assert client.get(f"/api/tracer/turns?search={marker}", headers=make_actor(founder)).json()["total"] == 2


# --- calibration bay records who ran it ----------------------------------------


def test_an_experiment_remembers_who_started_it(client: TestClient) -> None:
    from lab.repository import calibration as store

    user_id = create_user(["founder"])
    started = client.post(
        "/api/experiments", json={"runs": 1, "mock": True}, headers=make_actor(user_id)
    )
    assert started.status_code == 200, started.text
    exp_id = started.json()["id"]
    client.post(f"/api/experiments/{exp_id}/stop", headers=BEARER)
    assert store.load_experiment(exp_id)["user_id"] == user_id

    anonymous = client.post(
        "/api/experiments", json={"runs": 1, "mock": True, "force": True}, headers=BEARER
    )
    assert store.load_experiment(anonymous.json()["id"])["user_id"] is None
    client.post(f"/api/experiments/{anonymous.json()['id']}/stop", headers=BEARER)


def test_there_is_one_page_one_stylesheet_and_one_script_with_the_apps_in_key_order() -> None:
    assert (STATIC / "index.html").is_file()
    script = (STATIC / "lab.js").read_text()
    deck = re.search(r"const DECK_APPS = \[(.*?)\];", script, re.S)
    assert deck, "lab.js needs its DECK_APPS list"
    assert re.findall(r'id: "(\w+)"', deck.group(1)) == ["tracer", "calibration_bay", "memory"]
    assert 'ACCESS_BAY = { id: "access_bay"' in script or "id: \"access_bay\"" in script
    for app_id in ["tracer", "calibration_bay", "memory", "access_bay"]:
        assert re.search(rf'register\(\{{\s*id:\s*"{app_id}"', script), f"{app_id} never registers itself"
    assert re.search(r'key === "a" \|\| e\.key === "A"', script), "A should open Access Bay"
    assert "openAccessBay" in script and "leaveAccessBay" in script
    pages = [p for p in STATIC.rglob("*.html")]
    assert pages == [STATIC / "index.html"]  # no app has its own page
    hints = (STATIC / "index.html").read_text()
    assert "<kbd>A</kbd> access" in hints


def test_static_files_are_rechecked_every_time_so_an_edit_is_never_stale(client: TestClient) -> None:
    for path in ["/static/lab.css", "/static/lab.js"]:
        response = client.get(path)
        assert response.status_code == 200, path
        assert response.headers["cache-control"] == "no-cache", path
        assert response.headers.get("etag"), f"{path} can be answered as unchanged"
