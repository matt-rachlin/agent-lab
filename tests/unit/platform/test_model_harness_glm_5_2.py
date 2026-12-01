"""Tests for the glm-5.2-cloud harness.

Fixtures use real responses captured on 2026-06-28 during the surface
probe at scratchpad/glm52_probe_out/, so the parser is exercised
against actual API shapes, not synthetic ones.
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

# ---------- registry ----------


def test_glm52_registered() -> None:
    assert "glm-5.2-cloud" in list_harnesses()


def test_get_harness_returns_protocol_conformant() -> None:
    h = get_harness("glm-5.2-cloud")
    assert isinstance(h, ModelHarness)
    assert h.name == "glm-5.2-cloud"
    assert isinstance(h.capabilities, ModelCapabilities)


def test_get_unknown_harness_raises() -> None:
    with pytest.raises(KeyError, match="no harness registered"):
        get_harness("not-a-real-model")


# ---------- capabilities ----------


def test_capabilities_match_probe() -> None:
    cap = get_harness("glm-5.2-cloud").capabilities
    assert cap.has_native_tools is True
    assert cap.has_thinking is True
    # thinking_default MUST stay False: keeps the model usable on small
    # max_tokens budgets without callers learning the PONG-empty trap.
    assert cap.thinking_default is False
    assert cap.max_context == 1_000_000
    assert cap.safe_max_tokens >= 2048
    assert cap.max_output_tokens == 131_072
    assert cap.has_json_mode is True
    assert cap.has_streaming is True
    assert cap.has_vision is False
    assert cap.is_agent_optimized is True
    assert cap.cost_per_m_input_usd > 0
    assert cap.cost_per_m_output_usd > 0


# ---------- build_request ----------


def _messages() -> list[dict[str, str]]:
    return [{"role": "user", "content": "ping"}]


def test_build_request_basic_shape() -> None:
    h = get_harness("glm-5.2-cloud")
    body = h.build_request(messages=_messages())
    assert body["model"] == "glm-5.2-cloud"
    assert body["messages"] == _messages()
    assert body["temperature"] == 0.0
    assert body["max_tokens"] == h.capabilities.safe_max_tokens


def test_build_request_thinking_default_off() -> None:
    h = get_harness("glm-5.2-cloud")
    body = h.build_request(messages=_messages())
    assert body["extra_body"] == {"think": False}


def test_build_request_thinking_explicit_on() -> None:
    h = get_harness("glm-5.2-cloud")
    body = h.build_request(messages=_messages(), thinking=True)
    assert body["extra_body"] == {"think": True}


def test_build_request_thinking_explicit_off() -> None:
    h = get_harness("glm-5.2-cloud")
    body = h.build_request(messages=_messages(), thinking=False)
    assert body["extra_body"] == {"think": False}


def test_build_request_reasoning_effort_high_maps_to_think_high() -> None:
    """glm-5.2 mirrors gpt-oss's reasoning_effort kwarg; "high" routes to think="high"."""
    h = get_harness("glm-5.2-cloud")
    body = h.build_request(messages=_messages(), reasoning_effort="high")
    assert body["extra_body"] == {"think": "high"}


@pytest.mark.parametrize("effort", ["low", "medium"])
def test_build_request_reasoning_effort_low_medium_maps_to_think_true(effort: str) -> None:
    """GLM has no low/medium tier per the Ollama card — both route to think=True."""
    h = get_harness("glm-5.2-cloud")
    body = h.build_request(messages=_messages(), reasoning_effort=effort)
    assert body["extra_body"] == {"think": True}


def test_build_request_reasoning_effort_wins_over_thinking() -> None:
    h = get_harness("glm-5.2-cloud")
    body = h.build_request(messages=_messages(), thinking=False, reasoning_effort="high")
    assert body["extra_body"] == {"think": "high"}


def test_build_request_rejects_bogus_reasoning_effort() -> None:
    h = get_harness("glm-5.2-cloud")
    with pytest.raises(ValueError, match="reasoning_effort"):
        h.build_request(messages=_messages(), reasoning_effort="ultra")


def test_build_request_rejects_unknown_model_specific_kwargs() -> None:
    h = get_harness("glm-5.2-cloud")
    with pytest.raises(TypeError, match="unknown model-specific kwargs"):
        h.build_request(messages=_messages(), nonsense_param=True)


def test_build_request_reasoning_effort_max_maps_to_think_high() -> None:
    """'max' is the documented top tier; on Ollama path it routes via think='high'."""
    h = get_harness("glm-5.2-cloud")
    body = h.build_request(messages=_messages(), reasoning_effort="max")
    assert body["extra_body"] == {"think": "high"}


def test_build_request_response_format_passthrough() -> None:
    h = get_harness("glm-5.2-cloud")
    rf = {"type": "json_object"}
    body = h.build_request(messages=_messages(), response_format=rf)
    assert body["response_format"] == rf


def test_build_request_response_format_omitted_when_none() -> None:
    h = get_harness("glm-5.2-cloud")
    body = h.build_request(messages=_messages())
    assert "response_format" not in body


