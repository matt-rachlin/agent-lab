"""E2E: call_via_harness against the live proxy + a registered harness.

Validates the harness-aware path lab.platform.litellm_client.call_via_harness
works end-to-end on the real LiteLLM proxy. Exercises one cloud path
(glm-5.2-cloud) and one local path (devstral-24b-local).
"""

from __future__ import annotations

import os

import httpx
import pytest

from lab.core.settings import get_settings
from lab.platform.litellm_client import call_via_harness
from lab.platform.model_harness import ParsedResponse, get_harness

pytestmark = pytest.mark.integration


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


@_SKIP
def test_call_via_harness_glm52_basic() -> None:
    h = get_harness("glm-5.2-cloud")
    parsed, elapsed = call_via_harness(
        harness=h,
        actor="test:call_via_harness_e2e",
        purpose="harness consumer-side validation",
        messages=[{"role": "user", "content": "Reply with exactly the word PONG."}],
        max_tokens=256,
    )
    assert isinstance(parsed, ParsedResponse)
    assert "PONG" in parsed.content.upper()
    assert elapsed > 0


@_SKIP
def test_call_via_harness_glm52_with_thinking_high() -> None:
    """reasoning_effort routes through to think="high" and reasoning_content arrives."""
    h = get_harness("glm-5.2-cloud")
    parsed, _ = call_via_harness(
        harness=h,
        actor="test:call_via_harness_e2e",
        messages=[{"role": "user", "content": "Briefly: what is 17*23?"}],
        reasoning_effort="high",
        max_tokens=2048,
    )
    assert "391" in parsed.content
    assert len(parsed.reasoning) > 50


@_SKIP
def test_call_via_harness_devstral_basic() -> None:
    h = get_harness("devstral-24b-local")
    parsed, _ = call_via_harness(
        harness=h,
        actor="test:call_via_harness_e2e",
        messages=[{"role": "user", "content": "What is 7*8? Just the number."}],
        max_tokens=128,
    )
    assert "56" in parsed.content
    # devstral never emits reasoning_content.
    assert parsed.reasoning == ""
