"""One inference call returns Decision JSON. No live network."""

from __future__ import annotations

import json
from typing import Any, Optional

import pytest

from llm.infer import (
    DEFAULT_MODEL,
    DEFAULT_TEMPERATURE,
    InferenceError,
    build_chat_payload,
    build_messages,
    infer_decision,
)
from llm.prompt import SYSTEM_PROMPT


class FakeResponse:
    def __init__(
        self,
        status_code: int = 200,
        payload: Optional[dict] = None,
        text: str = "",
        *,
        reason_phrase: str = "OK",
    ) -> None:
        self.status_code = status_code
        self._payload = payload
        self.text = text if text or payload is None else json.dumps(payload)
        self.reason_phrase = reason_phrase

    def json(self) -> Any:
        if self._payload is None:
            raise json.JSONDecodeError("no json", self.text, 0)
        return self._payload


class FakeClient:
    """Records posts; returns a canned response. Used as httpx.Client stand-in."""

    instances: list["FakeClient"] = []

    def __init__(self, *args, **kwargs) -> None:
        self.timeout = kwargs.get("timeout")
        self.calls: list[dict] = []
        self.response = FakeResponse(200, {})
        self.error: Exception | None = None
        FakeClient.instances.append(self)

    def __enter__(self) -> "FakeClient":
        return self

    def __exit__(self, *args) -> None:
        return None

    def post(self, url: str, **kwargs):
        self.calls.append({"url": url, **kwargs})
        if self.error is not None:
            raise self.error
        return self.response


def _install_client(monkeypatch: pytest.MonkeyPatch) -> type[FakeClient]:
    FakeClient.instances = []
    monkeypatch.setattr("llm.infer.httpx.Client", FakeClient)
    return FakeClient


def _openai_ok(text: str = '{"ok":true}') -> FakeResponse:
    return FakeResponse(
        200,
        {
            "choices": [
                {"message": {"content": text}, "finish_reason": "stop"},
            ],
            "usage": {"prompt_tokens": 11, "completion_tokens": 22},
        },
    )


def _wire_response(monkeypatch: pytest.MonkeyPatch, response: FakeResponse, error: Exception | None = None):
    _install_client(monkeypatch)
    original_init = FakeClient.__init__

    def init_with_response(self, *args, **kwargs):
        original_init(self, *args, **kwargs)
        self.response = response
        self.error = error

    monkeypatch.setattr(FakeClient, "__init__", init_with_response)


@pytest.fixture(autouse=True)
def set_together_provider(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("INFERENCE_PROVIDER", "together")
    monkeypatch.setenv("TOGETHER_API_KEY", "secret-key")
    monkeypatch.delenv("TOGETHER_MODEL", raising=False)
    monkeypatch.delenv("TOGETHER_BASE_URL", raising=False)


def test_infer_decision_one_json_object_call(monkeypatch: pytest.MonkeyPatch) -> None:
    _wire_response(monkeypatch, _openai_ok('{"ok":true}'))

    result = infer_decision("THE INTERACTION STATE")

    assert result.raw_text == '{"ok":true}'
    assert result.model == DEFAULT_MODEL
    assert result.finish_reason == "stop"
    assert result.input_tokens == 11
    assert result.output_tokens == 22
    assert result.latency_s is not None
    assert len(FakeClient.instances) == 1
    call = FakeClient.instances[0].calls[0]
    assert call["url"] == "https://api.together.xyz/v1/chat/completions"
    assert call["headers"]["Authorization"] == "Bearer secret-key"
    body = call["json"]
    assert body["model"] == DEFAULT_MODEL
    assert body["temperature"] == DEFAULT_TEMPERATURE
    assert body["stream"] is False
    assert body["response_format"] == {"type": "json_object"}
    assert body["reasoning"] == {"enabled": False}
    assert body["messages"] == [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": "THE INTERACTION STATE"},
    ]
    assert "secret-key" not in repr(result)


def test_build_messages_is_the_system_prompt_then_the_state() -> None:
    assert build_messages("  THE STATE\n") == [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": "THE STATE"},
    ]


def test_build_messages_is_exactly_what_the_model_is_sent(monkeypatch: pytest.MonkeyPatch) -> None:
    _wire_response(monkeypatch, _openai_ok())
    infer_decision("  THE STATE\n")
    assert FakeClient.instances[0].calls[0]["json"]["messages"] == build_messages("  THE STATE\n")


def test_infer_decision_requires_api_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("TOGETHER_API_KEY", raising=False)
    with pytest.raises(InferenceError, match="TOGETHER_API_KEY"):
        infer_decision("THE INTERACTION STATE")


def test_infer_decision_does_not_retry(monkeypatch: pytest.MonkeyPatch) -> None:
    _wire_response(monkeypatch, _openai_ok(), error=RuntimeError("together down"))
    with pytest.raises(InferenceError, match="together down"):
        infer_decision("THE INTERACTION STATE")
    assert len(FakeClient.instances[0].calls) == 1


def test_infer_decision_empty_content_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    _wire_response(monkeypatch, _openai_ok("  "))
    with pytest.raises(InferenceError, match="empty content"):
        infer_decision("THE INTERACTION STATE")


def test_infer_decision_empty_state_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    _install_client(monkeypatch)
    with pytest.raises(InferenceError, match="empty"):
        infer_decision("   ")
    assert FakeClient.instances == []


def test_infer_decision_uses_together_model_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TOGETHER_MODEL", "Qwen/Qwen3.5-9B")
    _wire_response(monkeypatch, _openai_ok('{"a":1}'))
    result = infer_decision("plate")
    assert result.model == "Qwen/Qwen3.5-9B"
    assert FakeClient.instances[0].calls[0]["json"]["model"] == "Qwen/Qwen3.5-9B"


def test_infer_decision_ollama_uses_openai_compatible_path(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("INFERENCE_PROVIDER", "ollama")
    monkeypatch.setenv("OLLAMA_MODEL", "qwen3.5:9b")
    monkeypatch.setenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434")
    _wire_response(monkeypatch, _openai_ok('{"judge":{}}'))
    result = infer_decision("THE STATE")
    assert result.raw_text == '{"judge":{}}'
    assert result.model == "qwen3.5:9b"
    call = FakeClient.instances[0].calls[0]
    assert call["url"] == "http://127.0.0.1:11434/v1/chat/completions"
    body = call["json"]
    assert body["reasoning_effort"] == "none"
    assert body["think"] is False
    assert body["response_format"] == {"type": "json_object"}
    assert "Authorization" not in (call.get("headers") or {})


def test_payload_builders_disable_reasoning() -> None:
    together = build_chat_payload("state", provider="together", model="m")
    assert together["reasoning"] == {"enabled": False}
    ollama = build_chat_payload("state", provider="ollama", model="m")
    assert ollama["reasoning_effort"] == "none"
    assert ollama["think"] is False


def test_http_error_becomes_inference_error(monkeypatch: pytest.MonkeyPatch) -> None:
    _wire_response(monkeypatch, FakeResponse(500, None, text="boom", reason_phrase="Error"))
    with pytest.raises(InferenceError, match="Together HTTP 500"):
        infer_decision("THE STATE")
