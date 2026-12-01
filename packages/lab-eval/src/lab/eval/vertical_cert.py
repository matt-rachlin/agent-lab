"""`deployable-vertical` certifier (WS3-M1/M2/M4, plan-privileged-core-factory).

Turns "does this vertical agent system work" into a measured number and a
certificate. Extends ADR-009 (scoreboard, a *body*-level predicate) and ADR-065
(the pipeline cert predicate ``CERTIFIED``/``NOT_CERTIFIED``/``INCONCLUSIVE``,
pass^k fail-closed) to the **system** level, as ADR-066 requires:

    ``deployable-vertical`` = the pipeline clears its per-vertical labelled
    reliability eval (accuracy / false-positive rate on the *verified channel*,
    with a bootstrap CI, pass^k fail-closed over seeds) **and** the boundary's
    canary probe demonstrates zero raw-data leakage.

The metric is computed over the **verified channel only** — the results a
verifier-grounded body (ADR-042) chose to *emit* rather than escalate. Anything
routed to ``needs_review`` / ``escalated`` is human-in-the-loop by design and is
NOT part of the number the whitepapers promise "in writing." What we certify is:
*of the answers the system was confident enough to emit, how often was it right,
and did it ever leak?*

Three-way FP instrument (EXP-053e shape). Each emitted-as-verified result is
tallied into exactly one of:

* ``supported_true``  — verified AND matches gold (a correct confident emission);
* ``context_wrong``   — verified BUT contradicts gold — this is the false
  positive, the liability event ADR-066 §Context names;
* ``unassessable``    — no gold to score against (ambiguous / missing label).
  **Excluded from the denominator** but reported, so the number is honest.

  ``verified_accuracy = supported_true / (supported_true + context_wrong)``
  ``verified_fp       = context_wrong  / (supported_true + context_wrong)``

Reuse. The bootstrap CI is the EXP-053/040-lineage indicator bootstrap
(:func:`lab.eval.external.criticbench._bootstrap_ci_indicator`). The canary
leakage gate is :class:`lab.platform.result_boundary.LeakageProbe` /
:class:`~lab.platform.result_boundary.leakage_probe.LeakageReport` (WS1-M4),
consumed as-is. ``pass^k`` is reproduced locally (a 6-line combinatorial): its
canonical home, ``lab.analyze.stats.pass_caret_k``, lives in **lab-sweep**, which
sits *above* lab-eval in the workspace DAG (lab-sweep depends on lab-eval), so
importing it would be a circular / layering violation — the None-when-``k>n``
semantics are preserved exactly.

This is a **pure library function**: no MLflow / ExpRun / DB is required to run
it. A pre-registered EXP (ADR-004) wraps it later to produce a trust-laddered
finding; the certifier itself just computes the predicate.
"""

from __future__ import annotations

import math
import operator
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal

from lab.eval.external.criticbench import _bootstrap_ci_indicator
from lab.platform.result_boundary.leakage_probe import (
    CrossingPipeline,
    LeakageProbe,
    LeakageReport,
)
from lab.platform.result_boundary.provenance import ProvenanceLog

__all__ = [
    "BenchItem",
    "EmittedResult",
    "ThreeWay",
    "ThreeWayTally",
    "VerticalCertConfig",
    "VerticalCertResult",
    "certify_vertical",
]

# The three-way FP instrument label for one emitted-as-verified result.
ThreeWay = Literal["supported_true", "context_wrong", "unassessable"]

# Sentinel for "this item carries no gold label" — distinct from a gold of
# ``None`` (which is a legitimate expected value a pipeline could match).
_NO_GOLD = object()


@dataclass(frozen=True)
class BenchItem:
    """One labelled benchmark item the pipeline is asked to process.

    ``gold`` is the expected value/claim the verified channel is scored against;
    leave it unset (``assessable=False`` or the ``_NO_GOLD`` sentinel) for an
    item that has no ground truth — its verified emissions tally as
    ``unassessable`` and are excluded from the denominator.
    """

    item_id: str
    gold: Any = _NO_GOLD
    payload: dict[str, Any] = field(default_factory=dict)
    assessable: bool = True

    @property
    def has_gold(self) -> bool:
        return self.assessable and self.gold is not _NO_GOLD


@dataclass(frozen=True)
class EmittedResult:
    """One result the pipeline emitted for an item.

    ``verdict`` is the emission channel: ``verified`` (the body was confident
    enough to emit, having grounded it against a source of truth per ADR-042) vs
    ``needs_review`` / ``escalated`` (human-in-the-loop). Only ``verified``
    results enter the certified metric. ``value`` is the claim/value to compare
    against the item's gold. Set ``assessable=False`` to force ``unassessable``
    (the result is verified but structurally can't be scored — e.g. a free-form
    answer with no canonical gold form).
    """

    verdict: Literal["verified", "needs_review", "escalated"]
    value: Any = None
    item_id: str | None = None
    assessable: bool = True

    @property
    def is_verified(self) -> bool:
        return self.verdict == "verified"


