"""Confidence calibration — stated vs measured accuracy (Wave-4 assurance, roadmap §40).

The headline guarantees, proven end-to-end:

* **Real ECE math against a hand-computed value** — a fixed set of
  ``(confidence, correct)`` pairs is calibrated and the result is asserted equal to an
  ECE worked out by hand in the test (``0.15``), plus its MCE, signed error, and
  per-bin reliability rows. No placeholder.
* **Perfect calibration ⇒ ECE ≈ 0** — a set where every bin's stated confidence equals
  its accuracy scores ~zero and is classified ``calibrated``.
* **Over-confidence is flagged** — a set that states high confidence and is often wrong
  yields a large ECE, a positive signed error, and the ``overconfident`` verdict; the
  mirror-image under-confident set is flagged the other way.
* **The stated-confidence contract** — the default token grammar and the explicit
  structured-field extractor both pull the right scalar out of a real
  :class:`InteractionRecord`, and interactions that state no confidence are excluded.
* **Pairing** — grades join interactions by ``interaction_id``; skipped grades and
  unmatched interactions drop out.
"""

from __future__ import annotations

import math
from datetime import UTC, datetime

from lab.heddle.runs.calibration import (
    CALIBRATED,
    OVERCONFIDENT,
    UNDERCONFIDENT,
    CalibrationBin,
    ConfidenceSample,
    calibration,
    calibration_from_grades,
    pair_confidence_samples,
    parse_confidence_token,
    per_agent_calibration,
    structured_field_extractor,
    token_confidence,
)
from lab.heddle.runs.interaction import InteractionRecord, LLMCall
from lab.heddle.runs.online_eval import Grade

# --------------------------------------------------------------------------- #
# Builders
# --------------------------------------------------------------------------- #


def _sample(conf: float, correct: bool, *, agent: str = "assistant") -> ConfidenceSample:
    return ConfidenceSample(
        interaction_id=f"itx-{conf}-{correct}-{id(object())}",
        agent=agent,
        model="claude-sonnet",
        confidence=conf,
        correct=correct,
    )


def _record(iid: str, response: str, *, agent: str = "assistant") -> InteractionRecord:
    return InteractionRecord(
        interaction_id=iid, run_id="run-1", status="finished", response=response, agent=agent
    )


def _grade(iid: str, passed: bool, *, skipped: bool = False, agent: str = "assistant") -> Grade:
    return Grade(
        interaction_id=iid,
        run_id="run-1",
        agent=agent,
        model="claude-sonnet",
        evaluator="not_empty",
        evaluator_version="1",
        score=1.0 if passed else 0.0,
        passed=passed,
        skipped=skipped,
        reasoning=None,
        graded_at=datetime(2026, 7, 22, tzinfo=UTC),
    )


# --------------------------------------------------------------------------- #
# The load-bearing test — ECE against a HAND-COMPUTED value
# --------------------------------------------------------------------------- #


def test_ece_matches_hand_computed_value() -> None:
    """A fixed 10-sample set → ECE worked out by hand equals the computed ECE.

    Construction (n_bins=10, so bin b covers ``[b/10, (b+1)/10)``):

    * Group A — 5 samples at confidence 0.8, 4 correct.
        bin 8, avg_confidence = 0.80, accuracy = 4/5 = 0.80, |gap| = 0.00, weight 5/10.
    * Group B — 5 samples at confidence 0.3, 3 correct.
        bin 3, avg_confidence = 0.30, accuracy = 3/5 = 0.60, |gap| = 0.30, weight 5/10.

        ECE = (5/10)·0.00 + (5/10)·0.30 = 0.15
        MCE = max(0.00, 0.30) = 0.30
        signed = (5/10)·(0.80-0.80) + (5/10)·(0.30-0.60) = -0.15   (under-confident)
        overall confidence = (5·0.8 + 5·0.3)/10 = 0.55
        overall accuracy   = (4 + 3)/10 = 0.70
    """
    samples = (
        [_sample(0.8, True) for _ in range(4)]
        + [_sample(0.8, False)]
        + [_sample(0.3, True) for _ in range(3)]
        + [_sample(0.3, False) for _ in range(2)]
    )

    report = calibration("assistant", samples, n_bins=10, tolerance=0.05)

    assert report.n_samples == 10
    assert math.isclose(report.ece, 0.15, abs_tol=1e-12)
    assert math.isclose(report.mce, 0.30, abs_tol=1e-12)
    assert math.isclose(report.signed_calibration_error, -0.15, abs_tol=1e-12)
    assert math.isclose(report.overall_confidence, 0.55, abs_tol=1e-12)
    assert math.isclose(report.overall_accuracy, 0.70, abs_tol=1e-12)
    # signed error -0.15 < -tolerance ⇒ under-confident
    assert report.verdict == UNDERCONFIDENT

    # Per-bin reliability rows: exactly the two populated bins, 3 and 8.
    by_index: dict[int, CalibrationBin] = {b.index: b for b in report.bins}
    assert set(by_index) == {3, 8}
    assert by_index[8].count == 5
    assert math.isclose(by_index[8].avg_confidence, 0.80, abs_tol=1e-12)
    assert math.isclose(by_index[8].accuracy, 0.80, abs_tol=1e-12)
    assert math.isclose(by_index[8].gap, 0.0, abs_tol=1e-12)
    assert by_index[3].count == 5
    assert math.isclose(by_index[3].avg_confidence, 0.30, abs_tol=1e-12)
    assert math.isclose(by_index[3].accuracy, 0.60, abs_tol=1e-12)
    assert math.isclose(by_index[3].gap, 0.30, abs_tol=1e-12)
    assert math.isclose(by_index[3].signed_gap, -0.30, abs_tol=1e-12)


