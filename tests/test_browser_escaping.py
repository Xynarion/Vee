"""Browser checks: text a user typed stays text in the Lab and the Inspector.

Each test seeds a hostile string (markup with an onerror handler), opens the real page
in Chromium, and checks that the handler never ran and no live element was created.
Needs Playwright and its Chromium build (`pip install -r requirements-dev.txt` and
`python -m playwright install chromium`), and DATABASE_URL. Skips otherwise."""

from __future__ import annotations

import asyncio
import json
import os
import socket
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from typing import Iterator
from unittest.mock import patch

import pytest
from dotenv import load_dotenv

load_dotenv()

sync_api = pytest.importorskip("playwright.sync_api")

import uvicorn  # noqa: E402
from fastapi import FastAPI  # noqa: E402

from api.inspector.routes import router as inspector_router  # noqa: E402
from api.telegram.init_data import build_webapp_init_data  # noqa: E402
from lab.app import create_app  # noqa: E402
from lab.domain.fixtures.brain_dump import (  # noqa: E402
    build_golden_decision,
    build_golden_decision_02,
    build_golden_decision_07,
)
from lab.domain.fixtures.commitments import build_golden_decision_08  # noqa: E402
from llm.prompt import SYSTEM_PROMPT  # noqa: E402
from lab.repository.tracer_writes import PostgresRecorder  # noqa: E402
from llm.infer import InferenceResult  # noqa: E402
from memory.repository.ingress import run_ingress_turn  # noqa: E402
from memory.db import open_db_session  # noqa: E402
from tools.add_item import AddItemArgs  # noqa: E402
from tools.add_item import run as run_add_item  # noqa: E402
from workflow import handle_turn  # noqa: E402

needs_db = pytest.mark.skipif(
    not (os.getenv("DATABASE_URL") or "").strip(),
    reason="DATABASE_URL is required: the Lab and Inspector read the database",
)

LAB_TOKEN = "browser-lab-token"
INSPECTOR_BOT = "123456:browser-inspector-bot-token"
# Markup that would run a script and add a visible element if the browser parsed it.
HOSTILE = '<img src="x" onerror="window.__xss = 1"><b class="pwned">pwned</b>'


def inject_company_mini_app(page, chat_id: str, *, first_name: str = "Founder") -> None:
    """Pretend Telegram opened Company so the page has signed initData."""
    init = build_webapp_init_data(
        INSPECTOR_BOT,
        {"id": chat_id, "first_name": first_name},
    )
    page.add_init_script(
        """
        window.Telegram = {
          WebApp: {
            initData: %s,
            ready() {},
            expand() {},
            setHeaderColor() {},
            setBackgroundColor() {},
          },
        };
        """
        % (json.dumps(init),)
    )


async def send_nothing(*, chat_id: str, text: str) -> None:
    return None


def make_fresh_chat_id() -> str:
    return f"tg_browser_{uuid.uuid4().hex[:12]}"


async def send_into_the_void(*, chat_id: str, text: str) -> None:
    raise RuntimeError("telegram is down")


def seed_turn(text: str, model_says: object, send=send_nothing) -> str:
    """Run one Telegram turn whose founder message is `text` and whose model answer is `model_says`
    (a decision dict, or a string for a bad answer). Returns its platform user id."""
    chat = make_fresh_chat_id()
    raw = model_says if isinstance(model_says, str) else json.dumps(model_says)
    stub = InferenceResult(
        raw_text=raw, model="fake-model", finish_reason="stop",
        input_tokens=10, output_tokens=5, latency_s=0.1,
    )

    async def go():
        with patch("workflow.operations.infer_decision", lambda _prompt: stub):
            return await handle_turn(
                platform="telegram", platform_user_id=chat, text=text,
                send=send, recorder=PostgresRecorder(),
            )

    # Playwright's sync API keeps an event loop running on this thread, so seed on another one.
    with ThreadPoolExecutor(max_workers=1) as pool:
        pool.submit(asyncio.run, go()).result()
    return chat


def seed_hostile_turn(text: str) -> str:
    """Run one Telegram turn whose founder message is `text`. Returns its platform user id."""
    return seed_turn(text, build_golden_decision_08())


def seed_hostile_item(title: str) -> str:
    """A founder with one item whose title and source message are both `title`. Returns the platform id."""
    chat = make_fresh_chat_id()
    turn = run_ingress_turn(platform="telegram", platform_user_id=chat, role="user", text=title)
    with open_db_session() as db:
        run_add_item(
            db, AddItemArgs.model_validate({"type": "task", "title": title}),
            user_id=turn.user_id, message_id=turn.message_id,
        )
    return chat


