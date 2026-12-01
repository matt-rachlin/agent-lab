"""Engine mode logic with the LiteLLM transport mocked (R8-R10).

The real-model call is the caller's gate (R44), not this suite's — we mock
at the ``lab_completion`` boundary and assert the engine's resolution,
concurrency, synthesis, and graceful-degradation behavior. ``persist=False``
keeps these tests off Postgres.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

import lab.council.litellm as council_litellm
from lab.council import engine
from lab.council.bus import Bus
from lab.council.registry import RegistryError, load_registry


def _make_completion(
    *,
    fail_routes: set[str] | None = None,
    include_cost: bool = True,
    content: str | None = None,
    finish_reason: str = "stop",
) -> Any:
    fail_routes = fail_routes or set()

    def fake(*, model: str, messages: list[dict[str, str]], **kw: Any) -> dict[str, Any]:
        if model in fail_routes:
            raise RuntimeError(f"boom {model}")
        usage: dict[str, Any] = {"prompt_tokens": 5, "completion_tokens": 7}
        if include_cost:
            usage["cost_usd"] = 0.001
        text = content if content is not None else f"answer from {model}"
        return {
            "choices": [{"message": {"content": text}, "finish_reason": finish_reason}],
            "usage": usage,
        }

    return fake


@pytest.fixture(autouse=True)
def _disable_bus(monkeypatch: pytest.MonkeyPatch) -> None:
    # Keep engine tests off Valkey: force the Bus into disabled/no-op mode.
    monkeypatch.setattr(Bus, "emit", lambda self, event: None)
    monkeypatch.setattr(Bus, "set_consult_state", lambda self, cid, state: None)


@pytest.fixture
def reg(registry_path: Path):  # type: ignore[no-untyped-def]
    return load_registry(registry_path)


def test_advise_single_member(monkeypatch: pytest.MonkeyPatch, reg: Any) -> None:
    monkeypatch.setattr(council_litellm, "lab_completion", _make_completion())
    # math routes to the sole math card, deepseek-v4-pro
    result = engine.consult(mode="advise", task="q", tag="math", registry=reg, persist=False)
    assert result.model_ids == ["deepseek-v4-pro"]
    assert result.answer == "answer from deepseek-v4-pro-cloud"
    assert result.ok is True
    assert result.failed_members == []
    assert result.tokens_in == 5
    assert result.tokens_out == 7


def test_critique_routes_strongest(monkeypatch: pytest.MonkeyPatch, reg: Any) -> None:
    monkeypatch.setattr(council_litellm, "lab_completion", _make_completion())
    result = engine.consult(
        mode="critique", task="review this", tag="critique", registry=reg, persist=False
    )
    assert result.model_ids == ["kimi-k2.6"]


def test_model_override(monkeypatch: pytest.MonkeyPatch, reg: Any) -> None:
    monkeypatch.setattr(council_litellm, "lab_completion", _make_completion())
    result = engine.consult(
        mode="advise",
        task="q",
        tag="general",
        model_override="glm-5.2",
        registry=reg,
        persist=False,
    )
    assert result.model_ids == ["glm-5.2"]


def test_override_baseline_rejected(monkeypatch: pytest.MonkeyPatch, reg: Any) -> None:
    monkeypatch.setattr(council_litellm, "lab_completion", _make_completion())
    with pytest.raises(RegistryError, match="not routable"):
        engine.consult(
            mode="advise",
            task="q",
            tag="general",
            model_override="claude-baseline",
            registry=reg,
            persist=False,
        )


def test_panel_runs_members_and_synthesizes(monkeypatch: pytest.MonkeyPatch, reg: Any) -> None:
    monkeypatch.setattr(council_litellm, "lab_completion", _make_completion())
    result = engine.consult(
        mode="panel", task="big decision", tag="general", panel_n=3, registry=reg, persist=False
    )
    assert len(result.members) == 3
    assert all(m.ok for m in result.members)
    # synthesizer is kimi-k2.6 -> its route is kimi-k2.6-cloud
    assert result.synthesis == "answer from kimi-k2.6-cloud"
    assert result.answer == result.synthesis
    # tokens summed across the 3 members (not synthesis)
    assert result.tokens_in == 15


def test_panel_zero_n_raises_clear_error(monkeypatch: pytest.MonkeyPatch, reg: Any) -> None:
    """`--mode panel -n 0` must fail with an actionable message, not an opaque
    ThreadPoolExecutor(max_workers=0) ValueError deep in the engine."""
    monkeypatch.setattr(council_litellm, "lab_completion", _make_completion())
    with pytest.raises(ValueError, match="panel mode needs at least 1 member"):
        engine.consult(
            mode="panel", task="q", tag="general", panel_n=0, registry=reg, persist=False
        )


def test_panel_partial_failure_degrades(monkeypatch: pytest.MonkeyPatch, reg: Any) -> None:
    # fail one member route; survivors + synthesis still return (R10)
    monkeypatch.setattr(
        council_litellm,
        "lab_completion",
        _make_completion(fail_routes={"deepseek-v4-pro-cloud"}),
    )
    result = engine.consult(
        mode="panel", task="q", tag="general", panel_n=3, registry=reg, persist=False
    )
    assert "deepseek-v4-pro" in result.failed_members
    survivors = [m for m in result.members if m.ok]
    assert len(survivors) == 2
    assert result.ok is True
    assert result.synthesis is not None


def test_all_members_fail_marks_not_ok(monkeypatch: pytest.MonkeyPatch, reg: Any) -> None:
    monkeypatch.setattr(
        council_litellm,
        "lab_completion",
        _make_completion(fail_routes={"kimi-k2.6-cloud", "glm-5.2-cloud", "deepseek-v4-pro-cloud"}),
    )
    result = engine.consult(
        mode="panel", task="q", tag="general", panel_n=3, registry=reg, persist=False
    )
    assert result.ok is False
    assert len(result.failed_members) == 3
    assert result.synthesis is None


def test_finish_reason_captured(monkeypatch: pytest.MonkeyPatch, reg: Any) -> None:
    monkeypatch.setattr(council_litellm, "lab_completion", _make_completion(finish_reason="length"))
    result = engine.consult(
        mode="advise", task="q", tag="orchestration", registry=reg, persist=False
    )
    assert result.members[0].finish_reason == "length"


def test_cost_estimated_from_card_when_proxy_absent(
    monkeypatch: pytest.MonkeyPatch, reg: Any
) -> None:
    # No cost in the response body -> engine estimates from the cloud card's
    # per-Mtok rates and flags cost_is_estimate (F-026).
    monkeypatch.setattr(council_litellm, "lab_completion", _make_completion(include_cost=False))
    result = engine.consult(
        mode="advise", task="q", tag="orchestration", registry=reg, persist=False
    )
    assert result.model_ids == ["kimi-k2.6"]  # cost_per_mtok 0.20/0.80
    assert result.cost_is_estimate is True
    assert result.cost_usd == pytest.approx(5 * 0.20 / 1e6 + 7 * 0.80 / 1e6)
    assert result.members[0].cost_is_estimate is True


def test_real_proxy_cost_preferred_over_estimate(monkeypatch: pytest.MonkeyPatch, reg: Any) -> None:
    monkeypatch.setattr(council_litellm, "lab_completion", _make_completion(include_cost=True))
    result = engine.consult(
        mode="advise", task="q", tag="orchestration", registry=reg, persist=False
    )
    assert result.cost_usd == pytest.approx(0.001)
    assert result.cost_is_estimate is False


def test_local_zero_cost_is_not_flagged_estimate(monkeypatch: pytest.MonkeyPatch) -> None:
    # Local card rates are exactly 0/0 (cost_is_estimate false); the fallback
    # estimate is a real 0, not an "estimate". The active seed has no local
    # card (bulk/cheap is out of scope, R5a), so use a synthetic registry.
    from lab.council.registry import Registry

    synthetic = Registry.model_validate(
        {
            "version": 1,
            "routing_vocab": ["general", "cheap-local"],
            "panel_synthesizer": "local-z",
            "cards": [
                {
                    "id": "local-z",
                    "litellm_route": "local-z-route",
                    "provider": "ollama-local",
                    "cost_per_mtok_in": 0.0,
                    "cost_per_mtok_out": 0.0,
                    "cost_is_estimate": False,
                    "routing_tags": ["general", "cheap-local"],
                    "strengths": [
                        {
                            "claim": "c",
                            "benchmark": "b",
                            "score": "s",
                            "source_url": "https://example.com",
                            "as_of": "2026-01-01",
                        }
                    ],
                }
            ],
        }
    )
    monkeypatch.setattr(council_litellm, "lab_completion", _make_completion(include_cost=False))
    result = engine.consult(
        mode="advise", task="q", tag="general", registry=synthetic, persist=False
    )
    assert result.model_ids == ["local-z"]
    assert result.cost_usd == pytest.approx(0.0)
    assert result.cost_is_estimate is False