def test_perfectly_calibrated_set_has_zero_ece() -> None:
    """Every bin's stated confidence equals its accuracy ⇒ ECE ≈ 0, verdict calibrated.

    bin 8: 10 samples at 0.8, exactly 8 correct → accuracy 0.8 = confidence.
    bin 2: 10 samples at 0.2, exactly 2 correct → accuracy 0.2 = confidence.
    """
    samples = (
        [_sample(0.8, True) for _ in range(8)]
        + [_sample(0.8, False) for _ in range(2)]
        + [_sample(0.2, True) for _ in range(2)]
        + [_sample(0.2, False) for _ in range(8)]
    )
    report = calibration("assistant", samples, n_bins=10)
    assert math.isclose(report.ece, 0.0, abs_tol=1e-12)
    assert math.isclose(report.signed_calibration_error, 0.0, abs_tol=1e-12)
    assert report.verdict == CALIBRATED
    assert report.is_calibrated


def test_overconfident_set_is_flagged() -> None:
    """High stated confidence, often wrong ⇒ large ECE, positive signed error, flagged."""
    samples = [_sample(0.95, True) for _ in range(5)] + [_sample(0.95, False) for _ in range(5)]
    report = calibration("assistant", samples, n_bins=10)
    # bin 9: avg_conf 0.95, accuracy 0.5 → |gap| 0.45.
    assert math.isclose(report.ece, 0.45, abs_tol=1e-12)
    assert report.signed_calibration_error > 0.0
    assert report.verdict == OVERCONFIDENT
    assert report.is_overconfident


def test_underconfident_set_is_flagged() -> None:
    """Low stated confidence, usually right ⇒ negative signed error, under-confident."""
    samples = [_sample(0.1, True) for _ in range(9)] + [_sample(0.1, False)]
    report = calibration("assistant", samples, n_bins=10)
    assert report.signed_calibration_error < 0.0
    assert report.verdict == UNDERCONFIDENT
    assert report.is_underconfident


def test_empty_samples_are_no_data() -> None:
    report = calibration("assistant", [], n_bins=10)
    assert report.n_samples == 0
    assert report.ece == 0.0
    assert report.verdict == "no_data"


def test_top_bin_includes_confidence_one() -> None:
    """A confidence of exactly 1.0 lands in the last bin, not out of range."""
    report = calibration("assistant", [_sample(1.0, True), _sample(1.0, False)], n_bins=10)
    assert [b.index for b in report.bins] == [9]
    assert report.bins[0].count == 2


# --------------------------------------------------------------------------- #
# Stated-confidence contract — the default token grammar
# --------------------------------------------------------------------------- #


def test_parse_confidence_token_grammar() -> None:
    assert parse_confidence_token("Confidence: 0.85") == 0.85
    assert parse_confidence_token("confidence = 90%") == 0.90
    assert parse_confidence_token("My confidence is 80") == 0.80  # bare >1 ⇒ percent
    assert parse_confidence_token("confidence of 100%") == 1.0
    # last match wins
    assert parse_confidence_token("confidence 0.2 ... final confidence 0.7") == 0.70
    # no number ⇒ no signal
    assert parse_confidence_token("no confidence stated here") is None
    assert parse_confidence_token("") is None


