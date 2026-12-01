"""EXP-053f tests — fact-level coverage instrument (H5-invariance mechanism).

The instrument is a TWO-PASS design:

* pass 1 — ``judge_question`` (LEGACY) whose ``_JUDGE_SYSTEM`` prompt + output
  JSON shape are BYTE-IDENTICAL to the committed EXP-053e version (H5
  cross-run comparability is load-bearing);
* pass 2 — ``judge_fact_coverage`` (NEW) scoring coverage of the FROZEN
  gold-facts decomposition (``analysis/exp-053f/gold-facts.json``, built
  one-shot by ``scripts/exp053f_build_gold_facts.py``).

Covered here: the legacy prompt byte-identity + the removal of the inline fact
keys; the ``judge_fact_coverage`` pass; ``run_cell``'s ``gold_facts`` plumbing;
the gold-facts builder; and the unchanged driver aggregation + H5b gate.

Scripts are imported by module name off ``scripts/`` (the sweep helpers import
each other by bare name), so we prepend that dir to ``sys.path``.
"""

from __future__ import annotations

import hashlib
import importlib
import json
import sys
from pathlib import Path
from typing import Any

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO_ROOT / "scripts"))

# sha256 of the committed EXP-053e ``_JUDGE_SYSTEM`` string (git 56cb2dd). The
# H5 claim-level comparability across all five campaign parents rests on this
# byte-identity, so we pin the hash rather than an approximate substring set.
_JUDGE_SYSTEM_SHA256_56CB2DD = "3289983b4f3a6f4731bbf3aa3bd5ac247389c8ef4b410caa4d3b493037f9e123"


@pytest.fixture(scope="module")
def judge_mod():
    return importlib.import_module("research_assistant_judge")


@pytest.fixture(scope="module")
def cell_mod():
    return importlib.import_module("research_assistant_cell")


@pytest.fixture(scope="module")
def driver_mod():
    return importlib.import_module("exp053_research_assistant")


@pytest.fixture(scope="module")
def scoring_mod():
    return importlib.import_module("research_assistant_scoring")


@pytest.fixture(scope="module")
def builder_mod():
    return importlib.import_module("exp053f_build_gold_facts")


# --------------------------------------------------------------------------- #
# Pass 1 — the LEGACY judge prompt must be byte-identical (no inline facts).
# --------------------------------------------------------------------------- #


def test_legacy_judge_system_byte_identical_to_56cb2dd(judge_mod: Any) -> None:
    p = judge_mod._JUDGE_SYSTEM
    got = hashlib.sha256(p.encode("utf-8")).hexdigest()
    assert got == _JUDGE_SYSTEM_SHA256_56CB2DD, (
        "legacy _JUDGE_SYSTEM drifted from the committed 053e prompt — H5 "
        "cross-run comparability is broken"
    )


def test_legacy_judge_system_has_no_inline_fact_keys(judge_mod: Any) -> None:
    p = judge_mod._JUDGE_SYSTEM
    # The fact-decomposition was reverted OUT of the legacy call.
    for banned in ("RECOVERED_FACTS", "N_FACTS", "recovered_facts", "n_facts", "FACT-LEVEL"):
        assert banned not in p
    # The legacy claim-level coverage metric is retained.
    assert "RECOVERED" in p
    assert "N_ANNOTATED" in p


