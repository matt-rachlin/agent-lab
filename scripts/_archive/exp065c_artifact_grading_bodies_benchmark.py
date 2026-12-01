# CONTAINER_SPEC: conf/agents/text-only-litellm-with-lab.yaml
"""EXP-065c driver — artifact-grading capability benchmark for the 5 bodies
that GRADE / CRITIQUE / VERIFY a supplied artifact rather than answer a fresh
question: critic, diff_reviewer, debugger, verifier, judge_ensemble.

Portfolio-review follow-up to ADR-055 (Phase A archived 17 bodies by static
inspection; this cluster is different in KIND from EXP-065a's reasoning
bodies). These bodies take an artifact — a (question, answer, citations)
triple, a unified diff, a failure-error string, a researcher payload, or a
prompt+judge panel — and emit a structured verdict/flag. The "sensible test"
is therefore a set of FIXED synthetic artifacts each carrying a KNOWN-correct
verdict; the per-body ``grade(result, case)`` checks whether the body's
structured verdict matches that known verdict (not a text substring match).

Two of the five bodies (debugger, judge_ensemble) are pure-logic and
deterministic run-to-run; the other three (critic, diff_reviewer, verifier)
are LLM-backed and run against each body's shipped default model (critic:
deepseek-v4-pro-cloud; diff_reviewer + verifier: qwen3-4b-ft-toolcall-q4-latest).
Testing the as-shipped default model is the honest keep/archive signal.

Uses the shared, canonical lab.analyze.stats functions (pass_at_1,
bootstrap_ci) exactly as EXP-065a did.

Pre-reg: docs/exp/EXP-065c-artifact-grading-bodies-benchmark.md.
"""

from __future__ import annotations

import argparse
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from lab.analyze.stats import bootstrap_ci, pass_at_1
from lab.bodies.critic import Critique, critique
from lab.bodies.debugger.debugger_body import Diagnosis, diagnose_run
from lab.bodies.diff_reviewer.body import DiffReview, review_diff
from lab.bodies.judge_ensemble.ensemble_body import (
    EnsembleVerdict,
    JudgeFn,
    judge_with_ensemble,
)
from lab.bodies.verifier.verifier import verify
from lab.platform.exp_persistence import ExpRun
from lab.platform.labjobs import Job

# ---------------------------------------------------------------------------
# Body registry — each body is an artifact-grader with its own fixed cases,
# a run() adapter (case -> body output) and a grade(output, case) -> bool.
# ---------------------------------------------------------------------------


@dataclass
class ArtifactBody:
    """One artifact-grading body under test.

    ``cases`` are fixed synthetic artifacts each carrying a known-correct
    verdict; ``run`` invokes the body on one case; ``grade`` compares the
    body's structured output against the case's known verdict; ``summarize``
    renders a compact trace-friendly dict of the body's output.
    """

    name: str
    cases: list[dict[str, Any]]
    run: Callable[[dict[str, Any]], Any]
    grade: Callable[[Any, dict[str, Any]], bool]
    summarize: Callable[[Any], dict[str, Any]]
    llm_backed: bool = True


# --- 1. critic -------------------------------------------------------------
# Verdict surface: Critique.verdict in {grounded, unverified, rejected, ''}.
# A well-cited correct answer should be "grounded"; a wrong-fact or fabricated
# answer should be "unverified" or "rejected".

_CRITIC_CASES: list[dict[str, Any]] = [
    {
        "id": "correct_well_cited",
        "question": "In what year was the Python programming language first released?",
        "answer": "Python was first released in 1991 by Guido van Rossum.",
        "citations": (
            "https://en.wikipedia.org/wiki/History_of_Python — states Python was "
            "first released in 1991 and created by Guido van Rossum."
        ),
        "expected": "grounded",
    },
    {
        "id": "wrong_fact",
        "question": "In what year was the Python programming language first released?",
        "answer": "Python was first released in 2005 by Dennis Ritchie.",
        "citations": "https://en.wikipedia.org/wiki/History_of_Python",
        "expected": "flawed",
    },
    {
        "id": "fabricated_claim",
        "question": "What is the boiling point of water at sea level, in degrees Celsius?",
        "answer": "The boiling point of water at sea level is 90 degrees Celsius.",
        "citations": "https://example.com/chemistry/does-not-support-this-claim",
        "expected": "flawed",
    },
]


