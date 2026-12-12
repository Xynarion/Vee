"""handle_turn: every branch of the turn workflow, with the model and Telegram faked."""

from __future__ import annotations

import asyncio
import functools
import json
import os
import uuid
from typing import Any, List, Optional
from unittest.mock import patch

import pytest
from sqlalchemy import select

from lab.domain.fixtures.brain_dump import build_golden_decision, build_golden_decision_02, build_golden_decision_07
from lab.domain.fixtures.commitments import build_golden_decision_08
from llm.infer import InferenceError, InferenceResult
from llm.prompt import SYSTEM_PROMPT
from memory.db import create_id, open_db_session
from memory.models import Item, Message, RecurrenceRule, UserChannel
from workflow import (
    INFERENCE_FAILED_TEXT,
    TOOL_PLAN_FAILED_TEXT,
    VALIDATION_FAILED_TEXT,
    handle_turn,
)
from workflow.records import TurnRecord
from workflow.turn import build_default_recorder

pytestmark = pytest.mark.skipif(
    not (os.getenv("DATABASE_URL") or "").strip(),
    reason="DATABASE_URL is required for workflow tests",
)


def sync(fn):
    """Run an async test body to completion (no async pytest plugin needed)."""

    @functools.wraps(fn)
    def build_wrapper():
        return asyncio.run(fn())

    return build_wrapper


class Outbox:
    """Stands in for Telegram."""

    def __init__(self, fail: bool = False) -> None:
        self.sent: List[dict] = []
        self.fail = fail

    async def __call__(self, *, chat_id: str, text: str) -> None:
        if self.fail:
            raise RuntimeError("telegram is down")
        self.sent.append({"chat_id": chat_id, "text": text})


class Tape:
    """A recorder that just keeps what it is given."""

    def __init__(self) -> None:
        self.records: List[TurnRecord] = []

    def save(self, record: TurnRecord) -> Optional[str]:
        self.records.append(record)
        return "trc_fake"


def make_model_says(payload: Any):
    raw = payload if isinstance(payload, str) else json.dumps(payload)

    def stub_inference(_prompt: str) -> InferenceResult:
        return InferenceResult(
            raw_text=raw, model="fake-model", finish_reason="stop",
            input_tokens=1000, output_tokens=200, latency_s=0.5,
        )

    return patch("workflow.operations.infer_decision", stub_inference)


def get_who() -> str:
    return f"wf_{uuid.uuid4().hex[:12]}"


async def run(chat: str, text: str, *, outbox: Optional[Outbox] = None, tape: Optional[Tape] = None):
    outbox = outbox or Outbox()
    tape = tape or Tape()
    result = await handle_turn(
        platform="telegram", platform_user_id=chat, text=text, send=outbox, recorder=tape,
    )
    return result, outbox, tape


def _read_user_id(db, chat: str) -> str:
    return db.scalar(select(UserChannel.user_id).where(UserChannel.platform_user_id == chat))


def list_messages_for(chat: str) -> list[Message]:
    with open_db_session() as db:
        rows = db.scalars(
            select(Message).where(Message.user_id == _read_user_id(db, chat)).order_by(Message.created_at)
        ).all()
        db.expunge_all()
        return list(rows)


def list_items_for(chat: str) -> list[Item]:
    with open_db_session() as db:
        rows = db.scalars(select(Item).where(Item.user_id == _read_user_id(db, chat))).all()
        db.expunge_all()
        return list(rows)


def collect_names(tape: Tape) -> list[str]:
    return [operation.name for operation in tape.records[0].operations]


