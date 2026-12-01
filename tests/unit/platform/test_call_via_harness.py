"""Unit tests for ``lab.platform.litellm_client.call_via_harness``.

Mocks the underlying httpx POST so the test runs offline. Validates:

- Harness's ``build_request`` shapes the body.
- ``extra_body`` keys are flattened into the top-level request before
  posting (the litellm proxy merges them anyway, but we want the wire
  shape consistent with ``lab_completion``).
- Harness's ``parse_response`` parses the JSON the proxy returns.
- ``LAB_LITELLM_KEY`` unset raises a descriptive RuntimeError.
"""

from __future__ import annotations

from typing import Any

import httpx
import pytest

from lab.platform.litellm_client import call_via_harness, lab_completion
from lab.platform.model_harness import ParsedResponse, get_harness


@pytest.fixture(autouse=True)
def _stub_spend_ledger(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep these offline wire-shape unit tests DB-free (audit N-9).

    ``call_via_harness`` / ``lab_completion`` call the Postgres spend ledger
    (``reserve_spend`` fail-closed for cloud tier, ``finalize_spend`` fail-open)
    as a side-effect. On a PG-less CI runner that stalls on ``PoolTimeout``;
    stub the reservation seams so the tests exercise only the wire shape.
    """
    from lab.platform.spend import SpendReservation

    def _reserve(*, actor: str, tier: int, max_cost_usd: float) -> SpendReservation:
        return SpendReservation(
            reservation_id="resv-stub",
            actor=actor,
            tier=tier,  # type: ignore[arg-type]
            reserved_micros=0,
            persisted=False,
        )

    monkeypatch.setattr("lab.platform.litellm_client.reserve_spend", _reserve)
    monkeypatch.setattr("lab.platform.litellm_client.finalize_spend", lambda **_: None)
    monkeypatch.setattr("lab.platform.litellm_client.release_spend", lambda **_: None)


class _MockTransport(httpx.BaseTransport):
    """Captures the last request body + serves a canned response."""

    def __init__(self, canned_response: dict[str, Any]) -> None:
        self.canned_response = canned_response
        self.last_request_body: dict[str, Any] | None = None
        self.last_url: str | None = None

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        import json

        self.last_request_body = json.loads(request.content)
        self.last_url = str(request.url)
        return httpx.Response(200, json=self.canned_response)


@pytest.fixture
def env_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LAB_LITELLM_KEY", "test-key-not-real")
    monkeypatch.setenv("LAB_LITELLM_URL", "http://test-proxy:4000")


def _patch_httpx(monkeypatch: pytest.MonkeyPatch, transport: _MockTransport) -> None:
    """Replace httpx.Client so the POST goes through our mock transport."""
    real_client = httpx.Client

    def _wrapped(*args: Any, **kwargs: Any) -> httpx.Client:
        kwargs["transport"] = transport
        return real_client(*args, **kwargs)

    monkeypatch.setattr("lab.platform.litellm_client.httpx.Client", _wrapped)


def test_no_key_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("LAB_LITELLM_KEY", raising=False)
    h = get_harness("glm-5.2-cloud")
    with pytest.raises(RuntimeError, match="LAB_LITELLM_KEY"):
        call_via_harness(
            harness=h,
            actor="test",
            messages=[{"role": "user", "content": "hi"}],
        )


def test_glm52_body_shape_and_parse(env_key: None, monkeypatch: pytest.MonkeyPatch) -> None:
    canned = {
        "choices": [
            {
                "finish_reason": "stop",
                "message": {
                    "role": "assistant",
                    "content": "hello",
                    "reasoning_content": "thinking out loud",
                },
            }
        ],
        "usage": {"prompt_tokens": 5, "completion_tokens": 3, "total_tokens": 8},
    }
    transport = _MockTransport(canned)
    _patch_httpx(monkeypatch, transport)

    h = get_harness("glm-5.2-cloud")
    parsed, elapsed = call_via_harness(
        harness=h,
        actor="test:unit",
        messages=[{"role": "user", "content": "hi"}],
        thinking=True,
    )

    assert isinstance(parsed, ParsedResponse)
    assert parsed.content == "hello"
    assert parsed.reasoning == "thinking out loud"
    assert parsed.finish_reason == "stop"
    assert parsed.usage["total_tokens"] == 8
    assert elapsed >= 0

    body = transport.last_request_body
    assert body is not None
    assert body["model"] == "glm-5.2-cloud"
    # extra_body.think=True should be flattened to top-level think=True.
    assert body.get("think") is True
    # And the temporary "extra_body" key should be gone from the wire.
    assert "extra_body" not in body


def test_gpt_oss_120b_reasoning_effort_routed(
    env_key: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    canned = {
        "choices": [{"finish_reason": "stop", "message": {"role": "assistant", "content": "ok"}}],
        "usage": {},
    }
    transport = _MockTransport(canned)
    _patch_httpx(monkeypatch, transport)

    h = get_harness("gpt-oss-120b-cloud")
    parsed, _ = call_via_harness(
        harness=h,
        actor="test:unit",
        messages=[{"role": "user", "content": "hi"}],
        reasoning_effort="medium",
    )

    assert parsed.content == "ok"
    body = transport.last_request_body
    assert body is not None
    assert body["reasoning_effort"] == "medium"


def test_devstral_thinking_true_raises_before_post(
    env_key: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The harness fail-fast guard fires before the network call —
    no request should be posted at all."""
    transport = _MockTransport({})
    _patch_httpx(monkeypatch, transport)

    h = get_harness("devstral-24b-local")
    with pytest.raises(ValueError, match="no thinking surface"):
        call_via_harness(
            harness=h,
            actor="test:unit",
            messages=[{"role": "user", "content": "hi"}],
            thinking=True,
        )

    assert transport.last_request_body is None  # never reached the wire


def test_usage_null_does_not_crash(env_key: None, monkeypatch: pytest.MonkeyPatch) -> None:
    """A response with ``"usage": null`` must not raise AttributeError.

    Regression for the 2026-07-10 review MEDIUM: LiteLLM emits ``usage: null``
    for some backends/error shapes; ``data.get("usage", {})`` returned ``None``
    and the chained ``.get("cost_usd")`` raised, discarding a completed call.
    """
    canned = {
        "choices": [{"finish_reason": "stop", "message": {"role": "assistant", "content": "ok"}}],
        "usage": None,
    }
    transport = _MockTransport(canned)
    _patch_httpx(monkeypatch, transport)

    h = get_harness("glm-5.2-cloud")
    parsed, _ = call_via_harness(
        harness=h,
        actor="test:unit",
        messages=[{"role": "user", "content": "hi"}],
    )
    # Completion is preserved; cost degrades to 0.0 rather than crashing.
    assert parsed.content == "ok"


def test_lab_completion_usage_null_does_not_crash(
    env_key: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Same ``usage: null`` guard on the ``lab_completion`` path (site #1)."""
    canned = {
        "choices": [{"finish_reason": "stop", "message": {"role": "assistant", "content": "ok"}}],
        "usage": None,
    }
    transport = _MockTransport(canned)
    _patch_httpx(monkeypatch, transport)

    data = lab_completion(
        model="glm-5.2-cloud",
        messages=[{"role": "user", "content": "hi"}],
        actor="test:unit",
    )
    assert data["choices"][0]["message"]["content"] == "ok"


def test_url_override_used(env_key: None, monkeypatch: pytest.MonkeyPatch) -> None:
    canned = {
        "choices": [{"finish_reason": "stop", "message": {"role": "assistant", "content": "x"}}],
        "usage": {},
    }
    transport = _MockTransport(canned)
    _patch_httpx(monkeypatch, transport)

    h = get_harness("glm-5.2-cloud")
    call_via_harness(
        harness=h,
        actor="test:unit",
        messages=[{"role": "user", "content": "hi"}],
        url="http://override-host:9999",
    )
    assert transport.last_url is not None
    assert transport.last_url.startswith("http://override-host:9999/")