@contextmanager
def serve_app(app) -> Iterator[str]:
    """Run an ASGI app on a free local port in a thread. Yields its base URL."""
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning", ws="none"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.time() + 15
    while not server.started:
        if time.time() > deadline:
            raise RuntimeError("test server did not start")
        time.sleep(0.05)
    try:
        yield f"http://127.0.0.1:{port}"
    finally:
        server.should_exit = True
        thread.join(15)


@pytest.fixture(name="browser", scope="module")
def launch_browser():
    with sync_api.sync_playwright() as playwright:
        try:
            browser = playwright.chromium.launch()
        except Exception as exc:  # noqa: BLE001 - any launch failure means "not installed here"
            pytest.skip(f"Chromium is not available (python -m playwright install chromium): {exc}")
        yield browser
        browser.close()


@pytest.fixture(name="page")
def open_browser_page(browser):
    context = browser.new_context()  # a fresh context: no storage carried between tests
    page = context.new_page()
    yield page
    context.close()


@pytest.fixture(name="lab_url")
def start_lab(monkeypatch: pytest.MonkeyPatch) -> Iterator[str]:
    monkeypatch.setenv("LAB_ACCESS_TOKEN", LAB_TOKEN)
    with serve_app(create_app()) as url:
        yield url


@pytest.fixture(name="inspector_url")
def start_inspector(monkeypatch: pytest.MonkeyPatch) -> Iterator[str]:
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", INSPECTOR_BOT)
    app = FastAPI()
    app.include_router(inspector_router)
    with serve_app(app) as url:
        yield url


def log_into_lab(page, url: str) -> None:
    page.goto(url + "/")
    page.locator("#tokenInput").fill(LAB_TOKEN)
    page.locator("#enterBtn").click()
    page.wait_for_function("() => !document.getElementById('shell').hidden", timeout=15000)
    page.wait_for_selector("#deck .key")


def assert_inert(page) -> None:
    """Give a bad handler time to fire, then check that nothing ran and no markup went live."""
    page.wait_for_timeout(600)
    assert page.evaluate("() => window.__xss === undefined"), "a hostile handler ran"
    assert page.locator("b.pwned").count() == 0, "hostile markup became a live element"
    assert page.locator('img[src="x"]').count() == 0, "hostile image became a live element"


@needs_db
def test_the_token_stays_in_this_tab_only(page, lab_url: str) -> None:
    log_into_lab(page, lab_url)
    stored = page.evaluate(
        "() => ({ session: sessionStorage.getItem('vee-lab-token') !== null,"
        "        local: localStorage.getItem('vee-lab-token') !== null })"
    )
    assert stored == {"session": True, "local": False}


@needs_db
def test_hostile_calibration_message_stays_text(page, lab_url: str) -> None:
    log_into_lab(page, lab_url)
    page.locator("#deck .key").nth(1).click()  # Calibration Bay
    message = page.locator("#currentMessage")
    message.wait_for(timeout=15000)
    message.fill("</textarea>" + HOSTILE)
    page.locator("#runs").fill("1")
    # The page adopts the newest experiment on the server when it loads, so an older
    # completed one can already be remembered here. Only a different id is ours.
    previous_id = page.evaluate("() => localStorage.getItem('vee-lab-id')")
    page.locator("#runBtn").click()

    experiment_id = None
    deadline = time.time() + 40
    while time.time() < deadline:
        experiment_id = page.evaluate("() => localStorage.getItem('vee-lab-id')")
        if experiment_id == previous_id:
            time.sleep(0.2)
            continue
        status = page.evaluate(
            "async (id) => { if (!id) return null; const r = await fetch('/api/experiments/' + id,"
            " { headers: { Authorization: 'Bearer ' + sessionStorage.getItem('vee-lab-token') } });"
            " return (await r.json()).status; }",
            experiment_id,
        )
        if status == "completed":
            break
        time.sleep(0.5)
    else:
        pytest.fail("the mock experiment did not complete")

    stored = page.evaluate(
        "async (id) => { const r = await fetch('/api/experiments/' + id,"
        " { headers: { Authorization: 'Bearer ' + sessionStorage.getItem('vee-lab-token') } });"
        " return (await r.json()).settings.message; }",
        experiment_id,
    )
    assert "onerror" in stored, "the hostile message did not reach the server"
    assert_inert(page)


