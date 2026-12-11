"""Company Mini App: signed Telegram login and a glance of open vs recently done work."""

from __future__ import annotations

import os
import time
import uuid
from datetime import datetime, timezone

import pytest
from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.testclient import TestClient

load_dotenv()

from api.inspector.routes import router
from api.telegram.init_data import build_webapp_init_data
from memory.db import open_db_session
from memory.domain.snapshots import Turn
from memory.repository.ingress import run_ingress_turn
from tools.add_item import AddItemArgs
from tools.add_item import run as run_add_item
from tools.manage_commitments import ManageCommitmentsArgs
from tools.manage_commitments import run as run_manage
from tools.update_item import UpdateItemArgs
from tools.update_item import run as run_update_item

BOT = "123456:inspector-test-bot-token"
DUE = datetime(2026, 11, 7, 23, 59, 59, tzinfo=timezone.utc)
NOW = datetime(2026, 12, 9, 10, 0, tzinfo=timezone.utc)

needs_db = pytest.mark.skipif(
    not (os.getenv("DATABASE_URL") or "").strip(),
    reason="DATABASE_URL is required for Inspector reads",
)


def open_founder(text: str = "record this") -> Turn:
    return run_ingress_turn(
        platform="telegram",
        platform_user_id=f"insp_{uuid.uuid4().hex[:12]}",
        role="user",
        text=text,
    )


def write_add(turn: Turn, **payload) -> str:
    with open_db_session() as db:
        item_id, _ = run_add_item(
            db, AddItemArgs.model_validate(payload), user_id=turn.user_id, message_id=turn.message_id
        )
    return item_id


def write_update(turn: Turn, payload: dict) -> None:
    with open_db_session() as db:
        run_update_item(
            db, UpdateItemArgs.model_validate(payload), user_id=turn.user_id, message_id=turn.message_id
        )


def sign_as(chat_id: str, *, first_name: str = "Founder", last_name: str = "") -> dict[str, str]:
    """Build auth headers. `chat_id` is the Telegram platform_user_id (numeric in prod)."""
    user: dict = {"id": chat_id, "first_name": first_name}
    if last_name:
        user["last_name"] = last_name
    return {"X-Telegram-Init-Data": build_webapp_init_data(BOT, user)}


def show(heading: str, *lines: str) -> None:
    print(f"\n\033[1m{heading}\033[0m\n{'─' * len(heading)}")
    for line in lines:
        print(f"  {line}")


