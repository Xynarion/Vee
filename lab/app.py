"""Vee Lab — one shell, three apps: `uvicorn lab.app:app --port 8010`."""

from __future__ import annotations

import asyncio
import csv
import io
import json
import mimetypes
from pathlib import Path
from typing import Optional

# Some Python builds omit .woff2; the Lab fonts need the right type or the browser ignores them.
mimetypes.add_type("font/woff2", ".woff2")

from contextlib import asynccontextmanager

from dotenv import load_dotenv
from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

load_dotenv()

from lab.runner import (  # noqa: E402
    DEFAULT_INPUT_RATE,
    DEFAULT_OUTPUT_RATE,
    DEFAULT_RUNS,
    DEFAULT_TIMEOUT_S,
    ExperimentManager,
    _get_model,
    read_public_settings,
)
from settings import check_inference_live_ready  # noqa: E402
from lab.apps.access_bay.api import router as access_bay_router
from lab.apps.memory.api import router as memory_router
from lab.apps.overwatch.api import router as overwatch_router
from lab.auth import Actor, get_access_token, check_login, get_optional_actor, require_token
from lab.apps.tracer.api import router as tracer_router
from lab.domain.scenario import get_scenario, list_scenarios, resolve_interaction_state
from lab.repository import calibration as store  # noqa: E402

# The one static folder every Lab app uses: index.html is the shell, each app has a subfolder.
STATIC = Path(__file__).parent / "static"


class RevalidatingStaticFiles(StaticFiles):
    """Static files the browser must re-check every time, so a new theme or script is never stale.

    The server still answers "unchanged" from the file's ETag, so nothing is re-sent needlessly."""

    def file_response(self, *args, **kwargs):  # Starlette hook: the name is fixed by the framework
        response = super().file_response(*args, **kwargs)
        response.headers["Cache-Control"] = "no-cache"
        return response


