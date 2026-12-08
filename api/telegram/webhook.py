"""POST /telegram/webhook — Telegram auth/parse/send; turn logic lives in workflow/."""

from __future__ import annotations

import logging
import os
from typing import Any, Dict, Optional, Tuple

from fastapi import APIRouter, Header, HTTPException, Request

from api.telegram.client import keep_typing, send_message
from workflow.gates import TOOL_PLAN_FAILED_TEXT, VALIDATION_FAILED_TEXT
from workflow.turn import handle_turn

logger = logging.getLogger(__name__)

router = APIRouter(tags=["telegram"])

# Re-export gate copy for tests / callers that import from the webhook module.
__all__ = ["router", "VALIDATION_FAILED_TEXT", "TOOL_PLAN_FAILED_TEXT"]


def _read_webhook_secret() -> str:
    return (os.getenv("TELEGRAM_WEBHOOK_SECRET") or "").strip()


def _extract_text_message(update: Dict[str, Any]) -> Optional[Tuple[str, str]]:
    message = update.get("message") or update.get("edited_message")
    if not isinstance(message, dict):
        return None
    text = message.get("text")
    chat = message.get("chat") or {}
    chat_id = chat.get("id")
    if not text or chat_id is None:
        return None
    return str(chat_id), str(text)


@router.post("/telegram/webhook")
async def handle_telegram_webhook(
    request: Request,
    x_telegram_bot_api_secret_token: Optional[str] = Header(default=None),
) -> Dict[str, str]:
    expected = _read_webhook_secret()
    if not expected or x_telegram_bot_api_secret_token != expected:
        raise HTTPException(status_code=401, detail="invalid webhook secret")

    update = await request.json()
    extracted = _extract_text_message(update)
    if extracted is None:
        return {"status": "ignored"}

    chat_id, text = extracted
    async with keep_typing(chat_id):
        await handle_turn(
            platform="telegram",
            platform_user_id=chat_id,
            text=text,
            send=send_message,
        )
    return {"status": "ok"}
