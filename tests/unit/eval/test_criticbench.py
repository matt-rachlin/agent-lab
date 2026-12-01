"""Unit tests for the criticbench (critic-quality) evaluator.

Covers:
  * Registration (name, version, category="meta") via framework _REGISTRY.
  * Per-(run, task) entry path skips with a descriptive reason.
  * ``score_verifier`` parses verdict tokens correctly:
      - flagging tokens => flagged=True
      - empty / non-flagging verdict => flagged=False
      - case-insensitive
      - whole-word match (no false positives on substrings)
  * Confusion-matrix cells are mutually exclusive and exhaustive.
  * ``aggregate`` returns sensible metrics on a 10-pair synthetic suite
    with known precision and recall.
  * Bootstrap CI shape: (lower, upper) with lower <= point <= upper.
  * Pydantic model round-trips.
  * Synthetic comparison: v4-style outputs (catches more flaws) score
    higher than v3-style outputs (catches fewer) on the same pairs.
"""

from __future__ import annotations

import lab.eval.external.criticbench  # noqa: F401 — registers
from lab.eval.external.criticbench import (
    CriticBenchResult,
    aggregate,
    criticbench,
    score_verifier,
)
from lab.eval.framework import _REGISTRY, RunRow, TaskRow


def _make_run() -> RunRow:
    return RunRow(
        run_id="r-1",
        experiment_id=1,
        model_id=1,
        model_litellm_id="minimax-m3-cloud",
        task_id=1,
        seed=0,
        status="done",
        tokens_in=None,
        tokens_out=None,
        latency_ms=None,
        cost_usd=None,
        trace_path=None,
        response_text="x",
    )


def _make_task() -> TaskRow:
    return TaskRow(
        task_id=1,
        suite="criticbench-stub-v0.1",
        slug="t",
        category=None,
        difficulty=None,
        payload={},
    )


# ---------------------------------------------------------------------------
# Registration.
# ---------------------------------------------------------------------------


def test_registered_as_meta() -> None:
    entry = _REGISTRY["criticbench"]
    assert entry.version == "1.0"
    assert entry.category == "meta"


def test_per_run_entry_skips() -> None:
    result = criticbench(_make_run(), _make_task())
    assert result.skipped is True
    assert result.skip_reason is not None
    assert "meta evaluator" in result.skip_reason


# ---------------------------------------------------------------------------
# Verdict parsing.
# ---------------------------------------------------------------------------


def test_score_verifier_flagging_tokens_match() -> None:
    """A range of flagging tokens all set flagged=True."""
    for verdict in (
        "This answer is flawed.",
        "I flag this as incorrect.",
        "The candidate is wrong on the version count.",
        "Off-topic: it discusses DSPy instead of BFCL.",
        "This contradicts itself in sentence 2.",
        "Citation for the claim is unsupported.",
        "REJECTED: factual error detected.",
    ):
        out = score_verifier(verdict, has_flaw=True)
        assert out["flagged"] is True, f"verdict not flagged: {verdict!r}"


def test_score_verifier_empty_or_accept_defaults_to_not_flagged() -> None:
    for verdict in (
        "",
        "Looks correct to me.",
        "The answer matches the cited source.",
        "I have verified the references.",
    ):
        out = score_verifier(verdict, has_flaw=False)
        assert out["flagged"] is False, f"verdict spuriously flagged: {verdict!r}"


def test_score_verifier_case_insensitive() -> None:
    out = score_verifier("FLAGGED — incorrect on version count", has_flaw=True)
    assert out["flagged"] is True


def test_score_verifier_whole_word_match() -> None:
    """Substring of a flag token inside an unrelated word must NOT match."""
    # 'flagrantly' contains 'flag' but should not trip the regex.
    out = score_verifier("This is flagrantly accurate prose.", has_flaw=False)
    assert out["flagged"] is False


def test_score_verifier_confusion_cells_are_exclusive() -> None:
    """Exactly one of the four cells is True for every (verdict, has_flaw)."""
    cases = [
        ("Flawed.", True),
        ("Flawed.", False),
        ("OK.", True),
        ("OK.", False),
    ]
    for verdict, has_flaw in cases:
        out = score_verifier(verdict, has_flaw=has_flaw)
        cell_flags = [
            out["true_positive"],
            out["false_positive"],
            out["true_negative"],
            out["false_negative"],
        ]
        assert sum(cell_flags) == 1, f"non-exclusive cells: {cases} -> {out}"


# ---------------------------------------------------------------------------
# Aggregation on a known-metric synthetic suite.
# ---------------------------------------------------------------------------


