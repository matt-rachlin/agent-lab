"""Shared LiteLLM proxy client.

Single source of truth for the request shape we send to the LiteLLM proxy
(OpenAI-compatible `/v1/chat/completions`). The single-turn sweep runner and
the multi-turn agent solver both go through this so we keep their request
shapes from drifting apart.

The function returns the raw response JSON plus the wall-clock latency in
milliseconds. Callers parse the response themselves — agent loops need the
`tool_calls` field that single-turn callers ignore.

For a harness-aware variant that handles per-model decoding-surface knobs
(thinking control, reasoning effort, response_format quirks), see
:func:`lab.platform.litellm_client.call_via_harness`. New code touching
models with registered harnesses should prefer that path.
"""

from __future__ import annotations

from typing import Any, Protocol

from lab.platform.litellm_client import lab_chat_completion


class _SettingsLike(Protocol):
    litellm_url: str


def call_litellm_chat(
    *,
    settings: _SettingsLike,
    litellm_key: str,
    model: str,
    messages: list[dict[str, Any]],
    temperature: float = 0.0,
    top_p: float = 1.0,
    max_tokens: int | None = None,
    tools: list[dict[str, Any]] | None = None,
    tool_choice: str | dict[str, Any] | None = None,
    extra: dict[str, Any] | None = None,
    timeout: int = 600,
    actor: str = "core-llm",
    purpose: str = "legacy",
) -> tuple[dict[str, Any], int]:
    """POST to the LiteLLM proxy's `/v1/chat/completions` via the audited chokepoint.

    Returns `(response_json, latency_ms)`. `extra` is forwarded into the body
    verbatim — useful for backend knobs like Ollama's `think: false` — but
    `system_prompt` is dropped because it is consumed locally by the
    message-building precedence rules.
    """

    data, latency_ms = lab_chat_completion(
        model=model,
        messages=messages,
        actor=actor,
        purpose=purpose,
        temperature=temperature,
        top_p=top_p,
        max_tokens=max_tokens,
        tools=tools,
        tool_choice=tool_choice,
        extra=extra,
        timeout_sec=timeout,
        url=settings.litellm_url,
        api_key=litellm_key,
    )
    return data, latency_ms


__all__ = ["call_litellm_chat"]
