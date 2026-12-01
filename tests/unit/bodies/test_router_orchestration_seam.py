"""Seam tests for the ADR-070 orchestration strategy axis in `router_body`.

These pin the *wiring* between the frozen `should_orchestrate` decision and the
single/multi arm dispatch — the additive strategy axis on `route`, plus the
`signals_from_task_spec` builder from an EXP-072 `TaskSpec`. The frozen decision
policy itself is pinned in `test_router_contracts.py`; here we assert the router
body honours it and dispatches the mocked arms accordingly.

Doctrine anchor: with the DEFAULT (EXP-072 KILL) config the router is provably
single; the multi branch is reachable only behind an explicit escalating config
(the in-EXP path).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any

import pytest

from lab.bodies.router.contracts import (
    RouteDecision,
    RouterConfig,
    RoutingSignals,
)
from lab.bodies.router.router_body import (
    DEPLOYED_ROUTER_CONFIG,
    KNOWN_STRATEGIES,
    RouterResult,
    route,
    signals_from_task_spec,
)


# --------------------------------------------------------------------------
# A TaskSpec-shaped stand-in (duck-typed; mirrors the EXP-072 TaskSpec fields).
# --------------------------------------------------------------------------
@dataclass(frozen=True)
class _FakeTaskSpec:
    slug: str
    category: str | None
    difficulty: str | None
    input: str
    workspace_files: dict[str, str]
    max_turns: int
    tool_budget: int


def _coupled_task() -> _FakeTaskSpec:
    return _FakeTaskSpec(
        slug="rename-field-across-4",
        category="invariant",
        difficulty="hard",
        input="Rename the coupled field across every file consistently.",
        workspace_files={"a.py": "", "b.py": "", "c.py": "", "d.py": ""},
        max_turns=12,
        tool_budget=24,
    )


class _Arm:
    """A mock arm that records its call and returns a marker."""

    def __init__(self, marker: str) -> None:
        self.marker = marker
        self.calls: list[dict[str, Any]] = []

    def __call__(self, **kwargs: Any) -> str:
        self.calls.append(kwargs)
        return self.marker


# --------------------------------------------------------------------------
# signals_from_task_spec builder
# --------------------------------------------------------------------------
def test_signals_from_task_spec_maps_every_field() -> None:
    task = _coupled_task()
    sig = signals_from_task_spec(task, token_estimate=24_000, prior_pass_rate=0.1)
    assert isinstance(sig, RoutingSignals)
    assert sig.file_count == 4  # len(workspace_files)
    assert sig.coupling_category == "invariant"  # TaskSpec.category
    assert sig.difficulty == "hard"
    assert sig.token_estimate == 24_000
    assert sig.max_turns == 12
    assert sig.tool_budget == 24
    assert sig.prior_pass_rate == 0.1
    assert sig.prompt_chars == len(task.input)


def test_signals_from_task_spec_defaults_are_safe() -> None:
    # A minimal duck-typed object with only the required attrs still builds.
    task = _FakeTaskSpec(
        slug="s",
        category=None,
        difficulty=None,
        input="",
        workspace_files={},
        max_turns=0,
        tool_budget=0,
    )
    sig = signals_from_task_spec(task)
    assert sig.file_count == 0
    assert sig.coupling_category is None
    assert sig.prior_pass_rate is None
    assert sig.prompt_chars == 0
    assert sig.token_estimate == 0


# --------------------------------------------------------------------------
# Default-single: the deployed (KILL) config always routes single.
# --------------------------------------------------------------------------
def test_default_config_always_dispatches_single_arm() -> None:
    single, multi = _Arm("SINGLE-OUT"), _Arm("MULTI-OUT")
    task = _coupled_task()  # 4 coupled files, weak-baseline evidence…
    out = route(
        hint=None,
        strategy="orchestration",
        task=task,
        prior_pass_rate=0.0,  # …and a floor baseline — still single by doctrine.
        single_arm=single,
        multi_arm=multi,
    )
    assert isinstance(out, RouterResult)
    assert out.pipeline_ok is True
    assert out.body == "single_arm"
    assert out.output == "SINGLE-OUT"
    assert out.verdict is not None
    assert out.verdict.decision is RouteDecision.SINGLE
    assert len(single.calls) == 1
    assert multi.calls == []
    # reasons flow into notes.
    assert out.notes == out.verdict.reasons


def test_default_config_no_escalation_across_all_categories() -> None:
    single, multi = _Arm("S"), _Arm("M")
    for cat in ("rename", "signature", "field", "enum", "schema", "interface", "invariant"):
        sig = RoutingSignals(file_count=5, coupling_category=cat, prior_pass_rate=0.0)
        out = route(
            hint=None,
            strategy="orchestration",
            signals=sig,
            single_arm=single,
            multi_arm=multi,
        )
        assert out.verdict is not None
        assert out.verdict.decision is RouteDecision.SINGLE, cat
    assert multi.calls == []


# --------------------------------------------------------------------------
# In-EXP config: an explicit escalating config can select multi.
# --------------------------------------------------------------------------
def test_experiment_config_can_dispatch_multi_arm() -> None:
    single, multi = _Arm("SINGLE-OUT"), _Arm("MULTI-OUT")
    exp_cfg = RouterConfig(escalate_categories=frozenset({"invariant"}))
    out = route(
        hint=None,
        strategy="orchestration",
        task=_coupled_task(),
        prior_pass_rate=0.1,  # weak single-agent baseline = the escalation evidence
        router_config=exp_cfg,
        single_arm=single,
        multi_arm=multi,
    )
    assert out.body == "multi_arm"
    assert out.output == "MULTI-OUT"
    assert out.verdict is not None
    assert out.verdict.decision is RouteDecision.MULTI
    assert len(multi.calls) == 1
    assert single.calls == []


def test_experiment_config_stays_single_without_evidence() -> None:
    # Escalation category enabled but NO measured prior_pass_rate → no escalation.
    single, multi = _Arm("S"), _Arm("M")
    exp_cfg = RouterConfig(escalate_categories=frozenset({"invariant"}))
    out = route(
        hint=None,
        strategy="orchestration",
        task=_coupled_task(),
        prior_pass_rate=None,
        router_config=exp_cfg,
        single_arm=single,
        multi_arm=multi,
    )
    assert out.verdict is not None
    assert out.verdict.decision is RouteDecision.SINGLE
    assert single.calls
    assert not multi.calls


# --------------------------------------------------------------------------
# Determinism at the seam.
# --------------------------------------------------------------------------
def test_seam_dispatch_is_deterministic() -> None:
    exp_cfg = RouterConfig(escalate_categories=frozenset({"field"}))
    sig = RoutingSignals(file_count=4, coupling_category="field", prior_pass_rate=0.2)
    outs = [
        route(
            hint=None,
            strategy="orchestration",
            signals=sig,
            router_config=exp_cfg,
            single_arm=_Arm("S"),
            multi_arm=_Arm("M"),
        )
        for _ in range(5)
    ]
    decisions = {o.verdict.decision for o in outs if o.verdict}
    assert decisions == {RouteDecision.MULTI}
    logs = [o.verdict.to_log() for o in outs if o.verdict]
    assert all(log == logs[0] for log in logs)


def test_verdict_to_log_shape_is_carried_through() -> None:
    out = route(
        hint=None,
        strategy="orchestration",
        signals=RoutingSignals(file_count=3, coupling_category="enum"),
        single_arm=_Arm("S"),
    )
    assert out.verdict is not None
    log = out.verdict.to_log()
    assert log["router_decision"] == "single"
    assert all(isinstance(v, str | int | float) for v in log.values())


# --------------------------------------------------------------------------
# Arm-injection contract + error surfaces.
# --------------------------------------------------------------------------
def test_arm_receives_passthrough_kwargs() -> None:
    single = _Arm("S")
    route(
        hint=None,
        strategy="orchestration",
        signals=RoutingSignals(file_count=2),
        single_arm=single,
        seed=7,
        model="qwen3-14b-q4",
    )
    assert single.calls == [{"seed": 7, "model": "qwen3-14b-q4"}]


def test_selected_arm_missing_is_a_clean_error() -> None:
    exp_cfg = RouterConfig(escalate_categories=frozenset({"invariant"}))
    out = route(
        hint=None,
        strategy="orchestration",
        signals=RoutingSignals(file_count=5, coupling_category="invariant", prior_pass_rate=0.1),
        router_config=exp_cfg,
        single_arm=_Arm("S"),
        # multi_arm intentionally omitted
    )
    assert out.pipeline_ok is False
    assert out.verdict is not None
    assert out.verdict.decision is RouteDecision.MULTI
    assert "no multi_arm provided" in (out.error or "")


def test_orchestration_requires_signals_or_task() -> None:
    out = route(hint=None, strategy="orchestration", single_arm=_Arm("S"))
    assert out.pipeline_ok is False
    assert "requires `signals=` or `task=`" in (out.error or "")


def test_unknown_strategy_is_rejected_no_fallback() -> None:
    out = route(hint="research", strategy="bogus", question="Q?")
    assert out.pipeline_ok is False
    assert "unknown strategy" in (out.error or "")


def test_arm_exception_is_captured() -> None:
    def _boom(**_: Any) -> str:
        raise RuntimeError("arm crashed")

    out = route(
        hint=None,
        strategy="orchestration",
        signals=RoutingSignals(file_count=2),
        single_arm=_boom,
    )
    assert out.pipeline_ok is False
    assert "arm crashed" in (out.error or "")
    assert out.body.startswith("(dispatch-failed")


def test_known_strategies_frozen() -> None:
    assert frozenset({"orchestration"}) == KNOWN_STRATEGIES


# --------------------------------------------------------------------------
# Deployed default config: escalation disabled + empty escalate set (ADR-070).
# --------------------------------------------------------------------------
def test_deployed_router_config_is_escalation_off_and_empty() -> None:
    assert DEPLOYED_ROUTER_CONFIG.escalation_enabled is False
    assert DEPLOYED_ROUTER_CONFIG.escalate_categories == frozenset()
    assert DEPLOYED_ROUTER_CONFIG.default_branch is RouteDecision.SINGLE


def test_deployed_default_stays_single_even_with_weak_evidence() -> None:
    # No router_config passed → DEPLOYED_ROUTER_CONFIG (escalation OFF): the
    # multi branch is unreachable regardless of the signals.
    single, multi = _Arm("S"), _Arm("M")
    sig = RoutingSignals(file_count=8, coupling_category="invariant", prior_pass_rate=0.0)
    out = route(
        hint=None,
        strategy="orchestration",
        signals=sig,
        single_arm=single,
        multi_arm=multi,
    )
    assert out.verdict is not None
    assert out.verdict.decision is RouteDecision.SINGLE
    assert multi.calls == []


# --------------------------------------------------------------------------
# Every verdict is logged via to_log() (ADR-070 observability requirement).
# --------------------------------------------------------------------------
def test_every_verdict_is_logged_via_to_log(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.INFO, logger="lab.bodies.router.router_body"):
        out = route(
            hint=None,
            strategy="orchestration",
            signals=RoutingSignals(file_count=3, coupling_category="enum"),
            single_arm=_Arm("S"),
        )
    assert out.verdict is not None
    # The router_body logger emitted the flat to_log() projection for this verdict.
    recs = [r for r in caplog.records if r.name == "lab.bodies.router.router_body"]
    assert recs, "router_body emitted no verdict log record"
    logged = "".join(r.getMessage() for r in recs)
    assert "router.orchestration verdict=" in logged
    # The to_log() dict — with its stable scalar keys — is what was logged.
    assert "router_decision" in logged
    assert "sig_prior_pass_rate" in logged


# --------------------------------------------------------------------------
# The additive guarantee: hint dispatch is untouched when strategy is None.
# --------------------------------------------------------------------------
def test_hint_dispatch_unchanged_when_no_strategy(monkeypatch: Any) -> None:
    monkeypatch.setattr("lab.bodies.research_pipeline.answer", lambda **k: "answer-stub")
    out = route(hint="research", question="Q?")
    assert out.body == "research_pipeline"
    assert out.output == "answer-stub"
    assert out.verdict is None