@needs_db
def test_hostile_turn_text_in_tracer_stays_text(page, lab_url: str) -> None:
    marker = f"zz{uuid.uuid4().hex[:10]}"
    seed_hostile_turn(f"{HOSTILE} {marker}")

    log_into_lab(page, lab_url)
    page.locator("#deck .key").nth(0).click()  # Tracer
    pick = page.locator("#trPick")
    pick.wait_for(timeout=15000)
    pick.click()
    pick.fill(marker)
    page.locator(".combo-option", has_text="<img").first.wait_for(timeout=15000)
    assert_inert(page)
    page.locator(".combo-option", has_text="<img").first.click()

    page.locator(".node").first.click()  # open the first operation in the X-ray chamber
    modal = page.locator("#modalRoot")
    modal.wait_for(timeout=15000)
    assert "<img src=" in modal.inner_text(), "the turn text should show as readable text"
    assert_inert(page)


@needs_db
def test_hostile_item_title_in_inspector_stays_text(page, inspector_url: str, monkeypatch) -> None:
    founder = seed_hostile_item(HOSTILE)
    inject_company_mini_app(page, founder)
    page.goto(f"{inspector_url}/inspector")
    page.locator(".title", has_text="<img").first.wait_for(timeout=15000)
    page.locator("button.row", has_text="<img").first.click()  # open the item's details
    page.locator("details.source > summary").first.click()  # the source messages are folded
    page.locator(".bubble p", has_text="<img").first.wait_for(timeout=15000)
    assert_inert(page)


@needs_db
def test_hostile_telegram_name_in_access_bay_stays_text(page, lab_url: str, monkeypatch) -> None:
    chat = seed_hostile_item("plain title")  # a founder whose Telegram name we control

    async def answer_with_hostile_name(chat_id: str) -> str:
        return HOSTILE

    monkeypatch.setattr("api.telegram.profile.ask_telegram_for_name", answer_with_hostile_name)
    log_into_lab(page, lab_url)
    page.locator("#deck .key").nth(2).click()  # Access Bay
    page.locator("#abSearch").wait_for(timeout=15000)
    page.locator("#abSearch").fill(chat)
    page.locator(".crew-row .who b", has_text="<img").first.wait_for(timeout=15000)
    assert_inert(page)


@needs_db
def test_hostile_telegram_name_in_inspector_heading_stays_text(page, inspector_url: str, monkeypatch) -> None:
    founder = seed_hostile_item("plain title")
    inject_company_mini_app(page, founder, first_name=HOSTILE)
    page.goto(f"{inspector_url}/inspector")
    page.locator("#heading", has_text="<img").wait_for(timeout=15000)
    assert_inert(page)


def read_active_app(page) -> str:
    """The app on the screen is the one whose key is lit; the bar no longer names the screen."""
    return page.locator("#deck .deck-keys .key.on .name").text_content()


def is_logout_armed(page) -> bool:
    return page.evaluate("() => document.querySelector('.key.logout').classList.contains('armed')")


def is_logged_in(page) -> bool:
    return page.evaluate("() => sessionStorage.getItem('vee-lab-token') !== null")