def test_legacy_judge_parse_failure_has_no_fact_keys(
    judge_mod: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    def _fake_completion(**kwargs: Any) -> dict[str, Any]:
        return {"choices": [{"message": {"content": "no json here"}}]}

    monkeypatch.setattr(judge_mod, "lab_completion", _fake_completion)
    out = judge_mod.judge_question(
        question="q",
        draft="d",
        body_claims=[{"text": "c", "verdict": "verified"}],
        annotated_claims=[{"claim": "a", "ground_truth": "g"}],
        model="fake",
    )
    assert out["recovered"] is None
    assert "recovered_facts" not in out
    assert "n_facts" not in out


def test_legacy_judge_parseable_has_no_fact_setdefaults(
    judge_mod: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    def _fake_completion(**kwargs: Any) -> dict[str, Any]:
        return {
            "choices": [
                {"message": {"content": '{"answer_correct": 1, "recovered": 2, "n_annotated": 3}'}}
            ]
        }

    monkeypatch.setattr(judge_mod, "lab_completion", _fake_completion)
    out = judge_mod.judge_question(
        question="q",
        draft="d",
        body_claims=[{"text": "c", "verdict": "verified"}],
        annotated_claims=[{"claim": "a", "ground_truth": "g"}],
        model="fake",
    )
    assert out["recovered"] == 2
    assert "recovered_facts" not in out
    assert "n_facts" not in out


# --------------------------------------------------------------------------- #
# Pass 2 — judge_fact_coverage (the H5b instrument).
# --------------------------------------------------------------------------- #


def test_fact_coverage_happy_path(judge_mod: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    def _fake_completion(**kwargs: Any) -> dict[str, Any]:
        return {"choices": [{"message": {"content": '{"covered": [1, 0, 1]}'}}]}

    monkeypatch.setattr(judge_mod, "lab_completion", _fake_completion)
    out = judge_mod.judge_fact_coverage(
        question="q",
        gold_facts=["f1", "f2", "f3"],
        claims=[{"text": "c", "verdict": "verified"}],
        model="fake",
    )
    assert out == {"recovered_facts": 2, "n_facts": 3, "covered": [1, 0, 1]}


def test_fact_coverage_parse_failure(judge_mod: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    def _fake_completion(**kwargs: Any) -> dict[str, Any]:
        return {"choices": [{"message": {"content": "no json at all"}}]}

    monkeypatch.setattr(judge_mod, "lab_completion", _fake_completion)
    out = judge_mod.judge_fact_coverage(
        question="q",
        gold_facts=["f1", "f2"],
        claims=[{"text": "c", "verdict": "verified"}],
        model="fake",
    )
    assert out["recovered_facts"] is None
    assert out["n_facts"] == 2
    assert out["covered"] is None
    assert "raw" in out


def test_fact_coverage_length_mismatch_is_parse_failure(
    judge_mod: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    # covered length != len(gold_facts) -> treated as a parse failure.
    def _fake_completion(**kwargs: Any) -> dict[str, Any]:
        return {"choices": [{"message": {"content": '{"covered": [1, 0]}'}}]}

    monkeypatch.setattr(judge_mod, "lab_completion", _fake_completion)
    out = judge_mod.judge_fact_coverage(
        question="q",
        gold_facts=["f1", "f2", "f3"],
        claims=[{"text": "c", "verdict": "verified"}],
        model="fake",
    )
    assert out["recovered_facts"] is None
    assert out["n_facts"] == 3
    assert out["covered"] is None


def test_fact_coverage_non_int_entries_is_parse_failure(
    judge_mod: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    def _fake_completion(**kwargs: Any) -> dict[str, Any]:
        return {"choices": [{"message": {"content": '{"covered": [1, "yes"]}'}}]}

    monkeypatch.setattr(judge_mod, "lab_completion", _fake_completion)
    out = judge_mod.judge_fact_coverage(
        question="q",
        gold_facts=["f1", "f2"],
        claims=[{"text": "c", "verdict": "verified"}],
        model="fake",
    )
    assert out["recovered_facts"] is None
    assert out["covered"] is None


def test_fact_coverage_empty_facts_short_circuits(
    judge_mod: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Empty gold_facts must NOT hit the LLM.
    def _boom(**kwargs: Any) -> dict[str, Any]:
        raise AssertionError("lab_completion must not be called for empty gold_facts")

    monkeypatch.setattr(judge_mod, "lab_completion", _boom)
    out = judge_mod.judge_fact_coverage(
        question="q",
        gold_facts=[],
        claims=[{"text": "c", "verdict": "verified"}],
        model="fake",
    )
    assert out == {"recovered_facts": 0, "n_facts": 0, "covered": []}


# --------------------------------------------------------------------------- #
# Cell plumbing: gold_facts -> judge_fact_coverage -> h5b_fact_recall.
# --------------------------------------------------------------------------- #


class _FakeClaim:
    def __init__(self, text: str, verdict: str) -> None:
        self.text = text
        self.verifier = "none"
        self.verdict = verdict
        self.evidence: dict[str, Any] = {}


class _FakeAnswer:
    def __init__(self, claims: list[_FakeClaim]) -> None:
        self.draft = "a draft"
        self.claims = claims
        self.retrieval_hits: list[dict[str, Any]] = []
        self.verified_count = sum(1 for c in claims if c.verdict == "verified")
        self.refuted_count = sum(1 for c in claims if c.verdict == "refuted")
        self.unverified_count = sum(1 for c in claims if c.verdict == "unverified")
        self.ungraded_claim_rate = self.unverified_count / max(1, len(claims))


def _suite_q(scoring_mod: Any):
    return scoring_mod.SuiteQuestion(
        id="q001",
        category="lookup",
        verifier="none",
        question="what is x?",
        claims=(
            scoring_mod.AnnotatedClaim(
                claim="x is 3 and y is 4", ground_truth="3,4", source="d.md"
            ),
        ),
    )


def _legacy_judge_ok(**kw: Any) -> dict[str, Any]:
    return {
        "answer_correct": 1,
        "recovered": 1,
        "n_annotated": 1,
        "claim_assessments": [{"verdict": "verified", "assessment": "supported_true"}],
    }


def test_run_cell_threads_fact_coverage_from_separate_pass(
    cell_mod: Any, scoring_mod: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        cell_mod,
        "research_assistant",
        lambda *, question, config: _FakeAnswer([_FakeClaim("x is 3", "verified")]),
    )
    monkeypatch.setattr(cell_mod, "judge_question", _legacy_judge_ok)
    monkeypatch.setattr(
        cell_mod,
        "judge_fact_coverage",
        lambda **kw: {"recovered_facts": 1, "n_facts": 2, "covered": [1, 0]},
    )
    cell = cell_mod.run_cell(
        question_text="what is x?",
        suite_q=_suite_q(scoring_mod),
        arm="arm-research-assistant",
        seed=1,
        model="fake",
        judge_model="fake-judge",
        run_judge=True,
        gold_facts=["x is 3", "y is 4"],
    )
    assert cell["recovered_facts"] == 1
    assert cell["n_facts"] == 2
    # fact_recall(1, 2) == 0.5 (distinct from claim-level h5_recall == 1.0).
    assert cell["h5b_fact_recall"] == 0.5
    assert cell["h5_recall"] == 1.0
    assert cell["fact_coverage"] == {"recovered_facts": 1, "n_facts": 2, "covered": [1, 0]}


def test_run_cell_no_gold_facts_leaves_fact_keys_none(
    cell_mod: Any, scoring_mod: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        cell_mod,
        "research_assistant",
        lambda *, question, config: _FakeAnswer([_FakeClaim("x is 3", "verified")]),
    )
    monkeypatch.setattr(cell_mod, "judge_question", _legacy_judge_ok)

    def _boom(**kw: Any) -> dict[str, Any]:
        raise AssertionError("judge_fact_coverage must not run without gold_facts")

    monkeypatch.setattr(cell_mod, "judge_fact_coverage", _boom)
    cell = cell_mod.run_cell(
        question_text="what is x?",
        suite_q=_suite_q(scoring_mod),
        arm="arm-research-assistant",
        seed=1,
        model="fake",
        judge_model="fake-judge",
        run_judge=True,
        gold_facts=None,
    )
    assert cell["recovered_facts"] is None
    assert cell["n_facts"] is None
    assert cell["h5b_fact_recall"] is None
    assert cell["fact_coverage"] is None


def test_run_cell_fact_coverage_parse_failure_yields_none_recall(
    cell_mod: Any, scoring_mod: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        cell_mod,
        "research_assistant",
        lambda *, question, config: _FakeAnswer([_FakeClaim("x is 3", "verified")]),
    )
    monkeypatch.setattr(cell_mod, "judge_question", _legacy_judge_ok)
    monkeypatch.setattr(
        cell_mod,
        "judge_fact_coverage",
        lambda **kw: {"recovered_facts": None, "n_facts": 2, "covered": None, "raw": "x"},
    )
    cell = cell_mod.run_cell(
        question_text="what is x?",
        suite_q=_suite_q(scoring_mod),
        arm="arm-research-assistant",
        seed=1,
        model="fake",
        judge_model="fake-judge",
        run_judge=True,
        gold_facts=["x is 3", "y is 4"],
    )
    # Frozen denominator is still known; coverage failed -> recall is None.
    assert cell["n_facts"] == 2
    assert cell["recovered_facts"] is None
    assert cell["h5b_fact_recall"] is None


# --------------------------------------------------------------------------- #
# Gold-facts builder (one-shot frozen artifact).
# --------------------------------------------------------------------------- #


def _write_suite(tmp_path: Path) -> Path:
    y = tmp_path / "suite.yaml"
    y.write_text(
        "questions:\n"
        "  - id: q001\n"
        "    category: lookup\n"
        "    verifier: none\n"
        "    question: what is x\n"
        "    claims:\n"
        "      - claim: x is 3 and y is 4\n"
        "        ground_truth: '3,4'\n"
        "        source: docs/a.md\n"
        "  - id: q002\n"
        "    category: math\n"
        "    verifier: sympy_eval\n"
        "    question: what is 2+2\n"
        "    claims:\n"
        "      - claim: 2+2=4\n"
        "        ground_truth: '4'\n"
        "        source: docs/b.md\n",
        encoding="utf-8",
    )
    return y


def _fake_decompose_completion(**kwargs: Any) -> dict[str, Any]:
    """One inner fact-list per claim in the payload (robust to claim count)."""
    payload = kwargs["messages"][1]["content"]
    n = payload.count(". CLAIM:")
    assert "GROUND_TRUTH:" not in payload  # claim-text-only decomposition
    fbc = [[f"fact-{i}-a", f"fact-{i}-b"] for i in range(n)]
    return {"choices": [{"message": {"content": json.dumps({"facts_by_claim": fbc})}}]}


def test_builder_writes_expected_schema(
    builder_mod: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(builder_mod, "lab_completion", _fake_decompose_completion)
    suite = _write_suite(tmp_path)
    out = tmp_path / "gold-facts.json"
    rc = builder_mod.main(["--suite", str(suite), "--out", str(out), "--judge", "fake-judge"])
    assert rc == 0

    data = json.loads(out.read_text(encoding="utf-8"))
    assert data["meta"]["model"] == "fake-judge"
    assert data["meta"]["suite"] == str(suite)
    assert data["meta"]["n_questions"] == 2
    assert data["meta"]["n_claims"] == 2
    assert data["meta"]["n_facts"] == 4  # 2 questions x 1 claim x 2 facts
    q1 = data["questions"]["q001"]
    assert q1["facts_by_claim"] == [["fact-0-a", "fact-0-b"]]
    assert q1["facts"] == ["fact-0-a", "fact-0-b"]


def test_builder_refuses_overwrite_without_force(
    builder_mod: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(builder_mod, "lab_completion", _fake_decompose_completion)
    suite = _write_suite(tmp_path)
    out = tmp_path / "gold-facts.json"
    out.write_text("{}", encoding="utf-8")  # pre-existing frozen artifact
    with pytest.raises(SystemExit):
        builder_mod.main(["--suite", str(suite), "--out", str(out), "--judge", "fake-judge"])
    # ...but --force rebuilds it.
    rc = builder_mod.main(
        ["--suite", str(suite), "--out", str(out), "--judge", "fake-judge", "--force"]
    )
    assert rc == 0
    assert json.loads(out.read_text(encoding="utf-8"))["meta"]["n_questions"] == 2


def test_builder_decompose_parse_failure_raises(
    builder_mod: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    def _bad(**kwargs: Any) -> dict[str, Any]:
        return {"choices": [{"message": {"content": "no json"}}]}

    monkeypatch.setattr(builder_mod, "lab_completion", _bad)
    with pytest.raises(ValueError, match="parse failure"):
        builder_mod.decompose_claims(
            question="q",
            claims=[{"claim": "a", "ground_truth": "g"}],
            model="fake",
        )


def test_builder_decompose_empty_claims_short_circuits(
    builder_mod: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    def _boom(**kwargs: Any) -> dict[str, Any]:
        raise AssertionError("must not call the model for empty claims")

    monkeypatch.setattr(builder_mod, "lab_completion", _boom)
    assert builder_mod.decompose_claims(question="q", claims=[], model="fake") == []


# --------------------------------------------------------------------------- #
# Driver summary: extraction_fact_recall + CI + the H5b gate flag (UNCHANGED).
# --------------------------------------------------------------------------- #


def _agg(driver_mod: Any, *, h5b: float | None, arm: str = "arm-research-assistant"):
    """Build one aggregate record via _agg_record from a minimal cell dict."""
    return driver_mod._agg_record(
        {
            "arm": arm,
            "category": "lookup",
            "error": None,
            "wall_s": 1.0,
            "n_claims": 1,
            "applicable_claims": 0,
            "unavailable_applicable": 0,
            "answer_correct": 1,
            "h5_recall": 0.5,
            "h5b_fact_recall": h5b,
            "ungraded_flags": [False],
            "graded_correct": [True],
            "rubric": {"tp": 1, "fp": 0, "tn": 0, "fn": 0, "verified_unassessable": 0},
        }
    )


def test_agg_record_carries_h5b_fact_recall(driver_mod: Any) -> None:
    rec = _agg(driver_mod, h5b=0.6)
    assert rec["h5b_fact_recall"] == 0.6


def test_arm_summary_emits_extraction_fact_recall(driver_mod: Any) -> None:
    records = [_agg(driver_mod, h5b=v) for v in (0.4, 0.6, 0.8)]
    summ = driver_mod._arm_summary(records)
    assert summ["extraction_fact_recall"] == pytest.approx(0.6, abs=1e-9)
    lo, hi = summ["extraction_fact_recall_ci95"]
    assert lo <= summ["extraction_fact_recall"] <= hi


def test_arm_summary_fact_recall_none_when_absent(driver_mod: Any) -> None:
    records = [_agg(driver_mod, h5b=None) for _ in range(3)]
    summ = driver_mod._arm_summary(records)
    assert summ["extraction_fact_recall"] is None


def test_h5b_gate_threshold(driver_mod: Any) -> None:
    # The gate mirrors the H5 shape: PASS iff extraction_fact_recall >= 0.80.
    pass_arm = driver_mod._arm_summary([_agg(driver_mod, h5b=v) for v in (0.85, 0.90, 0.95)])
    fail_arm = driver_mod._arm_summary([_agg(driver_mod, h5b=v) for v in (0.40, 0.60, 0.70)])
    assert ((pass_arm.get("extraction_fact_recall") or 0.0) >= 0.80) is True
    assert ((fail_arm.get("extraction_fact_recall") or 0.0) >= 0.80) is False


def test_driver_load_gold_facts_flattens(driver_mod: Any, tmp_path: Path) -> None:
    art = tmp_path / "gf.json"
    art.write_text(
        json.dumps(
            {
                "meta": {"model": "m"},
                "questions": {
                    "q001": {"facts_by_claim": [["a", "b"], ["c"]], "facts": ["a", "b", "c"]},
                    "q002": {"facts_by_claim": [], "facts": []},
                },
            }
        ),
        encoding="utf-8",
    )
    gf = driver_mod.load_gold_facts(art)
    assert gf["q001"] == ["a", "b", "c"]
    assert gf["q002"] == []