# ---------- strip_json_fence ----------


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ('```json\n{"a": 1}\n```', '{"a": 1}'),
        ('```JSON\n{"a": 1}\n```', '{"a": 1}'),
        ('```\n{"a": 1}\n```', '{"a": 1}'),
        ('{"a": 1}', '{"a": 1}'),  # already clean — idempotent
        ('  ```json\n{"a": 1}\n```  ', '{"a": 1}'),  # whitespace
    ],
)
def test_strip_json_fence_variants(raw: str, expected: str) -> None:
    from lab.platform.model_harness import strip_json_fence

    assert strip_json_fence(raw) == expected


def test_build_request_tools_passthrough() -> None:
    h = get_harness("glm-5.2-cloud")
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
    h = get_harness("glm-5.2-cloud")
    body = h.build_request(messages=_messages(), max_tokens=128)
    assert body["max_tokens"] == 128


def test_build_request_seed_passthrough() -> None:
    h = get_harness("glm-5.2-cloud")
    body = h.build_request(messages=_messages(), seed=42)
    assert body["seed"] == 42


def test_build_request_seed_omitted_when_none() -> None:
    h = get_harness("glm-5.2-cloud")
    body = h.build_request(messages=_messages())
    assert "seed" not in body


# ---------- parse_response ----------
#
# Fixtures below are abbreviated forms of the real responses captured
# during the 2026-06-28 surface probe (scratchpad/glm52_probe_out/).


# Captured from 03_effort_low.json — tool-call cell, thinking on by
# default for that probe (reasoning_content nonempty, content empty).
_FIXTURE_TOOL_CALL_WITH_REASONING: dict[str, object] = {
    "id": "chatcmpl-abc",
    "model": "glm-5.2-cloud",
    "choices": [
        {
            "finish_reason": "tool_calls",
            "index": 0,
            "message": {
                "role": "assistant",
                "content": "",
                "reasoning_content": "User wants area. base=10 height=5. Call the function.",
                "tool_calls": [
                    {
                        "id": "call_001",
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
    "usage": {"completion_tokens": 38, "prompt_tokens": 242, "total_tokens": 280},
}


# Captured from 02_no_tools_pong.json — no tools, both fields populated.
_FIXTURE_CONTENT_AND_REASONING: dict[str, object] = {
    "id": "chatcmpl-def",
    "model": "glm-5.2-cloud",
    "choices": [
        {
            "finish_reason": "stop",
            "index": 0,
            "message": {
                "role": "assistant",
                "content": "PONG",
                "reasoning_content": "User wants the exact word PONG. Return PONG only.",
            },
        }
    ],
    "usage": {"completion_tokens": 84, "prompt_tokens": 23, "total_tokens": 107},
}


# Captured from 06_effort_max.json — content-only path (no reasoning_content).
_FIXTURE_CONTENT_ONLY: dict[str, object] = {
    "id": "chatcmpl-ghi",
    "model": "glm-5.2-cloud",
    "choices": [
        {
            "finish_reason": "tool_calls",
            "index": 0,
            "message": {
                "role": "assistant",
                "content": "I'll compute the triangle area for you.",
                "tool_calls": [
                    {
                        "id": "call_002",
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
    "usage": {"completion_tokens": 31, "prompt_tokens": 236, "total_tokens": 267},
}


def test_parse_tool_call_with_reasoning() -> None:
    h = get_harness("glm-5.2-cloud")
    p = h.parse_response(_FIXTURE_TOOL_CALL_WITH_REASONING)
    assert isinstance(p, ParsedResponse)
    assert p.content == ""
    assert p.reasoning.startswith("User wants area")
    assert len(p.tool_calls) == 1
    tc = p.tool_calls[0]
    assert isinstance(tc, ToolCall)
    assert tc.name == "calculate_triangle_area"
    assert tc.arguments == '{"base": 10, "height": 5}'
    assert tc.id == "call_001"
    assert p.finish_reason == "tool_calls"
    assert p.usage["total_tokens"] == 280


def test_parse_content_and_reasoning_both_populated() -> None:
    h = get_harness("glm-5.2-cloud")
    p = h.parse_response(_FIXTURE_CONTENT_AND_REASONING)
    assert p.content == "PONG"
    assert "PONG" in p.reasoning
    assert p.tool_calls == ()
    assert p.finish_reason == "stop"


def test_parse_content_only_no_reasoning_field() -> None:
    h = get_harness("glm-5.2-cloud")
    p = h.parse_response(_FIXTURE_CONTENT_ONLY)
    assert p.content.startswith("I'll compute")
    assert p.reasoning == ""  # never None — empty string when absent
    assert len(p.tool_calls) == 1


def test_parse_empty_response_safe() -> None:
    h = get_harness("glm-5.2-cloud")
    p = h.parse_response({"choices": [], "usage": {}})
    assert p.content == ""
    assert p.reasoning == ""
    assert p.tool_calls == ()
    assert p.finish_reason == ""
    assert p.usage == {}


def test_parse_missing_message_safe() -> None:
    h = get_harness("glm-5.2-cloud")
    p = h.parse_response({"choices": [{"finish_reason": "stop"}], "usage": {}})
    assert p.content == ""
    assert p.reasoning == ""
    assert p.tool_calls == ()
    assert p.finish_reason == "stop"