@needs_db
def test_the_key_deck_layout_arrows_and_two_press_logout(page, lab_url: str) -> None:
    log_into_lab(page, lab_url)

    # Tracer comes first, so it is key 1 and the first screen.
    names = page.locator("#deck .deck-keys .key .name").evaluate_all("els => els.map((e) => e.textContent)")
    assert names == ["Tracer", "Calibration Bay", "Access Bay"]
    page.wait_for_selector("#deck .deck-keys .key.on", timeout=15000)
    assert read_active_app(page) == "Tracer"

    # The three app keys sit in the middle of the deck, and Logout is off to the right of them.
    deck = page.locator("#deck").bounding_box()
    keys = page.locator("#deck .deck-keys").bounding_box()
    logout = page.locator(".key.logout").bounding_box()
    assert abs((keys["x"] + keys["width"] / 2) - (deck["x"] + deck["width"] / 2)) < 2
    assert logout["x"] > keys["x"] + keys["width"]

    # Arrows walk the three app keys in a loop and never land on Logout.
    seen = []
    for _ in range(7):
        page.keyboard.press("ArrowRight")
        seen.append(read_active_app(page))
        assert page.evaluate("() => document.activeElement.dataset.logout === undefined")
    assert seen == ["Calibration Bay", "Access Bay", "Tracer", "Calibration Bay", "Access Bay", "Tracer", "Calibration Bay"]
    page.keyboard.press("ArrowLeft")
    assert read_active_app(page) == "Tracer"
    page.keyboard.press("ArrowLeft")
    assert read_active_app(page) == "Access Bay"  # wraps the other way too
    page.keyboard.press("1")
    assert read_active_app(page) == "Tracer"

    # Enter does not log out any more, and one L only arms it.
    page.keyboard.press("Enter")
    assert is_logged_in(page)
    page.keyboard.press("l")
    assert is_logged_in(page) and is_logout_armed(page)
    assert page.locator(".key.logout .name").text_content() == "Press L again"

    # Any other key cancels it; so does waiting.
    page.keyboard.press("ArrowRight")
    assert not is_logout_armed(page)
    page.keyboard.press("l")
    assert is_logout_armed(page)
    page.wait_for_timeout(4400)
    assert not is_logout_armed(page) and is_logged_in(page)

    # A held-down L repeats, but a repeat is not a second press.
    page.keyboard.down("l")
    page.keyboard.down("l")
    page.keyboard.down("l")
    page.keyboard.up("l")
    assert is_logged_in(page) and is_logout_armed(page)
    page.keyboard.press("Escape")
    assert not is_logout_armed(page)

    # The letter belongs to a text box while you type in one.
    page.locator("#deck .key").nth(1).click()  # Calibration Bay
    message = page.locator("#currentMessage")
    message.wait_for(timeout=15000)
    message.focus()
    page.keyboard.type("ll")
    assert not is_logout_armed(page) and is_logged_in(page)
    page.keyboard.press("Escape")  # leave the field

    # Two separate presses log out and lock the Lab again.
    page.keyboard.press("l")
    page.keyboard.press("l")
    page.wait_for_function("() => !document.getElementById('airlock').hidden", timeout=5000)
    assert not is_logged_in(page)


@needs_db
def test_the_actor_name_from_telegram_is_shown_as_text_and_cleared_on_logout(page, lab_url: str, monkeypatch) -> None:
    from api.telegram import profile as telegram_profile

    async def answer_with_hostile_name(chat_id: str) -> str:
        return HOSTILE

    telegram_profile._cache.clear()  # a prior whoami in this process must not hide the live name
    monkeypatch.setattr("api.telegram.profile.ask_telegram_for_name", answer_with_hostile_name)
    log_into_lab(page, lab_url)
    page.wait_for_function(
        "() => (document.getElementById('actorLabel') || {}).textContent && "
        "document.getElementById('actorLabel').textContent.includes('<img')",
        timeout=15000,
    )
    assert_inert(page)
    # Only the acting user's name is kept in this tab, as plain text in sessionStorage.
    stored = page.evaluate("() => JSON.parse(sessionStorage.getItem('vee-lab-names') || '{}')")
    assert list(stored.values()) == [HOSTILE]
    page.keyboard.press("l")
    page.keyboard.press("l")
    page.wait_for_function("() => !document.getElementById('airlock').hidden", timeout=5000)
    assert page.evaluate("() => sessionStorage.getItem('vee-lab-names')") is None


@needs_db
def test_the_top_bar_says_each_thing_once_and_the_actor_opens_the_access_bay(page, lab_url: str) -> None:
    log_into_lab(page, lab_url)
    page.wait_for_selector("#deck .deck-keys .key.on", timeout=15000)

    # The bar holds the mark, the name, the lock lamp and the actor. It no longer names the screen.
    assert page.locator(".strip .vee-mark").count() == 1
    assert page.locator(".strip .word").inner_text() == "Vee" and page.locator(".strip .sub").inner_text() == "Lab"
    assert page.locator("#screenName").count() == 0
    assert "Screen" not in page.locator(".strip").inner_text()
    assert page.locator("#lockLamp").get_attribute("title")  # the lock is a lamp; its words are a tooltip
    assert "Unlocked" not in page.locator(".strip").inner_text()
    assert page.locator(".strip").bounding_box()["height"] <= 48

    # The actor's name is on the page once, in the bar, with its roles. No screen repeats it.
    actor = page.locator("#actorLabel").inner_text()
    assert actor and actor != "—"
    for app_index in range(3):
        page.locator("#deck .key").nth(app_index).click()
        page.wait_for_timeout(300)
        body = page.locator("#display").inner_text()
        assert "Viewing as" not in body and "Acting as" not in body
        assert "Unlocked with the shared Lab token" not in body
        if app_index == 0:  # the Tracer shows no message count in its header
            assert page.locator(".app-head").inner_text().replace("\n", " ").strip() == "TRACER Refresh"

    # Clicking the actor goes to the Access Bay, and the keyboard can do it too.
    page.locator("#deck .key").nth(0).click()
    page.locator("#actorBtn").click()
    assert read_active_app(page) == "Access Bay"
    page.locator("#deck .key").nth(0).click()
    page.locator("#actorBtn").focus()
    page.keyboard.press("Enter")
    assert read_active_app(page) == "Access Bay"