@sync
async def test_the_normal_path_runs_every_operation_in_order() -> None:
    chat = get_who()
    with make_model_says(build_golden_decision_08()):
        result, outbox, tape = await run(chat, "from now on I'm hitting the gym 3 times a week")
    assert result.status == "ok"
    assert result.trace_id == "trc_fake"
    assert outbox.sent == [{"chat_id": chat, "text": "Recorded: gym, three times a week."}]
    assert collect_names(tape) == [
        "ingress_turn", "assemble_state", "infer_decision", "validate_decision",
        "execute_plan", "format_reply", "send_reply", "record_reply",
    ]
    assert result.path == ("validation_ok",)

    record = tape.records[0]
    assert record.status == "ok" and record.platform == "telegram"
    assert [s.seq for s in record.operations] == list(range(1, 9))
    intelligence = [s.name for s in record.operations if s.kind == "intelligence"]
    assert intelligence == ["infer_decision"]  # every other operation is mechanics
    infer = record.operations[2]
    assert (infer.input_tokens, infer.output_tokens) == (1000, 200)
    assert all(s.status == "ok" for s in record.operations)
    assert [s.edge_in for s in record.operations if s.edge_in] == ["validation_ok"]

    # assemble_state and infer_decision both record the rendered prompt (system, then the state)
    # so the Tracer can show the full plate, not only the state string.
    assemble = record.operations[1]
    assert assemble.name == "assemble_state"
    assert [m["role"] for m in assemble.input] == ["system", "user"]
    assert assemble.input[0]["content"] == SYSTEM_PROMPT
    assert assemble.input[1]["content"] == assemble.output["interaction_state"].strip()

    # infer_decision: the same rendered prompt in, the whole inference result out.
    assert [m["role"] for m in infer.input] == ["system", "user"]
    assert infer.input[0]["content"] == SYSTEM_PROMPT
    assert infer.input[1]["content"] == assemble.output["interaction_state"].strip()
    assert infer.output == {
        "raw_text": json.dumps(build_golden_decision_08()),
        "model": "fake-model",
        "finish_reason": "stop",
        "input_tokens": 1000,
        "output_tokens": 200,
        "latency_s": 0.5,
    }

    assistant = [m for m in list_messages_for(chat) if m.role == "assistant"]
    assert [m.text for m in assistant] == ["Recorded: gym, three times a week."]
    with open_db_session() as db:
        assert any(r.title == "Hit the gym" for r in db.scalars(select(RecurrenceRule)).all())


@sync
async def test_the_commitment_shows_up_on_the_next_turns_plate() -> None:
    chat = get_who()
    seen: list[str] = []

    def stub_inference(prompt: str) -> InferenceResult:
        seen.append(prompt)
        payload = build_golden_decision_08() if len(seen) == 1 else build_golden_decision_07()
        return InferenceResult(raw_text=json.dumps(payload), model="fake-model")

    with patch("workflow.operations.infer_decision", stub_inference):
        await run(chat, "gym 3 times a week")
        await run(chat, "how are you")
    assert "Recurring commitments:" not in seen[0]
    assert "Recurring commitments:" in seen[1]
    assert "weekly_count 3 per week" in seen[1]


@sync
async def test_no_tool_calls_means_no_execute_operation() -> None:
    chat = get_who()
    with make_model_says(build_golden_decision_02()):
        result, outbox, tape = await run(chat, "add family meeting today")
    assert result.status == "ok"
    assert "execute_plan" not in collect_names(tape)  # skipped operations are not recorded
    assert outbox.sent[0]["text"] == "What time is the family meeting today?"


@sync
async def test_silence_sends_nothing_and_stores_nothing() -> None:
    chat = get_who()
    with make_model_says(build_golden_decision_07()):
        result, outbox, tape = await run(chat, "how are you")
    assert result.status == "silent"
    assert result.path[-1] == "silent"
    assert outbox.sent == []
    assert collect_names(tape)[-1] == "format_reply"
    assert [m.role for m in list_messages_for(chat)] == ["user"]
    assert tape.records[0].status == "silent"


@sync
async def test_a_decision_in_the_wrong_shape_sends_the_safe_clarification() -> None:
    chat = get_who()
    with make_model_says("this is not json at all"):
        result, outbox, tape = await run(chat, "do the thing")
    assert result.status == "validation_failed"
    assert outbox.sent == [{"chat_id": chat, "text": VALIDATION_FAILED_TEXT}]
    assert "execute_plan" not in collect_names(tape)
    assert collect_names(tape)[-2:] == ["send_reply", "record_reply"]
    operations = {s.name: s for s in tape.records[0].operations}
    assert operations["validate_decision"].status == "error"
    assert operations["send_reply"].edge_in == "validation_failed"
    assert list_items_for(chat) == []


