"""E2E: llama-3.3-70b-q4-local harness against the live proxy.

Slow — model is 43GB GGUF on 12 GB VRAM (10/80 layers offloaded),
inference at ~1.8 tok/s steady-state. Cold-load adds ~38s. Tests
keep max_tokens tiny so the test runs in <60s.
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

MODEL = "llama-3.3-70b-q4-local"


def _litellm_up() -> bool:
    try:
        r = httpx.get(get_settings().litellm_url.rstrip("/") + "/health/liveliness", timeout=1.5)
        return r.status_code < 500
    except Exception:
        return False


def _route_live() -> bool:
    """True only if MODEL is an active alias in the live serving catalog.

    The llama-3.3-70b-q4-local route was REMOVED from conf/serving/litellm-config.yaml
    on 2026-07-09 (disk trim; GGUF re-downloadable). The e2e call is skipped —
    not failed — while the route is absent, so the dead route no longer masquerades
    as a broken test (EXEC-09 dead-route staleness).
    """
    try:
        from lab.platform.serving_catalog import get_serving_catalog

        return get_serving_catalog().get(MODEL) is not None
    except Exception:
        return False


_SKIP = pytest.mark.skipif(
    not _litellm_up() or not os.environ.get("LAB_LITELLM_KEY") or not _route_live(),
    reason="LiteLLM down / no LAB_LITELLM_KEY / route llama-3.3-70b-q4-local removed 2026-07-09",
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
        actor="test:model_harness_llama_3_3_70b_e2e",
        purpose="harness e2e validation",
        temperature=float(body.get("temperature", 0.0)),
        max_tokens=int(body.get("max_tokens", 512)),
        timeout_sec=300,  # 70B is slow
        extra_body=extra_keys,
    )


@_SKIP
def test_e2e_tool_call() -> None:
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
        max_tokens=256,
    )
    raw = _fire(body)
    parsed = h.parse_response(raw)
    assert parsed.tool_calls
    tc = parsed.tool_calls[0]
    assert tc.name == "calculate_triangle_area"
    args = json.loads(tc.arguments)
    assert args.get("base") == 10
    assert args.get("height") == 5
    # Never emits reasoning_content.
    assert parsed.reasoning == ""


def test_thinking_true_raises_before_network() -> None:
    """Guard fires synchronously — no need for proxy to be up."""
    h = get_harness(MODEL)
    with pytest.raises(ValueError, match="no thinking surface"):
        h.build_request(messages=[{"role": "user", "content": "ping"}], thinking=True)