@needs_db
def test_the_theme_script_reads_tokens_builds_safe_chips_and_picks_tones(page, lab_url: str) -> None:
    log_into_lab(page, lab_url)

    # A token comes back as the colour the stylesheet defines, so a chart never carries its own.
    cyan = page.evaluate("() => LabTheme.readColor('cyan')")
    assert cyan == page.evaluate("() => getComputedStyle(document.documentElement).getPropertyValue('--cyan').trim()")
    assert cyan.startswith("#")

    # A chip is escaped text with the right tone class; an unknown tone falls back to the plain cyan chip.
    chips = page.evaluate(
        "() => ['red', 'violet', 'cyan', 'nope'].map((tone) => LabTheme.buildChip('<img src=x onerror=window.__xss=1>', tone))"
    )
    page.evaluate("(html) => { document.body.insertAdjacentHTML('beforeend', html.join('')); }", chips)
    assert page.locator("body > span.chip").count() == 4
    assert [c for c in page.locator("body > span.chip").evaluate_all("els => els.map((e) => e.className)")] == [
        "chip red", "chip violet", "chip", "chip",
    ]
    assert_inert(page)

    # A score reads as high, mid or low on the HUD bar.
    tones = page.evaluate("() => [100, 90, 89.9, 70, 69.9, 0].map((v) => LabTheme.pickScoreTone(v))")
    assert tones == ["high", "high", "mid", "mid", "low", "low"]

    # replayClass plays an animation again even when the class is already on the node.
    restarted = page.evaluate(
        "() => { const n = document.createElement('div'); n.classList.add('x'); LabTheme.replayClass(n, 'x'); return n.classList.contains('x'); }"
    )
    assert restarted is True

    # An icon is a labelled drawing; an unknown name draws nothing.
    icons = page.evaluate("() => ['intelligence', 'mechanics', 'success', 'failed', 'silent'].map((n) => LabTheme.buildIcon(n))")
    assert all(i.startswith("<svg") and 'role="img"' in i for i in icons)
    assert 'aria-label="intelligence"' in icons[0] and 'aria-label="failed"' in icons[3]
    assert page.evaluate("() => LabTheme.buildIcon('<script>')") == ""


# The paths a turn can take, with what the Neural Spine must show for each:
# the operations that ran, the colour of every line between them, the arrow names, the skipped
# operations, and the marked end of a turn that sent no reply.
NORMAL = ["ingress_turn", "assemble_state", "infer_decision", "validate_decision", "execute_plan", "format_reply", "send_reply", "record_reply"]
SPINE_PATHS = {
    "normal": dict(
        decision=build_golden_decision_08, send=send_nothing, names=NORMAL,
        lines=["ok"] * 7, tags=["validation_ok"], skipped=[], end=None,
    ),
    "no_tools": dict(
        decision=build_golden_decision_02, send=send_nothing, names=[n for n in NORMAL if n != "execute_plan"],
        lines=["ok"] * 6, tags=["validation_ok"], skipped=["skipped: execute_plan"], end=None,
    ),
    "validation_failed": dict(
        decision=lambda: "this is not json at all", send=send_nothing,
        names=["ingress_turn", "assemble_state", "infer_decision", "validate_decision", "send_reply", "record_reply"],
        lines=["ok", "ok", "ok", "fail", "fail"], tags=["validation_failed"],
        skipped=["skipped: execute_plan, format_reply"], end=None,
    ),
    "write_failed": dict(
        decision=build_golden_decision, send=send_nothing,
        names=["ingress_turn", "assemble_state", "infer_decision", "validate_decision", "execute_plan", "send_reply", "record_reply"],
        lines=["ok", "ok", "ok", "ok", "fail", "fail"], tags=["validation_ok", "plan_failed"],
        skipped=["skipped: format_reply"], end=None,
    ),
    "silent": dict(
        decision=build_golden_decision_07, send=send_nothing,
        names=["ingress_turn", "assemble_state", "infer_decision", "validate_decision", "format_reply"],
        lines=["ok", "ok", "ok", "ok", "silent"], tags=["validation_ok", "silent"],
        skipped=["skipped: execute_plan", "skipped: send_reply, record_reply"], end="Vee stayed silent",
    ),
    "send_failed": dict(
        decision=build_golden_decision_08, send=send_into_the_void,
        names=["ingress_turn", "assemble_state", "infer_decision", "validate_decision", "execute_plan", "format_reply", "send_reply"],
        lines=["ok"] * 6 + ["fail"], tags=["validation_ok", "send_failed"],
        skipped=["skipped: record_reply"], end="Reply was not delivered",
    ),
}


