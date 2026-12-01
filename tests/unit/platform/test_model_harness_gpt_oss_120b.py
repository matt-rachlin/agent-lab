"""Tests for the gpt-oss-120b-cloud harness.

Fixtures use real responses captured during the 2026-06-28 surface
probe at scratchpad/gptoss120_probe_out/.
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

NAME = "gpt-oss-120b-cloud"


# ---------- registry ----------


def test_gpt_oss_120b_registered() -> None:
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
    assert cap.has_thinking is True
    # Floor is "low" — model cannot disable reasoning entirely, so
    # thinking_default=False maps to the cheapest effort, not OFF.
    assert cap.thinking_default is False
    assert cap.max_context >= 32_000
    assert cap.safe_max_tokens >= 2048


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
    # No effort param when neither thinking nor reasoning_effort is set —
    # model uses its own baseline.
    assert "reasoning_effort" not in body


def test_build_request_thinking_true_maps_to_high() -> None:
    h = get_harness(NAME)
    body = h.build_request(messages=_messages(), thinking=True)
    assert body["reasoning_effort"] == "high"


def test_build_request_thinking_false_maps_to_low() -> None:
    """False maps to "low" — the floor — because this model can't disable reasoning."""
    h = get_harness(NAME)
    body = h.build_request(messages=_messages(), thinking=False)
    assert body["reasoning_effort"] == "low"


def test_build_request_explicit_reasoning_effort_wins() -> None:
    h = get_harness(NAME)
    body = h.build_request(messages=_messages(), thinking=True, reasoning_effort="medium")
    assert body["reasoning_effort"] == "medium"


def test_build_request_explicit_reasoning_effort_wins_again() -> None:
    """Sanity: passing through Protocol surface still routes model-specific kwarg."""
    h: ModelHarness = get_harness(NAME)
    body = h.build_request(messages=_messages(), reasoning_effort="high")
    assert body["reasoning_effort"] == "high"


@pytest.mark.parametrize("effort", ["low", "medium", "high"])
def test_build_request_reasoning_effort_passthrough(effort: str) -> None:
    h = get_harness(NAME)
    body = h.build_request(messages=_messages(), reasoning_effort=effort)
    assert body["reasoning_effort"] == effort


def test_build_request_rejects_bogus_effort() -> None:
    h = get_harness(NAME)
    with pytest.raises(ValueError, match="reasoning_effort"):
        h.build_request(messages=_messages(), reasoning_effort="ultra")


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


# ---------- parse_response ----------
#
# Fixtures abbreviated from real probe responses
# (scratchpad/gptoss120_probe_out/).


# Captured from 01_baseline_no_effort.json: baseline tool call,
# reasoning_content nonempty.
_FIXTURE_TOOL_CALL_WITH_REASONING: dict[str, object] = {
    "id": "chatcmpl-001",
    "model": "gpt-oss-120b-cloud",
    "choices": [
        {
            "finish_reason": "tool_calls",
            "index": 0,
            "message": {
                "role": "assistant",
                "content": "",
                "reasoning_content": (
                    "We need to compute area: (base*height)/2 = 10*5/2 = 25. "
                    "Use function calculate_triangle_area."
                ),
                "tool_calls": [
                    {
                        "id": "call_g120_001",
                        "type": "function",
                        "function": {
                            "name": "calculate_triangle_area",
                            "arguments": '{"base": 10, "height": 5, "unit": "units"}',
                        },
                    }
                ],
            },
        }
    ],
    "usage": {"completion_tokens": 72, "prompt_tokens": 173, "total_tokens": 245},
}


# Captured from 05_effort_high.json: high effort produced prose content
# AND no tool call (model chose to explain instead).
_FIXTURE_HIGH_EFFORT_PROSE: dict[str, object] = {
    "id": "chatcmpl-002",
    "model": "gpt-oss-120b-cloud",
    "choices": [
        {
            "finish_reason": "stop",
            "index": 0,
            "message": {
                "role": "assistant",
                "content": "The area of the triangle is 25 square units (A = 1/2 * base * height = 1/2 * 10 * 5).",
                "reasoning_content": "User asks for area. base 10 height 5. Formula 1/2*b*h=25. Provide answer in prose with the formula.",
            },
        }
    ],
    "usage": {"completion_tokens": 274, "prompt_tokens": 173, "total_tokens": 447},
}


def test_parse_tool_call_with_reasoning() -> None:
    h = get_harness(NAME)
    p = h.parse_response(_FIXTURE_TOOL_CALL_WITH_REASONING)
    assert isinstance(p, ParsedResponse)
    assert p.content == ""
    assert p.reasoning.startswith("We need to compute")
    assert len(p.tool_calls) == 1
    tc = p.tool_calls[0]
    assert isinstance(tc, ToolCall)
    assert tc.name == "calculate_triangle_area"
    assert '"base": 10' in tc.arguments
    assert tc.id == "call_g120_001"
    assert p.finish_reason == "tool_calls"
    assert p.usage["total_tokens"] == 245


def test_parse_high_effort_prose_no_tool() -> None:
    """At effort=high the model sometimes prefers prose over a tool call."""
    h = get_harness(NAME)
    p = h.parse_response(_FIXTURE_HIGH_EFFORT_PROSE)
    assert "25" in p.content
    assert p.reasoning
    assert p.tool_calls == ()
    assert p.finish_reason == "stop"


def test_parse_empty_response_safe() -> None:
    h = get_harness(NAME)
    p = h.parse_response({"choices": [], "usage": {}})
    assert p.content == ""
    assert p.reasoning == ""
    assert p.tool_calls == ()
    assert p.finish_reason == ""
    assert p.usage == {}
