"""Unit tests for the single audited LLM dispatch chokepoint (_post_chat).

Covers the per-call discipline the 2026-07-10 master review asked to
consolidate onto one chokepoint, now on the atomic reservation path (EXEC-07):

- pre-call spend RESERVATION fires (and is fail-closed);
- post-call finalize fires with the reservation id as the idempotency key;
- a refused reservation aborts before the wire; a failed POST releases the hold;
- temperature default is 0.0 (deterministic; sampling is opt-in);
- proxy-rate cost is computed and labelled when the provider reports none;
- the agent-runtime fallback wrapper (lab_chat_completion) is audited too;
- an opt-in WorkloadContext enforces the route policy before dispatch.

All network + DB seams are mocked so the tests run offline.
"""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest

from lab.platform import litellm_client
from lab.platform.litellm_client import (
    _resolve_cost,
    lab_chat_completion,
    lab_completion,
)
from lab.platform.route_policy import RoutePolicyViolation, WorkloadContext
from lab.platform.spend import SpendCapExceeded, SpendReservation


class _MockTransport(httpx.BaseTransport):
    """Captures the last request body + serves a canned response."""

    def __init__(self, canned_response: dict[str, Any]) -> None:
        self.canned_response = canned_response
        self.last_request_body: dict[str, Any] | None = None

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        self.last_request_body = json.loads(request.content)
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


@pytest.fixture
def spy_spend(monkeypatch: pytest.MonkeyPatch) -> dict[str, list[Any]]:
    """Replace the reservation seams so no DB is touched; record calls + order.

    ``authority`` mirrors the pre-call reservation (kept under the old key name
    so the order assertions read naturally); ``record`` mirrors finalize.
    """
    events: dict[str, list[Any]] = {"authority": [], "record": [], "released": [], "order": []}

    def _reserve(*, actor: str, tier: int, max_cost_usd: float) -> SpendReservation:
        events["authority"].append({"actor": actor, "tier": tier})
        events["order"].append("authority")
        return SpendReservation(
            reservation_id="resv-fixture",
            actor=actor,
            tier=tier,  # type: ignore[arg-type]
            reserved_micros=max(1, round(max_cost_usd * 1_000_000)) if tier > 0 else 0,
            persisted=tier > 0,
        )

    def _finalize(*, reservation: SpendReservation, actual_usd: float) -> None:
        events["record"].append(
            {
                "actor": reservation.actor,
                "tier": reservation.tier,
                "usd_spent": actual_usd,
                "idempotency_key": reservation.reservation_id,
            }
        )
        events["order"].append("record")

    def _release(*, reservation: SpendReservation) -> None:
        events["released"].append(reservation.reservation_id)
        events["order"].append("released")

    monkeypatch.setattr(litellm_client, "reserve_spend", _reserve)
    monkeypatch.setattr(litellm_client, "finalize_spend", _finalize)
    monkeypatch.setattr(litellm_client, "release_spend", _release)
    return events


_CANNED = {
    "id": "req-abc-123",
    "choices": [{"finish_reason": "stop", "message": {"role": "assistant", "content": "ok"}}],
    "usage": {"prompt_tokens": 1000, "completion_tokens": 1000},
}


def test_spend_authority_checked_before_post(
    env_key: None, spy_spend: dict[str, list[Any]], monkeypatch: pytest.MonkeyPatch
) -> None:
    transport = _MockTransport(_CANNED)
    _patch_httpx(monkeypatch, transport)

    lab_completion(
        model="gpt-oss-120b-cloud",  # classify_tier -> 1
        messages=[{"role": "user", "content": "hi"}],
        actor="test:unit",
    )
    # The authority check ran, at tier 1, and BEFORE the record_spend.
    assert spy_spend["authority"] == [{"actor": "test:unit", "tier": 1}]
    assert spy_spend["order"][0] == "authority"
    assert spy_spend["order"].index("authority") < spy_spend["order"].index("record")