def open_newest_turn_in_tracer(page, lab_url: str) -> None:
    log_into_lab(page, lab_url)
    page.locator("#trSpine .node").first.wait_for(timeout=15000)


@needs_db
@pytest.mark.parametrize("path_name", list(SPINE_PATHS))
def test_the_spine_shows_the_real_names_the_path_colours_and_what_was_skipped(page, lab_url: str, path_name: str) -> None:
    path = SPINE_PATHS[path_name]
    seed_turn("zz spine path", path["decision"](), send=path["send"])
    open_newest_turn_in_tracer(page, lab_url)

    # The rows are the operations, named exactly as traced, in the order they ran.
    names = page.locator("#trSpine .node .name").evaluate_all("els => els.map((e) => e.firstChild.textContent.trim())")
    assert names == path["names"]

    # Every gap has its own line, coloured by the state of the path, with the arrow name on it.
    lines = page.locator("#trSpine .link").evaluate_all(
        "els => els.map((e) => ['ok', 'fail', 'silent'].find((s) => e.classList.contains(s)))"
    )
    assert lines == path["lines"]
    assert page.locator("#trSpine .link .tag").evaluate_all("els => els.map((e) => e.textContent)") == path["tags"]

    # What did not run is said on the line where the path jumped.
    assert page.locator("#trSpine .link .skip").evaluate_all("els => els.map((e) => e.textContent)") == path["skipped"]

    # A turn that sent no reply ends on a marked terminal node; every other turn does not.
    ends = page.locator("#trSpine .end .name").evaluate_all("els => els.map((e) => e.textContent.trim())")
    assert ends == ([path["end"]] if path["end"] else [])

    # The spine is a list, and every line says in words what it is for screen readers.
    assert page.locator("#trSpine ol.spine").count() == 1
    spoken = page.locator("#trSpine .link .sr-only").evaluate_all("els => els.map((e) => e.textContent)")
    assert len(spoken) == len(path["lines"]) and all(s.startswith("then") for s in spoken)


@needs_db
def test_a_spine_row_reads_indicators_then_name_then_latency_then_tokens(page, lab_url: str) -> None:
    seed_turn("zz spine row", build_golden_decision_08())
    open_newest_turn_in_tracer(page, lab_url)

    rows = page.locator("#trSpine .node").evaluate_all(
        """els => els.map((e) => ({
            order: [...e.children].map((c) => c.classList.contains('bubble') ? 'type'
                : c.matches('svg') ? 'result' : c.classList[0]),
            type: e.querySelector('.bubble svg').getAttribute('aria-label'),
            result: e.querySelector(':scope > svg').getAttribute('aria-label'),
            words: e.textContent,
        }))"""
    )
    # Mechanics rows: type icon, result icon, name, latency. Intelligence adds in / out / cost last.
    assert [r["order"] for r in rows if r["type"] == "mechanics"] == [["type", "result", "name", "lat"]] * 7
    infer = next(r for r in rows if r["type"] == "intelligence")
    assert infer["order"] == ["type", "result", "name", "lat", "tok"]
    assert "in 10 · out 5 · $" in infer["words"]
    assert all(r["result"] == "success" for r in rows)
    # The kind is an icon now, not a word, and the old row number is gone.
    assert page.locator("#trSpine .node .kind, #trSpine .node .seq").count() == 0

    # Latency sits next to the name on every row (not parked in a distant right column).
    gaps = page.locator("#trSpine .node").evaluate_all(
        """els => els.map((e) => {
            const name = e.querySelector('.name');
            const lat = e.querySelector('.lat');
            if (!name || !lat) return null;
            return Math.round(lat.getBoundingClientRect().left - name.getBoundingClientRect().right);
        })"""
    )
    assert gaps and all(g is not None and 0 <= g <= 24 for g in gaps)