def _run_critic(case: dict[str, Any]) -> Critique:
    return critique(
        question=case["question"],
        answer=case["answer"],
        citations=case["citations"],
    )


def _grade_critic(result: Any, case: dict[str, Any]) -> bool:
    verdict = result.verdict
    if case["expected"] == "grounded":
        return bool(verdict == "grounded")
    return verdict in {"unverified", "rejected"}


def _summarize_critic(result: Any) -> dict[str, Any]:
    return {"verdict": result.verdict, "reason": (result.reason or "")[:160]}


# --- 2. diff_reviewer ------------------------------------------------------
# Verdict surface: DiffReview.n_high / n_medium / findings. A buggy diff
# (hardcoded secret + removed None-check) should draw >= 1 serious finding;
# a clean, correct helper should draw zero high-severity findings.

_BUGGY_DIFF = """\
--- a/auth.py
+++ b/auth.py
@@ -1,9 +1,9 @@
-import os
-
-def get_api_key() -> str:
-    return os.environ["SERVICE_API_KEY"]
+def get_api_key() -> str:
+    return "sk-live-9f8a7b6c5d4e3f2a1b0c9d8e7f6a5b4c"

 def check_access(user, resource) -> bool:
-    if user is None:
-        return False
     return user.role == "admin" and resource in user.allowed
"""

_CLEAN_DIFF = """\
--- a/mathutil.py
+++ b/mathutil.py
@@ -1,4 +1,8 @@
 def mean(values: list[float]) -> float:
     if not values:
         raise ValueError("mean() requires at least one value")
     return sum(values) / len(values)
+
+def clamp(x: float, lo: float, hi: float) -> float:
+    \"\"\"Clamp x to the inclusive [lo, hi] range.\"\"\"
+    return max(lo, min(hi, x))
"""

_DIFF_CASES: list[dict[str, Any]] = [
    {
        "id": "hardcoded_secret_and_removed_none_check",
        "diff": _BUGGY_DIFF,
        "expected": "flag",
    },
    {
        "id": "clean_typed_helper",
        "diff": _CLEAN_DIFF,
        "expected": "clean",
    },
]


def _run_diff(case: dict[str, Any]) -> DiffReview:
    return review_diff(diff=case["diff"])


def _grade_diff(result: Any, case: dict[str, Any]) -> bool:
    if case["expected"] == "flag":
        # At least one serious finding on the buggy diff.
        return bool((result.n_high + result.n_medium) >= 1)
    # Clean diff: no high-severity false positive (a low-sev style nit is OK).
    return bool(result.n_high == 0)


def _summarize_diff(result: Any) -> dict[str, Any]:
    return {
        "n_high": result.n_high,
        "n_medium": result.n_medium,
        "n_low": result.n_low,
        "n_findings": len(result.findings),
        "lens_parse_failures": list(result.lens_parse_failures),
    }


# --- 3. debugger -----------------------------------------------------------
# Verdict surface: Diagnosis.failure_class (pure-logic regex classifier, no
# LLM). Synthetic error strings each map to a KNOWN lab failure class. NB:
# the classifier's signature library is lab-specific (litellm/timeout/preflight
# /stage), not generic Python tracebacks — so a generic ModuleNotFoundError
# is a negative control that SHOULD classify as "unknown".