def test_spend_reservation_fail_closed_aborts_before_wire(
    env_key: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A cap refusal at reservation aborts the dispatch — POST must never happen."""
    transport = _MockTransport(_CANNED)
    _patch_httpx(monkeypatch, transport)

    def _refuse(*, actor: str, tier: int, max_cost_usd: float) -> SpendReservation:
        raise SpendCapExceeded(actor=actor, tier=tier, spent_micros=3_000_000, cap_micros=2_000_000)

    monkeypatch.setattr(litellm_client, "reserve_spend", _refuse)

    with pytest.raises(SpendCapExceeded):
        lab_completion(
            model="gpt-oss-120b-cloud",
            messages=[{"role": "user", "content": "hi"}],
            actor="test:unit",
        )
    assert transport.last_request_body is None  # never reached the wire


def test_failed_post_releases_reservation(
    env_key: None, spy_spend: dict[str, list[Any]], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A non-2xx upstream releases the reservation hold (no orphan hold)."""

    class _FailTransport(httpx.BaseTransport):
        def handle_request(self, request: httpx.Request) -> httpx.Response:
            return httpx.Response(500, json={"error": "boom"})

    _patch_httpx(monkeypatch, _FailTransport())
    with pytest.raises(httpx.HTTPStatusError):
        lab_completion(
            model="gpt-oss-120b-cloud",
            messages=[{"role": "user", "content": "hi"}],
            actor="test:unit",
        )
    assert spy_spend["released"] == ["resv-fixture"]
    assert spy_spend["record"] == []  # never finalized


def test_finalize_keyed_on_reservation_id(
    env_key: None, spy_spend: dict[str, list[Any]], monkeypatch: pytest.MonkeyPatch
) -> None:
    transport = _MockTransport(_CANNED)
    _patch_httpx(monkeypatch, transport)

    lab_completion(
        model="gpt-oss-120b-cloud",
        messages=[{"role": "user", "content": "hi"}],
        actor="test:unit",
    )
    assert len(spy_spend["record"]) == 1
    rec = spy_spend["record"][0]
    assert rec["idempotency_key"] == "resv-fixture"  # the reservation id
    assert rec["tier"] == 1


def test_temperature_default_is_zero(
    env_key: None, spy_spend: dict[str, list[Any]], monkeypatch: pytest.MonkeyPatch
) -> None:
    transport = _MockTransport(_CANNED)
    _patch_httpx(monkeypatch, transport)

    lab_completion(
        model="gpt-oss-120b-cloud",
        messages=[{"role": "user", "content": "hi"}],
        actor="test:unit",
    )
    assert transport.last_request_body is not None
    assert transport.last_request_body["temperature"] == 0.0


def test_proxy_cost_computed_and_recorded(
    env_key: None, spy_spend: dict[str, list[Any]], monkeypatch: pytest.MonkeyPatch
) -> None:
    """cost_usd absent -> proxy rate from the token counts is recorded."""
    transport = _MockTransport(_CANNED)  # usage has tokens but no cost_usd
    _patch_httpx(monkeypatch, transport)

    lab_completion(
        model="gpt-oss-120b-cloud",  # 0.50 in / 1.50 out per 1M
        messages=[{"role": "user", "content": "hi"}],
        actor="test:unit",
    )
    # (1000*0.50 + 1000*1.50) / 1e6 = 0.002 USD.
    rec = spy_spend["record"][0]
    assert rec["usd_spent"] == pytest.approx(0.002)


def test_resolve_cost_prefers_provider_then_proxy_then_zero() -> None:
    # Provider number wins.
    cost, source = _resolve_cost("gpt-oss-120b-cloud", {"cost_usd": 0.05})
    assert (cost, source) == (0.05, "provider")
    # No provider number -> proxy rate table.
    cost, source = _resolve_cost(
        "gpt-oss-120b-cloud", {"prompt_tokens": 1000, "completion_tokens": 1000}
    )
    assert source == "proxy_rate"
    assert cost == pytest.approx(0.002)
    # Unknown model, no provider number -> 0.0 / provider (never fabricate).
    cost, source = _resolve_cost("totally-unknown-model", {"prompt_tokens": 10})
    assert (cost, source) == (0.0, "provider")


def test_fallback_wrapper_is_audited(
    env_key: None, spy_spend: dict[str, list[Any]], monkeypatch: pytest.MonkeyPatch
) -> None:
    """lab_chat_completion (the agent-runtime fallback path) carries the same
    discipline: spend authority + record_spend both fire."""
    transport = _MockTransport(_CANNED)
    _patch_httpx(monkeypatch, transport)

    data, latency_ms = lab_chat_completion(
        model="gpt-oss-120b-cloud",
        messages=[{"role": "user", "content": "hi"}],
        actor="agent:test",
    )
    assert data["choices"][0]["message"]["content"] == "ok"
    assert isinstance(latency_ms, int)
    assert spy_spend["authority"] == [{"actor": "agent:test", "tier": 1}]
    assert len(spy_spend["record"]) == 1


def test_local_model_tier_zero_no_spend_recorded(
    env_key: None, spy_spend: dict[str, list[Any]], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A local (tier-0, zero-cost) model still runs the authority check
    (a no-op at tier 0) but records no positive spend."""
    canned = {
        "id": "req-local-1",
        "choices": [{"finish_reason": "stop", "message": {"role": "assistant", "content": "ok"}}],
        "usage": {"prompt_tokens": 100, "completion_tokens": 50},
    }
    transport = _MockTransport(canned)
    _patch_httpx(monkeypatch, transport)

    lab_completion(
        model="qwen3-4b",  # local, tier 0, rate 0
        messages=[{"role": "user", "content": "hi"}],
        actor="test:unit",
    )
    assert spy_spend["authority"] == [{"actor": "test:unit", "tier": 0}]
    # finalize is invoked but with usd_spent 0.0 (a no-op in the real impl).
    assert spy_spend["record"][0]["usd_spent"] == 0.0


# ---------- opt-in route policy enforcement (EXEC-03/04/06) ----------


def test_workload_local_only_refuses_cloud_before_wire(
    env_key: None, spy_spend: dict[str, list[Any]], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A local-only workload passed to lab_completion refuses a cloud route
    BEFORE the wire (private-workload floor enforced on the dispatch path)."""
    transport = _MockTransport(_CANNED)
    _patch_httpx(monkeypatch, transport)

    with pytest.raises(RoutePolicyViolation) as ei:
        lab_completion(
            model="gpt-oss-120b-cloud",  # tier 1 cloud
            messages=[{"role": "user", "content": "hi"}],
            actor="finance-quarterly",
            workload=WorkloadContext(actor="finance-quarterly", local_only=True),
        )
    assert ei.value.code == "local_only_violation"
    assert transport.last_request_body is None  # never dispatched
    assert spy_spend["authority"] == []  # refused before reservation too


def test_workload_certified_refuses_uncertified_sglang(
    env_key: None, spy_spend: dict[str, list[Any]], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Certified traffic passed to lab_completion refuses the uncertified SGLang
    lane before the wire (ADR-015 guard on the dispatch path)."""
    transport = _MockTransport(_CANNED)
    _patch_httpx(monkeypatch, transport)

    with pytest.raises(RoutePolicyViolation) as ei:
        lab_completion(
            model="qwen3-4b-awq",  # SGLang, uncertified
            messages=[{"role": "user", "content": "hi"}],
            actor="bakeoff",
            workload=WorkloadContext(actor="bakeoff", certified=True),
        )
    assert ei.value.code == "uncertified_traffic"
    assert transport.last_request_body is None
