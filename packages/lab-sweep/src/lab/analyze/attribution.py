"""Composition-pipeline attribution (ADR-014 §5, EXP-018 H4).

For each composition cell in an experiment, decide WHICH STAGE was
responsible for a pipeline-level failure. The output is the harness's
attribution verdict; it is later compared against a human-labeled set
(n=24 per the EXP-018 pre-reg) to score H4.

Inputs (all in Postgres):
    composition_attribution.pipeline_ok / error_stage_name / stage_outputs
    eval_results (joined per-run, filtered to the rubric evaluator)

Rules (applied in order; first match wins):

    1. pipeline_ok = FALSE and error_stage_name = "researcher"
        → attrib = "researcher" (rule: stage_error_researcher)
    2. pipeline_ok = FALSE and error_stage_name = "verifier"
        → attrib = "verifier"  (rule: stage_error_verifier)
    3. pipeline_ok = FALSE and other / unknown error_stage_name
        → attrib = "unknown"   (rule: stage_error_unknown)
    4. pipeline_ok = TRUE and rubric eval PASSED
        → not labeled (return None; pipeline succeeded, no attribution)
    5. pipeline_ok = TRUE and rubric eval FAILED:
       a. researcher had zero grounded citations
            → attrib = "researcher" (rule: no_researcher_citations)
       b. researcher had ≥1 citations, verifier produced zero verified citations
            → attrib = "verifier"   (rule: verifier_stripped_all_citations)
       c. both stages produced citations but eval still failed — v2 (2026-06-18,
          F-031 followup) subdivides the previously-coarse `both` bucket by
          inspecting the answer-surface text:
            i.   both researcher.answer AND verifier.verified_answer are empty
                 / whitespace-only → attrib = "both"
                                     (rule: joint_omission)
            ii.  researcher.answer is empty / whitespace but verifier produced a
                 non-empty verified_answer → attrib = "both"
                                     (rule: researcher_omits)
            iii. verifier.verified_answer contains the literal "Verification
                 note:" marker (the v3 verifier's appended note that EXP-030 v4
                 will suppress) → attrib = "both"
                                     (rule: verifier_note_overshadowed)
            iv.  fallback when none of i-iii apply → attrib = "both"
                                     (rule: mixed_grounding_eval_failed)
                 — preserved verbatim so v1/v2 cells already labeled with this
                 rule remain comparable; v3+ failures that don't match a
                 sub-rule still land here.
       d. otherwise (no stage_outputs cached, etc.)
            → attrib = "unknown"    (rule: insufficient_stage_outputs)

Rule 5 deliberately uses cached `stage_outputs` from
`composition_attribution.stage_outputs` rather than re-loading trace
files from MinIO — the runner caches them at cell-completion time so
this labeler can be a pure-DB job.
"""

from __future__ import annotations

from typing import Any

import psycopg

from lab.core.settings import get_settings

#: Evaluator name whose pass/fail determines whether a successful pipeline run
#: still counts as "failed" for attribution purposes. Matches the EXP-018 rubric
#: scorer (packages/lab-eval/src/lab/eval/builtin/research_grounded_judge.py).
_RUBRIC_EVALUATOR = "llm_judge_research_grounded"