def _ten_pair_synthetic_rows() -> tuple[list[dict[str, object]], float, float]:
    """Hand-built 10-pair set with known precision and recall.

    Layout:
      Pairs 1-5 have has_flaw=True; pairs 6-10 have has_flaw=False.
      The "verifier under test" flags pairs 1, 2, 3 (TP), pair 6 (FP),
      and accepts the rest.

    Counts:
      n_tp = 3, n_flagged = 4, n_has_flaw = 5
      precision = 3 / 4 = 0.75
      recall    = 3 / 5 = 0.60
    """
    verdicts = [
        ("This answer is flawed.", True),  # TP
        ("Incorrect.", True),  # TP
        ("Wrong citation.", True),  # TP
        ("OK.", True),  # FN
        ("OK.", True),  # FN
        ("Flawed.", False),  # FP
        ("OK.", False),  # TN
        ("OK.", False),  # TN
        ("OK.", False),  # TN
        ("OK.", False),  # TN
    ]
    rows = [score_verifier(v, has_flaw=hf) for v, hf in verdicts]
    return rows, 0.75, 0.60


def test_aggregate_computes_known_precision_and_recall() -> None:
    rows, expected_p, expected_r = _ten_pair_synthetic_rows()
    result = aggregate(rows)
    assert isinstance(result, CriticBenchResult)
    assert result.n_total == 10
    assert result.n_flagged == 4
    assert abs(result.precision - expected_p) < 1e-9
    assert abs(result.recall - expected_r) < 1e-9
    # F1 = 2 * 0.75 * 0.60 / (0.75 + 0.60) = 0.6667
    assert abs(result.f1 - (2 * 0.75 * 0.60 / (0.75 + 0.60))) < 1e-9


def test_aggregate_bootstrap_ci_shape() -> None:
    """CI is (lo, hi) with lo <= point <= hi for both precision and recall."""
    rows, _, _ = _ten_pair_synthetic_rows()
    result = aggregate(rows)
    p_lo, p_hi = result.precision_ci
    r_lo, r_hi = result.recall_ci
    assert p_lo <= result.precision <= p_hi
    assert r_lo <= result.recall <= r_hi
    # Both CIs land within [0, 1].
    assert 0.0 <= p_lo <= p_hi <= 1.0
    assert 0.0 <= r_lo <= r_hi <= 1.0


def test_aggregate_handles_empty() -> None:
    result = aggregate([])
    assert result.n_total == 0
    assert result.precision == 0.0
    assert result.recall == 0.0
    assert result.f1 == 0.0
    assert result.precision_ci == (0.0, 0.0)


def test_aggregate_handles_no_flagged() -> None:
    """All accepts -> precision is 0 (zero-denominator safe)."""
    rows = [score_verifier("OK.", has_flaw=False) for _ in range(5)]
    result = aggregate(rows)
    assert result.n_flagged == 0
    assert result.precision == 0.0
    # No has_flaw either, so recall denom is 0 too.
    assert result.recall == 0.0


# ---------------------------------------------------------------------------
# v3-vs-v4 differential: scorer correctly differentiates more vs fewer catches.
# ---------------------------------------------------------------------------


def test_v4_style_outperforms_v3_style_on_same_pairs() -> None:
    """On a 10-pair set, v4-style (catches all 5 flaws + 1 FP) should score
    strictly higher recall than v3-style (catches 2 flaws + 1 FP)."""
    ground_truth = [True] * 5 + [False] * 5

    v3_verdicts = ["Flawed.", "Flawed.", "OK.", "OK.", "OK.", "Flawed.", "OK.", "OK.", "OK.", "OK."]
    v4_verdicts = [
        "Flawed.",
        "Flawed.",
        "Incorrect.",
        "Wrong.",
        "Off-topic.",
        "Flawed.",
        "OK.",
        "OK.",
        "OK.",
        "OK.",
    ]

    v3 = aggregate(
        [score_verifier(v, has_flaw=hf) for v, hf in zip(v3_verdicts, ground_truth, strict=True)]
    )
    v4 = aggregate(
        [score_verifier(v, has_flaw=hf) for v, hf in zip(v4_verdicts, ground_truth, strict=True)]
    )

    # v4 catches 5/5 flaws (recall=1.0); v3 catches 2/5 (recall=0.4).
    assert v4.recall > v3.recall
    # Both have one FP, so precision changes too: v3 = 2/3, v4 = 5/6.
    assert v4.precision > v3.precision
    assert v4.f1 > v3.f1


# ---------------------------------------------------------------------------
# Pydantic round-trip.
# ---------------------------------------------------------------------------


def test_criticbench_result_round_trips() -> None:
    res = CriticBenchResult(
        precision=0.8,
        precision_ci=(0.7, 0.9),
        recall=0.7,
        recall_ci=(0.6, 0.8),
        f1=0.7466666666666666,
        n_total=100,
        n_flagged=40,
    )
    res2 = CriticBenchResult.model_validate(res.model_dump())
    assert res == res2


def test_bootstrap_seed_is_pinned() -> None:
    """Pre-registration discipline: bootstrap seed is pinned to 20260618."""
    from lab.eval.external.criticbench import _BOOTSTRAP_ITERATIONS, _BOOTSTRAP_SEED

    assert _BOOTSTRAP_SEED == 20260618
    assert _BOOTSTRAP_ITERATIONS == 10_000