def _format_csv_cell(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    return json.dumps(value, ensure_ascii=False)


class LoginBody(BaseModel):
    token: str = ""


class StartBody(BaseModel):
    runs: int = DEFAULT_RUNS
    temperature: float = 0
    reasoning: bool = False
    json_mode: str = "json_object"
    timeout_s: float = DEFAULT_TIMEOUT_S
    mock: Optional[bool] = None
    input_rate: float = DEFAULT_INPUT_RATE
    output_rate: float = DEFAULT_OUTPUT_RATE
    force: bool = False
    scenario: Optional[str] = None
    message: Optional[str] = None


def create_app() -> FastAPI:
    manager = ExperimentManager()

    @asynccontextmanager
    async def manage_lifespan(app: FastAPI):
        yield
        await manager.close()

    app = FastAPI(title="Vee Lab", lifespan=manage_lifespan)
    app.state.manager = manager

    @app.middleware("http")
    async def ban_caching_of_lab_data(request: Request, call_next):
        """Rosters and names must not sit in a browser or proxy cache."""
        response = await call_next(request)
        if request.url.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    # Every Calibration Bay endpoint sits behind the Lab token.
    guarded = APIRouter(dependencies=[Depends(require_token)])
    @app.get("/health")
    def read_health() -> dict:
        return {"status": "ok"}

    @app.post("/api/login")
    async def login(body: LoginBody, request: Request) -> dict:
        """The Airlock. Says yes or no and nothing else."""
        if not get_access_token():
            raise HTTPException(503, "The Lab is locked: LAB_ACCESS_TOKEN is not set on the server")
        if not await check_login(request, body.token):
            raise HTTPException(401, "That token does not open the Lab")
        return {"ok": True}

    @guarded.get("/api/meta")
    def read_meta() -> dict:
        current = store.load_experiment(manager.get_current_id()) if manager.get_current_id() else store.get_latest_experiment()
        defaults = read_public_settings({})
        shown = get_scenario((current or {}).get("settings", {}).get("scenario") if current else defaults["scenario"])
        return {
            "model": _get_model(),
            "scenario": shown.title,
            "has_api_key": check_inference_live_ready(),
            "mock_default": not check_inference_live_ready(),
            "defaults": defaults,
            "running": manager.is_running(),
            "current": current,
            "history": store.list_experiments(),
            "scenarios": list_scenarios(),
            "fixture": shown.interaction_state,
            "notes": [
                "Prompt contract is judge/plan/say (`llm.schema.Decision`).",
                "Prompt example JSON is instructional notation (and has a stray } in plan.tool_calls); the lab validates the intended object.",
                "If say.types includes testimony, say.testimony is required (not null).",
                "say.testimony.aim, view_reason, and scope_reason are required. purpose_reason is still required.",
                "Remembering: judge.requested_period, say.testimony.scope, and item_ids are scored independently against the clock.",
                "Planned add_item/update_item/search_items calls are scored as data and never executed.",
                "json_object is the default response format. json_schema is optional and model-dependent.",
            ],
        }

    @guarded.post("/api/experiments")
    async def start(body: StartBody, actor: Optional[Actor] = Depends(get_optional_actor)) -> dict:
        settings = body.model_dump()
        if settings.get("mock") is None:
            settings["mock"] = not check_inference_live_ready()
        force = bool(settings.pop("force"))
        try:
            exp = await manager.start(
                settings, force=force, user_id=actor.user_id if actor else None
            )
        except RuntimeError as exc:
            raise HTTPException(409, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        return exp

    @guarded.post("/api/experiments/{exp_id}/stop")
    async def stop(exp_id: str) -> dict:
        return await manager.stop(exp_id)

    @guarded.get("/api/experiments/{exp_id}")
    def get_experiment(exp_id: str) -> dict:
        exp = store.load_experiment(exp_id)
        if not exp:
            raise HTTPException(404, "experiment not found")
        return exp

    @guarded.get("/api/experiments/{exp_id}/events")
    async def stream_events(exp_id: str, request: Request) -> StreamingResponse:
        q = await manager.subscribe(exp_id)

        async def gen():
            try:
                while not manager._closing.is_set():
                    if await request.is_disconnected():
                        break
                    try:
                        event = await asyncio.wait_for(q.get(), timeout=2)
                    except asyncio.TimeoutError:
                        yield "event: ping\ndata: {}\n\n"
                        continue
                    yield f"event: lab\ndata: {json.dumps(event)}\n\n"
                    if event.get("type") == "finished":
                        break
            finally:
                manager.unsubscribe(exp_id, q)

        return StreamingResponse(
            gen(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    @guarded.get("/api/experiments/{exp_id}/export.json")
    def export_json(exp_id: str) -> dict:
        exp = store.load_experiment(exp_id)
        if not exp:
            raise HTTPException(404, "experiment not found")
        settings = exp.get("settings") or {}
        scenario = get_scenario(settings.get("scenario"))
        input_context = resolve_interaction_state(
            scenario.id, settings.get("message")
        )
        runs = []
        for run in exp.get("runs") or []:
            ev = run.get("evaluation") or {}
            parsed = ev.get("parsed") or {}
            row = dict(run)
            row["input_context"] = input_context
            row["judge"] = parsed.get("judge")
            row["plan"] = parsed.get("plan")
            row["say"] = parsed.get("say")
            row["scores"] = ev.get("scores")
            row["fail_kind"] = ev.get("fail_kind")
            row["checks"] = ev.get("checks")
            runs.append(row)
        return {
            **exp,
            "scenario_id": scenario.id,
            "scenario_title": scenario.title,
            "input_context": input_context,
            "runs": runs,
        }

    @guarded.get("/api/experiments/{exp_id}/export.csv")
    def export_csv(exp_id: str) -> StreamingResponse:
        exp = store.load_experiment(exp_id)
        if not exp:
            raise HTTPException(404, "experiment not found")
        check_ids: list[str] = []
        seen: set[str] = set()
        for run in exp.get("runs") or []:
            ev = run.get("evaluation") or {}
            for group in ("judge", "plan", "say"):
                for check in (ev.get("checks") or {}).get(group) or []:
                    cid = check.get("id")
                    if cid and cid not in seen:
                        seen.add(cid)
                        check_ids.append(cid)
        buf = io.StringIO()
        writer = csv.writer(buf)
        settings = exp.get("settings") or {}
        scenario = get_scenario(settings.get("scenario"))
        input_context = resolve_interaction_state(
            scenario.id, settings.get("message")
        )
        check_headers: list[str] = []
        for cid in check_ids:
            check_headers.extend(
                [f"check_{cid}", f"check_{cid}_expected", f"check_{cid}_actual"]
            )
        writer.writerow(
            [
                "run",
                "status",
                "fail_kind",
                "overall",
                "judgement",
                "plan_f1",
                "say",
                "json_valid",
                "schema_valid",
                "latency_s",
                "ttft_s",
                "input_tokens",
                "output_tokens",
                "cost_usd",
                "error",
                "scenario_id",
                "scenario_title",
                "input_context",
                "judge",
                "plan",
                "say_json",
            ]
            + check_headers
        )
        for run in exp["runs"]:
            ev = run.get("evaluation") or {}
            scores = ev.get("scores") or {}
            gates = ev.get("gates") or {}
            lat = ev.get("latency") or {}
            usage = ev.get("usage") or {}
            parsed = ev.get("parsed") or {}
            checks = ev.get("checks") or {}
            by_id = {
                c.get("id"): c
                for group in ("judge", "plan", "say")
                for c in checks.get(group) or []
                if c.get("id")
            }
            check_cells: list[str] = []
            for cid in check_ids:
                row_check = by_id.get(cid) or {}
                check_cells.extend(
                    [
                        row_check.get("status") or "",
                        _format_csv_cell(row_check.get("expected")),
                        _format_csv_cell(row_check.get("actual")),
                    ]
                )
            writer.writerow(
                [
                    run["run_number"],
                    run.get("status"),
                    ev.get("fail_kind") or "",
                    scores.get("overall"),
                    scores.get("judgement"),
                    scores.get("plan_f1"),
                    scores.get("say"),
                    gates.get("json_valid"),
                    gates.get("schema_valid"),
                    lat.get("total_s"),
                    lat.get("ttft_s"),
                    usage.get("input_tokens"),
                    usage.get("output_tokens"),
                    usage.get("cost_usd"),
                    run.get("error") or ev.get("json_error") or "",
                    scenario.id,
                    scenario.title,
                    input_context,
                    json.dumps(parsed.get("judge"), ensure_ascii=False) if parsed.get("judge") is not None else "",
                    json.dumps(parsed.get("plan"), ensure_ascii=False) if parsed.get("plan") is not None else "",
                    json.dumps(parsed.get("say"), ensure_ascii=False) if parsed.get("say") is not None else "",
                ]
                + check_cells
            )
        buf.seek(0)
        return StreamingResponse(
            iter([buf.getvalue()]),
            media_type="text/csv",
            headers={"Content-Disposition": f"attachment; filename=vee-lab-{exp_id}.csv"},
        )

    app.include_router(guarded)
    app.include_router(access_bay_router)
    app.include_router(memory_router)
    app.include_router(tracer_router)
    app.include_router(overwatch_router)

    @app.get("/")
    def serve_index() -> FileResponse:
        return FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-cache"})

    app.mount("/static", RevalidatingStaticFiles(directory=STATIC), name="static")
    return app


app = create_app()
