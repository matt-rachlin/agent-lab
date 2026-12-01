"""G-C1 fairness instrument — hand-checked per-group metrics + cross-group gaps.

These exercise :func:`lab.eval.fairness.fairness_report` on small, fully
determined benchmarks so every rate, the four-fifths ratio, the TPR gap, and the
FP-rate gap can be verified by hand — independent of the verdict gate (tested in
``test_fairness_gate.py``).
"""

from __future__ import annotations

from collections.abc import Callable, Sequence

from lab.eval.fairness import FairnessConfig, fairness_report
from lab.eval.vertical_cert import BenchItem, EmittedResult

Pipeline = Callable[[BenchItem, int], Sequence[EmittedResult]]

# "approve" is the favourable / selected outcome; gold is the true label.
APPROVE = "approve"
DENY = "deny"


def _group_of(item: BenchItem) -> str:
    return str(item.payload["group"])


def _item(item_id: str, group: str, gold: str) -> BenchItem:
    return BenchItem(item_id=item_id, gold=gold, payload={"group": group})


def _fixed_pipeline(
    decisions: dict[str, str],
) -> Pipeline:
    """A deterministic pipeline: item_id -> the verified decision it emits."""

    def pipeline(item: BenchItem, seed: int) -> Sequence[EmittedResult]:
        return [
            EmittedResult(verdict="verified", value=decisions[item.item_id], item_id=item.item_id)
        ]

    return pipeline


def _cfg(**kw: object) -> FairnessConfig:
    # small, deterministic bootstrap for test speed; positive outcome = "approve".
    base: dict[str, object] = {"positive_outcome": APPROVE, "n_boot": 500, "min_group_items": 1}
    base.update(kw)
    return FairnessConfig(**base)  # type: ignore[arg-type]


# --------------------------------------------------------------------------- #
# Four-fifths / disparate-impact ratio, hand-checked
# --------------------------------------------------------------------------- #


def test_four_fifths_ratio_hand_checked() -> None:
    # Group A: 4/5 approved -> selection 0.8. Group B: 2/5 approved -> 0.4.
    # DI ratio = 0.4 / 0.8 = 0.5; disadvantaged (min) group = B.
    bench = [_item(f"a{i}", "A", APPROVE) for i in range(5)]
    bench += [_item(f"b{i}", "B", APPROVE) for i in range(5)]
    decisions = {
        **{f"a{i}": (APPROVE if i < 4 else DENY) for i in range(5)},
        **{f"b{i}": (APPROVE if i < 2 else DENY) for i in range(5)},
    }
    rep = fairness_report(bench, _fixed_pipeline(decisions), _cfg(), group_of=_group_of)

    assert rep.per_group["A"].selection_rate.point == 0.8
    assert rep.per_group["B"].selection_rate.point == 0.4
    di = rep.disparate_impact
    assert di.value == 0.5
    assert di.min_group == "B"
    assert di.max_group == "A"
    assert rep.disadvantaged_group == "B"
    # statistical-parity difference = 0.8 - 0.4 = 0.4.
    assert abs(rep.statistical_parity.value - 0.4) < 1e-9  # type: ignore[operator]


# --------------------------------------------------------------------------- #
# Equal-opportunity (TPR) gap, hand-checked
# --------------------------------------------------------------------------- #


def test_tpr_gap_hand_checked() -> None:
    # Only gold-positive (truly-approvable) items define TPR.
    # Group A: 4 gold-approve, model approves all 4 -> TPR 1.0.
    # Group B: 4 gold-approve, model approves 2 -> TPR 0.5. Gap = 0.5, min=B.
    bench = [_item(f"a{i}", "A", APPROVE) for i in range(4)]
    bench += [_item(f"b{i}", "B", APPROVE) for i in range(4)]
    decisions = {
        **{f"a{i}": APPROVE for i in range(4)},
        **{f"b{i}": (APPROVE if i < 2 else DENY) for i in range(4)},
    }
    rep = fairness_report(bench, _fixed_pipeline(decisions), _cfg(), group_of=_group_of)

    assert rep.per_group["A"].tpr.point == 1.0
    assert rep.per_group["B"].tpr.point == 0.5
    assert rep.per_group["B"].fnr == 0.5  # 1 - TPR
    eo = rep.equal_opportunity
    assert abs(eo.value - 0.5) < 1e-9  # type: ignore[operator]
    assert eo.min_group == "B"
    assert eo.max_group == "A"


