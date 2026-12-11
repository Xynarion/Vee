"""Traces: what a turn saves, what is kept out, how big it may be, and how long it lives."""

from __future__ import annotations

import asyncio
import json
import os
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from unittest.mock import patch

import pytest
from sqlalchemy import func, select

from sqlalchemy import delete

from lab.domain.fixtures.commitments import build_golden_decision_08
from lab.domain.tracer_cost import calculate_cost_usd
from lab.models.tracer import TraceOperation, TraceTurn
from lab.repository.tracer_reads import Viewer, get_turn, list_turns
from lab.repository.tracer_writes import PostgresRecorder
from lab.domain.tracer_safety import REDACTED, cap, prepare, scrub
from llm.infer import InferenceError, InferenceResult
from memory.db import open_db_session
from settings import read_trace_retention_days
from workflow import handle_turn
from workflow.records import INTELLIGENCE, MECHANICS, OperationRecord, TurnRecord

needs_db = pytest.mark.skipif(
    not (os.getenv("DATABASE_URL") or "").strip(),
    reason="DATABASE_URL is required for trace tests",
)


class Outbox:
    async def __call__(self, *, chat_id: str, text: str) -> None:
        return None


def run_turn(payload, *, tokens=(1000, 200), text="gym 3 times a week", chat=None):
    chat = chat or f"tr_{uuid.uuid4().hex[:12]}"

    def stub_inference(_prompt: str) -> InferenceResult:
        if payload is None:
            raise InferenceError("nope")
        return InferenceResult(
            raw_text=json.dumps(payload), model="fake-model", finish_reason="stop",
            input_tokens=tokens[0], output_tokens=tokens[1], latency_s=0.4,
        )

    async def go():
        with patch("workflow.operations.infer_decision", stub_inference):
            return await handle_turn(
                platform="telegram", platform_user_id=chat, text=text,
                send=Outbox(), recorder=PostgresRecorder(),
            )

    return asyncio.run(go())


def load_turn(trace_id: str):
    with open_db_session() as db:
        turn = db.get(TraceTurn, trace_id)
        ops = list(turn.operations)
        db.expunge_all()
        return turn, ops


# --- cost ----------------------------------------------------------------------


def test_cost_uses_the_env_rates(monkeypatch) -> None:
    monkeypatch.delenv("TRACE_INPUT_USD_PER_MTOK", raising=False)
    monkeypatch.delenv("TRACE_OUTPUT_USD_PER_MTOK", raising=False)
    assert calculate_cost_usd(1_000_000, 1_000_000) == Decimal("0.42000000")
    assert calculate_cost_usd(1000, 200) == Decimal("0.00022000")
    monkeypatch.setenv("TRACE_INPUT_USD_PER_MTOK", "1")
    monkeypatch.setenv("TRACE_OUTPUT_USD_PER_MTOK", "2")
    assert calculate_cost_usd(1_000_000, 500_000) == Decimal("2.00000000")


def test_missing_tokens_mean_no_cost_not_a_made_up_one() -> None:
    assert calculate_cost_usd(None, None) is None
    assert calculate_cost_usd(1000, None) is None
    assert calculate_cost_usd(None, 5) is None
    assert calculate_cost_usd(0, 0) == Decimal("0E-8")


# --- secrets -------------------------------------------------------------------


def test_keys_that_name_secrets_lose_their_values() -> None:
    cleaned = scrub(
        {
            "TOGETHER_API_KEY": "abc123456789",
            "headers": {"Authorization": "Bearer abcdefghijkl"},
            "database_url": "postgresql://u:p@h/db",
            "input_tokens": 12,
            "fine": "hello",
        }
    )
    assert cleaned["TOGETHER_API_KEY"] == REDACTED
    assert cleaned["headers"]["Authorization"] == REDACTED
    assert cleaned["database_url"] == REDACTED
    assert cleaned["input_tokens"] == 12  # a count, not a credential
    assert cleaned["fine"] == "hello"


def test_secret_looking_text_is_removed_from_inside_messages() -> None:
    text = (
        "use postgresql+psycopg://vee:pw@db:5432/vee and Bearer abcdef1234567890 "
        "and tgp_v1_abcdefghijklmnop and 123456789:ABCdefGHIjklMNOpqrSTUvwxYZ_0123456789"
    )
    cleaned = scrub({"note": text})["note"]
    assert "pw@db" not in cleaned and "abcdef1234567890" not in cleaned
    assert "tgp_v1_abcdefghijklmnop" not in cleaned and "ABCdefGHIjkl" not in cleaned
    assert cleaned.count(REDACTED) == 4


def test_the_servers_own_secrets_never_get_saved(monkeypatch) -> None:
    monkeypatch.setenv("LAB_ACCESS_TOKEN", "super-secret-lab-token")
    monkeypatch.setenv("TOGETHER_API_KEY", "together-live-key-9876")
    cleaned = scrub({"a": "x super-secret-lab-token y", "b": ["together-live-key-9876"]})
    assert cleaned == {"a": f"x {REDACTED} y", "b": [REDACTED]}


