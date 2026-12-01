"""Tests for the devstral-24b-local harness.

Fixtures use real responses captured during the 2026-06-28 probe at
scratchpad/devstral_probe_out/.
"""

from __future__ import annotations

import pytest

from lab.platform.model_harness import (
    ModelCapabilities,
    ModelHarness,
    ParsedResponse,
    ToolCall,
    get_harness,
    list_harnesses,
)

NAME = "devstral-24b-local"


# ---------- registry ----------


def test_devstral_registered() -> None:
    assert NAME in list_harnesses()


def test_get_harness_returns_protocol_conformant() -> None:
    h = get_harness(NAME)
    assert isinstance(h, ModelHarness)
    assert h.name == NAME
    assert isinstance(h.capabilities, ModelCapabilities)


# ---------- capabilities ----------


def test_capabilities_match_probe() -> None:
    cap = get_harness(NAME).capabilities
    assert cap.has_native_tools is True
    assert cap.has_thinking is False
    # Local — no per-call cost
    assert cap.cost_per_m_input_usd == 0.0
    assert cap.cost_per_m_output_usd == 0.0


# ---------- build_request ----------


def _messages() -> list[dict[str, str]]:
    return [{"role": "user", "content": "ping"}]


def test_build_request_basic_shape() -> None:
    h = get_harness(NAME)
    body = h.build_request(messages=_messages())
    assert body["model"] == NAME
    assert body["messages"] == _messages()
    assert body["temperature"] == 0.0
    assert body["max_tokens"] == h.capabilities.safe_max_tokens
    # NO thinking-related fields — devstral has no such surface.
    assert "extra_body" not in body
    assert "reasoning_effort" not in body
    assert "think" not in body


def test_build_request_thinking_true_raises() -> None:
    """Fail fast — Ollama would 500; harness tells caller WHY first."""
    h = get_harness(NAME)
    with pytest.raises(ValueError, match="no thinking surface"):
        h.build_request(messages=_messages(), thinking=True)


def test_build_request_thinking_false_is_ok() -> None:
    """thinking=False matches the model's reality — no error."""
    h = get_harness(NAME)
    body = h.build_request(messages=_messages(), thinking=False)
    # No thinking-related fields end up in the body either way.
    assert "extra_body" not in body
    assert "reasoning_effort" not in body


def test_build_request_thinking_none_default_is_ok() -> None:
    """thinking=None (default) is fine — caller didn't ask for anything."""
    h = get_harness(NAME)
    body = h.build_request(messages=_messages())
    assert "extra_body" not in body


def test_build_request_tools_passthrough() -> None:
    h = get_harness(NAME)
    tools = [
        {
            "type": "function",
            "function": {
                "name": "calculate_triangle_area",
                "description": "Calculate area",
                "parameters": {
                    "type": "object",
                    "properties": {"base": {"type": "integer"}, "height": {"type": "integer"}},
                    "required": ["base", "height"],
                },
            },
        }
    ]
    body = h.build_request(messages=_messages(), tools=tools, tool_choice="required")
    assert body["tools"] == tools
    assert body["tool_choice"] == "required"


def test_build_request_max_tokens_override() -> None:
    h = get_harness(NAME)
    body = h.build_request(messages=_messages(), max_tokens=128)
    assert body["max_tokens"] == 128


def test_build_request_seed_passthrough() -> None:
    h = get_harness(NAME)
    body = h.build_request(messages=_messages(), seed=42)
    assert body["seed"] == 42


def test_build_request_rejects_unknown_model_specific_kwargs() -> None:
    h = get_harness(NAME)
    with pytest.raises(TypeError, match="unknown model-specific kwargs"):
        h.build_request(messages=_messages(), reasoning_effort="high")


# ---------- parse_response ----------
#
# Fixtures from scratchpad/devstral_probe_out/ — devstral never emits
# a reasoning_content field, so the parser should always set
# ParsedResponse.reasoning = "".


# Captured from 02_baseline_with_tools.json.
_FIXTURE_TOOL_CALL: dict[str, object] = {
    "id": "chatcmpl-dev-001",
    "model": "devstral-24b-local",
    "choices": [
        {
            "finish_reason": "tool_calls",
            "index": 0,
            "message": {
                "role": "assistant",
                "content": "",
                "tool_calls": [
                    {
                        "id": "call_dev_001",
                        "type": "function",
                        "function": {
                            "name": "calculate_triangle_area",
                            "arguments": '{"base": 10, "height": 5}',
                        },
                    }
                ],
            },
        }
    ],
    "usage": {"completion_tokens": 23, "prompt_tokens": 1334, "total_tokens": 1357},
}


# Captured from 07_code_question.json.
_FIXTURE_CODE_PROSE: dict[str, object] = {
    "id": "chatcmpl-dev-002",
    "model": "devstral-24b-local",
    "choices": [
        {
            "finish_reason": "stop",
            "index": 0,
            "message": {
                "role": "assistant",
                "content": "Sure! Here's a one-line Python function that reverses a string:\n\n```python\nreverse_string = lambda s: s[::-1]\n```",
            },
        }
    ],
    "usage": {"completion_tokens": 60, "prompt_tokens": 1237, "total_tokens": 1297},
}


def test_parse_tool_call() -> None:
    h = get_harness(NAME)
    p = h.parse_response(_FIXTURE_TOOL_CALL)
    assert isinstance(p, ParsedResponse)
    assert p.content == ""
    assert p.reasoning == ""  # devstral never populates this
    assert len(p.tool_calls) == 1
    tc = p.tool_calls[0]
    assert isinstance(tc, ToolCall)
    assert tc.name == "calculate_triangle_area"
    assert '"base": 10' in tc.arguments
    assert p.finish_reason == "tool_calls"
    assert p.usage["total_tokens"] == 1357


def test_parse_prose_response() -> None:
    h = get_harness(NAME)
    p = h.parse_response(_FIXTURE_CODE_PROSE)
    assert "lambda" in p.content
    assert p.reasoning == ""
    assert p.tool_calls == ()
    assert p.finish_reason == "stop"


def test_parse_even_if_reasoning_content_somehow_present() -> None:
    """Defensive: if a future devstral build leaks reasoning_content,
    the harness still returns empty per its current contract."""
    h = get_harness(NAME)
    p = h.parse_response(
        {
            "choices": [
                {
                    "finish_reason": "stop",
                    "message": {
                        "role": "assistant",
                        "content": "ok",
                        "reasoning_content": "should be ignored by this harness",
                    },
                }
            ],
            "usage": {},
        }
    )
    assert p.content == "ok"
    assert p.reasoning == ""  # devstral parser always ignores it


def test_parse_empty_response_safe() -> None:
    h = get_harness(NAME)
    p = h.parse_response({"choices": [], "usage": {}})
    assert p.content == ""
    assert p.reasoning == ""
    assert p.tool_calls == ()
    assert p.finish_reason == ""
