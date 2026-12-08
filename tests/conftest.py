"""Shared test setup."""

from __future__ import annotations

import pytest


@pytest.fixture(autouse=True)
def stub_name_lookups(monkeypatch: pytest.MonkeyPatch) -> None:
    """Tests never call Telegram for names. A test that needs one sets its own stub."""
    from api.telegram import profile

    async def answer_with_no_name(chat_id: str):
        return None

    monkeypatch.setattr(profile, "ask_telegram_for_name", answer_with_no_name)
