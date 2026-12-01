"""E2E integration: gpt-oss-120b-cloud harness against the live proxy."""

from __future__ import annotations

import json
import os
from typing import Any

import httpx
import pytest

from lab.core.settings import get_settings
from lab.platform.litellm_client import lab_completion
from lab.platform.model_harness import get_harness

pytestmark = pytest.mark.integration

MODEL = "gpt-oss-120b-cloud"


def _litellm_up() -> bool:
    try:
        r = httpx.get(get_settings().litellm_url.rstrip("/") + "/health/liveliness", timeout=1.5)
        return r.status_code < 500
    except Exception:
        return False


_SKIP = pytest.mark.skipif(
    not _litellm_up() or not os.environ.get("LAB_LITELLM_KEY"),
    reason="LiteLLM not reachable on :4000 or LAB_LITELLM_KEY not set",
)


def _bfcl_simple_0_tool() -> dict[str, Any]:
    return {
        "type": "function",
        "function": {
            "name": "calculate_triangle_area",
            "description": "Calculate the area of a triangle given its base and height.",
            "parameters": {
                "type": "object",
                "properties": {
                    "base": {"type": "integer"},
                    "height": {"type": "integer"},
                    "unit": {"type": "string"},
                },
                "required": ["base", "height"],
            },
        },
    }


def _fire(body: dict[str, Any]) -> dict[str, Any]:
    model = str(body["model"])
    messages = body["messages"]
    assert isinstance(messages, list)
    extra_keys = {
        k: v
        for k, v in body.items()
        if k not in {"model", "messages", "temperature", "max_tokens", "seed"}
    }
    return lab_completion(
        model=model,
        messages=messages,
        actor="test:model_harness_gpt_oss_120b_e2e",
        purpose="harness e2e validation",
        temperature=float(body.get("temperature", 0.0)),
        max_tokens=int(body.get("max_tokens", 4096)),
        extra_body=extra_keys,
    )


@_SKIP
def test_e2e_tool_call_or_correct_prose() -> None:
    """gpt-oss-120b at baseline effort *usually* calls the tool, but
    sometimes answers in correct prose instead — observed
    2026-06-28 even with ``tool_choice="required"``. This test
    accepts EITHER as long as the answer (25) is right somewhere.

    The probe captured at scratchpad/gptoss120_probe_out/ shows the
    tool-call path at low effort; in repeated proxy calls we've seen
    the prose path leak through even with ``required``. Treat that
    as a known model-behavior quirk, not a harness bug.
    """
    h = get_harness(MODEL)
    body = h.build_request(
        messages=[
            {
                "role": "user",
                "content": "Find the area of a triangle with a base of 10 units and height of 5 units.",
            }
        ],
        tools=[_bfcl_simple_0_tool()],
        tool_choice="required",
        reasoning_effort="low",
        max_tokens=1024,
    )
    raw = _fire(body)
    parsed = h.parse_response(raw)
    if parsed.tool_calls:
        tc = parsed.tool_calls[0]
        assert tc.name == "calculate_triangle_area"
        args = json.loads(tc.arguments)
        assert args.get("base") == 10
        assert args.get("height") == 5
    else:
        # Prose path — answer must still be correct.
        assert "25" in parsed.content, f"expected 25 in prose, got {parsed.content!r}"


@_SKIP
def test_e2e_reasoning_effort_low_keeps_short_reasoning() -> None:
    """reasoning_effort=low → reasoning present but small."""
    h = get_harness(MODEL)
    body = h.build_request(
        messages=[{"role": "user", "content": "What is 7*8? Just the number."}],
        reasoning_effort="low",
        max_tokens=512,
    )
    raw = _fire(body)
    parsed = h.parse_response(raw)
    # Reasoning is present (model can't disable it) — but should be modest.
    assert "56" in parsed.content
    # The 2026-06-28 probe showed ~71 reasoning_chars at low; allow 4x headroom.
    assert len(parsed.reasoning) < 4 * 71 + 200, (
        f"reasoning unexpectedly long at low effort: {len(parsed.reasoning)} chars"
    )


@_SKIP
def test_e2e_thinking_true_routes_to_high_effort() -> None:
    """Generic thinking=True should map to reasoning_effort=high under the hood."""
    h = get_harness(MODEL)
    body = h.build_request(
        messages=[{"role": "user", "content": "What is 7*8? Just the number."}],
        thinking=True,
        max_tokens=1024,
    )
    assert body["reasoning_effort"] == "high"
    raw = _fire(body)
    parsed = h.parse_response(raw)
    # Reasoning should be present at high effort.
    assert parsed.reasoning
