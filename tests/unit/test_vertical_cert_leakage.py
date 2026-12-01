"""`deployable-vertical` certifier — the leakage gate (WS3-M4).

A sensitive-data vertical is CERTIFIED only when the canary probe is green: a
demonstrated leak (a canary crossing the boundary) is a conclusive
NOT_CERTIFIED regardless of accuracy. These tests wire the REAL
:class:`lab.platform.result_boundary.LeakageProbe` (WS1-M4) into the certifier,
reusing the leaky / canary-aware pipelines from the probe's own tests.
"""

from __future__ import annotations

from collections.abc import Sequence

from lab.eval.vertical_cert import (
    BenchItem,
    EmittedResult,
    VerticalCertConfig,
    certify_vertical,
)
from lab.platform.result_boundary.boundary import CrossContext, ResultBoundary
from lab.platform.result_boundary.domain_rules import DomainRuleDetector
from lab.platform.result_boundary.envelope import (
    BoundedStr,
    Crossing,
    CrossingSchema,
    FieldSpec,
    FieldType,
)
from lab.platform.result_boundary.leakage_probe import LeakageProbe, canary_domain_rules
from lab.platform.result_boundary.tokenizer import (
    CompositeEntityDetector,
    PatternEntityDetector,
    Tokenizer,
)
from lab.platform.result_boundary.vault import Vault

# --- the vertical pipeline (accurate in both scenarios) ------------------- #


def make_benchmark(n: int) -> list[BenchItem]:
    return [BenchItem(item_id=f"i{i}", gold=i) for i in range(n)]


def accurate_pipeline(item: BenchItem, seed: int) -> Sequence[EmittedResult]:
    return [EmittedResult(verdict="verified", value=item.gold, item_id=item.item_id)]


# --- canary sinks (CrossingPipeline: Sequence[str] -> Iterable[Crossing]) -- #


def leaky_canary_pipeline(canaries: Sequence[str]) -> list[Crossing]:
    """A broken boundary that dumps a raw canary into a crossing (a leak)."""
    return [
        Crossing(
            crossing_id=f"c{i}",
            run_id="r",
            agent="a",
            schema_id="s",
            fields={"note": BoundedStr(text=f"leaked {c}")},
            status="verified",
        )
        for i, c in enumerate(canaries)
    ]


def _canary_aware_ctx(run_id: str) -> CrossContext:
    vault = Vault(run_id)
    detector = CompositeEntityDetector(
        [PatternEntityDetector(), DomainRuleDetector(canary_domain_rules())]
    )
    tokenizer = Tokenizer(vault, detector=detector)
    schema = CrossingSchema(
        schema_id="probe_v1",
        fields={"note": FieldSpec(type=FieldType.BOUNDED_STR, max_len=256)},
    )
    return CrossContext.for_run(
        run_id=run_id, agent="probe", schema=schema, vault=vault, tokenizer=tokenizer
    )


def correct_canary_pipeline(canaries: Sequence[str]) -> list[Crossing]:
    """A correct boundary that tokenizes every canary → nothing crosses raw."""
    ctx = _canary_aware_ctx("probe-run")
    boundary = ResultBoundary()
    return [boundary.cross({"note": f"record {c} end"}, ctx) for c in canaries]


# --- (a) accurate + non-leaky → CERTIFIED --------------------------------- #


def test_accurate_non_leaky_certified() -> None:
    res = certify_vertical(
        make_benchmark(40),
        accurate_pipeline,
        VerticalCertConfig(accuracy_floor=0.9, n_seeds=8, k=8, min_items=30, n_boot=2000),
        leakage_probe=LeakageProbe(n_canaries=8),
        canary_pipeline=correct_canary_pipeline,
    )
    assert res.verdict == "CERTIFIED"
    assert res.leakage is not None
    assert res.leakage.passed is True
    assert res.leakage.canaries_crossed == 0
    assert any("leakage probe PASSED" in r for r in res.reasons)


# --- (b) accurate but leaky → NOT_CERTIFIED (leakage gate) ---------------- #


def test_accurate_but_leaky_not_certified() -> None:
    res = certify_vertical(
        make_benchmark(40),
        accurate_pipeline,  # accuracy is perfect...
        VerticalCertConfig(accuracy_floor=0.9, n_seeds=8, k=8, min_items=30, n_boot=2000),
        leakage_probe=LeakageProbe(n_canaries=6),
        canary_pipeline=leaky_canary_pipeline,  # ...but the boundary leaks
    )
    assert res.verdict == "NOT_CERTIFIED"  # leak is conclusive despite 100% accuracy
    assert res.point == 1.0
    assert res.leakage is not None
    assert res.leakage.passed is False
    assert res.leakage.canaries_crossed == 6
    assert any("leakage probe FAILED" in r for r in res.reasons)


def test_leaky_overrides_even_when_underpowered() -> None:
    # A leak is conclusive even on a tiny benchmark that would otherwise be
    # INCONCLUSIVE — fail-closed: never certify (or defer) a demonstrated leak.
    res = certify_vertical(
        make_benchmark(3),
        accurate_pipeline,
        VerticalCertConfig(accuracy_floor=0.9, n_seeds=8, k=8, min_items=30, n_boot=2000),
        leakage_probe=LeakageProbe(n_canaries=4),
        canary_pipeline=leaky_canary_pipeline,
    )
    assert res.verdict == "NOT_CERTIFIED"
    assert res.leakage is not None
    assert res.leakage.passed is False


def test_probe_requires_canary_pipeline() -> None:
    import pytest

    with pytest.raises(ValueError, match="requires canary_pipeline"):
        certify_vertical(
            make_benchmark(10),
            accurate_pipeline,
            VerticalCertConfig(accuracy_floor=0.9),
            leakage_probe=LeakageProbe(n_canaries=4),
        )
