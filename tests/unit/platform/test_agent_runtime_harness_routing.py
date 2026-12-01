"""Tests for ADR-051 harness routing inside lab.platform.agent_runtime.

Validates that `_agent_turn_lm_call`:

- Routes through `call_via_harness` whenever the model has a registered
  harness — INCLUDING when `call_extra` carries wire-level passthrough
  keys (num_ctx, vendor options), which now ride `extra_body` on the
  audited harness path instead of forcing the fallback.
- Falls back to the audited `lab_chat_completion` wrapper (module alias
  `call_litellm_chat`) only for unregistered (non-harness) models.
- Gates thinking on the harness's capabilities, so a no-thinking model
  stays on the audited path rather than dropping to the fallback.
- Lets a genuine harness error PROPAGATE instead of silently rerouting.
- Translates `call_extra["think"] = "high"` to `reasoning_effort="high"`.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any
from unittest.mock import MagicMock

import pytest

from lab.platform import agent_runtime
from lab.platform.model_harness import ParsedResponse, ToolCall


@dataclass
class _FakeSettings:
    litellm_url: str = "http://test-proxy:4000"


@pytest.fixture
def patched_calls(monkeypatch: pytest.MonkeyPatch) -> dict[str, MagicMock]:
    raw_mock = MagicMock(
        return_value=(
            {
                "choices": [
                    {
                        "finish_reason": "stop",
                        "message": {
                            "role": "assistant",
                            "content": "raw response",
                            "tool_calls": [],
                        },
                    }
                ],
                "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
            },
            17,
        )
    )
    harness_mock = MagicMock(
        return_value=(
            ParsedResponse(
                content="harness response",
                reasoning="",
                tool_calls=(ToolCall(id="tc1", name="tool_a", arguments='{"x": 1}'),),
                finish_reason="tool_calls",
                usage={"prompt_tokens": 5, "completion_tokens": 3, "total_tokens": 8},
            ),
            0.123,
        )
    )
    monkeypatch.setattr(agent_runtime, "call_litellm_chat", raw_mock)
    monkeypatch.setattr(agent_runtime, "call_via_harness", harness_mock)
    return {"raw": raw_mock, "harness": harness_mock}


def _call(
    model: str,
    call_extra: dict[str, Any],
) -> tuple[dict[str, Any], int]:
    # _FakeSettings is structurally what the runtime reads from Settings
    # (only litellm_url is accessed); mypy needs the explicit cast.
    return agent_runtime._agent_turn_lm_call(
        settings=_FakeSettings(),  # type: ignore[arg-type]
        litellm_key="fake-key",
        model=model,
        messages=[{"role": "user", "content": "hi"}],
        schemas=[{"type": "function", "function": {"name": "tool_a"}}],
        call_extra=call_extra,
        timeout=60,
        actor="test",
    )


def test_registered_model_with_default_extra_uses_harness(
    patched_calls: dict[str, MagicMock],
) -> None:
    resp, latency_ms = _call("glm-5.2-cloud", {"think": False})
    assert patched_calls["harness"].called
    assert not patched_calls["raw"].called
    # The conversion adapter turns ParsedResponse back into OpenAI shape.
    msg = resp["choices"][0]["message"]
    assert msg["content"] == "harness response"
    assert msg["tool_calls"][0]["function"]["name"] == "tool_a"
    assert resp["choices"][0]["finish_reason"] == "tool_calls"
    assert resp["usage"]["total_tokens"] == 8
    assert latency_ms == 123  # 0.123s * 1000

    # Verify the harness was called with thinking=False (translated from
    # call_extra["think"]=False).
    kwargs = patched_calls["harness"].call_args.kwargs
    assert kwargs["thinking"] is False
    assert kwargs["tools"][0]["function"]["name"] == "tool_a"
    assert kwargs["tool_choice"] == "auto"


def test_unregistered_model_uses_raw_path(patched_calls: dict[str, MagicMock]) -> None:
    resp, _ = _call("made-up-model-no-harness", {"think": False})
    assert patched_calls["raw"].called
    assert not patched_calls["harness"].called
    assert resp["choices"][0]["message"]["content"] == "raw response"


def test_num_ctx_rides_harness_extra_body(
    patched_calls: dict[str, MagicMock],
) -> None:
    """num_ctx (a wire-level passthrough) now rides the AUDITED harness path
    via ``call_via_harness(extra_body=...)`` — it must NOT drop to the
    fallback anymore (2026-07-10 review, Observability #2: the common
    num_ctx agent case was bypassing the audit)."""
    _call("glm-5.2-cloud", {"think": False, "num_ctx": 8192})
    assert patched_calls["harness"].called
    assert not patched_calls["raw"].called
    kwargs = patched_calls["harness"].call_args.kwargs
    assert kwargs["extra_body"] == {"num_ctx": 8192}
    # The harness-semantic knob is still translated separately.
    assert kwargs["thinking"] is False


def test_think_high_routes_to_reasoning_effort(patched_calls: dict[str, MagicMock]) -> None:
    """call_extra["think"]="high" → harness.build_request(reasoning_effort="high")."""
    _call("glm-5.2-cloud", {"think": "high"})
    assert patched_calls["harness"].called
    kwargs = patched_calls["harness"].call_args.kwargs
    assert kwargs.get("reasoning_effort") == "high"
    assert "thinking" not in kwargs


def test_no_thinking_model_stays_on_audited_harness_path(
    patched_calls: dict[str, MagicMock],
) -> None:
    """A model without a thinking surface (devstral) asked for think=True no
    longer forces the un-audited fallback. Instead we simply DON'T request
    thinking (capability-gated) and route through the audited harness path.
    """
    _call("devstral-24b-local", {"think": True})
    assert patched_calls["harness"].called
    assert not patched_calls["raw"].called
    kwargs = patched_calls["harness"].call_args.kwargs
    # Thinking was gated off (devstral has no thinking surface), so neither
    # knob is forwarded to the harness.
    assert "thinking" not in kwargs
    assert "reasoning_effort" not in kwargs


def test_genuine_harness_error_propagates_not_silently_rerouted(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A genuine harness failure must SURFACE, not silently reroute to the
    fallback (2026-07-10 review: the old broad ``except (TypeError, ValueError)``
    masked real harness bugs). The raw fallback must never be reached."""
    raw_mock = MagicMock(
        return_value=(
            {
                "choices": [
                    {"finish_reason": "stop", "message": {"role": "assistant", "content": "raw"}}
                ],
                "usage": {},
            },
            10,
        )
    )
    failing_harness_mock = MagicMock(side_effect=ValueError("harness build bug"))
    monkeypatch.setattr(agent_runtime, "call_litellm_chat", raw_mock)
    monkeypatch.setattr(agent_runtime, "call_via_harness", failing_harness_mock)

    with pytest.raises(ValueError, match="harness build bug"):
        _call("glm-5.2-cloud", {"think": True})
    assert failing_harness_mock.called
    assert not raw_mock.called  # no silent reroute