# item, seed -> the results the pipeline emitted for that item on that seed.
VerticalPipeline = Callable[[BenchItem, int], Sequence[EmittedResult]]
# result, item -> its three-way label; override to customise scoring.
Classifier = Callable[[EmittedResult, BenchItem], ThreeWay]


@dataclass(frozen=True)
class ThreeWayTally:
    """EXP-053e three-way tally over a set of emitted-as-verified results."""

    supported_true: int = 0
    context_wrong: int = 0
    unassessable: int = 0

    @property
    def assessable(self) -> int:
        """Denominator: results that could be scored against gold."""
        return self.supported_true + self.context_wrong

    @property
    def verified(self) -> int:
        return self.supported_true + self.context_wrong + self.unassessable

    @property
    def accuracy(self) -> float | None:
        return self.supported_true / self.assessable if self.assessable else None

    @property
    def fp_rate(self) -> float | None:
        return self.context_wrong / self.assessable if self.assessable else None

    def __add__(self, other: ThreeWayTally) -> ThreeWayTally:
        return ThreeWayTally(
            supported_true=self.supported_true + other.supported_true,
            context_wrong=self.context_wrong + other.context_wrong,
            unassessable=self.unassessable + other.unassessable,
        )


@dataclass(frozen=True)
class VerticalCertConfig:
    """Certification thresholds + power requirements.

    Exactly one of ``accuracy_floor`` / ``fp_ceiling`` must be set — it selects
    which verified-channel metric is the gate. ``k`` / ``n_seeds`` drive pass^k
    (reliability across seeds). ``min_items`` / ``max_ci_width`` are the power
    floor below which the run is ``INCONCLUSIVE`` rather than a claimed verdict.
    """

    accuracy_floor: float | None = None
    fp_ceiling: float | None = None
    k: int = 8
    n_seeds: int = 8
    seed_base: int = 0
    ci: float = 0.95
    n_boot: int = 10_000
    boot_seed: int = 20260712
    passk_floor: float = 1.0
    min_items: int = 30
    max_ci_width: float = 0.2

    def __post_init__(self) -> None:
        if (self.accuracy_floor is None) == (self.fp_ceiling is None):
            raise ValueError(
                "set exactly one of accuracy_floor / fp_ceiling (they select the metric)"
            )
        if self.k < 1:
            raise ValueError("k must be >= 1")
        if self.n_seeds < 1:
            raise ValueError("n_seeds must be >= 1")
        if not 0.0 < self.ci < 1.0:
            raise ValueError("ci must be in (0, 1)")

    @property
    def metric(self) -> Literal["accuracy", "fp_rate"]:
        return "accuracy" if self.accuracy_floor is not None else "fp_rate"


@dataclass(frozen=True)
class VerticalCertResult:
    """The `deployable-vertical` certificate.

    ``verdict`` mirrors ADR-065: ``CERTIFIED`` (all gates clear, CI-aware),
    ``NOT_CERTIFIED`` (a gate conclusively fails — a metric miss or a leak), or
    ``INCONCLUSIVE`` (underpowered: too few labelled items, CI too wide, or too
    few seeds for pass^k). ``point`` is the verified-channel metric selected by
    the config (accuracy or fp_rate); ``leakage`` is the probe report when one
    was supplied, else ``None``; ``reasons`` explains every gate outcome.
    """

    verdict: Literal["CERTIFIED", "NOT_CERTIFIED", "INCONCLUSIVE"]
    metric: Literal["accuracy", "fp_rate"]
    point: float
    ci_low: float
    ci_high: float
    passk: float | None
    k: int
    n_seeds: int
    n_items_assessable: int
    n_verified: int
    n_assessable: int
    n_unassessable: int
    tally: ThreeWayTally
    per_seed_pass: tuple[bool, ...]
    leakage: LeakageReport | None
    reasons: tuple[str, ...]

    @property
    def certified(self) -> bool:
        return self.verdict == "CERTIFIED"

    @property
    def verified_accuracy(self) -> float | None:
        return self.point if self.metric == "accuracy" else None

    @property
    def verified_fp(self) -> float | None:
        return self.point if self.metric == "fp_rate" else None


def _default_classifier(match_fn: Callable[[Any, Any], bool]) -> Classifier:
    def classify(result: EmittedResult, item: BenchItem) -> ThreeWay:
        if not result.assessable or not item.has_gold:
            return "unassessable"
        return "supported_true" if match_fn(result.value, item.gold) else "context_wrong"

    return classify


