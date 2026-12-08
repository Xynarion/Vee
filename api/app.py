"""FastAPI application factory."""

from __future__ import annotations

import asyncio
import logging
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI

from clerk import run_clerk_loop
from api.inspector.routes import router as inspector_router
from api.telegram import client as telegram_client
from api.telegram.webhook import router as telegram_router

logger = logging.getLogger(__name__)


def _build_webhook_endpoint_url() -> str:
    base = (os.getenv("WEBHOOK_URL") or "").strip().rstrip("/")
    if not base:
        raise RuntimeError("WEBHOOK_URL is required (ngrok HTTPS origin, no path)")
    return f"{base}/telegram/webhook"


@asynccontextmanager
async def manage_lifespan(app: FastAPI):
    secret = (os.getenv("TELEGRAM_WEBHOOK_SECRET") or "").strip()
    if not secret:
        raise RuntimeError("TELEGRAM_WEBHOOK_SECRET is required")
    url = _build_webhook_endpoint_url()
    await telegram_client.set_webhook(url=url, secret_token=secret)
    logger.info("Telegram webhook registered: %s", url)
    clerk = asyncio.create_task(run_clerk_loop(), name="clerk")
    try:
        yield
    finally:
        clerk.cancel()
        try:
            await clerk
        except asyncio.CancelledError:
            pass


def create_app() -> FastAPI:
    app = FastAPI(title="Company Progress Memory", lifespan=manage_lifespan)
    app.include_router(telegram_router)
    app.include_router(inspector_router)

    @app.get("/health")
    def read_health() -> dict[str, str]:
        return {"status": "ok"}

    return app