@needs_db
def test_a_failed_operation_shows_the_failed_icon(page, lab_url: str) -> None:
    seed_turn("zz failed row", "this is not json at all")
    open_newest_turn_in_tracer(page, lab_url)
    failed = page.locator("#trSpine .node.failed")
    assert failed.count() == 1
    assert failed.locator(".name").text_content().strip() == "validate_decision"
    assert failed.locator(":scope > svg").get_attribute("aria-label") == "failed"


@needs_db
@pytest.mark.parametrize("width,height", [(390, 844), (768, 1024)])
def test_the_tracer_fits_phone_and_ipad_viewports(page, lab_url: str, width: int, height: int) -> None:
    """Spine stays tappable and X-Ray opens without horizontal page scroll on narrow screens."""
    seed_turn(f"zz viewport {width}", build_golden_decision_08())
    page.set_viewport_size({"width": width, "height": height})
    open_newest_turn_in_tracer(page, lab_url)

    assert page.locator("#trSpine .node").count() >= 1
    overflow_x = page.evaluate("() => document.documentElement.scrollWidth > document.documentElement.clientWidth + 1")
    assert not overflow_x, f"the page scrolls sideways at {width}x{height}"

    page.locator("#trSpine .node").first.click()
    modal = page.locator("#modalRoot")
    modal.wait_for(timeout=15000)
    assert modal.locator(".xr-sec").count() == 3
    overflow_x = page.evaluate("() => document.documentElement.scrollWidth > document.documentElement.clientWidth + 1")
    assert not overflow_x, f"opening X-Ray scrolls sideways at {width}x{height}"


@needs_db
def test_the_xray_shows_input_logs_output_in_that_order_and_nothing_else(page, lab_url: str) -> None:
    seed_turn("zz xray order", build_golden_decision_08())
    open_newest_turn_in_tracer(page, lab_url)

    # assemble_state Input is the full rendered prompt (system + Interaction State), not only the state string.
    page.locator("#trSpine .node").nth(1).click()  # assemble_state
    modal = page.locator("#modalRoot")
    modal.wait_for(timeout=15000)
    assert page.locator(".modal-head .title").text_content().endswith("02 assemble_state")
    assemble_roles = modal.locator(".xr-sec[data-section=input] .xr-role").evaluate_all(
        "els => els.map((e) => e.textContent.trim())"
    )
    assert assemble_roles == ["system", "user"]
    assemble_blocks = modal.locator(".xr-sec[data-section=input] pre.j-block").evaluate_all(
        "els => els.map((e) => e.textContent)"
    )
    assert assemble_blocks[0] == SYSTEM_PROMPT
    assert "zz xray order" in assemble_blocks[1]
    page.locator("#modalRoot button", has_text="Close").click()

    page.locator("#trSpine .node.violet").click()  # infer_decision
    modal.wait_for(timeout=15000)
    sections = modal.locator(".xr-sec").evaluate_all("els => els.map((e) => e.dataset.section)")
    assert sections == ["input", "logs", "output"]
    titles = modal.locator(".xr-title").evaluate_all("els => els.map((e) => e.textContent.trim())")
    assert titles == ["Input", "Logs", "Output"]
    text = modal.inner_text()
    for gone in ["Arrow in", "Kind", "Result", "Tokens"]:
        assert gone not in text, f"the pop-up still shows {gone!r}"

    # The title is the operation's own name, in its own letters.
    assert page.locator(".modal-head .title").text_content().endswith("03 infer_decision")

    # Input is the rendered prompt: the system prompt, then the Interaction State, each in full.
    roles = modal.locator(".xr-sec[data-section=input] .xr-role").evaluate_all("els => els.map((e) => e.textContent.trim())")
    assert roles == ["system", "user"]
    blocks = modal.locator(".xr-sec[data-section=input] pre.j-block").evaluate_all("els => els.map((e) => e.textContent)")
    assert blocks[0] == SYSTEM_PROMPT
    assert "zz xray order" in blocks[1]

    # Logs are lines; Output is indented JSON with Decision fields expanded inside raw_text.
    assert modal.locator(".xr-sec[data-section=logs] li").first.text_content().startswith("model=")
    output = modal.locator(".xr-sec[data-section=output]")
    pretty = output.locator("pre.j-pretty")
    assert pretty.count() == 1
    output_text = pretty.inner_text()
    for key in ['"raw_text"', '"model"', '"finish_reason"', '"input_tokens"', '"output_tokens"', '"latency_s"']:
        assert key in output_text
    for key in ['"judge"', '"plan"', '"say"']:
        assert key in output_text
    assert "\n" in output_text  # indented, not a single minified line

    # Execute-plan Input is also inspectable indented JSON (tool_calls).
    page.locator("#modalRoot button", has_text="Close").click()
    page.locator("#trSpine .node").nth(4).click()  # execute_plan
    modal.wait_for(timeout=15000)
    assert page.locator(".modal-head .title").text_content().endswith("05 execute_plan")
    exec_in = modal.locator(".xr-sec[data-section=input] pre.j-pretty").inner_text()
    assert '"tool_calls"' in exec_in
    assert "\n" in exec_in


