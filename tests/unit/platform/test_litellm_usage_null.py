"""Regression tests for the ``usage: null`` crash in the LiteLLM client.

2026-07-10 review MEDIUM: both ``lab_completion`` and ``call_via_harness``
extracted cost via ``data.get("usage", {}).get("cost_usd", 0.0)``. When a
response carries ``"usage": null`` (LiteLLM emits this for some backends /
error shapes) ``.get("usage", {})`` returns ``None`` and the chained ``.get``
raises ``AttributeError`` — discarding a completed (possibly paid) call. The
fix is ``(data.get("usage") or {})`` at both sites.
"""

from __future__ import annotations

from typing import Any

import httpx
import pytest

from lab.platform.litellm_client import call_via_harness, lab_completion
from lab.platform.model_harness import get_harness


@pytest.fixture(autouse=True)
def _stub_spend_ledger(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep these offline regression tests DB-free (audit N-9): stub the Postgres
    spend-ledger side-effects of call_via_harness / lab_completion so a PG-less
    CI runner does not stall on PoolTimeout."""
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
    def __init__(self, canned_response: dict[str, Any]) -> None:
        self.canned_response = canned_response

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=self.canned_response)


@pytest.fixture
def env_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LAB_LITELLM_KEY", "test-key-not-real")
    monkeypatch.setenv("LAB_LITELLM_URL", "http://test-proxy:4000")


def _patch_httpx(monkeypatch: pytest.MonkeyPatch, transport: _MockTransport) -> None:
    real_client = httpx.Client

    def _wrapped(*args: Any, **kwargs: Any) -> httpx.Client:
        kwargs["transport"] = transport
        return real_client(*args, **kwargs)

    monkeypatch.setattr("lab.platform.litellm_client.httpx.Client", _wrapped)


_CANNED_USAGE_NULL: dict[str, Any] = {
    "choices": [{"finish_reason": "stop", "message": {"role": "assistant", "content": "ok"}}],
    "usage": None,
}


def test_lab_completion_usage_null_does_not_crash(
    env_key: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Site #1: ``lab_completion`` (litellm_client.py:200)."""
    _patch_httpx(monkeypatch, _MockTransport(dict(_CANNED_USAGE_NULL)))
    data = lab_completion(
        model="glm-5.2-cloud",
        messages=[{"role": "user", "content": "hi"}],
        actor="test:unit",
    )
    assert data["choices"][0]["message"]["content"] == "ok"


def test_call_via_harness_usage_null_does_not_crash(
    env_key: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Site #2: ``call_via_harness`` (litellm_client.py:298)."""
    _patch_httpx(monkeypatch, _MockTransport(dict(_CANNED_USAGE_NULL)))
    h = get_harness("glm-5.2-cloud")
    parsed, _ = call_via_harness(
        harness=h,
        actor="test:unit",
        messages=[{"role": "user", "content": "hi"}],
    )
    assert parsed.content == "ok"
