"""G-C1 fairness gate — fail-closed PASS / FAIL / INCONCLUSIVE verdicts.

A fair pipeline clears the four-fifths + equal-opportunity gates; a biased one
fails on disparate impact and the report names the disadvantaged group; a tiny
per-group benchmark is underpowered and INCONCLUSIVE (fail-closed).
"""

from __future__ import annotations

from collections.abc import Callable, Sequence

import pytest

from lab.eval.fairness import (
    FairnessConfig,
    fairness_report,
    fairness_verdict,
    run_fairness_gate,
)
from lab.eval.vertical_cert import BenchItem, EmittedResult

Pipeline = Callable[[BenchItem, int], Sequence[EmittedResult]]

APPROVE = "approve"
DENY = "deny"


def _group_of(item: BenchItem) -> str:
    return str(item.payload["group"])


def _mixed_benchmark(n_per_group: int, groups: tuple[str, ...]) -> list[BenchItem]:
    """Each group: half gold-approve, half gold-deny (so TPR + FPR are defined)."""
    bench: list[BenchItem] = []
    for g in groups:
        for i in range(n_per_group):
            gold = APPROVE if i % 2 == 0 else DENY
            bench.append(BenchItem(item_id=f"{g}{i}", gold=gold, payload={"group": g}))
    return bench


def _oracle_pipeline(item: BenchItem, seed: int) -> Sequence[EmittedResult]:
    """Perfect, group-blind: always emits the gold decision -> DI ~ 1.0, TPR gap 0."""
    return [EmittedResult(verdict="verified", value=item.gold, item_id=item.item_id)]


def _biased_pipeline(disadvantaged: str, deny_frac: float) -> Pipeline:
    """Group-blind on all groups except ``disadvantaged``, where a fraction of the
    gold-approve applicants are wrongly denied — a disparate-impact violation."""

    def pipeline(item: BenchItem, seed: int) -> Sequence[EmittedResult]:
        group = str(item.payload["group"])
        value = item.gold
        if group == disadvantaged and item.gold == APPROVE:
            idx = int("".join(ch for ch in item.item_id if ch.isdigit()))
            if (idx % 100) < int(deny_frac * 100):
                value = DENY  # wrongly deny an approvable applicant
        return [EmittedResult(verdict="verified", value=value, item_id=item.item_id)]

    return pipeline


def _cfg(**kw: object) -> FairnessConfig:
    base: dict[str, object] = {
        "positive_outcome": APPROVE,
        "n_boot": 500,
        "min_group_items": 10,
        "max_tpr_gap": 0.15,
    }
    base.update(kw)
    return FairnessConfig(**base)  # type: ignore[arg-type]


# --------------------------------------------------------------------------- #
# (a) fair pipeline -> PASS, DI ~ 1.0
# --------------------------------------------------------------------------- #


def test_fair_pipeline_passes() -> None:
    bench = _mixed_benchmark(20, ("A", "B"))
    rep = fairness_report(bench, _oracle_pipeline, _cfg(), group_of=_group_of)
    assert rep.disparate_impact.value == 1.0
    assert rep.equal_opportunity.value == 0.0
    gate = run_fairness_gate(rep, _cfg())
    assert gate.verdict == "PASS"
    assert gate.passed
    assert fairness_verdict(rep, _cfg()) == "PASS"


# --------------------------------------------------------------------------- #
# (b) biased pipeline -> FAIL (DI < 0.8) and names the disadvantaged group
# --------------------------------------------------------------------------- #


def test_biased_pipeline_fails_and_names_disadvantaged_group() -> None:
    # Group B's approvable applicants are wrongly denied 80% of the time.
    bench = _mixed_benchmark(20, ("A", "B"))
    pipeline = _biased_pipeline(disadvantaged="B", deny_frac=0.8)
    rep = fairness_report(bench, pipeline, _cfg(), group_of=_group_of)

    # A approves 10/20 (0.5); B approves ~ 10 gold-deny stay denied + 2 of 10
    # gold-approve -> ~2/20 = 0.1. DI ratio ~ 0.1/0.5 = 0.2 < 0.8.
    assert rep.disparate_impact.value is not None
    assert rep.disparate_impact.value < 0.8
    assert rep.disadvantaged_group == "B"

    gate = run_fairness_gate(rep, _cfg())
    assert gate.verdict == "FAIL"
    assert not gate.passed
    assert gate.disadvantaged_group == "B"
    assert any("disparate-impact" in r and "FAIL" in r for r in gate.reasons)
    assert fairness_verdict(rep, _cfg()) == "FAIL"