def test_token_confidence_reads_response() -> None:
    rec = _record("itx-1", "The answer is 42. Confidence: 0.9")
    assert token_confidence(rec) == 0.9
    assert token_confidence(_record("itx-2", "The answer is 42.")) is None


# --------------------------------------------------------------------------- #
# Stated-confidence contract — the explicit structured field
# --------------------------------------------------------------------------- #


def _record_with_tool_call(iid: str, tool_call: dict[str, object]) -> InteractionRecord:
    call = LLMCall(
        seq=1,
        model="claude-sonnet",
        messages=[],
        response="",
        tool_calls=[tool_call],
        prompt_tokens=0,
        completion_tokens=0,
        cost_usd=0.0,
        latency_ms=0.0,
        cached=False,
        exact=True,
        request_hash=None,
    )
    rec = _record(iid, "")
    rec.llm_calls.append(call)
    return rec


def test_structured_field_extractor_reads_explicit_field() -> None:
    extract = structured_field_extractor("confidence")
    # top-level field
    assert extract(_record_with_tool_call("a", {"confidence": 0.75})) == 0.75
    # nested under args, as a percentage int
    assert extract(_record_with_tool_call("b", {"args": {"confidence": 90}})) == 0.90
    # nested under arguments
    assert extract(_record_with_tool_call("c", {"arguments": {"confidence": 0.6}})) == 0.6
    # absent ⇒ None
    assert extract(_record_with_tool_call("d", {"args": {"answer": 42}})) is None
    # no llm calls at all ⇒ None
    assert extract(_record("e", "")) is None


# --------------------------------------------------------------------------- #
# Pairing + end-to-end
# --------------------------------------------------------------------------- #


def test_pairing_joins_by_interaction_id_and_drops_unusable() -> None:
    records = [
        _record("itx-1", "Confidence: 0.9"),  # graded pass → sample
        _record("itx-2", "Confidence: 0.4"),  # graded fail → sample
        _record("itx-3", "no confidence here"),  # graded but no stated confidence → dropped
        _record("itx-4", "Confidence: 0.5"),  # grade skipped → dropped
        _record("itx-5", "Confidence: 0.8"),  # no matching grade → dropped
    ]
    grades = [
        _grade("itx-1", True),
        _grade("itx-2", False),
        _grade("itx-3", True),
        _grade("itx-4", True, skipped=True),
        _grade("itx-99", True),  # no matching record → dropped
    ]
    samples = pair_confidence_samples(records, grades)
    by_id = {s.interaction_id: s for s in samples}
    assert set(by_id) == {"itx-1", "itx-2"}
    assert by_id["itx-1"].confidence == 0.9
    assert by_id["itx-1"].correct is True
    assert by_id["itx-2"].confidence == 0.4
    assert by_id["itx-2"].correct is False


def test_calibration_from_grades_end_to_end() -> None:
    """Two real signals — stated confidence (token) ⋈ measured label (Grade) — to a report."""
    # 4 confident-and-right, 4 confident-but-wrong at 0.9 ⇒ overconfident.
    records = []
    grades = []
    for i in range(8):
        iid = f"itx-{i}"
        records.append(_record(iid, "Confidence: 0.9"))
        grades.append(_grade(iid, passed=i < 4))
    report = calibration_from_grades("assistant", records, grades, n_bins=10)
    assert report.n_samples == 8
    # bin 9: conf 0.9, accuracy 0.5 → ECE 0.4, overconfident.
    assert math.isclose(report.ece, 0.4, abs_tol=1e-12)
    assert report.verdict == OVERCONFIDENT


def test_per_agent_calibration_splits_by_agent() -> None:
    samples = [
        _sample(0.9, True, agent="alpha"),
        _sample(0.9, False, agent="alpha"),
        _sample(0.2, True, agent="beta"),
        _sample(0.2, False, agent="beta"),
    ]
    reports = per_agent_calibration(samples, n_bins=10)
    assert set(reports) == {"alpha", "beta"}
    assert reports["alpha"].n_samples == 2
    assert reports["beta"].n_samples == 2