def _classify(
    *,
    pipeline_ok: bool,
    error_stage_name: str | None,
    stage_outputs: list[Any] | None,
    eval_passed: bool | None,
) -> tuple[str | None, str | None]:
    """Apply the attribution rules. Returns (attrib, rule_fired).

    `attrib=None` means "this cell was a clean pipeline success that also
    passed the rubric — no failure to attribute." Don't label it.
    """
    # Rules 1-3: pipeline crashed mid-flight.
    if not pipeline_ok:
        if error_stage_name == "researcher":
            return "researcher", "stage_error_researcher"
        if error_stage_name == "verifier":
            return "verifier", "stage_error_verifier"
        return "unknown", "stage_error_unknown"

    # Rule 4: pipeline ran clean; if the rubric was happy too, nothing to do.
    # eval_passed is None when no eval_result row exists (eval didn't run yet
    # OR was skipped); treat that as "we don't know it passed" — label as
    # unknown so the operator notices.
    if eval_passed is True:
        return None, None

    # Rule 5: pipeline succeeded but the answer failed grading.
    if not isinstance(stage_outputs, list) or len(stage_outputs) < 2:
        return "unknown", "insufficient_stage_outputs"
    researcher = stage_outputs[0] if isinstance(stage_outputs[0], dict) else {}
    verifier = stage_outputs[1] if isinstance(stage_outputs[1], dict) else {}
    researcher_cites = researcher.get("citations") or []
    verifier_cites = verifier.get("verified_citations") or []

    if not researcher_cites:
        return "researcher", "no_researcher_citations"
    if researcher_cites and not verifier_cites:
        return "verifier", "verifier_stripped_all_citations"
    if researcher_cites and verifier_cites:
        # v2 (2026-06-18, F-031 followup): subdivide the previously-coarse
        # `mixed_grounding_eval_failed` bucket so EXP-030 v4 prompt iteration
        # has signal. Sub-rules inspect the answer-surface text, not just the
        # citation lists, since v3 verifier preserves citations by invariant.
        researcher_answer = str(researcher.get("answer") or "").strip()
        verifier_answer = str(verifier.get("verified_answer") or "").strip()
        if not researcher_answer and not verifier_answer:
            return "both", "joint_omission"
        if not researcher_answer and verifier_answer:
            return "both", "researcher_omits"
        if "Verification note:" in verifier_answer:
            return "both", "verifier_note_overshadowed"
        # Fallback retains the v1 bucket name so historical analyses stay
        # comparable; v3+ cells that don't match a sub-rule land here.
        return "both", "mixed_grounding_eval_failed"
    return "unknown", "insufficient_stage_outputs"


_QUERY = """
    SELECT
        ca.run_id,
        ca.pipeline_ok,
        ca.error_stage_name,
        ca.stage_outputs,
        er.passed AS eval_passed
    FROM composition_attribution ca
    LEFT JOIN evaluators ev
        ON ev.name = %(evaluator)s
    LEFT JOIN eval_results er
        ON er.run_id = ca.run_id AND er.evaluator_id = ev.evaluator_id
    WHERE ca.experiment_slug = %(slug)s
"""

_UPSERT_VERDICT = """
    UPDATE composition_attribution
    SET attrib = %(attrib)s,
        rule_fired = %(rule)s,
        labeled_at = NOW()
    WHERE run_id = %(run_id)s
"""


def label_pipeline_failures(experiment_slug: str) -> dict[str, int]:
    """Label every composition_attribution row for `experiment_slug`.

    Returns a count breakdown by verdict + per-rule sub-counts, e.g.::

        {"researcher": 4, "verifier": 2, "both": 1, "unknown": 0, "skipped": 17,
         "rule.joint_omission": 0, "rule.researcher_omits": 0, ...}

    `skipped` counts cells that were clean successes (pipeline_ok AND
    eval_passed) — those aren't labeled. The `rule.*` keys are the v2
    sub-rule counts so callers can see the EXP-030 v4 prompt-iteration
    signal (researcher_omits / verifier_note_overshadowed / joint_omission)
    without having to hit Postgres themselves.
    """
    counts: dict[str, int] = {
        "researcher": 0,
        "verifier": 0,
        "both": 0,
        "unknown": 0,
        "skipped": 0,
    }
    with (
        psycopg.connect(get_settings().pg_dsn) as conn,
        conn.cursor() as cur,
    ):
        cur.execute(_QUERY, {"slug": experiment_slug, "evaluator": _RUBRIC_EVALUATOR})
        rows = cur.fetchall()
        for run_id, pipeline_ok, error_stage_name, stage_outputs, eval_passed in rows:
            attrib, rule = _classify(
                pipeline_ok=pipeline_ok,
                error_stage_name=error_stage_name,
                stage_outputs=stage_outputs,
                eval_passed=eval_passed,
            )
            if attrib is None:
                counts["skipped"] += 1
                continue
            cur.execute(
                _UPSERT_VERDICT,
                {"attrib": attrib, "rule": rule, "run_id": run_id},
            )
            counts[attrib] += 1
            if rule is not None:
                counts[f"rule.{rule}"] = counts.get(f"rule.{rule}", 0) + 1
    return counts


__all__ = ["label_pipeline_failures"]