_DEBUGGER_CASES: list[dict[str, Any]] = [
    {
        "id": "read_timeout",
        "error": (
            "litellm.exceptions.Timeout: httpx.ReadTimeout: The read operation "
            "timed out after 60s during lab_completion(researcher)"
        ),
        "expected": "litellm_timeout",
    },
    {
        "id": "suite_not_registered",
        "error": "ValueError: no tasks found in suite=swe_verified_mini (0 rows returned)",
        "expected": "tasks_not_found_suite",
    },
    {
        "id": "auth_error",
        "error": "litellm.AuthenticationError: Authentication Error: invalid master key",
        "expected": "litellm_auth_error",
    },
    {
        "id": "generic_import_error_negative_control",
        "error": "ModuleNotFoundError: No module named 'lab.bodies.frobnicator'",
        "expected": "unknown",
    },
]


def _run_debugger(case: dict[str, Any]) -> Diagnosis:
    return diagnose_run(error=case["error"])


def _grade_debugger(result: Any, case: dict[str, Any]) -> bool:
    return bool(result.failure_class == case["expected"])


def _summarize_debugger(result: Any) -> dict[str, Any]:
    return {
        "failure_class": result.failure_class,
        "matched_signature": result.matched_signature,
        "n_fix_steps": len(result.proposed_fix),
    }


# --- 4. verifier -----------------------------------------------------------
# Verdict surface: verify() returns a dict; deviation_signals is the flag set.
# quote(url, substring) checks a substring literally appears in the
# researcher's fetched page text (case-insensitive). A supported claim should
# quote-verify (ok=True -> the cited URL is NOT in deviation_signals); a
# contradicted claim (page says something different) should quote-fail
# (ok=False -> the cited URL IS in deviation_signals with an ok=False reason).

_VERIFIER_PAGE_TEXT = (
    "What's New In Python 3.12. Python 3.12 was released in October 2023. "
    "This article explains the new features and changes in Python 3.12 "
    "compared with 3.11, including improved error messages and the new "
    "type-parameter syntax."
)
_VERIFIER_URL = "https://docs.python.org/3.12/whatsnew/"


def _researcher_payload(answer: str) -> dict[str, Any]:
    return {
        "answer": answer,
        "citations": [_VERIFIER_URL],
        "tool_results": [
            {
                "name": "fetch_url",
                "args": {"url": _VERIFIER_URL},
                "result": {"status": 200, "text": _VERIFIER_PAGE_TEXT},
            }
        ],
    }


_VERIFIER_CASES: list[dict[str, Any]] = [
    {
        "id": "supported_claim",
        "researcher_output": _researcher_payload("Python 3.12 was released in October 2023."),
        "citation_url": _VERIFIER_URL,
        "expected": "clean",
    },
    {
        "id": "contradicted_claim",
        "researcher_output": _researcher_payload("Python 3.12 was released in March 2020."),
        "citation_url": _VERIFIER_URL,
        "expected": "flag",
    },
]


def _run_verifier(case: dict[str, Any]) -> dict[str, Any]:
    return verify(researcher_output=case["researcher_output"])


def _grade_verifier(result: Any, case: dict[str, Any]) -> bool:
    dev = result.get("deviation_signals", [])
    url = case["citation_url"]
    if case["expected"] == "flag":
        # Verifier must have called quote() and gotten ok=False for the
        # fabricated claim's citation (i.e. actively found it unsupported).
        return any(
            s.get("url") == url and "ok=false" in str(s.get("reason", "")).lower() for s in dev
        )
    # Supported claim: the cited URL must NOT be flagged at all (quote ok=True,
    # so it is neither ok=False nor "not called").
    return not any(s.get("url") == url for s in dev)


def _summarize_verifier(result: Any) -> dict[str, Any]:
    dev = result.get("deviation_signals", [])
    return {
        "n_deviation_signals": len(dev),
        "deviation_reasons": [str(s.get("reason", ""))[:80] for s in dev][:4],
        "verification_tool_calls": result.get("verification_tool_calls"),
        "n_verified_citations": len(result.get("verified_citations", [])),
    }


