"""Calibration Bay experiments and runs live in Postgres and behave like the SQLite store did."""

from __future__ import annotations

import os
import uuid

import pytest

from lab.repository import calibration as store
from memory.db import open_db_session
from tests.users import make_fresh_platform_user_id, test_turn

pytestmark = pytest.mark.skipif(
    not (os.getenv("DATABASE_URL") or "").strip(),
    reason="DATABASE_URL is required for Calibration Bay store tests",
)


def build_experiment(**extra) -> dict:
    return {
        "id": uuid.uuid4().hex[:12],
        "number": None,
        "created_at": store.get_now(),
        "status": "running",
        "settings": {"scenario": extra.pop("scenario", "brain-dump-01"), "runs": 2},
        "prompt_hash": "p" * 12,
        "fixture_hash": "f" * 12,
        "metrics": {},
        **extra,
    }


def test_numbers_count_up_and_are_never_reused() -> None:
    first, second = build_experiment(), build_experiment()
    store.insert_experiment(first)
    store.insert_experiment(second)
    assert second["number"] == first["number"] + 1
    assert store.get_next_number() == second["number"] + 1


def test_an_experiment_round_trips_with_its_runs() -> None:
    exp = build_experiment()
    store.insert_experiment(exp)
    store.upsert_run(exp["id"], {"run_number": 2, "status": "PASS", "raw_response": "{}",
                                 "evaluation": {"scores": {"overall": 100}}})
    store.upsert_run(exp["id"], {"run_number": 1, "status": "running", "started_at": store.get_now()})
    loaded = store.load_experiment(exp["id"])
    assert loaded["settings"] == exp["settings"]
    assert loaded["status"] == "running" and loaded["metrics"] == {}
    assert [r["run_number"] for r in loaded["runs"]] == [1, 2]
    assert loaded["runs"][1]["evaluation"] == {"scores": {"overall": 100}}
    assert loaded["runs"][0]["started_at"] and loaded["runs"][0]["finished_at"] is None
    assert store.load_experiment("missing") is None


def test_a_run_is_updated_in_place() -> None:
    exp = build_experiment()
    store.insert_experiment(exp)
    store.upsert_run(exp["id"], {"run_number": 1, "status": "running", "raw_response": ""})
    store.upsert_run(exp["id"], {"run_number": 1, "status": "FAIL", "raw_response": "x",
                                 "finished_at": store.get_now(), "error": "boom"})
    runs = store.load_experiment(exp["id"])["runs"]
    assert len(runs) == 1
    assert runs[0]["status"] == "FAIL" and runs[0]["error"] == "boom" and runs[0]["finished_at"]


def test_updates_change_status_and_metrics() -> None:
    exp = build_experiment()
    store.insert_experiment(exp)
    store.update_experiment(exp["id"], status="completed", metrics={"strict_pass_rate": 100})
    loaded = store.load_experiment(exp["id"])
    assert loaded["status"] == "completed" and loaded["metrics"] == {"strict_pass_rate": 100}


def test_who_ran_it_is_optional() -> None:
    anonymous, owned = build_experiment(), build_experiment()
    user_id = test_turn("hi", platform_user_id=make_fresh_platform_user_id()).user_id
    store.insert_experiment(anonymous)
    store.insert_experiment(owned, user_id=user_id)
    assert store.load_experiment(anonymous["id"])["user_id"] is None
    assert store.load_experiment(owned["id"])["user_id"] == user_id


def test_stop_running_only_touches_running_experiments() -> None:
    running, done = build_experiment(), build_experiment(status="completed")
    store.insert_experiment(running)
    store.insert_experiment(done)
    store.stop_running()
    assert store.load_experiment(running["id"])["status"] == "stopped"
    assert store.load_experiment(done["id"])["status"] == "completed"


def test_latest_and_history_are_newest_first() -> None:
    older, newer = build_experiment(), build_experiment()
    store.insert_experiment(older)
    store.insert_experiment(newer)
    assert store.get_latest_experiment()["id"] == newer["id"]
    history = store.list_experiments(limit=2)
    assert [h["id"] for h in history] == [newer["id"], older["id"]]
    assert set(history[0]) == {"id", "number", "created_at", "status", "metrics"}


def test_a_restart_stops_experiments_left_running() -> None:
    from lab.runner import ExperimentManager

    left = build_experiment()
    store.insert_experiment(left)
    ExperimentManager()  # starting the Lab again
    assert store.load_experiment(left["id"])["status"] == "stopped"
