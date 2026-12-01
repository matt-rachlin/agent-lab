"""Verify bfcl_battery routes through the per-model harness when the
subject is harness-registered, and through the raw path otherwise.

Mocks both call paths to assert which one is invoked — the assertion
is structural (which function was called), not semantic (output
correctness), since the eval path is already covered by other tests.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any
from unittest.mock import MagicMock

import pytest

from lab.eval import bfcl_battery
from lab.platform.model_harness import ParsedResponse, ToolCall


@dataclass
class _FakeSettings:
    litellm_url: str = "http://test-proxy:4000"
    pg_dsn: str = "postgresql://nope"
    litellm_key: str = "fake-key"


@pytest.fixture
def patched_calls(monkeypatch: pytest.MonkeyPatch) -> dict[str, MagicMock]:
    """Patch both possible call paths so we can see which one bfcl_battery picks."""
    raw_mock = MagicMock(
        return_value=(
            {
                "choices": [
                    {
                        "message": {
                            "tool_calls": [
                                {
                                    "id": "tc_raw",
                                    "type": "function",
                                    "function": {
                                        "name": "calculate_triangle_area",
                                        "arguments": '{"base": 10, "height": 5}',
                                    },
                                }
                            ],
                        }
                    }
                ]
            },
            42,
        )
    )
    harness_mock = MagicMock(
        return_value=(
            ParsedResponse(
                content="",
                reasoning="",
                tool_calls=(
                    ToolCall(
                        id="tc_harness",
                        name="calculate_triangle_area",
                        arguments='{"base": 10, "height": 5}',
                    ),
                ),
                finish_reason="tool_calls",
                usage={"total_tokens": 100},
            ),
            0.5,
        )
    )
    monkeypatch.setattr(bfcl_battery, "call_litellm_chat", raw_mock)
    monkeypatch.setattr(bfcl_battery, "call_via_harness", harness_mock)
    # grade_bfcl_response is independent — stub it to a deterministic pass so
    # we focus on routing, not grading.
    monkeypatch.setattr(
        bfcl_battery,
        "grade_bfcl_response",
        lambda **_: {"valid": True},
    )
    return {"raw": raw_mock, "harness": harness_mock}


def _task() -> Any:
    return bfcl_battery._Task(
        input="Find area of triangle with base 10, height 5.",
        system="",
        tools=[{"type": "function", "function": {"name": "calculate_triangle_area"}}],
        raw_functions=[],
        ground_truth=[{"calculate_triangle_area": {}}],
        category="simple",
    )


def test_registered_model_uses_harness_path(patched_calls: dict[str, MagicMock]) -> None:
    """glm-5.2-cloud is harness-registered — battery must use call_via_harness."""
    settings = _FakeSettings()
    ast, indep, emitted, infra = bfcl_battery._call(
        settings,
        "fake-key",
        "glm-5.2-cloud",
        _task(),
        seed=1,
        system="",
        tool_choice="required",
    )
    assert patched_calls["harness"].called, "harness path should have been invoked"
    assert not patched_calls["raw"].called, "raw path should NOT have been invoked"
    # Harness mock returns a valid tool call.
    assert ast is True
    assert emitted is True
    assert indep is True
    assert infra is False

    # And the harness was called with the BFCL inputs (not with hardcoded ones).
    kwargs = patched_calls["harness"].call_args.kwargs
    assert kwargs["actor"] == "bfcl_battery"
    assert kwargs["tool_choice"] == "required"
    assert kwargs["tools"][0]["function"]["name"] == "calculate_triangle_area"


def test_unregistered_model_uses_raw_path(patched_calls: dict[str, MagicMock]) -> None:
    """Models without a harness entry must keep using call_litellm_chat."""
    settings = _FakeSettings()
    ast, _indep, emitted, _infra = bfcl_battery._call(
        settings,
        "fake-key",
        "made-up-model-not-registered",
        _task(),
        seed=1,
        system="",
        tool_choice="required",
    )
    assert patched_calls["raw"].called, "raw path should have been invoked"
    assert not patched_calls["harness"].called, "harness path should NOT have been invoked"
    assert ast is True
    assert emitted is True


def test_devstral_thinking_guard_does_not_break_battery(
    patched_calls: dict[str, MagicMock], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The battery never asks for thinking — devstral's fail-fast guard
    should NOT fire here. Sanity that the migration didn't accidentally
    pass thinking=True somewhere."""
    settings = _FakeSettings()
    bfcl_battery._call(
        settings,
        "fake-key",
        "devstral-24b-local",
        _task(),
        seed=1,
        system="",
        tool_choice="required",
    )
    assert patched_calls["harness"].called
    kwargs = patched_calls["harness"].call_args.kwargs
    assert kwargs.get("thinking") is None, (
        f"thinking should be None, got {kwargs.get('thinking')!r}"
    )
