"""Tests for the llama-3.3-70b-q4-local harness.

Fixtures use real responses captured during the 2026-06-28 probe at
scratchpad/llama70b_probe_out/.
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

NAME = "llama-3.3-70b-q4-local"


# ---------- registry ----------


def test_llama33_registered() -> None:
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
    # 8192 is the llama-swap --ctx-size, NOT Llama's native 128K.
    # If the llama-swap config changes, update this expectation.
    assert cap.max_context == 8_192
    assert cap.max_output_tokens == 8_192
    # Local — no API cost.
    assert cap.cost_per_m_input_usd == 0.0
    assert cap.cost_per_m_output_usd == 0.0
    # No native JSON mode on Llama 3.3.
    assert cap.has_json_mode is False
    assert cap.is_agent_optimized is False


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
    # NO thinking-related fields — Llama has no such surface.
    assert "extra_body" not in body
    assert "reasoning_effort" not in body
    assert "think" not in body


def test_build_request_thinking_true_raises() -> None:
    """Fail loud on silent-drop — llama.cpp would silently accept and
    do nothing, which is exactly the F-037 trap."""
    h = get_harness(NAME)
    with pytest.raises(ValueError, match="no thinking surface"):
        h.build_request(messages=_messages(), thinking=True)


def test_build_request_thinking_false_is_ok() -> None:
    h = get_harness(NAME)
    body = h.build_request(messages=_messages(), thinking=False)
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
# Fixtures from scratchpad/llama70b_probe_out/ — Llama never emits
# reasoning_content.


# Captured from 01_baseline_with_tools.json.
_FIXTURE_TOOL_CALL: dict[str, object] = {
    "id": "chatcmpl-llama-001",
    "model": "llama-3.3-70b-q4-local",
    "choices": [
        {
            "finish_reason": "tool_calls",
            "index": 0,
            "message": {
                "role": "assistant",
                "content": "",
                "tool_calls": [
                    {
                        "id": "call_llama_001",
                        "type": "function",
                        "function": {
                            "name": "calculate_triangle_area",
                            "arguments": '{"base":10,"height":5}',
                        },
                    }
                ],
            },
        }
    ],
    "usage": {"completion_tokens": 30, "prompt_tokens": 231, "total_tokens": 261},
}


# Captured from 03_no_tools_simple.json.
_FIXTURE_CODE_RESPONSE: dict[str, object] = {
    "id": "chatcmpl-llama-002",
    "model": "llama-3.3-70b-q4-local",
    "choices": [
        {
            "finish_reason": "stop",
            "index": 0,
            "message": {
                "role": "assistant",
                "content": "def calculate_triangle_area(base, height):\n    area = (base * height) / 2\n    return area",
            },
        }
    ],
    "usage": {"completion_tokens": 95, "prompt_tokens": 63, "total_tokens": 158},
}


def test_parse_tool_call() -> None:
    h = get_harness(NAME)
    p = h.parse_response(_FIXTURE_TOOL_CALL)
    assert isinstance(p, ParsedResponse)
    assert p.content == ""
    assert p.reasoning == ""  # llama never populates this
    assert len(p.tool_calls) == 1
    tc = p.tool_calls[0]
    assert isinstance(tc, ToolCall)
    assert tc.name == "calculate_triangle_area"
    assert '"base":10' in tc.arguments
    assert p.finish_reason == "tool_calls"
    assert p.usage["total_tokens"] == 261


def test_parse_text_response() -> None:
    h = get_harness(NAME)
    p = h.parse_response(_FIXTURE_CODE_RESPONSE)
    assert "calculate_triangle_area" in p.content
    assert p.reasoning == ""
    assert p.tool_calls == ()
    assert p.finish_reason == "stop"


def test_parse_ignores_reasoning_content_even_if_present() -> None:
    """Defensive: if a future Llama build leaks reasoning_content,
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
                        "reasoning_content": "should be ignored",
                    },
                }
            ],
            "usage": {},
        }
    )
    assert p.content == "ok"
    assert p.reasoning == ""