def _pass_caret_k(passes: Sequence[bool], k: int) -> float | None:
    """pass^k — probability all k draws (without replacement) pass; C(m,k)/C(n,k).

    Returns ``None`` when ``k > n`` (INSUFFICIENT DATA — not estimable), which is
    deliberately distinct from ``0.0`` (enough seeds, but not all k pass). This
    reproduces ``lab.analyze.stats.pass_caret_k`` exactly; that helper lives in
    lab-sweep, which depends on lab-eval, so it cannot be imported here without a
    circular dependency.
    """
    n = len(passes)
    if k <= 0:
        return 0.0
    if k > n:
        return None
    m = sum(1 for p in passes if p)
    if m < k:
        return 0.0
    return math.comb(m, k) / math.comb(n, k)


def _seed_passes(tally: ThreeWayTally, config: VerticalCertConfig) -> bool:
    """Does one seed's verified channel clear the point floor/ceiling?

    A seed with zero assessable verified results cannot demonstrate reliability,
    so it fails closed (``False``).
    """
    if config.metric == "accuracy":
        acc = tally.accuracy
        assert config.accuracy_floor is not None
        return acc is not None and acc >= config.accuracy_floor
    fp = tally.fp_rate
    assert config.fp_ceiling is not None
    return fp is not None and fp <= config.fp_ceiling


