"""Typing indicator while a Telegram turn is processed."""

from __future__ import annotations

import asyncio
import functools
from unittest.mock import AsyncMock, patch

import pytest

from api.telegram.client import keep_typing, send_typing


def sync(fn):
    """Run an async test body to completion (no async pytest plugin needed)."""

    @functools.wraps(fn)
    def build_wrapper(*args, **kwargs):
        return asyncio.run(fn(*args, **kwargs))

    return build_wrapper


@sync
async def test_send_typing_posts_chat_action(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "bot-token")
    fake = AsyncMock()
    fake.__aenter__.return_value = fake
    fake.__aexit__.return_value = None
    response = AsyncMock()
    response.raise_for_status = lambda: None
    response.json = lambda: {"ok": True}
    fake.post = AsyncMock(return_value=response)
    with patch("api.telegram.client.httpx.AsyncClient", return_value=fake):
        await send_typing(chat_id="42")
    fake.post.assert_awaited_once()
    args, kwargs = fake.post.await_args
    assert args[0].endswith("/sendChatAction")
    assert kwargs["json"] == {"chat_id": "42", "action": "typing"}


@sync
async def test_send_typing_swallows_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("TELEGRAM_BOT_TOKEN", raising=False)
    await send_typing(chat_id="42")  # no token — must not raise


@sync
async def test_keep_typing_pulses_until_the_block_exits() -> None:
    calls: list[object] = []

    async def record_typing(*, chat_id: object) -> None:
        calls.append(chat_id)

    with patch("api.telegram.client.send_typing", side_effect=record_typing):
        with patch("api.telegram.client.TYPING_REFRESH_S", 0.05):
            async with keep_typing("99"):
                await asyncio.sleep(0.12)
    assert len(calls) >= 2
    assert all(c == "99" for c in calls)