@pytest.fixture(name="client")
def make_client(monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", BOT)
    app = FastAPI()
    app.include_router(router)
    return TestClient(app)


def test_page_is_served(client: TestClient) -> None:
    response = client.get("/inspector")
    show("page", f"status {response.status_code}", response.headers["content-type"])
    assert response.status_code == 200
    assert "Company" in response.text
    assert "telegram-web-app.js" in response.text
    assert "X-Telegram-Init-Data" in response.text
    # Basics from docs/symbols.md — alignment + completed reflection.
    assert 'task: "•"' in response.text
    assert 'event: "○"' in response.text
    assert 'note: "–"' in response.text
    assert 'REFLECTION_DONE = "×"' in response.text
    assert "#/commitments" in response.text


def test_glance_needs_signed_init_data(client: TestClient) -> None:
    missing = client.get("/inspector/api/glance")
    wrong = client.get("/inspector/api/glance", headers={"X-Telegram-Init-Data": "user=%7B%7D&hash=nope"})
    show(
        "initData guard",
        f"no initData   {missing.status_code}",
        f"bad signature {wrong.status_code}",
    )
    assert missing.status_code == 401
    assert wrong.status_code == 401


def test_bot_token_missing_is_503(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("TELEGRAM_BOT_TOKEN", raising=False)
    headers = sign_as("42")
    response = client.get("/inspector/api/glance", headers=headers)
    assert response.status_code == 503


def test_expired_init_data_is_rejected(client: TestClient) -> None:
    user = {"id": "42", "first_name": "Old"}
    stale = build_webapp_init_data(BOT, user, auth_date=int(time.time()) - 100_000)
    response = client.get("/inspector/api/glance", headers={"X-Telegram-Init-Data": stale})
    assert response.status_code == 401
    assert "expired" in response.json()["detail"]


@needs_db
def test_unknown_telegram_user_sees_empty_glance(client: TestClient) -> None:
    chat = f"nobody_{uuid.uuid4().hex[:10]}"
    # user.id must stringify to the platform id; keep it as a string for tests
    body = client.get("/inspector/api/glance", headers=sign_as(chat)).json()
    show("unknown user", f"pulse {body['pulse']}")
    assert body["pulse"] == {"open": 0, "blocked": 0, "done_lately": 0}
    assert body["open"] == []
    assert body["done"] == []


@needs_db
def test_glance_is_scoped_to_the_signed_user(client: TestClient) -> None:
    founder = open_founder()
    stranger = open_founder()
    write_add(founder, title="Mine", type="task", due_at=DUE)
    write_add(stranger, title="Not yours", type="task")
    blocked_id = write_add(founder, title="Stuck", type="task")
    write_update(founder, {"id": blocked_id, "status": "blocked"})
    done_id = write_add(founder, title="Shipped", type="task")
    write_update(founder, {"id": done_id, "status": "completed"})

    body = client.get("/inspector/api/glance", headers=sign_as(founder.platform_user_id)).json()
    titles_open = [row["title"] for row in body["open"]]
    titles_done = [row["title"] for row in body["done"]]
    show(
        "scoped glance",
        f"pulse {body['pulse']}",
        f"open  {titles_open}",
        f"done  {titles_done}",
        f"name  {body['display_name']}",
    )
    assert body["display_name"] == "Founder"
    assert "Not yours" not in titles_open and "Not yours" not in titles_done
    assert "Mine" in titles_open
    assert "Stuck" in titles_open
    assert titles_open.index("Stuck") < titles_open.index("Mine")  # blocked first
    assert "Shipped" in titles_done
    assert body["pulse"]["open"] == 2
    assert body["pulse"]["blocked"] == 1
    assert body["pulse"]["done_lately"] == 1


@needs_db
def test_in_progress_does_not_beat_sooner_todo(client: TestClient) -> None:
    """A later in-progress item must not jump ahead of tomorrow's appointment."""
    founder = open_founder()
    later_id = write_add(
        founder,
        title="Later build",
        type="task",
        due_at=datetime(2026, 12, 20, 17, 0, tzinfo=timezone.utc),
    )
    write_update(founder, {"id": later_id, "status": "in_progress"})
    write_add(
        founder,
        title="Doctors appointment",
        type="event",
        start_at=datetime(2026, 12, 9, 10, 0, tzinfo=timezone.utc),
    )
    body = client.get("/inspector/api/glance", headers=sign_as(founder.platform_user_id)).json()
    titles = [row["title"] for row in body["open"]]
    show("time over in_progress", f"open {titles}")
    assert titles.index("Doctors appointment") < titles.index("Later build")


@needs_db
def test_open_and_done_pages_load_more(client: TestClient) -> None:
    founder = open_founder()
    for n in range(5):
        write_add(founder, title=f"Open {n}", type="task")
    for n in range(3):
        item_id = write_add(founder, title=f"Done {n}", type="task")
        write_update(founder, {"id": item_id, "status": "completed"})

    headers = sign_as(founder.platform_user_id)
    open_page = client.get("/inspector/api/open", params={"limit": 2, "offset": 0}, headers=headers).json()
    open_more = client.get("/inspector/api/open", params={"limit": 2, "offset": 2}, headers=headers).json()
    done_page = client.get("/inspector/api/done", params={"limit": 2, "offset": 0}, headers=headers).json()
    show(
        "paging",
        f"open total {open_page['total']}",
        f"open page  {[row['title'] for row in open_page['items']]}",
        f"open more  {[row['title'] for row in open_more['items']]}",
        f"done total {done_page['total']}",
    )
    assert open_page["total"] == 5
    assert len(open_page["items"]) == 2
    assert len(open_more["items"]) == 2
    assert done_page["total"] == 3
    assert len(done_page["items"]) == 2


@needs_db
def test_glance_shows_parents_not_children(client: TestClient) -> None:
    founder = open_founder()
    parent = write_add(founder, title="Company Mini App", type="task")
    write_add(founder, title="Ship glance", type="task", parent_id=parent)
    write_add(founder, title="Fix auth", type="task", parent_id=parent)
    write_update(founder, {"id": parent, "status": "in_progress"})

    body = client.get("/inspector/api/glance", headers=sign_as(founder.platform_user_id)).json()
    titles = [row["title"] for row in body["open"]]
    show("roots only", f"open {titles}", f"child_open {body['open'][0].get('child_open')}")
    assert titles == ["Company Mini App"]
    assert body["open"][0]["child_open"] == 2
    assert body["open"][0]["child_total"] == 2
    assert body["pulse"]["open"] == 3  # parent + two children


@needs_db
def test_open_sorts_by_next_moment_not_only_due(client: TestClient) -> None:
    """Coming start_at competes with due_at; undated parents inherit a child's moment."""
    founder = open_founder()
    later_due = write_add(
        founder,
        title="Later due task",
        type="task",
        due_at=datetime(2026, 12, 20, 23, 59, 59, tzinfo=timezone.utc),
    )
    soon_event = write_add(
        founder,
        title="Soon event",
        type="event",
        start_at=datetime(2026, 12, 10, 15, 0, tzinfo=timezone.utc),
        end_at=datetime(2026, 12, 10, 16, 0, tzinfo=timezone.utc),
    )
    undated_parent = write_add(founder, title="Undated parent", type="task")
    write_add(
        founder,
        title="Child starts earliest",
        type="event",
        parent_id=undated_parent,
        start_at=datetime(2026, 12, 9, 10, 0, tzinfo=timezone.utc),
    )
    # same status bucket (todo) so next-moment decides order
    headers = sign_as(founder.platform_user_id)
    body = client.get("/inspector/api/glance", headers=headers).json()
    titles = [row["title"] for row in body["open"]]
    show("next moment", f"open {titles}")
    assert titles.index("Undated parent") < titles.index("Soon event") < titles.index("Later due task")
    # sanity: ids still round-trip
    assert {later_due, soon_event, undated_parent} <= {row["id"] for row in body["open"]}


@needs_db
def test_item_detail_lists_children(client: TestClient) -> None:
    founder = open_founder()
    parent = write_add(founder, title="Launch story", type="task")
    write_add(founder, title="Draft note", type="task", parent_id=parent)
    body = client.get(
        f"/inspector/api/items/{parent}",
        headers=sign_as(founder.platform_user_id),
    ).json()
    assert body["parent"] is None
    assert [row["title"] for row in body["children"]] == ["Draft note"]


@needs_db
def test_item_detail_includes_parent(client: TestClient) -> None:
    founder = open_founder()
    parent = write_add(founder, title="Company Mini App", type="task")
    child = write_add(founder, title="Ship glance", type="task", parent_id=parent)
    body = client.get(
        f"/inspector/api/items/{child}",
        headers=sign_as(founder.platform_user_id),
    ).json()
    show("parent link", f"parent {body['parent']}", f"children {body['children']}")
    assert body["parent"] == {"id": parent, "title": "Company Mini App"}
    assert body["children"] == []


@needs_db
def test_cancelled_is_not_recently_done(client: TestClient) -> None:
    founder = open_founder()
    item_id = write_add(founder, title="Dropped plan", type="task")
    write_update(founder, {"id": item_id, "status": "cancelled"})
    body = client.get("/inspector/api/glance", headers=sign_as(founder.platform_user_id)).json()
    assert body["pulse"]["done_lately"] == 0
    assert body["done"] == []


@needs_db
def test_details_show_fields_history_and_source_messages(client: TestClient) -> None:
    founder = open_founder("move the Acme chase to tomorrow")
    item_id = write_add(founder, title="Chase Acme", type="task")
    later = run_ingress_turn(
        platform="telegram",
        platform_user_id=founder.platform_user_id,
        role="user",
        text="the Acme chase is done",
    )
    write_update(later, {"id": item_id, "status": "completed", "due_at": DUE})

    body = client.get(
        f"/inspector/api/items/{item_id}",
        headers=sign_as(founder.platform_user_id),
    ).json()
    show(
        "item details",
        f"title     {body['item']['title']}",
        f"status    {body['item']['status']}",
        *[f"history   {row['kind']:<10} {row['changes']}" for row in body["history"]],
        *[f"message   {row['text']}" for row in body["messages"]],
    )
    assert body["item"]["status"] == "completed"
    assert body["item"]["due_at"].startswith("2026-11-07")
    assert body["parent"] is None
    assert [row["kind"] for row in body["history"]] == ["created", "completed"]
    assert [row["text"] for row in body["messages"]] == [
        "move the Acme chase to tomorrow",
        "the Acme chase is done",
    ]


@needs_db
def test_another_users_item_is_not_found(client: TestClient) -> None:
    founder = open_founder()
    stranger = open_founder()
    foreign = write_add(stranger, title="Not yours", type="task")

    response = client.get(
        f"/inspector/api/items/{foreign}",
        headers=sign_as(founder.platform_user_id),
    )
    show("foreign item", f"status {response.status_code}", response.json()["detail"])
    assert response.status_code == 404


def write_commitment(turn: Turn, **payload) -> str:
    with open_db_session() as db:
        rule_id, _ = run_manage(
            db,
            ManageCommitmentsArgs.model_validate({"action": "create", **payload}),
            user_id=turn.user_id,
            message_id=turn.message_id,
            now=NOW,
        )
    return rule_id


@needs_db
def test_commitments_are_scoped_and_counted_on_glance(client: TestClient) -> None:
    founder = open_founder()
    stranger = open_founder()
    rule_id = write_commitment(
        founder, title="Hit the gym", type="task", pattern="weekly_count", times_per_week=3
    )
    write_commitment(stranger, title="Not yours", type="task", pattern="daily")

    headers = sign_as(founder.platform_user_id)
    glance = client.get("/inspector/api/glance", headers=headers).json()
    body = client.get("/inspector/api/commitments", headers=headers).json()
    show(
        "commitments",
        f"count {glance['commitment_count']}",
        f"titles {[row['title'] for row in body['commitments']]}",
        f"next_due {body['commitments'][0]['next_due']}",
    )
    assert glance["commitment_count"] == 1
    assert [row["title"] for row in body["commitments"]] == ["Hit the gym"]
    assert body["commitments"][0]["id"] == rule_id
    assert body["commitments"][0]["next_due"] == "2026-12-13"
    assert body["commitments"][0]["status"] == "active"

    missing = client.get("/inspector/api/commitments")
    assert missing.status_code == 401


def test_init_data_helper_round_trips() -> None:
    from api.telegram.init_data import verify_webapp_init_data

    raw = build_webapp_init_data(BOT, {"id": 99, "first_name": "Mo"})
    parsed = verify_webapp_init_data(raw, BOT)
    assert parsed["user"]["id"] == 99
    assert parsed["user"]["first_name"] == "Mo"