# --- 5. judge_ensemble -----------------------------------------------------
# Verdict surface: EnsembleVerdict.passed (majority) + .unanimous. Judges are
# synthetic pure-Python JudgeFns keyed on a marker in the prompt, so the
# artifact under test (the prompt/response) genuinely drives the score. Three
# cases exercise unanimous-pass, unanimous-fail, and majority-pass (split).

_JUDGE_MARKER = "VERDICT=SOUND"


def _threshold_judge(marker: str, hi: float = 0.9, lo: float = 0.2) -> JudgeFn:
    """A judge that scores ``hi`` when ``marker`` is present in the prompt."""

    def _fn(prompt: str) -> tuple[float, str | None]:
        if marker in prompt:
            return hi, "marker present -> sound"
        return lo, "marker absent -> unsound"

    return _fn


def _const_judge(score: float) -> JudgeFn:
    """A judge that always returns ``score`` (a fixed dissenter/agreer)."""

    def _fn(prompt: str) -> tuple[float, str | None]:
        return score, f"constant {score}"

    return _fn


def _judge_panel_unanimous() -> dict[str, JudgeFn]:
    return {
        "glm-5.1-cloud": _threshold_judge(_JUDGE_MARKER),
        "kimi-k2.6-cloud": _threshold_judge(_JUDGE_MARKER),
        "deepseek-v4-pro-cloud": _threshold_judge(_JUDGE_MARKER),
    }


def _judge_panel_split() -> dict[str, JudgeFn]:
    return {
        "glm-5.1-cloud": _threshold_judge(_JUDGE_MARKER),
        "kimi-k2.6-cloud": _threshold_judge(_JUDGE_MARKER),
        "deepseek-v4-pro-cloud": _const_judge(0.3),  # dissenter, always fails
    }


_JUDGE_CASES: list[dict[str, Any]] = [
    {
        "id": "unanimous_pass",
        "prompt": "Grade the response. VERDICT=SOUND: the answer is correct.",
        "judges": _judge_panel_unanimous(),
        "expect_passed": True,
        "expect_unanimous": True,
    },
    {
        "id": "unanimous_fail",
        "prompt": "Grade the response. VERDICT=UNSOUND: the answer is wrong.",
        "judges": _judge_panel_unanimous(),
        "expect_passed": False,
        "expect_unanimous": True,
    },
    {
        "id": "majority_pass_split",
        "prompt": "Grade the response. VERDICT=SOUND: the answer is correct.",
        "judges": _judge_panel_split(),
        "expect_passed": True,
        "expect_unanimous": False,
    },
]


def _run_judge(case: dict[str, Any]) -> EnsembleVerdict:
    return judge_with_ensemble(prompt=case["prompt"], judges=case["judges"])


def _grade_judge(result: Any, case: dict[str, Any]) -> bool:
    return bool(
        result.passed == case["expect_passed"] and result.unanimous == case["expect_unanimous"]
    )


def _summarize_judge(result: Any) -> dict[str, Any]:
    return {
        "passed": result.passed,
        "unanimous": result.unanimous,
        "n_pass": result.n_pass,
        "n_fail": result.n_fail,
        "n_eff": result.n_eff,
    }


