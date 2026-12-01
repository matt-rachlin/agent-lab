"""Interface pins for the FROZEN router contract (ADR-070).

These tests pin the *shape* of the contract — importability, enum values,
``to_log`` keys, and determinism — NOT a calibrated policy. When EXP-072
calibrates thresholds, these pins must still hold; a change that breaks one is
a contract break, not a tuning change.
"""

from __future__ import annotations

from lab.bodies.router.contracts import (
    RouteDecision,
    RouterConfig,
    RouterVerdict,
    RoutingSignals,
    should_orchestrate,
)


def test_route_decision_enum_values_are_frozen() -> None:
    assert RouteDecision.SINGLE.value == "single"
    assert RouteDecision.MULTI.value == "multi"
    assert {d.value for d in RouteDecision} == {"single", "multi"}
    # str-valued: the member IS its loggable string.
    assert RouteDecision.SINGLE == "single"


def test_signals_from_features_drops_unknown_fields_without_raising() -> None:
    sig = RoutingSignals.from_features(
        {"file_count": 4, "coupling_category": "invariant", "totally_unknown": 99}
    )
    assert sig.file_count == 4
    assert sig.coupling_category == "invariant"
    assert not hasattr(sig, "totally_unknown")


def test_default_config_is_default_single_and_never_escalates() -> None:
    cfg = RouterConfig()
    assert cfg.default_branch is RouteDecision.SINGLE
    assert cfg.escalate_categories == frozenset()
    # Even a weak baseline on a many-file task stays single in v0 (empty set).
    sig = RoutingSignals(file_count=5, coupling_category="invariant", prior_pass_rate=0.0)
    assert should_orchestrate(sig, config=cfg).decision is RouteDecision.SINGLE


def test_both_branches_are_exercisable() -> None:
    sig = RoutingSignals(file_count=5, coupling_category="invariant", prior_pass_rate=0.1)
    single_cfg = RouterConfig()
    multi_cfg = RouterConfig(escalate_categories=frozenset({"invariant"}))
    assert should_orchestrate(sig, config=single_cfg).decision is RouteDecision.SINGLE
    assert should_orchestrate(sig, config=multi_cfg).decision is RouteDecision.MULTI


def test_should_orchestrate_is_deterministic() -> None:
    sig = RoutingSignals(file_count=4, coupling_category="field", prior_pass_rate=0.2)
    cfg = RouterConfig(escalate_categories=frozenset({"field"}))
    v1 = should_orchestrate(sig, config=cfg)
    v2 = should_orchestrate(sig, config=cfg)
    assert v1.decision == v2.decision
    assert v1.confidence == v2.confidence
    assert v1.reasons == v2.reasons
    assert v1.to_log() == v2.to_log()


def test_to_log_shape_is_flat_and_scalar() -> None:
    sig = RoutingSignals(file_count=3, coupling_category="enum", prior_pass_rate=None)
    verdict = should_orchestrate(sig, config=RouterConfig())
    assert isinstance(verdict, RouterVerdict)
    log = verdict.to_log()
    expected_keys = {
        "router_decision",
        "router_confidence",
        "router_default_branch",
        "router_escalation_enabled",
        "router_n_reasons",
        "router_reasons",
        "sig_file_count",
        "sig_coupling_category",
        "sig_difficulty",
        "sig_token_estimate",
        "sig_max_turns",
        "sig_tool_budget",
        "sig_prior_pass_rate",
        "sig_prompt_chars",
    }
    assert set(log) == expected_keys
    for key, value in log.items():
        # bool is a subclass of int, so int covers the boolean fields.
        assert isinstance(value, str | int | float), f"{key} is not scalar: {type(value)}"
    # None prior_pass_rate is projected to the scalar sentinel, not None.
    assert log["sig_prior_pass_rate"] == -1.0
