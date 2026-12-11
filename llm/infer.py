"""One inference call: Interaction State in, Decision JSON out. No parse, no retry.

Together and Ollama both use the OpenAI-compatible chat completions HTTP API over httpx.
Reasoning / thinking is always off.
"""

from __future__ import annotations

import json
import logging
import re
import time
from dataclasses import dataclass
from typing import Any, Dict, Iterator, List, Optional, Tuple

import httpx

from llm.prompt import SYSTEM_PROMPT
from settings import (
    read_inference_model,
    read_inference_provider,
    read_ollama_base_url,
    read_together_api_key,
    read_together_base_url,
)

logger = logging.getLogger(__name__)

# Kept for tests and Lab imports that still name the Together default.
DEFAULT_MODEL = "Qwen/Qwen3.5-9B"
DEFAULT_TIMEOUT_S = 90.0
DEFAULT_TEMPERATURE = 0.0

_THINK_BLOCK = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)


class InferenceError(RuntimeError):
    """Inference call failed or returned nothing we can hand to parse/validate."""


@dataclass(frozen=True)
class InferenceResult:
    """Raw model JSON, ready for parse_and_validate. Never includes the API key."""

    raw_text: str
    model: str
    finish_reason: Optional[str] = None
    input_tokens: Optional[int] = None
    output_tokens: Optional[int] = None
    latency_s: Optional[float] = None


@dataclass(frozen=True)
class ChatEndpoint:
    """Resolved OpenAI-compatible chat target for the active provider."""

    provider: str
    base_url: str
    model: str
    api_key: Optional[str]


def build_messages(interaction_state: str) -> List[Dict[str, str]]:
    """The rendered prompt: the system prompt, then the Interaction State."""
    return [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": (interaction_state or "").strip()},
    ]


def strip_thinking(text: str) -> str:
    """Drop accidental thinking blocks some local models still emit."""
    cleaned = _THINK_BLOCK.sub("", text or "")
    return cleaned.strip()


def resolve_chat_endpoint(*, model: Optional[str] = None) -> ChatEndpoint:
    """Pick base URL, model, and optional API key from INFERENCE_PROVIDER."""
    provider = read_inference_provider()
    if provider == "ollama":
        return ChatEndpoint(
            provider="ollama",
            base_url=read_ollama_base_url(),
            model=model or read_inference_model(),
            api_key=None,
        )
    key = read_together_api_key()
    if not key:
        raise InferenceError("TOGETHER_API_KEY is required")
    return ChatEndpoint(
        provider="together",
        base_url=read_together_base_url(),
        model=model or read_inference_model(),
        api_key=key,
    )


def build_chat_completions_url(base_url: str) -> str:
    """OpenAI-compatible chat completions path for any provider base URL."""
    return f"{base_url.rstrip('/')}/v1/chat/completions"


def build_chat_headers(api_key: Optional[str] = None) -> Dict[str, str]:
    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    return headers


