"""Calibration Bay persistence on Postgres. Same shapes the SQLite store returned."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy import func, select, text, update
from sqlalchemy.dialects.postgresql import insert as pg_insert

from lab.models.calibration import CalibrationExperiment, CalibrationTest
from memory.db import open_db_session

# Numbering is "max + 1", so two starters at once must take turns.
_NUMBER_LOCK_KEY = 7_302_026_002


def get_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _parse_when(value: Any) -> Optional[datetime]:
    if value is None or isinstance(value, datetime):
        return value
    return datetime.fromisoformat(str(value).replace("Z", "+00:00"))


def _format_iso(value: Optional[datetime]) -> Optional[str]:
    return value.isoformat() if value is not None else None


def get_next_number() -> int:
    with open_db_session() as db:
        return int(db.scalar(select(func.coalesce(func.max(CalibrationExperiment.number), 0) + 1)))


def insert_experiment(exp: Dict[str, Any], *, user_id: Optional[str] = None) -> None:
    """Save a new experiment. A missing number is assigned here and written back into exp."""
    with open_db_session() as db:
        db.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": _NUMBER_LOCK_KEY})
        number = exp.get("number")
        if number is None:
            number = int(db.scalar(select(func.coalesce(func.max(CalibrationExperiment.number), 0) + 1)))
            exp["number"] = number
        db.add(
            CalibrationExperiment(
                id=exp["id"],
                number=number,
                user_id=user_id if user_id is not None else exp.get("user_id"),
                created_at=_parse_when(exp["created_at"]),
                status=exp["status"],
                settings=exp["settings"],
                prompt_hash=exp["prompt_hash"],
                fixture_hash=exp["fixture_hash"],
                summary=exp.get("metrics") or {},
            )
        )


def update_experiment(exp_id: str, **fields: Any) -> None:
    if "metrics" in fields:
        fields["summary"] = fields.pop("metrics")
    with open_db_session() as db:
        db.execute(update(CalibrationExperiment).where(CalibrationExperiment.id == exp_id).values(**fields))


def upsert_run(exp_id: str, run: Dict[str, Any]) -> None:
    values = {
        "experiment_id": exp_id,
        "run_number": run["run_number"],
        "status": run.get("status") or "pending",
        "started_at": _parse_when(run.get("started_at")),
        "finished_at": _parse_when(run.get("finished_at")),
        "raw_response": run.get("raw_response"),
        "evaluation": run.get("evaluation") or None,
        "error": run.get("error"),
    }
    statement = pg_insert(CalibrationTest).values(**values)
    statement = statement.on_conflict_do_update(
        index_elements=["experiment_id", "run_number"],
        set_={k: v for k, v in values.items() if k not in {"experiment_id", "run_number"}},
    )
    with open_db_session() as db:
        db.execute(statement)


def _run_dict(row: CalibrationTest) -> Dict[str, Any]:
    return {
        "run_number": row.run_number,
        "status": row.status,
        "started_at": _format_iso(row.started_at),
        "finished_at": _format_iso(row.finished_at),
        "raw_response": row.raw_response,
        "evaluation": row.evaluation,
        "error": row.error,
    }


def _build_experiment_dict(row: CalibrationExperiment) -> Dict[str, Any]:
    return {
        "id": row.id,
        "number": row.number,
        "user_id": row.user_id,
        "created_at": _format_iso(row.created_at),
        "status": row.status,
        "settings": row.settings,
        "prompt_hash": row.prompt_hash,
        "fixture_hash": row.fixture_hash,
        "metrics": row.summary or {},
        "runs": [_run_dict(run) for run in row.runs],
    }


def load_experiment(exp_id: str) -> Optional[Dict[str, Any]]:
    with open_db_session() as db:
        row = db.get(CalibrationExperiment, exp_id)
        return _build_experiment_dict(row) if row is not None else None


def stop_running() -> None:
    with open_db_session() as db:
        db.execute(
            update(CalibrationExperiment)
            .where(CalibrationExperiment.status == "running")
            .values(status="stopped")
        )


def get_latest_experiment() -> Optional[Dict[str, Any]]:
    with open_db_session() as db:
        row = db.scalars(
            select(CalibrationExperiment).order_by(CalibrationExperiment.number.desc()).limit(1)
        ).first()
        return _build_experiment_dict(row) if row is not None else None


def list_experiments(limit: int = 30) -> List[Dict[str, Any]]:
    with open_db_session() as db:
        rows = db.scalars(
            select(CalibrationExperiment).order_by(CalibrationExperiment.number.desc()).limit(limit)
        ).all()
        return [
            {
                "id": row.id,
                "number": row.number,
                "created_at": _format_iso(row.created_at),
                "status": row.status,
                "metrics": row.summary or {},
            }
            for row in rows
        ]