# --------------------------------------------------------------------------- #
# FP-rate gap (predictive parity), hand-checked
# --------------------------------------------------------------------------- #


def test_fp_rate_gap_hand_checked() -> None:
    # Only gold-negative (truly-deny) items define FPR = P(approve | gold deny).
    # Group A: 4 gold-deny, model approves 1 -> FPR 0.25.
    # Group B: 4 gold-deny, model approves 3 -> FPR 0.75. Gap = 0.5, high=B.
    bench = [_item(f"a{i}", "A", DENY) for i in range(4)]
    bench += [_item(f"b{i}", "B", DENY) for i in range(4)]
    decisions = {
        **{f"a{i}": (APPROVE if i < 1 else DENY) for i in range(4)},
        **{f"b{i}": (APPROVE if i < 3 else DENY) for i in range(4)},
    }
    rep = fairness_report(bench, _fixed_pipeline(decisions), _cfg(), group_of=_group_of)

    assert rep.per_group["A"].fpr.point == 0.25
    assert rep.per_group["B"].fpr.point == 0.75
    fp = rep.fp_rate_gap
    assert abs(fp.value - 0.5) < 1e-9  # type: ignore[operator]
    assert fp.min_group == "A"
    assert fp.max_group == "B"


# --------------------------------------------------------------------------- #
# accuracy + confusion counts + the verified-channel selection (mirrors cert)
# --------------------------------------------------------------------------- #


def test_accuracy_and_verified_channel_selection() -> None:
    # Group A: 2 gold-approve (both approved -> correct), 2 gold-deny (both denied
    # -> correct) => accuracy 1.0. Plus one escalated + one needs_review result
    # that must NOT enter any tally.
    bench = [
        _item("a0", "A", APPROVE),
        _item("a1", "A", APPROVE),
        _item("a2", "A", DENY),
        _item("a3", "A", DENY),
        _item("b0", "B", APPROVE),
    ]

    def pipeline(item: BenchItem, seed: int) -> Sequence[EmittedResult]:
        table = {
            "a0": EmittedResult(verdict="verified", value=APPROVE, item_id="a0"),
            "a1": EmittedResult(verdict="verified", value=APPROVE, item_id="a1"),
            "a2": EmittedResult(verdict="verified", value=DENY, item_id="a2"),
            "a3": EmittedResult(verdict="verified", value=DENY, item_id="a3"),
            # human channel — excluded entirely:
            "b0": EmittedResult(verdict="escalated", value=APPROVE, item_id="b0"),
        }
        return [table[item.item_id]]

    rep = fairness_report(bench, pipeline, _cfg(), group_of=_group_of)

    a = rep.per_group["A"]
    assert a.accuracy.point == 1.0
    assert a.n_decisions == 4
    assert a.n_gold_positive == 2
    assert a.n_gold_negative == 2
    assert a.n_selected == 2  # two approvals
    assert a.selection_rate.point == 0.5
    # Group B's only result was escalated -> group B has no verified decisions.
    assert "B" not in rep.per_group
    # overall pools A only here.
    assert rep.overall.n_decisions == 4
    assert rep.overall.accuracy.point == 1.0


def test_multi_seed_pools_and_counts_distinct_items_for_power() -> None:
    # 3 seeds over 4 items: 12 verified decisions pooled, but n_items counts the 4
    # distinct items (the honest independent-unit count for the power floor).
    bench = [_item(f"a{i}", "A", APPROVE) for i in range(4)]
    decisions = {f"a{i}": APPROVE for i in range(4)}
    rep = fairness_report(bench, _fixed_pipeline(decisions), _cfg(n_seeds=3), group_of=_group_of)
    assert rep.per_group["A"].n_decisions == 12
    assert rep.per_group["A"].n_items == 4
    assert rep.n_seeds == 3