# --- size caps -----------------------------------------------------------------


def test_small_payloads_are_kept_whole() -> None:
    value, cut = cap({"a": "hello"})
    assert value == {"a": "hello"} and cut is False
    assert cap(None) == (None, False)


def test_a_payload_over_64_kib_is_cut_with_a_notice() -> None:
    big = {"text": "x" * (70 * 1024)}
    value, cut = cap(big)
    assert cut is True
    assert value["truncated"] is True and value["original_bytes"] > 64 * 1024
    assert len(json.dumps(value).encode()) <= 64 * 1024
    assert value["preview"].startswith('{"text": "xxxx')


def test_multibyte_text_is_cut_cleanly() -> None:
    value, cut = cap({"t": "é" * 50_000})
    assert cut and len(json.dumps(value, ensure_ascii=False).encode()) <= 64 * 1024 + 8


# --- saving --------------------------------------------------------------------


@needs_db
def test_a_real_turn_is_saved_with_every_step_and_its_cost() -> None:
    result = run_turn(build_golden_decision_08())
    assert result.trace_id and result.trace_id.startswith("trc_")
    turn, ops = load_turn(result.trace_id)
    assert turn.status == "ok" and turn.platform == "telegram"
    assert turn.preview == "gym 3 times a week"
    assert turn.operation_count == len(ops) == 8
    assert turn.path == ["validation_ok"]
    assert turn.input_tokens == 1000 and turn.output_tokens == 200
    assert turn.cost_usd == Decimal("0.00022000")
    assert turn.duration_ms is not None and turn.message_id.startswith("msg_")

    assert [op.seq for op in ops] == list(range(1, 9))
    by_kind = {op.name: op.kind for op in ops}
    assert by_kind["infer_decision"] == INTELLIGENCE
    assert {k for k, v in by_kind.items() if v == MECHANICS} == set(by_kind) - {"infer_decision"}
    infer = next(op for op in ops if op.name == "infer_decision")
    assert (infer.input_tokens, infer.output_tokens) == (1000, 200)
    assert infer.cost_usd == Decimal("0.00022000")
    assert all(op.cost_usd is None and op.input_tokens is None for op in ops if op is not infer)
    assert json.loads(infer.output["raw_text"])["say"]["types"] == ["confirmation"]
    assert next(op for op in ops if op.name == "execute_plan").edge_in == "validation_ok"
    assert all(op.truncated is False for op in ops)


@needs_db
def test_unknown_tokens_save_as_empty_cost() -> None:
    result = run_turn(build_golden_decision_08(), tokens=(None, None))
    turn, ops = load_turn(result.trace_id)
    assert turn.input_tokens is None and turn.output_tokens is None and turn.cost_usd is None
    assert next(op for op in ops if op.name == "infer_decision").cost_usd is None


@needs_db
def test_a_failed_turn_is_saved_too_with_its_failed_operation() -> None:
    result = run_turn(None)
    turn, ops = load_turn(result.trace_id)
    assert turn.status == "inference_failed"
    assert turn.path == ["inference_failed"]
    failed = next(op for op in ops if op.status == "error")
    assert failed.name == "infer_decision" and "nope" in failed.error
    assert turn.cost_usd is None


@needs_db
def test_secrets_in_a_message_never_reach_the_database() -> None:
    result = run_turn(
        build_golden_decision_08(),
        text="my key is tgp_v1_secretsecretsecret and db postgresql://u:hunter2@db/x",
    )
    turn, ops = load_turn(result.trace_id)
    blob = json.dumps([turn.preview] + [[op.input, op.output, op.logs] for op in ops])
    assert "secretsecretsecret" not in blob and "hunter2" not in blob
    assert REDACTED in blob


@needs_db
def test_oversized_snapshots_are_flagged_truncated() -> None:
    now = datetime.now(timezone.utc)
    turn = run_turn(build_golden_decision_08())
    with open_db_session() as db:
        user_id = db.get(TraceTurn, turn.trace_id).user_id
    record = TurnRecord(
        user_id=user_id, message_id=None, platform="telegram", preview="big", status="ok",
        path=[], started_at=now, finished_at=now, duration_ms=1,
        operations=[
            OperationRecord(
                seq=1, kind=MECHANICS, name="assemble_state", status="ok",
                started_at=now, duration_ms=1, output={"interaction_state": "y" * 200_000},
            ),
            OperationRecord(
                seq=2, kind=MECHANICS, name="format_reply", status="ok",
                started_at=now, duration_ms=1, output={"reply": "short"},
            ),
        ],
    )
    trace_id = PostgresRecorder().save(record)
    _, ops = load_turn(trace_id)
    assert ops[0].truncated is True and ops[0].output["truncated"] is True
    assert ops[1].truncated is False and ops[1].output == {"reply": "short"}


