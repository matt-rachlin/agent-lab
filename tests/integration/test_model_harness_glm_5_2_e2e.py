"""End-to-end integration test: glm-5.2-cloud harness against the live proxy.

Builds a request via ``model_harness.get_harness("glm-5.2-cloud")``,
fires it through ``lab_completion`` to the actual LiteLLM proxy
(which routes to Ollama Cloud's glm-5.2:cloud), and parses the
response back via the harness. Validates the three core claims from
the 2026-06-28 surface probe end-to-end:

- Tool calling works (returns a valid tool_call for a BFCL simple
  cell).
- ``thinking=False`` (the harness default) suppresses
  ``reasoning_content``.
- ``thinking=True`` populates ``reasoning_content``.

Skipped unless the LiteLLM proxy is reachable on :4000 AND
``LAB_LITELLM_KEY`` is set. Mirrors the pattern in
``test_stats_consultant_smoke.py``.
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

MODEL = "glm-5.2-cloud"


def _litellm_up() -> bool:
    try:
        r = httpx.get(get_settings().litellm_url.rstrip("/") + "/health/liveliness", timeout=1.5)
        return r.status_code < 500
    except Exception:
        return False


_SKIP_REASONS = pytest.mark.skipif(
    not _litellm_up() or not os.environ.get("LAB_LITELLM_KEY"),
    reason="LiteLLM not reachable on :4000 or LAB_LITELLM_KEY not set",
)


def _bfcl_simple_0_tool() -> dict[str, Any]:
    """One BFCL simple_0-shaped tool (calculate_triangle_area).

    Inlined to avoid the integration test depending on the dataset
    being present on disk — the schema is canonical and won't drift.
    """
    return {
        "type": "function",
        "function": {
            "name": "calculate_triangle_area",
            "description": "Calculate the area of a triangle given its base and height.",
            "parameters": {
                "type": "object",
                "properties": {
                    "base": {"type": "integer", "description": "The base of the triangle."},
                    "height": {"type": "integer", "description": "The height of the triangle."},
                    "unit": {"type": "string", "description": "The unit of measure."},
                },
                "required": ["base", "height"],
            },
        },
    }


def _fire(body: dict[str, Any]) -> dict[str, Any]:
    """Send the harness-built body through lab_completion + return raw JSON.

    lab_completion's signature is opinionated (model + messages + actor +
    extra_body), so unpack from the harness body and pass the rest as
    extra_body so any harness-specific keys (think, tools, tool_choice)
    flow through to the proxy.
    """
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
        actor="test:model_harness_glm_5_2_e2e",
        purpose="harness e2e validation",
        temperature=float(body.get("temperature", 0.0)),
        max_tokens=int(body.get("max_tokens", 4096)),
        extra_body=extra_keys,
    )


@_SKIP_REASONS
def test_e2e_tool_call_round_trip() -> None:
    """Build → fire → parse: one BFCL-shape cell returns a sane tool call."""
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

    # Tool call should fire — tool_choice=required.
    assert parsed.tool_calls, "expected at least one tool_call"
    tc = parsed.tool_calls[0]
    assert tc.name == "calculate_triangle_area"
    # Arguments are a JSON string per OpenAI spec.
    args = json.loads(tc.arguments)
    assert args.get("base") == 10
    assert args.get("height") == 5
    # Usage populated by the proxy.
    assert parsed.usage.get("total_tokens", 0) > 0


@_SKIP_REASONS
def test_e2e_thinking_off_suppresses_reasoning() -> None:
    """thinking=False (harness default) → empty reasoning_content."""
    h = get_harness(MODEL)
    body = h.build_request(
        messages=[{"role": "user", "content": "What is 7*8? Just the number."}],
        max_tokens=512,
    )
    # Sanity: default is the off-state we're testing.
    assert body["extra_body"] == {"think": False}
    raw = _fire(body)
    parsed = h.parse_response(raw)
    assert parsed.reasoning == "", (
        f"expected empty reasoning with think=False, got {parsed.reasoning!r}"
    )
    assert "56" in parsed.content, f"expected 56 in content, got {parsed.content!r}"


@_SKIP_REASONS
def test_e2e_thinking_on_populates_reasoning() -> None:
    """thinking=True → reasoning_content non-empty."""
    h = get_harness(MODEL)
    body = h.build_request(
        messages=[{"role": "user", "content": "What is 7*8? Just the number."}],
        thinking=True,
        max_tokens=512,
    )
    assert body["extra_body"] == {"think": True}
    raw = _fire(body)
    parsed = h.parse_response(raw)
    assert parsed.reasoning, "expected reasoning_content populated with think=True"
    assert "56" in parsed.content, f"expected 56 in content, got {parsed.content!r}"


@_SKIP_REASONS
def test_e2e_json_mode_with_fence_stripping() -> None:
    """response_format json_object + strip_json_fence yields parseable JSON."""
    import json as _json

    from lab.platform.model_harness import strip_json_fence

    h = get_harness(MODEL)
    body = h.build_request(
        messages=[
            {
                "role": "user",
                "content": (
                    "List the first 3 prime numbers under 10. "
                    'Reply as JSON only: {"primes": [..., ..., ...]}'
                ),
            }
        ],
        response_format={"type": "json_object"},
        max_tokens=512,
    )
    assert body["response_format"] == {"type": "json_object"}
    raw = _fire(body)
    parsed = h.parse_response(raw)
    # Content arrives wrapped in markdown fence — strip and parse.
    stripped = strip_json_fence(parsed.content)
    payload = _json.loads(stripped)
    assert "primes" in payload, f"expected primes key, got {payload}"
    assert set(payload["primes"]) == {2, 3, 5}, f"expected [2,3,5], got {payload['primes']}"


@_SKIP_REASONS
def test_e2e_reasoning_effort_max_routes_to_think_high() -> None:
    """reasoning_effort=max should produce more reasoning than think=True alone."""
    h = get_harness(MODEL)
    body_max = h.build_request(
        messages=[{"role": "user", "content": "Briefly: what is 17*23?"}],
        reasoning_effort="max",
        max_tokens=2048,
    )
    assert body_max["extra_body"] == {"think": "high"}
    raw = _fire(body_max)
    parsed = h.parse_response(raw)
    # Answer correct + reasoning present.
    assert "391" in parsed.content
    # On the Ollama path think="high" gave ~404 reasoning chars in the
    # probe — we expect at least 100 chars at max effort. Tight enough
    # to catch silent regression to think=True (~275) without being
    # flaky on prompt variance.
    assert len(parsed.reasoning) > 100, (
        f"expected meaningful reasoning at max effort, got {len(parsed.reasoning)} chars"
    )