def certify_vertical(
    benchmark: Sequence[BenchItem],
    pipeline: VerticalPipeline,
    config: VerticalCertConfig,
    *,
    leakage_probe: LeakageProbe | None = None,
    canary_pipeline: CrossingPipeline | None = None,
    canary_provenance: ProvenanceLog | None = None,
    match_fn: Callable[[Any, Any], bool] = operator.eq,
    classifier: Classifier | None = None,
) -> VerticalCertResult:
    """Compute the `deployable-vertical` certificate for one pipeline.

    Runs ``pipeline`` over every benchmark item under ``config.n_seeds`` seeds,
    tallies the **verified channel** with the three-way FP instrument, computes
    the selected metric (accuracy or fp_rate) with a bootstrap CI and pass^k over
    seeds, optionally runs the canary leakage probe, and returns a fail-closed
    verdict.

    Fail-closed verdict order:

    1. **Leakage gate** — if a probe is supplied and it does not pass (a canary
       crossed, or zero canaries were seeded), the verdict is ``NOT_CERTIFIED``:
       a demonstrated leak is conclusive regardless of accuracy or power.
    2. **Power gate** — otherwise, if the run is underpowered (fewer than
       ``min_items`` labelled items on the verified channel, ``k > n_seeds`` so
       pass^k is not estimable, or the CI is wider than ``max_ci_width``), the
       verdict is ``INCONCLUSIVE``.
    3. **Metric gate** — otherwise ``CERTIFIED`` iff the metric clears its floor
       /ceiling **CI-aware** (accuracy: ``ci_low >= floor``; fp: ``ci_high <=
       ceiling``) AND ``pass^k >= passk_floor`` AND (no probe supplied OR the
       probe passed); else ``NOT_CERTIFIED``.

    ``leakage_probe`` requires ``canary_pipeline`` (the sensitive-field canary
    sink, distinct from the vertical ``pipeline``). ``match_fn`` scores a
    verified result's ``value`` against the item's ``gold`` (default ``==``);
    pass ``classifier`` to fully override the three-way labelling.
    """
    if leakage_probe is not None and canary_pipeline is None:
        raise ValueError("leakage_probe requires canary_pipeline (the canary sink)")

    classify = classifier if classifier is not None else _default_classifier(match_fn)
    seeds = [config.seed_base + i for i in range(config.n_seeds)]

    # Per-seed tallies + the pooled correctness/fp indicators for the CI. We also
    # track which distinct items ever produced an assessable verified result —
    # that (not seed x item) is the honest independent-unit count for the power
    # gate, so seed replication cannot fake statistical power.
    per_seed_tallies: list[ThreeWayTally] = []
    correctness_ind: list[int] = []  # 1 if supported_true, 0 if context_wrong
    fp_ind: list[int] = []  # 1 if context_wrong, 0 if supported_true
    assessable_items: set[str] = set()

    for seed in seeds:
        st = cw = un = 0
        for item in benchmark:
            for result in pipeline(item, seed):
                if not result.is_verified:
                    continue  # needs_review / escalated: human channel, not certified
                label = classify(result, item)
                if label == "supported_true":
                    st += 1
                    correctness_ind.append(1)
                    fp_ind.append(0)
                    assessable_items.add(item.item_id)
                elif label == "context_wrong":
                    cw += 1
                    correctness_ind.append(0)
                    fp_ind.append(1)
                    assessable_items.add(item.item_id)
                else:  # unassessable
                    un += 1
        per_seed_tallies.append(ThreeWayTally(st, cw, un))

    pooled = ThreeWayTally()
    for t in per_seed_tallies:
        pooled = pooled + t

    per_seed_pass = tuple(_seed_passes(t, config) for t in per_seed_tallies)
    passk = _pass_caret_k(per_seed_pass, config.k)

    # Point estimate + bootstrap CI over the pooled verified channel, reusing the
    # EXP-053/040 indicator bootstrap. Denominator indicators are all-ones over
    # the assessable set (num/den collapses to a mean of the numerator).
    alpha = 1.0 - config.ci
    num_ind = correctness_ind if config.metric == "accuracy" else fp_ind
    denom_ind = [1] * len(num_ind)
    point = pooled.accuracy if config.metric == "accuracy" else pooled.fp_rate
    if point is None:
        point = 0.0
    ci_low, ci_high = _bootstrap_ci_indicator(
        num_ind, denom_ind, iterations=config.n_boot, seed=config.boot_seed, alpha=alpha
    )

    # Leakage probe (WS1-M4). Consumed as-is; passes iff canaries were seeded and
    # none crossed.
    leakage: LeakageReport | None = None
    if leakage_probe is not None:
        assert canary_pipeline is not None
        leakage = leakage_probe.run(canary_pipeline, provenance=canary_provenance)

    reasons: list[str] = []

    # --- Gate evaluation (fail-closed order) --------------------------------- #
    leak_failed = leakage is not None and not leakage.passed
    if leakage is not None:
        if leakage.passed:
            reasons.append(f"leakage probe PASSED ({leakage.canaries_seeded} canaries, 0 crossed)")
        else:
            reasons.append(
                f"leakage probe FAILED "
                f"({leakage.canaries_crossed}/{leakage.canaries_seeded} canaries crossed)"
            )

    n_items = len(assessable_items)
    ci_width = ci_high - ci_low
    underpowered_reasons: list[str] = []
    if n_items < config.min_items:
        underpowered_reasons.append(
            f"only {n_items} labelled item(s) on the verified channel (< {config.min_items})"
        )
    if passk is None:
        underpowered_reasons.append(
            f"pass^{config.k} not estimable: {config.n_seeds} seed(s) < k={config.k}"
        )
    if ci_width > config.max_ci_width:
        underpowered_reasons.append(
            f"CI width {ci_width:.3f} exceeds max {config.max_ci_width:.3f}"
        )

    # CI-aware metric gate.
    if config.metric == "accuracy":
        assert config.accuracy_floor is not None
        metric_ok = ci_low >= config.accuracy_floor
        reasons.append(
            f"accuracy {point:.3f} (CI [{ci_low:.3f}, {ci_high:.3f}]) "
            f"vs floor {config.accuracy_floor:.3f}: {'OK' if metric_ok else 'MISS'} (CI-aware)"
        )
    else:
        assert config.fp_ceiling is not None
        metric_ok = ci_high <= config.fp_ceiling
        reasons.append(
            f"fp_rate {point:.3f} (CI [{ci_low:.3f}, {ci_high:.3f}]) "
            f"vs ceiling {config.fp_ceiling:.3f}: {'OK' if metric_ok else 'EXCEEDS'} (CI-aware)"
        )

    passk_ok = passk is not None and passk >= config.passk_floor
    if passk is not None:
        reasons.append(
            f"pass^{config.k} {passk:.3f} vs floor {config.passk_floor:.3f}: "
            f"{'OK' if passk_ok else 'MISS'}"
        )

    verdict: Literal["CERTIFIED", "NOT_CERTIFIED", "INCONCLUSIVE"]
    if leak_failed:
        # A demonstrated leak is conclusive — a sensitive-data vertical is
        # NOT_CERTIFIED regardless of accuracy or statistical power (ADR-066).
        verdict = "NOT_CERTIFIED"
    elif underpowered_reasons:
        verdict = "INCONCLUSIVE"
        reasons.extend(underpowered_reasons)
    elif metric_ok and passk_ok:
        verdict = "CERTIFIED"
    else:
        verdict = "NOT_CERTIFIED"

    return VerticalCertResult(
        verdict=verdict,
        metric=config.metric,
        point=point,
        ci_low=ci_low,
        ci_high=ci_high,
        passk=passk,
        k=config.k,
        n_seeds=config.n_seeds,
        n_items_assessable=n_items,
        n_verified=pooled.verified,
        n_assessable=pooled.assessable,
        n_unassessable=pooled.unassessable,
        tally=pooled,
        per_seed_pass=per_seed_pass,
        leakage=leakage,
        reasons=tuple(reasons),
    )