@needs_db
def test_the_xray_of_a_failed_operation_ends_its_logs_with_the_error(page, lab_url: str) -> None:
    seed_turn("zz xray error", "this is not json at all")
    open_newest_turn_in_tracer(page, lab_url)
    page.locator("#trSpine .node.failed").click()
    modal = page.locator("#modalRoot")
    modal.wait_for(timeout=15000)
    assert modal.locator(".xr-sec").evaluate_all("els => els.map((e) => e.dataset.section)") == ["input", "logs", "output"]
    assert modal.locator(".xr-sec[data-section=logs] li").last.text_content().startswith("error: ")
    assert "Nothing recorded" in modal.locator(".xr-sec[data-section=output]").inner_text()  # a failed check has no output


@needs_db
def test_the_memory_portal_list_is_searchable_paged_and_closes_cleanly(page, lab_url: str) -> None:
    marker = f"cb{uuid.uuid4().hex[:8]}"
    # One more than a page, so "Show more" appears. Newest first: last seed is the newest.
    for i in range(31):
        seed_turn(f"{marker} message {i:02d}", build_golden_decision_08())

    open_newest_turn_in_tracer(page, lab_url)
    pick = page.locator("#trPick")
    pick.click()
    pop = page.locator(".combo-pop")
    pop.wait_for(timeout=15000)

    # The list floats in the page-level popover layer, not inside a clipped panel.
    assert page.evaluate(
        "() => { const p = document.querySelector('.combo-pop'); return !!(p && p.parentElement && p.parentElement.id === 'popoverRoot'); }"
    )

    # Narrow to this test's messages so the page size is about our 31, not the whole database.
    pick.fill(marker)
    page.wait_for_function(
        "() => (document.querySelector('.combo-count') || {}).textContent === '30 of 31 messages'",
        timeout=15000,
    )
    assert page.locator(".combo-option").count() == 30
    first = page.locator(".combo-option").first
    assert marker in first.inner_text()
    # Each row names the channel the message came from (telegram, lab, …).
    assert "telegram" in first.locator(".chip").evaluate_all("els => els.map((e) => e.textContent.trim())")

    # Load more appends the last message without dropping the first page.
    page.locator(".combo-more").click()
    page.wait_for_function("() => document.querySelectorAll('.combo-option').length === 31", timeout=15000)
    assert page.locator(".combo-more").is_hidden()
    assert "31 messages" in page.locator(".combo-count").inner_text()

    # Typing further filters on the server; the keyboard picks one.
    pick.fill(f"{marker} message 07")
    page.wait_for_function(
        "() => document.querySelectorAll('.combo-option').length === 1", timeout=15000
    )
    page.keyboard.press("ArrowDown")
    page.keyboard.press("Enter")
    page.wait_for_function("() => !document.querySelector('.combo-pop')", timeout=5000)
    assert "message 07" in pick.input_value()
    assert_inert(page)

    # Opening again and changing app closes the list; so does logging out.
    pick.click()
    pop.wait_for(timeout=5000)
    page.locator("#deck .key").nth(1).click()  # Calibration Bay
    page.wait_for_function("() => !document.querySelector('.combo-pop')", timeout=5000)
    page.locator("#deck .key").nth(0).click()
    page.locator("#trPick").click()
    pop.wait_for(timeout=5000)
    page.keyboard.press("Escape")  # close the list
    page.keyboard.press("Escape")  # leave the field so L is a Lab key, not a typed letter
    page.keyboard.press("l")
    page.keyboard.press("l")
    page.wait_for_function("() => !document.getElementById('airlock').hidden", timeout=5000)
    assert page.locator(".combo-pop").count() == 0
    assert page.evaluate("() => document.getElementById('popoverRoot').childElementCount") == 0