def test_parsed_response_to_openai_dict_full_shape() -> None:
    parsed = ParsedResponse(
        content="hello",
        reasoning="thinking",
        tool_calls=(
            ToolCall(id="a", name="f", arguments='{"k": 1}'),
            ToolCall(id="b", name="g", arguments="{}"),
        ),
        finish_reason="tool_calls",
        usage={"total_tokens": 42},
    )
    d = agent_runtime._parsed_response_to_openai_dict(parsed)
    msg = d["choices"][0]["message"]
    assert msg["role"] == "assistant"
    assert msg["content"] == "hello"
    assert len(msg["tool_calls"]) == 2
    assert msg["tool_calls"][0]["function"]["name"] == "f"
    assert d["choices"][0]["finish_reason"] == "tool_calls"
    assert d["usage"]["total_tokens"] == 42


def test_parsed_response_with_no_content_or_tools_still_shapes() -> None:
    parsed = ParsedResponse(
        content="",
        reasoning="",
        tool_calls=(),
        finish_reason="",
        usage={},
    )
    d = agent_runtime._parsed_response_to_openai_dict(parsed)
    msg = d["choices"][0]["message"]
    assert msg["role"] == "assistant"
    assert "content" not in msg  # omitted when empty
    assert "tool_calls" not in msg  # omitted when empty
    assert d["choices"][0]["finish_reason"] == "stop"  # default
