"""Telegram Bot API client — setWebhook, sendMessage, typing."""

from __future__ import annotations

import asyncio
import logging
import os
from contextlib import asynccontextmanager
from typing import AsyncIterator, Union

import httpx

TELEGRAM_API = "https://api.telegram.org"
TYPING_REFRESH_S = 4.0  # Telegram clears the typing indicator after about five seconds

logger = logging.getLogger(__name__)


def _read_token() -> str:
    token = (os.getenv("TELEGRAM_BOT_TOKEN") or "").strip()
    if not token:
        raise RuntimeError("TELEGRAM_BOT_TOKEN is required")
    return token


def call_telegram_api(method: str) -> str:
    return f"{TELEGRAM_API}/bot{_read_token()}/{method}"


async def set_webhook(*, url: str, secret_token: str) -> None:
    async with httpx.AsyncClient(timeout=30.0) as client:
        response = await client.post(
            call_telegram_api("setWebhook"),
            json={
                "url": url,
                "secret_token": secret_token,
                "allowed_updates": ["message"],
                "drop_pending_updates": True,
            },
        )
        response.raise_for_status()
        payload = response.json()
        if not payload.get("ok"):
            raise RuntimeError(f"setWebhook failed: {payload}")


async def send_message(*, chat_id: Union[str, int], text: str) -> None:
    async with httpx.AsyncClient(timeout=30.0) as client:
        response = await client.post(
            call_telegram_api("sendMessage"),
            json={"chat_id": chat_id, "text": text},
        )
        response.raise_for_status()
        payload = response.json()
        if not payload.get("ok"):
            raise RuntimeError(f"sendMessage failed: {payload}")


async def send_typing(*, chat_id: Union[str, int]) -> None:
    """Show the typing indicator. A failure here must never break the chat."""
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await client.post(
                call_telegram_api("sendChatAction"),
                json={"chat_id": chat_id, "action": "typing"},
            )
            response.raise_for_status()
            payload = response.json()
            if not payload.get("ok"):
                raise RuntimeError(f"sendChatAction failed: {payload}")
    except Exception:  # noqa: BLE001 — typing is best-effort
        logger.debug("send_typing failed for chat_id=%s", chat_id, exc_info=True)


@asynccontextmanager
async def keep_typing(chat_id: Union[str, int]) -> AsyncIterator[None]:
    """Pulse the typing indicator until the block exits (covers a long workflow)."""
    stop = asyncio.Event()

    async def pulse() -> None:
        while not stop.is_set():
            await send_typing(chat_id=chat_id)
            try:
                await asyncio.wait_for(stop.wait(), timeout=TYPING_REFRESH_S)
            except asyncio.TimeoutError:
                pass

    task = asyncio.create_task(pulse())
    try:
        yield
    finally:
        stop.set()
        await task