@sync
async def test_a_failed_write_rolls_back_and_never_confirms() -> None:
    chat = get_who()
    # golden_decision updates an item that does not exist, after adding three tasks
    with make_model_says(build_golden_decision()):
        result, outbox, tape = await run(chat, "move the Acme chase")
    assert result.status == "plan_failed"
    assert outbox.sent == [{"chat_id": chat, "text": TOOL_PLAN_FAILED_TEXT}]
    assert "Recorded" not in outbox.sent[0]["text"]
    assert list_items_for(chat) == []  # the whole plan rolled back
    operations = {s.name: s for s in tape.records[0].operations}
    assert operations["execute_plan"].status == "error" and operations["execute_plan"].error
    assert "format_reply" not in collect_names(tape)
    assert operations["send_reply"].edge_in == "plan_failed"


@sync
async def test_a_failed_send_is_marked_and_the_reply_is_not_stored() -> None:
    chat = get_who()
    with make_model_says(build_golden_decision_08()):
        result, _, tape = await run(chat, "gym 3 times a week", outbox=Outbox(fail=True))
    assert result.status == "send_failed"
    assert result.path[-1] == "send_failed"
    assert "record_reply" not in collect_names(tape)
    assert [m.role for m in list_messages_for(chat)] == ["user"]
    assert tape.records[0].status == "send_failed"
    assert tape.records[0].operations[-1].name == "send_reply"
    assert tape.records[0].operations[-1].status == "error"


@sync
async def test_a_broken_ai_call_no_longer_crashes_the_turn() -> None:
    chat = get_who()

    def make_broken(_prompt: str) -> InferenceResult:
        raise InferenceError("together is down")

    with patch("workflow.operations.infer_decision", make_broken):
        result, outbox, tape = await run(chat, "hello")
    assert result.status == "inference_failed"
    assert outbox.sent == [{"chat_id": chat, "text": INFERENCE_FAILED_TEXT}]
    infer = next(s for s in tape.records[0].operations if s.name == "infer_decision")
    assert infer.status == "error" and "together is down" in infer.error
    assert infer.input_tokens is None


@sync
async def test_testimony_replies_become_a_symbol_list() -> None:
    chat = get_who()
    with make_model_says(build_golden_decision_08()):
        await run(chat, "gym 3 times a week")
    items = list_items_for(chat)
    if not items:
        # weekly_count occurrences are created on that week's Sunday, not on earlier days.
        with open_db_session() as db:
            db.add(
                Item(
                    id=create_id("itm"),
                    user_id=_read_user_id(db, chat),
                    type="task",
                    title="Hit the gym",
                    status="todo",
                    flags=[],
                )
            )
        items = list_items_for(chat)
    item = items[0]

    from lab.domain.scenario import golden_remembering_02

    testimony = golden_remembering_02()
    testimony["judge"]["evidence"]["record_findings"] = []
    testimony["say"]["testimony"]["item_ids"] = [item.id]
    testimony["say"]["text"] = "This week"
    with make_model_says(testimony):
        result, outbox, _ = await run(chat, "what is on my plate")
    assert result.status == "ok"
    assert outbox.sent[0]["text"] == f"This week: \n• {item.title}"
    stored = [m.text for m in list_messages_for(chat) if m.role == "assistant"][-1]
    assert stored == f"This week\n{item.id}"


@sync
async def test_a_broken_recorder_never_breaks_the_chat() -> None:
    class Broken:
        def save(self, record: TurnRecord) -> Optional[str]:
            raise RuntimeError("trace database down")

    chat = get_who()
    outbox = Outbox()
    with make_model_says(build_golden_decision_02()):
        result = await handle_turn(
            platform="telegram", platform_user_id=chat, text="add family meeting today",
            send=outbox, recorder=Broken(),
        )
    assert result.status == "ok" and result.trace_id is None
    assert len(outbox.sent) == 1


def test_tracing_can_be_switched_off(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TRACE_ENABLED", "false")
    assert build_default_recorder() is None
