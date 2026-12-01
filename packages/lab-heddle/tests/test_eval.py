"""``heddle.eval`` — the pipeline eval + certification harness.

Covers the check taxonomy (deterministic + judge, pass and fail), the StubJudge
path, ``run_eval`` end-to-end on the stub pipeline → a verdict + report with CIs,
the gate logic (a gate-failing suite → NOT-CERTIFIED; insufficient seeds →
INCONCLUSIVE), and that the cross-family-judge note is surfaced. All offline.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import lab.heddle.runs.pipelines  # noqa: F401 - registers context-package-gen + its eval suite
import pytest
from lab.heddle.runs.artifacts import ArtifactRef, ArtifactStore
from lab.heddle.runs.eval import (
    CERT_REPORT_NAME,
    MIN_CERTIFICATION_SEEDS,
    ArtifactPresent,
    CheckContext,
    CheckKind,
    EvalCase,
    EvalSuite,
    FieldItemsInText,
    FieldPermutationOf,
    Gates,
    JudgeCheck,
    LengthBounds,
    NoForbiddenContent,
    SchemaCheck,
    SerializedFieldContains,
    StubJudge,
    SubstringsPresent,
    Verdict,
    certification_eligibility,
    cross_family_note,
    model_family,
    persist_report,
    resolve_suite,
    run_eval,
)
from lab.heddle.runs.pipeline import PipelineResult, PipelineStatus
from lab.heddle.runs.pipeline import registry as pipeline_registry
from lab.heddle.runs.worker import ListSink

# --------------------------------------------------------------------------- #
# Check-context helpers
# --------------------------------------------------------------------------- #

_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {"package_markdown": {"type": "string"}},
    "required": ["package_markdown"],
}


def _ctx(
    output: dict[str, Any],
    *,
    artifacts: list[ArtifactRef] | None = None,
    judge: Any = None,
    status: PipelineStatus = PipelineStatus.OK,
    input: dict[str, Any] | None = None,
) -> CheckContext:
    result = PipelineResult(output=output, artifacts=artifacts or [], status=status)
    return CheckContext(
        input=input or {},
        output=output,
        result=result,
        artifacts={a.name: a for a in (artifacts or [])},
        judge=judge,
    )


# --------------------------------------------------------------------------- #
# Deterministic checks — pass + fail
# --------------------------------------------------------------------------- #


def test_schema_check_pass_and_fail() -> None:
    ok = SchemaCheck(schema=_SCHEMA).evaluate(_ctx({"package_markdown": "hi"}))
    assert ok.passed
    assert ok.kind is CheckKind.DETERMINISTIC
    bad = SchemaCheck(schema=_SCHEMA).evaluate(_ctx({"wrong": 1}))
    assert not bad.passed


def test_substrings_present_pass_and_fail() -> None:
    check = SubstringsPresent(substrings=("alpha", "beta"))
    ok = check.evaluate(_ctx({"package_markdown": "alpha and beta here"}))
    assert ok.passed
    bad = check.evaluate(_ctx({"package_markdown": "only alpha"}))
    assert not bad.passed
    assert "beta" in bad.detail


def test_field_items_in_text_pass_and_fail() -> None:
    check = FieldItemsInText(items_field="subdomains", text_field="package_markdown")
    ok = check.evaluate(
        _ctx({"subdomains": ["X", "Y"], "package_markdown": "covers X and Y fully"})
    )
    assert ok.passed
    bad = check.evaluate(_ctx({"subdomains": ["X", "Z"], "package_markdown": "only X"}))
    assert not bad.passed
    # a case with no items is a failure, not a vacuous pass
    empty = check.evaluate(_ctx({"subdomains": [], "package_markdown": "text"}))
    assert not empty.passed


def test_length_bounds_pass_and_fail() -> None:
    check = LengthBounds(field="package_markdown", min_len=5, max_len=10)
    assert check.evaluate(_ctx({"package_markdown": "hello!"})).passed
    assert not check.evaluate(_ctx({"package_markdown": "hi"})).passed  # too short
    assert not check.evaluate(_ctx({"package_markdown": "way too long text"})).passed  # too long


def test_no_forbidden_content_pass_and_fail() -> None:
    check = NoForbiddenContent(forbidden=("I cannot", "as an AI"))
    assert check.evaluate(_ctx({"package_markdown": "here is the answer"})).passed
    bad = check.evaluate(_ctx({"package_markdown": "As an AI I cannot help"}))
    assert not bad.passed


def test_serialized_field_contains_pass_and_fail() -> None:
    check = SerializedFieldContains(needles=("except:",), field="findings")
    # findings is a list of objects → JSON-serialized before the substring test
    ok = check.evaluate(
        _ctx({"findings": [{"severity": "high", "summary": "bare except: swallows errors"}]})
    )
    assert ok.passed
    assert ok.kind is CheckKind.DETERMINISTIC
    bad = check.evaluate(_ctx({"findings": [{"severity": "low", "summary": "nothing here"}]}))
    assert not bad.passed
    assert "except:" in bad.detail
    # a plain string field is searched as-is
    on_str = SerializedFieldContains(needles=("hello",), field="summary")
    assert on_str.evaluate(_ctx({"summary": "well hello there"})).passed
    # no needles is a failure, not a vacuous pass
    empty = SerializedFieldContains(needles=(), field="findings")
    assert not empty.evaluate(_ctx({"findings": []})).passed


def test_field_permutation_of_pass_and_fail() -> None:
    # ranking (dotted output path) vs items (input) — exact permutation passes
    check = FieldPermutationOf(field="recommendation.ranking", items_field="items")
    ok = check.evaluate(
        _ctx(
            {"recommendation": {"ranking": ["c", "a", "b"]}},
            input={"items": ["a", "b", "c"]},
        )
    )
    assert ok.passed
    assert ok.kind is CheckKind.DETERMINISTIC
    # a dropped member fails
    dropped = check.evaluate(
        _ctx({"recommendation": {"ranking": ["a", "b"]}}, input={"items": ["a", "b", "c"]})
    )
    assert not dropped.passed
    # a duplicated member fails (multiset, not set, equality)
    dup = check.evaluate(
        _ctx({"recommendation": {"ranking": ["a", "a", "b"]}}, input={"items": ["a", "b", "c"]})
    )
    assert not dup.passed
    # an invented member fails
    invented = check.evaluate(
        _ctx({"recommendation": {"ranking": ["a", "b", "z"]}}, input={"items": ["a", "b", "c"]})
    )
    assert not invented.passed
    # a non-list output fails rather than raising
    missing = check.evaluate(_ctx({"recommendation": {}}, input={"items": ["a"]}))
    assert not missing.passed


def test_field_permutation_of_reads_output_source() -> None:
    check = FieldPermutationOf(field="ranking", items_field="items", items_source="output")
    ok = check.evaluate(_ctx({"ranking": ["b", "a"], "items": ["a", "b"]}))
    assert ok.passed


def test_judge_check_resolves_dotted_field() -> None:
    # a nested output field (recommendation.rationale) is judgeable via a dotted path
    check = JudgeCheck(rubric="r", field="recommendation.rationale", min_score=3.5)
    ctx = _ctx(
        {"recommendation": {"rationale": "a real, considered justification"}},
        judge=StubJudge(fixed_score=4.0),
    )
    res = check.evaluate(ctx)
    assert res.passed
    assert res.score == 4.0
    # a missing nested field bottoms out (empty content → StubJudge 1.0)
    empty = JudgeCheck(rubric="r", field="recommendation.rationale").evaluate(
        _ctx({"recommendation": {}}, judge=StubJudge(fixed_score=4.0))
    )
    assert not empty.passed


def test_artifact_present_pass_and_fail(tmp_path: Path) -> None:
    store = ArtifactStore("run-x", root=tmp_path)
    ref = store.put("context-package.md", "a real non-empty document body")
    ctx = _ctx({"package_markdown": "x"}, artifacts=[ref])
    ok = ArtifactPresent(artifact_name="context-package.md", min_size=5).evaluate(ctx)
    assert ok.passed
    # missing artifact fails
    missing = ArtifactPresent(artifact_name="nope.md").evaluate(ctx)
    assert not missing.passed
    # too-small artifact fails the size floor
    small = store.put("tiny.md", "x")
    ctx2 = _ctx({"package_markdown": "x"}, artifacts=[small])
    assert not ArtifactPresent(artifact_name="tiny.md", min_size=100).evaluate(ctx2).passed


# --------------------------------------------------------------------------- #
# Judge checks (StubJudge)
# --------------------------------------------------------------------------- #


def test_stub_judge_scores_and_discriminates() -> None:
    judge = StubJudge(fixed_score=4.0)
    good = judge.score(rubric="r", content="a real answer", dimension="coherence")
    assert good.score == 4.0
    empty = judge.score(rubric="r", content="   ", dimension="coherence")
    assert empty.score == 1.0  # empty content bottoms out


def test_judge_check_pass_and_fail() -> None:
    check = JudgeCheck(rubric="r", min_score=3.5)
    ctx_good = _ctx({"package_markdown": "real content"}, judge=StubJudge(fixed_score=4.0))
    res_good = check.evaluate(ctx_good)
    assert res_good.passed
    assert res_good.kind is CheckKind.JUDGE
    assert res_good.score == 4.0
    ctx_bad = _ctx({"package_markdown": "real content"}, judge=StubJudge(fixed_score=2.0))
    res_bad = check.evaluate(ctx_bad)
    assert not res_bad.passed
    assert res_bad.score == 2.0


def test_judge_check_no_judge_fails_closed() -> None:
    res = JudgeCheck(rubric="r").evaluate(_ctx({"package_markdown": "x"}, judge=None))
    assert not res.passed
    assert res.score is None
    assert "no judge" in res.detail


# --------------------------------------------------------------------------- #
# Cross-family judge discipline
# --------------------------------------------------------------------------- #


def test_model_family() -> None:
    assert model_family("qwen3-4b") == "qwen"
    assert model_family("gpt-oss-120b-cloud") == "gpt-oss"
    assert model_family("deepseek-v31-671b-cloud") == "deepseek"


def test_cross_family_note_surfaces_states() -> None:
    # no judge → warned
    assert "NO JUDGE" in cross_family_note("qwen3-4b", None, stub=False, has_judge=False)
    # stub → flagged not certification-grade
    assert "stub" in cross_family_note("qwen3-4b", "stub-judge", stub=True, has_judge=True).lower()
    # same family live → violation
    viol = cross_family_note("qwen3-4b", "qwen3-14b", stub=False, has_judge=True)
    assert "VIOLATION" in viol
    # cross family live → OK
    ok = cross_family_note("qwen3-4b", "gpt-oss-120b-cloud", stub=False, has_judge=True)
    assert "cross-family OK" in ok


# --------------------------------------------------------------------------- #
# run_eval end-to-end on the stub pipeline
# --------------------------------------------------------------------------- #


def _mini_suite(gates: Gates, *, n_cases: int = 2) -> EvalSuite:
    from lab.heddle.runs.pipelines.context_package_gen import OUTPUT_SCHEMA

    checks = (
        SchemaCheck(schema=OUTPUT_SCHEMA),
        FieldItemsInText(items_field="subdomains", text_field="package_markdown"),
        JudgeCheck(rubric="coherent?", min_score=3.5),
    )
    cases = tuple(
        EvalCase(
            input={"question": f"Q{i}: how does thing {i} work?", "n_subdomains": 3},
            checks=checks,
            name=f"case-{i}",
        )
        for i in range(n_cases)
    )
    return EvalSuite(pipeline_name="context-package-gen", version="0.1.0", cases=cases, gates=gates)


def test_run_eval_stub_suite_is_never_certified(tmp_path: Path) -> None:
    # HEDDLE-11: a healthy stub run has perfect quality gates but is STRUCTURALLY
    # ineligible (stub is a smoke path) — it must NOT certify.
    suite = _mini_suite(Gates(deterministic_pass_rate=1.0, mean_judge_score=3.5, reliability_k=4))
    store = ListSink()
    report = run_eval(
        suite,
        pipeline_registry,
        store,
        seeds=8,  # meets the ADR-004 floor, so ONLY the stub reason blocks it
        judge=StubJudge(fixed_score=4.0),
        stub=True,
        artifact_root=tmp_path,
    )
    assert report.verdict is Verdict.NOT_CERTIFIED
    assert report.certification_eligible is False
    assert "stub run" in report.eligibility_note
    # The quality stats are still all green — proving eligibility is the blocker.
    assert report.aggregate.deterministic_pass_rate == 1.0
    assert report.aggregate.mean_judge_score == 4.0
    assert report.aggregate.mean_pass_hat_k == 1.0
    # The structural eligibility gate appears and is the only failing gate.
    elig = next(g for g in report.gates if g.name == "certification_eligibility")
    assert elig.passed is False
    assert all(g.passed for g in report.gates if g.name != "certification_eligibility")
    assert report.observed_trust == "local"
    assert "stub" in report.judge_note.lower()


def test_run_eval_not_certified_when_judge_gate_fails(tmp_path: Path) -> None:
    suite = _mini_suite(Gates(deterministic_pass_rate=1.0, mean_judge_score=3.5))
    store = ListSink()
    report = run_eval(
        suite,
        pipeline_registry,
        store,
        seeds=4,
        judge=StubJudge(fixed_score=2.0),  # below the 3.5 gate
        stub=True,
        artifact_root=tmp_path,
    )
    assert report.verdict is Verdict.NOT_CERTIFIED
    judge_gate = next(g for g in report.gates if g.name == "mean_judge_score")
    assert not judge_gate.passed
    assert judge_gate.observed == 2.0


def test_run_eval_not_certified_when_deterministic_gate_fails(tmp_path: Path) -> None:
    # a check that always fails drives the deterministic pass rate to 0
    from lab.heddle.runs.pipelines.context_package_gen import OUTPUT_SCHEMA

    always_fail = SubstringsPresent(substrings=("__never_present_token__",))
    suite = EvalSuite(
        pipeline_name="context-package-gen",
        version="0.1.0",
        cases=(
            EvalCase(
                input={"question": "how?", "n_subdomains": 2},
                checks=(SchemaCheck(schema=OUTPUT_SCHEMA), always_fail),
                name="c0",
            ),
        ),
        gates=Gates(deterministic_pass_rate=1.0),
    )
    store = ListSink()
    report = run_eval(
        suite,
        pipeline_registry,
        store,
        seeds=3,
        judge=StubJudge(),
        stub=True,
        artifact_root=tmp_path,
    )
    assert report.verdict is Verdict.NOT_CERTIFIED
    assert report.aggregate.deterministic_pass_rate == 0.0


def test_run_eval_inconclusive_when_seeds_below_k(tmp_path: Path) -> None:
    suite = _mini_suite(Gates(deterministic_pass_rate=1.0, reliability_k=4), n_cases=1)
    store = ListSink()
    report = run_eval(
        suite,
        pipeline_registry,
        store,
        seeds=2,  # < reliability_k=4 → pass^4 not estimable
        judge=StubJudge(),
        stub=True,
        artifact_root=tmp_path,
    )
    assert report.verdict is Verdict.INCONCLUSIVE
    rel_gate = next(g for g in report.gates if g.name.startswith("reliability"))
    assert rel_gate.observed is None
    assert "not estimable" in rel_gate.note


def test_run_eval_inconclusive_when_judge_gate_but_no_judge(tmp_path: Path) -> None:
    # gate demands a judge score but no judge configured → not evaluable
    suite = _mini_suite(Gates(deterministic_pass_rate=1.0, mean_judge_score=3.5), n_cases=1)
    store = ListSink()
    report = run_eval(
        suite, pipeline_registry, store, seeds=2, judge=None, stub=True, artifact_root=tmp_path
    )
    assert report.verdict is Verdict.INCONCLUSIVE


def test_run_eval_emits_real_pipeline_runs(tmp_path: Path) -> None:
    """Each eval seed is a genuine, watchable pipeline run on the event log."""
    suite = _mini_suite(Gates(deterministic_pass_rate=1.0), n_cases=1)
    store = ListSink()
    run_eval(
        suite,
        pipeline_registry,
        store,
        seeds=3,
        judge=StubJudge(),
        stub=True,
        artifact_root=tmp_path,
    )
    top_runs = {
        s.run_id
        for s in store.list_runs(limit=100)
        if s.run_id.startswith("pipe-") and ":" not in s.run_id
    }
    assert len(top_runs) == 3  # one top-level run per seed


def test_context_package_gen_suite_is_preregistered() -> None:
    suite = resolve_suite("context-package-gen")
    assert suite.pipeline_name == "context-package-gen"
    assert 3 <= len(suite.cases) <= 5
    assert suite.gates.deterministic_pass_rate == 1.0
    assert suite.gates.mean_judge_score == 3.5
    assert suite.gates.reliability_k == 4
    # every case carries both deterministic and judge checks
    for case in suite.cases:
        kinds = {c.kind for c in case.checks}
        assert CheckKind.DETERMINISTIC in kinds
        assert CheckKind.JUDGE in kinds


def test_registered_suite_stub_is_not_certified(tmp_path: Path) -> None:
    """HEDDLE-11: the real pre-registered suite on the STUB path is a smoke —
    structurally ineligible (stub judge), so it must NOT be CERTIFIED even though
    its quality gates all pass."""
    suite = resolve_suite("context-package-gen")
    store = ListSink()
    report = run_eval(
        suite,
        pipeline_registry,
        store,
        seeds=4,
        judge=StubJudge(fixed_score=4.0),
        stub=True,
        artifact_root=tmp_path,
    )
    assert report.verdict is Verdict.NOT_CERTIFIED
    assert report.certification_eligible is False
    assert report.observed_trust == "local"


def test_code_review_suite_is_preregistered() -> None:
    suite = resolve_suite("code-review")
    assert suite.pipeline_name == "code-review"
    assert 3 <= len(suite.cases) <= 5
    assert suite.gates.deterministic_pass_rate == 1.0
    assert suite.gates.mean_judge_score == 3.5
    assert suite.gates.reliability_k == 4
    # every case carries both deterministic and judge checks
    for case in suite.cases:
        kinds = {c.kind for c in case.checks}
        assert CheckKind.DETERMINISTIC in kinds
        assert CheckKind.JUDGE in kinds


def test_code_review_suite_stub_is_not_certified(tmp_path: Path) -> None:
    """HEDDLE-11: the code-review stub path catches every planted bug and its
    quality gates pass, but a stub run is structurally ineligible → NOT-CERTIFIED."""
    suite = resolve_suite("code-review")
    store = ListSink()
    report = run_eval(
        suite,
        pipeline_registry,
        store,
        seeds=4,
        judge=StubJudge(fixed_score=4.0),
        stub=True,
        artifact_root=tmp_path,
    )
    assert report.verdict is Verdict.NOT_CERTIFIED
    assert report.certification_eligible is False
    assert report.aggregate.deterministic_pass_rate == 1.0
    assert report.observed_trust == "local"


# --------------------------------------------------------------------------- #
# Live judge — skip when the proxy is unavailable
# --------------------------------------------------------------------------- #


def _litellm_up() -> bool:
    import httpx
    from lab.heddle.runs.worker import LITELLM_BASE_URL

    try:
        httpx.get(f"{LITELLM_BASE_URL}/health/liveliness", timeout=2.0)
        return True
    except Exception:
        return False


@pytest.mark.skipif(not _litellm_up(), reason="litellm proxy not reachable")
def test_live_judge_scores_one_case(tmp_path: Path) -> None:
    """One live cross-family judge call on a stub-generated package."""
    from lab.heddle.runs.eval import DEFAULT_JUDGE_MODEL, LiteLLMJudge
    from lab.heddle.runs.pipeline import registry
    from lab.heddle.runs.pipeline_run import run_pipeline

    store = ListSink()
    spec = registry.get("context-package-gen")
    result = run_pipeline(
        spec,
        {"question": "How do vector databases handle filtered search?", "n_subdomains": 3},
        store,
        stub=True,
        artifact_root=tmp_path,
    )
    judge = LiteLLMJudge(model=DEFAULT_JUDGE_MODEL)
    score = judge.score(
        rubric="Does the package coherently synthesize the subdomains into usable context?",
        content=result.output["package_markdown"],
        dimension="synthesis_coherence",
        question="How do vector databases handle filtered search?",
    )
    assert 1.0 <= score.score <= 5.0


def test_litellm_judge_routes_through_lab_completion(monkeypatch: pytest.MonkeyPatch) -> None:
    """The pipeline-eval judge call funnels through the audited ``lab_completion``
    chokepoint (D5 Phase-2) with the judge model carried through, so the judge's
    spend is recorded and tier-tagged — not a raw proxy POST."""
    from lab.heddle.runs.eval import DEFAULT_JUDGE_MODEL, LiteLLMJudge

    import lab.platform.litellm_client as litellm_client
    from lab.platform.model_tier import classify_tier

    captured: dict[str, object] = {}

    def fake_lab_completion(**kwargs: object) -> dict[str, object]:
        captured.update(kwargs)
        return {"choices": [{"message": {"content": '{"score": 4, "reasoning": "ok"}'}}]}

    monkeypatch.setattr(litellm_client, "lab_completion", fake_lab_completion)

    judge = LiteLLMJudge(model=DEFAULT_JUDGE_MODEL)
    js = judge.score(rubric="is it coherent?", content="a real answer", dimension="coherence")

    assert js.score == 4.0
    # Judge model reached the chokepoint verbatim → spend + tier attributed to it.
    assert captured["model"] == DEFAULT_JUDGE_MODEL
    # gpt-oss-120b-cloud is a tier-1 (cloud) model — the judge's spend is billed.
    assert classify_tier(str(captured["model"])) == 1
    assert captured["actor"] == "heddle-eval-judge"


# --------------------------------------------------------------------------- #
# HEDDLE-11: structural certification eligibility + durable report
# --------------------------------------------------------------------------- #


def _eligible_kwargs(**over: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "stub": False,
        "has_judge": True,
        "judge_note": "cross-family OK: judge 'gpt-oss-120b' differs from synthesis 'qwen3-4b'",
        "seeds": MIN_CERTIFICATION_SEEDS,
        "reliability_k": 4,
        "error_cells": 0,
        "has_provenance": True,
    }
    base.update(over)
    return base


def test_certification_eligibility_complete_fixture_is_eligible() -> None:
    eligible, note = certification_eligibility(**_eligible_kwargs())
    assert eligible is True
    assert note.startswith("eligible")


def test_certification_eligibility_blocks_each_structural_defect() -> None:
    # Each structural defect on its own makes the run ineligible with a named reason.
    for over, needle in (
        ({"stub": True}, "stub run"),
        ({"has_judge": False}, "no judge"),
        ({"judge_note": "CROSS-FAMILY VIOLATION: judge shares family"}, "same-family judge"),
        ({"error_cells": 2}, "errored"),
        ({"has_provenance": False}, "missing provenance"),
        ({"seeds": 2}, "insufficient seeds"),
    ):
        eligible, note = certification_eligibility(**_eligible_kwargs(**over))
        assert eligible is False, over
        assert needle in note, (over, note)


def test_persist_report_survives_terminal_output(tmp_path: Path) -> None:
    # HEDDLE-11: the report is durable — deleting terminal output does not delete
    # the evidence, and the persisted verdict matches the in-memory report.
    suite = _mini_suite(Gates(deterministic_pass_rate=1.0), n_cases=1)
    store = ListSink()
    report = run_eval(
        suite,
        pipeline_registry,
        store,
        seeds=2,
        judge=StubJudge(),
        stub=True,
        artifact_root=tmp_path,
    )
    dest = persist_report(report, tmp_path)
    assert dest.name == CERT_REPORT_NAME
    assert dest.exists()
    on_disk = json.loads(dest.read_text())
    assert on_disk["verdict"] == report.verdict.value
    assert on_disk["certification_eligible"] is False
    assert on_disk["pipeline_name"] == suite.pipeline_name
    assert any(g["name"] == "certification_eligibility" for g in on_disk["gates"])