def build_chat_payload(
    interaction_state: str,
    *,
    provider: str,
    model: str,
    stream: bool = False,
    temperature: float = DEFAULT_TEMPERATURE,
    response_format: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """OpenAI-compatible chat body. Reasoning / thinking is always disabled."""
    payload: Dict[str, Any] = {
        "model": model,
        "messages": build_messages(interaction_state),
        "temperature": temperature,
        "stream": stream,
        "response_format": response_format or {"type": "json_object"},
    }
    if provider == "ollama":
        # Ollama's OpenAI shim: reasoning_effort=none turns thinking off for Qwen3.5.
        payload["reasoning_effort"] = "none"
        payload["think"] = False
    else:
        payload["reasoning"] = {"enabled": False}
    return payload


def _raise_for_response(response: httpx.Response, *, label: str) -> None:
    if response.status_code < 400:
        return
    detail = (response.text or "").strip()
    if len(detail) > 500:
        detail = detail[:500] + "…"
    raise InferenceError(f"{label} HTTP {response.status_code}: {detail or response.reason_phrase}")


def _read_chat_choice(data: Dict[str, Any], *, label: str) -> Tuple[str, Optional[str], Optional[int], Optional[int]]:
    choices = data.get("choices") or []
    if not choices:
        raise InferenceError(f"{label} returned no choices")
    choice = choices[0] or {}
    message = choice.get("message") or {}
    content = message.get("content")
    if not isinstance(content, str):
        content = ""
    usage = data.get("usage") or {}
    return (
        content,
        choice.get("finish_reason"),
        usage.get("prompt_tokens"),
        usage.get("completion_tokens"),
    )


def complete_chat(
    interaction_state: str,
    *,
    timeout_s: float = DEFAULT_TIMEOUT_S,
    model: Optional[str] = None,
    response_format: Optional[Dict[str, Any]] = None,
) -> InferenceResult:
    """One non-streaming OpenAI-compatible chat completion over httpx."""
    endpoint = resolve_chat_endpoint(model=model)
    label = endpoint.provider.capitalize()
    url = build_chat_completions_url(endpoint.base_url)
    headers = build_chat_headers(endpoint.api_key)
    payload = build_chat_payload(
        interaction_state,
        provider=endpoint.provider,
        model=endpoint.model,
        stream=False,
        response_format=response_format,
    )
    t0 = time.perf_counter()
    try:
        with httpx.Client(timeout=timeout_s) as client:
            response = client.post(url, headers=headers, json=payload)
    except InferenceError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise InferenceError(str(exc)) from exc

    _raise_for_response(response, label=label)
    try:
        data = response.json()
    except json.JSONDecodeError as exc:
        raise InferenceError(f"{label} returned non-JSON") from exc

    raw_text, finish_reason, input_tokens, output_tokens = _read_chat_choice(data, label=label)
    raw_text = strip_thinking(raw_text)
    if not raw_text.strip():
        raise InferenceError(f"{label} returned empty content")

    latency = round(time.perf_counter() - t0, 4)
    logger.info(
        "inference complete: provider=%s model=%s chars=%s latency_s=%s finish=%s",
        endpoint.provider,
        endpoint.model,
        len(raw_text),
        latency,
        finish_reason,
    )
    return InferenceResult(
        raw_text=raw_text,
        model=endpoint.model,
        finish_reason=finish_reason if isinstance(finish_reason, str) else None,
        input_tokens=input_tokens if isinstance(input_tokens, int) else None,
        output_tokens=output_tokens if isinstance(output_tokens, int) else None,
        latency_s=latency,
    )


def iter_chat_stream_deltas(
    interaction_state: str,
    *,
    timeout_s: float = DEFAULT_TIMEOUT_S,
    model: Optional[str] = None,
    temperature: float = DEFAULT_TEMPERATURE,
    response_format: Optional[Dict[str, Any]] = None,
) -> Iterator[Tuple[str, Optional[str], Dict[str, Any]]]:
    """Yield (delta, finish_reason, usage) from OpenAI-compatible SSE. Reasoning always off."""
    endpoint = resolve_chat_endpoint(model=model)
    label = endpoint.provider.capitalize()
    url = build_chat_completions_url(endpoint.base_url)
    headers = build_chat_headers(endpoint.api_key)
    payload = build_chat_payload(
        interaction_state,
        provider=endpoint.provider,
        model=endpoint.model,
        stream=True,
        temperature=temperature,
        response_format=response_format,
    )
    usage: Dict[str, Any] = {}
    finish_reason: Optional[str] = None
    try:
        with httpx.Client(timeout=timeout_s) as client:
            with client.stream("POST", url, headers=headers, json=payload) as response:
                _raise_for_response(response, label=label)
                for line in response.iter_lines():
                    if not line:
                        continue
                    if line.startswith("data:"):
                        line = line[5:].strip()
                    if not line or line == "[DONE]":
                        if line == "[DONE]":
                            break
                        continue
                    try:
                        chunk = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    u = chunk.get("usage")
                    if isinstance(u, dict):
                        usage = {
                            "input_tokens": u.get("prompt_tokens"),
                            "output_tokens": u.get("completion_tokens"),
                        }
                    choices = chunk.get("choices") or []
                    if not choices:
                        continue
                    choice = choices[0] or {}
                    finish_reason = choice.get("finish_reason") or finish_reason
                    delta = choice.get("delta") or {}
                    content = delta.get("content")
                    if isinstance(content, str) and content:
                        yield content, finish_reason, usage
    except InferenceError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise InferenceError(str(exc)) from exc
    yield "", finish_reason, usage


def infer_decision(
    interaction_state: str,
    *,
    timeout_s: float = DEFAULT_TIMEOUT_S,
) -> InferenceResult:
    """Single chat completion for the configured provider. Returns JSON text; does not validate it."""
    plate = (interaction_state or "").strip()
    if not plate:
        raise InferenceError("interaction state is empty")
    return complete_chat(plate, timeout_s=timeout_s)
