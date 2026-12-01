"""E2E integration: devstral-24b-local harness against the live proxy.

Devstral has no thinking surface, so the e2e tests focus on tool
calling + the fail-fast guard that catches thinking=True before
hitting Ollama's 500.
"""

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

MODEL = "devstral-24b-local"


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
        actor="test:model_harness_devstral_24b_e2e",
        purpose="harness e2e validation",
        temperature=float(body.get("temperature", 0.0)),
        max_tokens=int(body.get("max_tokens", 2048)),
        extra_body=extra_keys,
    )


@_SKIP
def test_e2e_tool_call_round_trip() -> None:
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
        max_tokens=1024,
    )
    raw = _fire(body)
    parsed = h.parse_response(raw)
    assert parsed.tool_calls
    tc = parsed.tool_calls[0]
    assert tc.name == "calculate_triangle_area"
    args = json.loads(tc.arguments)
    assert args.get("base") == 10
    assert args.get("height") == 5
    # devstral never emits reasoning_content.
    assert parsed.reasoning == ""


@_SKIP
def test_e2e_basic_completion_no_tools() -> None:
    h = get_harness(MODEL)
    body = h.build_request(
        messages=[{"role": "user", "content": "What is 7*8? Just the number."}],
        max_tokens=128,
    )
    raw = _fire(body)
    parsed = h.parse_response(raw)
    assert "56" in parsed.content
    assert parsed.reasoning == ""
    assert parsed.tool_calls == ()


def test_thinking_true_raises_before_network() -> None:
    """Guard fires synchronously — no need for proxy to be up."""
    h = get_harness(MODEL)
    with pytest.raises(ValueError, match="no thinking surface"):
        h.build_request(messages=[{"role": "user", "content": "ping"}], thinking=True)