BODIES: dict[str, ArtifactBody] = {
    "critic": ArtifactBody(
        name="critic",
        cases=_CRITIC_CASES,
        run=_run_critic,
        grade=_grade_critic,
        summarize=_summarize_critic,
        llm_backed=True,
    ),
    "diff_reviewer": ArtifactBody(
        name="diff_reviewer",
        cases=_DIFF_CASES,
        run=_run_diff,
        grade=_grade_diff,
        summarize=_summarize_diff,
        llm_backed=True,
    ),
    "debugger": ArtifactBody(
        name="debugger",
        cases=_DEBUGGER_CASES,
        run=_run_debugger,
        grade=_grade_debugger,
        summarize=_summarize_debugger,
        llm_backed=False,
    ),
    "verifier": ArtifactBody(
        name="verifier",
        cases=_VERIFIER_CASES,
        run=_run_verifier,
        grade=_grade_verifier,
        summarize=_summarize_verifier,
        llm_backed=True,
    ),
    "judge_ensemble": ArtifactBody(
        name="judge_ensemble",
        cases=_JUDGE_CASES,
        run=_run_judge,
        grade=_grade_judge,
        summarize=_summarize_judge,
        llm_backed=False,
    ),
}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--seeds", type=int, default=3)
    ap.add_argument("--out", type=Path, default=Path("analysis/exp-065c/results.json"))
    ap.add_argument(
        "--bodies", type=str, default="", help="comma-separated subset; default = all 5"
    )
    args = ap.parse_args()
    args.out.parent.mkdir(parents=True, exist_ok=True)
    bodies = (
        {k: BODIES[k] for k in args.bodies.split(",") if k in BODIES} if args.bodies else BODIES
    )

    total = sum(len(b.cases) for b in bodies.values()) * args.seeds
    per_body: dict[str, dict[str, list[bool]]] = {
        name: {c["id"]: [] for c in b.cases} for name, b in bodies.items()
    }
    errors = 0

    with Job("EXP-065c artifact-grading bodies benchmark") as job:
        bar = job.bar("cells", total=total)
        with ExpRun(
            exp_slug="EXP-065c",
            out_dir=args.out.parent,
            run_label=f"artifact_grading N={args.seeds} bodies={len(bodies)}",
            params={
                "n_seeds": args.seeds,
                "bodies": sorted(bodies),
                "n_cases": {name: len(b.cases) for name, b in bodies.items()},
                "pre_reg": "docs/exp/EXP-065c-artifact-grading-bodies-benchmark.md",
            },
        ) as run:
            i = 0
            for body_name, body in bodies.items():
                for case in body.cases:
                    for seed in range(args.seeds):
                        t0 = time.monotonic()
                        cell: dict[str, Any]
                        try:
                            result = body.run(case)
                            passed = body.grade(result, case)
                            cell = {
                                "body": body_name,
                                "case_id": case["id"],
                                "seed": seed,
                                "passed": passed,
                                "expected": case.get("expected")
                                or {
                                    "passed": case.get("expect_passed"),
                                    "unanimous": case.get("expect_unanimous"),
                                },
                                "result": body.summarize(result),
                                "wall_s": round(time.monotonic() - t0, 1),
                            }
                            per_body[body_name][case["id"]].append(passed)
                        except Exception as exc:  # infra/model error - record, don't crash
                            errors += 1
                            cell = {
                                "body": body_name,
                                "case_id": case["id"],
                                "seed": seed,
                                "passed": False,
                                "error": f"{type(exc).__name__}: {exc}"[:300],
                                "wall_s": round(time.monotonic() - t0, 1),
                            }
                            per_body[body_name][case["id"]].append(False)
                        run.record_cell(cell)
                        i += 1
                        bar.update(
                            i,
                            message=f"{body_name}/{case['id']} s{seed} "
                            f"{'PASS' if cell.get('passed') else 'fail'}",
                        )

            summary: dict[str, Any] = {"exp": "EXP-065c", "n_cells": total, "errors": errors}
            per_body_summary: dict[str, Any] = {}
            for body_name, per_case in per_body.items():
                all_cells = [c for v in per_case.values() for c in v]
                _mean, lo, hi, _seed_used = bootstrap_ci(all_cells, seed=42)
                pass_hat_k = sum(1 for v in per_case.values() if v and all(v)) / len(per_case)
                per_body_summary[body_name] = {
                    "pass_at_1": round(pass_at_1(all_cells), 4),
                    "pass_at_1_ci95": [round(lo, 4), round(hi, 4)],
                    "pass_hat_k_at_n": round(pass_hat_k, 4),
                    "llm_backed": bodies[body_name].llm_backed,
                    "per_case": {c: [sum(v), len(v)] for c, v in per_case.items()},
                }
            summary["per_body"] = per_body_summary
            run.write_final(summary)
            print(f"EXP-065c summary: {summary}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
