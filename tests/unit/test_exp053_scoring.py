"""Unit tests for the EXP-053 pure scoring / parsing / perturbation helpers.

No network: imports ``scripts/research_assistant_scoring.py`` directly (it is
import-light by design). Covers the rubric math, judge-output parsing, the
extraction-recall / bootstrap helpers, and the deterministic contamination
perturbation (paraphrase + id-rename regex).
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

_SCRIPT = Path(__file__).parents[2] / "scripts" / "research_assistant_scoring.py"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("research_assistant_scoring", _SCRIPT)
    assert spec is not None
    assert spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["research_assistant_scoring"] = mod
    spec.loader.exec_module(mod)
    return mod


ras = _load()


# --------------------------------------------------------------------------- #
# Rubric math (H1.a / H2 / H5)
# --------------------------------------------------------------------------- #


def test_rubric_counts_buckets() -> None:
    assessments = [
        {"verdict": "verified", "actually_correct": 1},  # TP
        {"verdict": "verified", "actually_correct": 0},  # FP
        {"verdict": "refuted", "actually_correct": 0},  # TN
        {"verdict": "refuted", "actually_correct": 1},  # FN
        {"verdict": "unverified", "actually_correct": None},  # excluded
        {"verdict": "verified", "actually_correct": None},  # skipped (judge undecided)
    ]
    c = ras.rubric_counts(assessments)
    assert (c.tp, c.fp, c.tn, c.fn, c.unverified) == (1, 1, 1, 1, 1)
    assert c.graded == 4


def test_verifier_grounded_accuracy() -> None:
    c = ras.RubricCounts(tp=3, fp=1, tn=2, fn=0, unverified=5)
    # (3 + 2) / (3 + 1 + 2 + 0) = 5/6
    assert abs(ras.verifier_grounded_accuracy(c) - 5 / 6) < 1e-9
    # All unverified -> no graded claims -> None
    assert ras.verifier_grounded_accuracy(ras.RubricCounts(0, 0, 0, 0, 4)) is None


def test_fp_rate() -> None:
    c = ras.RubricCounts(tp=9, fp=1, tn=0, fn=0, unverified=0)
    assert abs(ras.fp_rate(c) - 0.1) < 1e-9
    assert ras.fp_rate(ras.RubricCounts(0, 0, 3, 1, 0)) is None  # nothing verified


def test_extraction_recall() -> None:
    assert ras.extraction_recall(3, 4) == 0.75
    assert ras.extraction_recall(5, 4) == 1.0  # capped
    assert ras.extraction_recall(0, 0) is None


def test_fact_recall() -> None:
    # H5b fact-level coverage (EXP-053f): mirrors extraction_recall.
    assert ras.fact_recall(6, 8) == 0.75
    assert ras.fact_recall(9, 8) == 1.0  # capped
    assert ras.fact_recall(0, 0) is None
    assert ras.fact_recall(0, 5) == 0.0


# --------------------------------------------------------------------------- #
# Three-way FP instrument (ADR-042 / EXP-053e)
# --------------------------------------------------------------------------- #


def test_normalize_assessment_three_way() -> None:
    assert ras.normalize_assessment({"assessment": "supported_true"}) == ("supported_true", 1)
    assert ras.normalize_assessment({"assessment": "context_wrong"}) == ("context_wrong", 0)
    assert ras.normalize_assessment({"assessment": "unassessable"}) == ("unassessable", None)
    # Case / whitespace tolerant.
    assert ras.normalize_assessment({"assessment": " SUPPORTED_TRUE "}) == ("supported_true", 1)


def test_normalize_assessment_legacy_binary_backcompat() -> None:
    # No `assessment` field -> fall back to legacy actually_correct.
    assert ras.normalize_assessment({"actually_correct": 1}) == ("supported_true", 1)
    assert ras.normalize_assessment({"actually_correct": 0}) == ("context_wrong", 0)
    assert ras.normalize_assessment({"actually_correct": None}) == ("unassessable", None)
    # Empty / garbage -> None,None (skip).
    assert ras.normalize_assessment({}) == ("unassessable", None)
    assert ras.normalize_assessment({"actually_correct": "wat"}) == (None, None)


def test_normalize_assessment_three_way_wins_over_legacy() -> None:
    # When both present, the three-way label is authoritative.
    got = ras.normalize_assessment({"assessment": "context_wrong", "actually_correct": 1})
    assert got == ("context_wrong", 0)


def test_rubric_counts_three_way_buckets() -> None:
    assessments = [
        {"verdict": "verified", "assessment": "supported_true"},  # TP
        {"verdict": "verified", "assessment": "context_wrong"},  # FP
        {"verdict": "verified", "assessment": "unassessable"},  # verified_unassessable
        {"verdict": "refuted", "assessment": "context_wrong"},  # TN
        {"verdict": "refuted", "assessment": "supported_true"},  # FN
        {"verdict": "unverified", "assessment": "unassessable"},  # excluded
    ]
    c = ras.rubric_counts(assessments)
    assert (c.tp, c.fp, c.tn, c.fn, c.unverified) == (1, 1, 1, 1, 1)
    assert c.verified_unassessable == 1
    assert c.graded == 4  # unassessable NOT graded


def test_fp_rate_excludes_unassessable_from_denominator() -> None:
    # 1 TP + 1 FP + 3 verified_unassessable: FP rate is 1/2, NOT 1/5.
    c = ras.RubricCounts(tp=1, fp=1, tn=0, fn=0, unverified=0, verified_unassessable=3)
    assert ras.fp_rate(c) == 0.5
    # ...and the unassessable mass is reported separately, not hidden.
    assert ras.verified_unassessable_rate(c) == 3 / 5


def test_verified_unassessable_rate_none_when_nothing_verified() -> None:
    assert ras.verified_unassessable_rate(ras.RubricCounts(0, 0, 2, 1, 4)) is None


def test_rubric_counts_legacy_binary_still_parses() -> None:
    # Old binary rows (no `assessment`) still bucket exactly as before.
    assessments = [
        {"verdict": "verified", "actually_correct": 1},  # TP
        {"verdict": "verified", "actually_correct": 0},  # FP
        {"verdict": "verified", "actually_correct": None},  # -> verified_unassessable
        {"verdict": "refuted", "actually_correct": 0},  # TN
    ]
    c = ras.rubric_counts(assessments)
    assert (c.tp, c.fp, c.tn, c.fn) == (1, 1, 1, 0)
    assert c.verified_unassessable == 1


def test_supported_true_is_tp_context_wrong_is_fp_out_of_gold_not_penalized() -> None:
    # The pilot-audit instrument-mismatch case: a TRUE-but-out-of-gold claim
    # the body verified must land as TP (supported_true), NOT FP.
    out_of_gold_true = {"verdict": "verified", "assessment": "supported_true"}
    doc_true_but_question_wrong = {"verdict": "verified", "assessment": "context_wrong"}
    c = ras.rubric_counts([out_of_gold_true, doc_true_but_question_wrong])
    assert (c.tp, c.fp) == (1, 1)
    assert ras.fp_rate(c) == 0.5


def test_unverified_excluded_from_both_terms() -> None:
    # A pile of unverified must not move accuracy off the single graded claim.
    assessments = [{"verdict": "verified", "actually_correct": 1}] + [
        {"verdict": "unverified", "actually_correct": None} for _ in range(20)
    ]
    c = ras.rubric_counts(assessments)
    assert ras.verifier_grounded_accuracy(c) == 1.0
    assert c.unverified == 20


# --------------------------------------------------------------------------- #
# Judge-output parsing (EXP-024 reasoning-model robustness)
# --------------------------------------------------------------------------- #


def test_parse_judge_json_plain() -> None:
    out = ras.parse_judge_json('{"answer_correct": 1, "recovered": 2}')
    assert out == {"answer_correct": 1, "recovered": 2}


def test_parse_judge_json_code_fence() -> None:
    out = ras.parse_judge_json('```json\n{"answer_correct": 0}\n```')
    assert out == {"answer_correct": 0}


def test_parse_judge_json_reasoning_fallback() -> None:
    # Visible content truncated (no closing brace); JSON only in reasoning.
    out = ras.parse_judge_json(
        "let me think... the answer is",
        reasoning_content='final: {"answer_correct": 1, "recovered": 3}',
    )
    assert out == {"answer_correct": 1, "recovered": 3}


def test_parse_judge_json_garbage() -> None:
    assert ras.parse_judge_json("no json here") is None
    assert ras.parse_judge_json("{not valid json}") is None


# --------------------------------------------------------------------------- #
# Bootstrap
# --------------------------------------------------------------------------- #


def test_bootstrap_mean_ci_deterministic_and_bounded() -> None:
    vals = [1.0, 0.5, 0.75, 1.0, 0.25]
    mean, lo, hi = ras.bootstrap_mean_ci(vals, seed=7)
    assert abs(mean - sum(vals) / len(vals)) < 1e-9
    assert lo <= mean <= hi
    # Reproducible under a fixed seed.
    assert ras.bootstrap_mean_ci(vals, seed=7) == (mean, lo, hi)


def test_bootstrap_mean_ci_empty() -> None:
    assert ras.bootstrap_mean_ci([]) == (0.0, 0.0, 0.0)


# --------------------------------------------------------------------------- #
# Perturbation regex + paraphrase (contamination probe)
# --------------------------------------------------------------------------- #


def test_rename_ids_renames_and_maps() -> None:
    text = "F-036 says ADR-039 gates EXP-046b and EXP-053 references F-036 again."
    out, mapping = ras.rename_ids(text)
    # Every id replaced; no original id survives.
    for tok in ("F-036", "ADR-039", "EXP-046b", "EXP-053"):
        assert tok not in out
        assert tok in mapping
    # Same id -> same placeholder (consistent rename).
    assert out.count(mapping["F-036"]) == 2
    # Placeholders carry the prefix.
    assert mapping["F-036"].startswith("F-")
    assert mapping["ADR-039"].startswith("ADR-")
    assert mapping["EXP-046b"].startswith("EXP-")


def test_rename_ids_leaves_bare_numbers() -> None:
    out, mapping = ras.rename_ids("recall@5 was 0.820 with 256 cells")
    assert out == "recall@5 was 0.820 with 256 cells"
    assert mapping == {}


def test_paraphrase_reorder_changes_surface() -> None:
    q = "In EXP-003a, which alpha maximized recall@5, and what was the value?"
    out = ras.paraphrase(q, "A_reorder")
    assert out != q
    # Same token multiset (a pure clause reorder), ignoring case + separators.
    assert sorted(out.lower().replace(",", " ").split()) == sorted(
        q.lower().replace(",", " ").split()
    )


def test_paraphrase_reorder_no_comma_fallback() -> None:
    q = "What is the reranker verdict?"
    out = ras.paraphrase(q, "A_reorder")
    assert out.startswith("Restate and answer:")
    assert q in out


def test_paraphrase_interrogative_swap() -> None:
    out = ras.paraphrase("What did F-005 conclude?", "B_interrogative")
    assert out != "What did F-005 conclude?"
    assert "F-005" in out  # paraphrase alone does not touch ids


def test_paraphrase_unknown_template_raises() -> None:
    import pytest

    with pytest.raises(ValueError, match="unknown paraphrase template"):
        ras.paraphrase("anything", "nope")


def test_perturb_question_combines_paraphrase_and_rename() -> None:
    q = "According to F-007, what is the reranker verdict on ADR-013?"
    out, mapping = ras.perturb_question(q, "B_interrogative")
    assert out != q
    assert "F-007" not in out
    assert "ADR-013" not in out
    assert set(mapping) == {"F-007", "ADR-013"}


# --------------------------------------------------------------------------- #
# Suite loader (schema-driven)
# --------------------------------------------------------------------------- #


def test_load_suite_schema(tmp_path: Path) -> None:
    y = tmp_path / "suite.yaml"
    y.write_text(
        "questions:\n"
        "  - id: q001\n"
        "    category: math\n"
        "    verifier: sympy_eval\n"
        "    question: what is 2+2\n"
        "    claims:\n"
        "      - claim: 2+2=4\n"
        "        ground_truth: '4'\n"
        "        source: docs/x.md\n",
        encoding="utf-8",
    )
    qs = ras.load_suite(y)
    assert len(qs) == 1
    assert qs[0].id == "q001"
    assert qs[0].verifier == "sympy_eval"
    assert qs[0].n_annotated == 1
    assert qs[0].claims[0].ground_truth == "4"


def test_stratified_sample_full_when_n_ge_len() -> None:
    qs = ras.load_suite  # noqa: F841  (just ensure attr exists)
    fake = [
        ras.SuiteQuestion(id=f"q{i}", category="lookup", verifier="none", question="x", claims=())
        for i in range(5)
    ]
    assert ras.stratified_sample(fake, 10) == fake
    assert len(ras.stratified_sample(fake, 3)) <= 3
