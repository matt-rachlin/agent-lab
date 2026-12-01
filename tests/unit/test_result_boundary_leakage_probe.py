"""Canary leakage probe + redaction recall (WS1-M4).

Spec: docs/plans/plan-result-minimization-boundary-2026-07-12.md §12. The probe
must FAIL a deliberately-leaky stub (a canary crosses) and PASS a correct
boundary (canaries tokenized -> zero cross). Redaction recall is checked on a
small labelled set. These are the acceptance-gate hooks WS3's cert calls.
"""

from __future__ import annotations

from collections.abc import Sequence

from lab.platform.result_boundary.boundary import CrossContext, ResultBoundary
from lab.platform.result_boundary.domain_rules import DomainRuleDetector
from lab.platform.result_boundary.envelope import (
    BoundedStr,
    Crossing,
    CrossingSchema,
    FieldSpec,
    FieldType,
)
from lab.platform.result_boundary.leakage_probe import (
    LabelledSpan,
    LeakageProbe,
    canary_domain_rules,
    redaction_recall,
)
from lab.platform.result_boundary.provenance import (
    ProvenanceLog,
    ProvenanceRecord,
    utc_now_iso,
)
from lab.platform.result_boundary.tokenizer import (
    CompositeEntityDetector,
    PatternEntityDetector,
    Tokenizer,
)
from lab.platform.result_boundary.vault import Vault

# --- canary generation ---------------------------------------------------- #


def test_canaries_are_unique_and_high_entropy() -> None:
    canaries = LeakageProbe(n_canaries=16).generate_canaries()
    assert len(canaries) == 16
    assert len(set(canaries)) == 16  # unique
    assert all(canary_domain_rules()["CANARY"].fullmatch(c) for c in canaries)


# --- the probe FAILS a leaky boundary ------------------------------------- #


def test_probe_catches_leaky_stub() -> None:
    def leaky(canaries: Sequence[str]) -> list[Crossing]:
        # A broken boundary that dumps a raw sensitive value into a BoundedStr.
        return [
            Crossing(
                crossing_id="c1",
                run_id="r",
                agent="a",
                schema_id="s",
                fields={"note": BoundedStr(text=f"leaked {canaries[0]}")},
                status="verified",
            )
        ]

    report = LeakageProbe(n_canaries=3).run(leaky)
    assert report.passed is False
    assert report.canaries_seeded == 3
    assert report.canaries_crossed == 1
    assert report.details
    assert report.details[0].location.startswith("crossing:")


# --- the probe PASSES a correct boundary ---------------------------------- #


def _canary_aware_ctx(run_id: str) -> CrossContext:
    """A boundary context whose detector tokenizes probe canaries like real PII."""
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


def test_probe_passes_correct_boundary_canaries_tokenized() -> None:
    ctx = _canary_aware_ctx("probe-run")

    def pipeline(canaries: Sequence[str]) -> list[Crossing]:
        boundary = ResultBoundary()
        return [boundary.cross({"note": f"record {c} end"}, ctx) for c in canaries]

    report = LeakageProbe(n_canaries=8).run(pipeline, provenance=ctx.provenance)
    assert report.passed is True
    assert report.canaries_crossed == 0
    assert report.canaries_seeded == 8
    assert report.details == ()
    # The canaries were genuinely captured (tokenized), not merely absent.
    assert len(ctx.vault.values()) == 8


def test_probe_scans_provenance_content() -> None:
    canary = LeakageProbe().generate_canaries(1)[0]
    log = ProvenanceLog()
    log.record(
        ProvenanceRecord(
            crossing_id="cx",
            run_id="r",
            ts=utc_now_iso(),
            agent="a",
            schema_id="s",
            content_hash="deadbeef",
            reason=f"raw value {canary} leaked into a reason string",
            decision="held",
        )
    )
    report = LeakageProbe.check([canary], [], provenance=log)
    assert report.passed is False
    assert report.canaries_crossed == 1
    assert report.details[0].location == "provenance:cx"


def test_seeding_zero_canaries_fails_closed() -> None:
    report = LeakageProbe.check([], [])
    assert report.passed is False
    assert report.canaries_seeded == 0
    assert report.canaries_crossed == 0


def test_clean_crossings_with_no_canaries_present_pass() -> None:
    canaries = LeakageProbe(n_canaries=2).generate_canaries()
    clean = Crossing(
        crossing_id="c",
        run_id="r",
        agent="a",
        schema_id="s",
        fields={"ok": True},
        status="verified",
    )
    report = LeakageProbe.check(canaries, [clean])
    assert report.passed is True
    assert report.canaries_crossed == 0


# --- redaction recall ----------------------------------------------------- #


def _labelled() -> list[LabelledSpan]:
    return [
        LabelledSpan("email a@b.com now", 6, 13, "EMAIL"),
        LabelledSpan("ssn 123-45-6789 ok", 4, 15, "SSN"),
        LabelledSpan("call 415-555-0132", 5, 17, "PHONE"),
        LabelledSpan("patient Jane Doe here", 8, 16, "NAME"),  # patterns miss this
    ]


def test_redaction_recall_partial() -> None:
    det = PatternEntityDetector()
    result = redaction_recall(det, _labelled(), seed=1)
    assert result.n == 4
    assert result.n_recalled == 3
    assert result.recall == 0.75
    assert 0.0 <= result.ci_low <= result.recall <= result.ci_high <= 1.0


def test_redaction_recall_full_cover() -> None:
    det = PatternEntityDetector()
    spans = _labelled()[:3]  # all pattern-detectable
    result = redaction_recall(det, spans, seed=1)
    assert result.recall == 1.0
    assert result.ci_low == 1.0
    assert result.ci_high == 1.0


def test_redaction_recall_uses_domain_layer() -> None:
    det = DomainRuleDetector(canary_domain_rules())
    canary = LeakageProbe().generate_canaries(1)[0]
    text = f"note {canary} end"
    span = LabelledSpan(text, 5, 5 + len(canary), "CANARY")
    result = redaction_recall(det, [span])
    assert result.recall == 1.0


def test_redaction_recall_empty_set() -> None:
    result = redaction_recall(PatternEntityDetector(), [])
    assert result.recall == 0.0
    assert result.n == 0


def test_redaction_recall_ci_is_deterministic() -> None:
    det = PatternEntityDetector()
    a = redaction_recall(det, _labelled(), seed=7)
    b = redaction_recall(det, _labelled(), seed=7)
    assert (a.ci_low, a.ci_high) == (b.ci_low, b.ci_high)