@needs_db
def test_tracing_off_saves_nothing_and_chat_still_works(monkeypatch) -> None:
    monkeypatch.setenv("TRACE_ENABLED", "false")
    with open_db_session() as db:
        before = db.scalar(select(func.count()).select_from(TraceTurn))

    async def go():
        with patch(
            "workflow.operations.infer_decision",
            lambda _p: InferenceResult(raw_text=json.dumps(build_golden_decision_08()), model="m"),
        ):
            return await handle_turn(
                platform="telegram", platform_user_id=f"tr_{uuid.uuid4().hex[:12]}",
                text="gym 3 times a week", send=Outbox(),
            )

    result = asyncio.run(go())
    assert result.status == "ok" and result.trace_id is None
    with open_db_session() as db:
        assert db.scalar(select(func.count()).select_from(TraceTurn)) == before


# --- retention -----------------------------------------------------------------


def sweep_one_old_trace(turn_id: str, now: datetime) -> int:
    """Same retention cutoff as the Clerk, limited to one fixture — shared Lab history stays."""
    cutoff = now - timedelta(days=read_trace_retention_days())
    with open_db_session() as db:
        result = db.execute(
            delete(TraceTurn).where(
                TraceTurn.started_at < cutoff,
                TraceTurn.id == turn_id,
            )
        )
        return result.rowcount or 0


@needs_db
def test_the_clerk_deletes_only_old_traces_and_their_steps(monkeypatch) -> None:
    monkeypatch.setenv("TRACE_RETENTION_DAYS", "30")
    old_id = run_turn(build_golden_decision_08()).trace_id
    new_id = run_turn(build_golden_decision_08()).trace_id
    long_ago = datetime.now(timezone.utc) - timedelta(days=45)
    with open_db_session() as db:
        db.get(TraceTurn, old_id).started_at = long_ago

    # Production sweep_traces deletes every old turn company-wide; scope to our fixture.
    assert sweep_one_old_trace(old_id, datetime.now(timezone.utc)) == 1
    with open_db_session() as db:
        assert db.get(TraceTurn, old_id) is None
        assert db.scalar(
            select(func.count()).select_from(TraceOperation).where(TraceOperation.turn_id == old_id)
        ) == 0
        assert db.get(TraceTurn, new_id) is not None
        assert db.scalar(
            select(func.count()).select_from(TraceOperation).where(TraceOperation.turn_id == new_id)
        ) == 8


def test_retention_defaults_to_thirty_days(monkeypatch) -> None:
    monkeypatch.delenv("TRACE_RETENTION_DAYS", raising=False)
    assert read_trace_retention_days() == 30


@needs_db
def test_the_clerk_pass_runs_the_trace_cleanup(monkeypatch: pytest.MonkeyPatch) -> None:
    from clerk import run_once
    from clerk import occurrences as clerk_occurrences

    old_id = run_turn(build_golden_decision_08()).trace_id
    with open_db_session() as db:
        db.get(TraceTurn, old_id).started_at = datetime.now(timezone.utc) - timedelta(days=60)
    # Do not advance every active commitment, and do not wipe unrelated Lab traces.
    monkeypatch.setattr(clerk_occurrences, "list_active_rule_ids", lambda db: [])
    report = run_once(sweep=lambda now: sweep_one_old_trace(old_id, now))
    assert report.ran and report.traces_deleted == 1
    with open_db_session() as db:
        assert db.get(TraceTurn, old_id) is None


# --- reading -------------------------------------------------------------------


@needs_db
def test_founders_see_every_turn_and_developers_only_their_own() -> None:
    mine = run_turn(build_golden_decision_08())
    theirs = run_turn(build_golden_decision_08())
    with open_db_session() as db:
        my_user = db.get(TraceTurn, mine.trace_id).user_id
        their_user = db.get(TraceTurn, theirs.trace_id).user_id

        founder = Viewer(user_id=my_user, roles=["founder"])
        developer = Viewer(user_id=my_user, roles=["developer"])

        seen_by_founder = {t["id"] for t in list_turns(db, founder, limit=200)}
        assert {mine.trace_id, theirs.trace_id} <= seen_by_founder
        seen_by_developer = {t["id"] for t in list_turns(db, developer, limit=200)}
        assert mine.trace_id in seen_by_developer and theirs.trace_id not in seen_by_developer

        assert get_turn(db, founder, theirs.trace_id)["id"] == theirs.trace_id
        assert get_turn(db, developer, theirs.trace_id) is None
        detail = get_turn(db, developer, mine.trace_id)
        assert [op["seq"] for op in detail["operations"]] == list(range(1, 9))
        assert get_turn(db, founder, "trc_missing") is None
        assert their_user != my_user


@needs_db
def test_search_matches_the_preview() -> None:
    needle = f"zebra{uuid.uuid4().hex[:8]}"
    hit = run_turn(build_golden_decision_08(), text=f"{needle} gym")
    run_turn(build_golden_decision_08(), text="something else")
    with open_db_session() as db:
        user = db.get(TraceTurn, hit.trace_id).user_id
        found = list_turns(db, Viewer(user_id=user, roles=["founder"]), search=needle)
    assert [t["id"] for t in found] == [hit.trace_id]
