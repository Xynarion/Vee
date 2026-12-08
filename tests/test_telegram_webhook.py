"""Webhook — secret check, parse, delegate to handle_turn (mocked)."""

from __future__ import annotations

from unittest.mock import AsyncMock, patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.telegram.webhook import TOOL_PLAN_FAILED_TEXT, VALIDATION_FAILED_TEXT, router
from workflow.turn import TurnResult

SECRET = "test-webhook-secret"


@pytest.fixture(name="client")
def make_client(monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setenv("TELEGRAM_WEBHOOK_SECRET", SECRET)
    app = FastAPI()
    app.include_router(router)
    return TestClient(app)


def _update(chat_id: int = 42, text: str = "hello memory") -> dict:
    return {
        "update_id": 1,
        "message": {
            "message_id": 10,
            "chat": {"id": chat_id, "type": "private"},
            "text": text,
        },
    }


def test_gate_copy_exports() -> None:
    assert "decision" in VALIDATION_FAILED_TEXT.lower()
    assert "tools" in TOOL_PLAN_FAILED_TEXT.lower()


def test_webhook_rejects_bad_secret(client: TestClient) -> None:
    response = client.post(
        "/telegram/webhook",
        json=_update(),
        headers={"X-Telegram-Bot-Api-Secret-Token": "nope"},
    )
    assert response.status_code == 401


def test_webhook_ignores_non_text(client: TestClient) -> None:
    with patch("api.telegram.webhook.handle_turn", new_callable=AsyncMock) as handle:
        response = client.post(
            "/telegram/webhook",
            json={"update_id": 1, "message": {"chat": {"id": 1}, "photo": []}},
            headers={"X-Telegram-Bot-Api-Secret-Token": SECRET},
        )
    assert response.status_code == 200
    assert response.json() == {"status": "ignored"}
    handle.assert_not_awaited()


def test_webhook_delegates_text_to_handle_turn(client: TestClient) -> None:
    with patch("api.telegram.webhook.keep_typing") as typing:
        typing.return_value.__aenter__ = AsyncMock(return_value=None)
        typing.return_value.__aexit__ = AsyncMock(return_value=None)
        with patch(
            "api.telegram.webhook.handle_turn",
            new_callable=AsyncMock,
            return_value=TurnResult(status="ok"),
        ) as handle:
            response = client.post(
                "/telegram/webhook",
                json=_update(chat_id=42, text="hello memory"),
                headers={"X-Telegram-Bot-Api-Secret-Token": SECRET},
            )
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    typing.assert_called_once_with("42")
    handle.assert_awaited_once()
    kwargs = handle.await_args.kwargs
    assert kwargs["platform"] == "telegram"
    assert kwargs["platform_user_id"] == "42"
    assert kwargs["text"] == "hello memory"
    assert callable(kwargs["send"])