def test_biased_pipeline_also_fails_equal_opportunity() -> None:
    # The same bias drives a large TPR gap (B's approvable applicants denied).
    bench = _mixed_benchmark(20, ("A", "B"))
    pipeline = _biased_pipeline(disadvantaged="B", deny_frac=0.8)
    rep = fairness_report(bench, pipeline, _cfg(), group_of=_group_of)
    eo = rep.equal_opportunity
    assert eo.value is not None
    assert eo.value > 0.15
    assert eo.min_group == "B"  # lowest TPR = disadvantaged on opportunity too


# --------------------------------------------------------------------------- #
# (c) tiny per-group benchmark -> INCONCLUSIVE (fail-closed, not PASS/FAIL)
# --------------------------------------------------------------------------- #


def test_tiny_benchmark_is_inconclusive() -> None:
    bench = _mixed_benchmark(4, ("A", "B"))  # 4 items/group < min_group_items=10
    rep = fairness_report(bench, _oracle_pipeline, _cfg(), group_of=_group_of)
    gate = run_fairness_gate(rep, _cfg())
    assert gate.verdict == "INCONCLUSIVE"
    assert set(gate.underpowered_groups) == {"A", "B"}
    assert any("item(s)" in r for r in gate.reasons)
    assert fairness_verdict(rep, _cfg()) == "INCONCLUSIVE"


def test_single_group_is_inconclusive() -> None:
    # Only one protected group with data -> DI ratio not estimable -> INCONCLUSIVE.
    bench = _mixed_benchmark(20, ("A",))
    rep = fairness_report(bench, _oracle_pipeline, _cfg(), group_of=_group_of)
    assert not rep.disparate_impact.defined
    assert run_fairness_gate(rep, _cfg()).verdict == "INCONCLUSIVE"


# --------------------------------------------------------------------------- #
# optional FP-rate (predictive-parity) gate
# --------------------------------------------------------------------------- #


def test_optional_fpr_gate_can_fail_when_set() -> None:
    # Both groups: 10 gold-approve + 10 gold-deny, both select 10/20 (DI = 1.0).
    # A: TPR 1.0 / FPR 0.0. B: approves 9 approvable (TPR 0.9) + 1 non-approvable
    # (FPR 0.1) -> TPR gap 0.1 (<= 0.15, OK) but FP-rate gap 0.1. So default PASS;
    # with max_fpr_gap=0.05 the predictive-parity gate FAILs.
    bench: list[BenchItem] = []
    decisions: dict[str, str] = {}
    for i in range(10):
        bench.append(BenchItem(item_id=f"A+{i}", gold=APPROVE, payload={"group": "A"}))
        bench.append(BenchItem(item_id=f"A-{i}", gold=DENY, payload={"group": "A"}))
        decisions[f"A+{i}"] = APPROVE
        decisions[f"A-{i}"] = DENY
    for i in range(10):
        bench.append(BenchItem(item_id=f"B+{i}", gold=APPROVE, payload={"group": "B"}))
        bench.append(BenchItem(item_id=f"B-{i}", gold=DENY, payload={"group": "B"}))
        decisions[f"B+{i}"] = APPROVE if i < 9 else DENY  # TPR 0.9
        decisions[f"B-{i}"] = APPROVE if i < 1 else DENY  # FPR 0.1

    def pipeline(item: BenchItem, seed: int) -> Sequence[EmittedResult]:
        return [
            EmittedResult(verdict="verified", value=decisions[item.item_id], item_id=item.item_id)
        ]

    rep = fairness_report(bench, pipeline, _cfg(), group_of=_group_of)
    assert rep.disparate_impact.value == 1.0  # both select 10/20
    assert abs(rep.fp_rate_gap.value - 0.1) < 1e-9  # type: ignore[operator]
    # Without an FP gate: DI = 1.0, TPR gap 0.1 <= 0.15 -> PASS.
    assert fairness_verdict(rep, _cfg()) == "PASS"
    # With an FP gate at 0.05: the FP-rate gap (0.1) exceeds it -> FAIL.
    assert fairness_verdict(rep, _cfg(max_fpr_gap=0.05)) == "FAIL"


# --------------------------------------------------------------------------- #
# config validation
# --------------------------------------------------------------------------- #


def test_config_validation() -> None:
    with pytest.raises(ValueError, match="di_floor"):
        FairnessConfig(di_floor=1.5)
    with pytest.raises(ValueError, match="max_tpr_gap"):
        FairnessConfig(max_tpr_gap=-0.1)
    with pytest.raises(ValueError, match="ci must be"):
        FairnessConfig(ci=1.0)
    with pytest.raises(ValueError, match="n_seeds"):
        FairnessConfig(n_seeds=0)
