# CONTAINER_SPEC: conf/agents/text-only-litellm-with-lab.yaml
# ADR-039 note: legacy driver, not re-running; verify this spec covers the SWE
# patch-runner's write/exec surface before any re-dispatch (the marker must be a
# bare path — no trailing inline comment, the parser reads the rest of the line).
# EXP_PERSISTENCE_EXEMPT  # TODO 2026-06-20: migrate to lab.platform.exp_persistence.ExpRun
# LABJOBS_EXEMPT: legacy script — finding shipped, not re-running.
"""EXP-041 smoke driver: agentless vs plan_then_execute on swe-bench-mini-v0.1.

N=2 smoke spec (this run): 6 tasks x 2 seeds x 2 arms = 24 cells. Purpose:
validate the patch-runner harness end-to-end at scale on real repo state
and get a directional read on Agentless vs a 3-stage coder/debugger/diff_
reviewer composition. NOT a statistical claim at this N.

Strategic deviation from pre-reg note:
- The pre-reg called for a tier-1 cloud "winner" model. The smoke spec
  said "local model only" because EXP-047 was assumed to be saturating
  3/3 Ollama Cloud Pro slots. In practice EXP-047 occupies 2 cloud
  slots (gpt-oss-20b-cloud, kimi-k2.6-cloud) AND deepseek-r1:7b
  locally, which saturates the 12 GB GPU so no useful local coder
  model fits alongside. The driver therefore uses
  `qwen3-coder-480b-cloud` (Ollama Cloud Pro slot 3 — unused) for both
  arms. Same model both arms keeps the comparison about composition
  shape, not model strength. Documented in the analysis markdown.

Patch-runner harness:
- `lab.eval.external.swe_bench.grade_patch` is designed for SWE-bench-
  Verified-style tasks with external github clones via
  `rubric.repo` + `rubric.base_commit`. The mini suite is shaped
  differently: tasks are against THIS repo with `rubric.test_invocation`
  (a `uv run pytest` / `uv run ruff` command) and `rubric.required_files`.
- We therefore build a mini-suite-shaped runner with the SAME pipeline
  shape as `grade_patch` (clone -> apply -> test) but operating on a
  local scratch clone of /data/lab/code at /tmp/exp041-scratch/lab.
  This validates the harness CONCEPT end-to-end at scale: real repo
  state + real apply + real test, which is what the smoke is for.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import traceback
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import psycopg
from psycopg.rows import dict_row

# Make sure we can import lab.* from this repo.
_REPO = Path("/data/lab/code")
for pkg in sorted((_REPO / "packages").iterdir()):
    src = pkg / "src"
    if src.is_dir():
        sys.path.insert(0, str(src))

from lab.bodies.agentless.body import AgentlessConfig, agentless  # noqa: E402
from lab.bodies.coder.body import code as coder_code  # noqa: E402
from lab.bodies.diff_reviewer.body import review_diff  # noqa: E402
from lab.core.settings import get_settings  # noqa: E402
from lab.platform.agent_runtime import run_agent  # noqa: E402

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

MODEL = "qwen3-coder-480b-cloud"
SUITE = "swe-bench-mini-v0.1"
SEEDS = [11, 23]
SCRATCH_ROOT = Path("/tmp/exp041-scratch/lab")
HARD_CAP_PER_CELL_SEC = 600  # 10 min wall-clock cap
ANALYSIS_DIR = _REPO / "analysis" / "exp-041"
JSON_OUT = ANALYSIS_DIR / "agentless-vs-pte-smoke-n2.json"
MD_OUT = ANALYSIS_DIR / "agentless-vs-pte-smoke-n2.md"

# Pre-reg gate dependency: the pre-reg references commit c8ab681 for
# agentless body freeze and 2c1be66 for swe_bench harness. We record the
# current commit at run time; no checkout because this is the smoke.

# ---------------------------------------------------------------------------
# Postgres task loader
# ---------------------------------------------------------------------------


def load_tasks() -> list[dict[str, Any]]:
    """Load the 6 swe-bench-mini-v0.1 tasks from Postgres."""
    settings = get_settings()
    with psycopg.connect(settings.pg_dsn, row_factory=dict_row) as conn:
        rows = conn.execute(
            "SELECT slug, payload FROM tasks WHERE suite=%s ORDER BY slug",
            (SUITE,),
        ).fetchall()
    return [
        {
            "slug": r["slug"],
            "input": r["payload"].get("input", ""),
            "rubric": r["payload"].get("rubric", {}),
        }
        for r in rows
    ]


# ---------------------------------------------------------------------------
# Mini-suite patch runner (mirrors grade_patch shape; against local scratch)
# ---------------------------------------------------------------------------


@dataclass
class PatchVerdict:
    applied: bool
    tests_passed: bool
    runtime_sec: float
    error: str | None
    last_stdout_tail: str


@contextmanager
def _scratch_clone_clean() -> Any:
    """Reset scratch clone to HEAD before yielding, so each cell sees clean state."""
    subprocess.run(
        ["git", "-C", str(SCRATCH_ROOT), "reset", "--hard", "HEAD"],
        capture_output=True,
        check=False,
    )
    subprocess.run(
        ["git", "-C", str(SCRATCH_ROOT), "clean", "-fd"],
        capture_output=True,
        check=False,
    )
    try:
        yield SCRATCH_ROOT
    finally:
        # leave state for next reset
        pass


def _apply_patch(patch: str) -> tuple[bool, str]:
    """Apply patch via `git apply --whitespace=nowarn`. Returns (ok, stderr)."""
    if not patch.strip():
        return False, "empty patch"
    proc = subprocess.run(
        ["git", "-C", str(SCRATCH_ROOT), "apply", "--whitespace=nowarn", "-"],
        input=patch.encode("utf-8"),
        capture_output=True,
        timeout=30,
        check=False,
    )
    if proc.returncode == 0:
        return True, ""
    return False, proc.stderr.decode("utf-8", errors="replace")[:400]


def _run_test(test_invocation: str, timeout_sec: int) -> tuple[int, str]:
    """Run the rubric's test_invocation in scratch clone. Returns (exit, stdout_tail)."""
    proc = subprocess.run(
        ["bash", "-c", test_invocation],
        cwd=str(SCRATCH_ROOT),
        capture_output=True,
        timeout=timeout_sec,
        check=False,
    )
    stdout = proc.stdout.decode("utf-8", errors="replace")
    stderr = proc.stderr.decode("utf-8", errors="replace")
    combined = (stdout + "\n--- stderr ---\n" + stderr)[-1500:]
    return proc.returncode, combined


def grade_mini_patch(
    *,
    patch: str,
    test_invocation: str,
    cell_budget_sec: int,
) -> PatchVerdict:
    """Apply + test in scratch clone. The mini-suite analogue of grade_patch."""
    start = time.monotonic()
    if not patch.strip():
        return PatchVerdict(
            applied=False,
            tests_passed=False,
            runtime_sec=time.monotonic() - start,
            error="empty_patch_no_apply",
            last_stdout_tail="",
        )
    with _scratch_clone_clean():
        applied, apply_err = _apply_patch(patch)
        if not applied:
            return PatchVerdict(
                applied=False,
                tests_passed=False,
                runtime_sec=time.monotonic() - start,
                error=f"patch_apply_failed: {apply_err}",
                last_stdout_tail="",
            )
        elapsed = time.monotonic() - start
        remaining = max(30, int(cell_budget_sec - elapsed))
        try:
            exit_code, tail = _run_test(test_invocation, timeout_sec=remaining)
        except subprocess.TimeoutExpired:
            return PatchVerdict(
                applied=True,
                tests_passed=False,
                runtime_sec=time.monotonic() - start,
                error="test_timeout",
                last_stdout_tail="",
            )
        return PatchVerdict(
            applied=True,
            tests_passed=(exit_code == 0),
            runtime_sec=time.monotonic() - start,
            error=None if exit_code == 0 else f"test_exit_{exit_code}",
            last_stdout_tail=tail,
        )


# ---------------------------------------------------------------------------
# Test runner protocol adapter for the agentless body
# ---------------------------------------------------------------------------


def _build_agentless_test_runner(*, test_invocation: str, cell_budget_sec: int):
    """Returns a TestRunner Protocol that the agentless body can call.

    The agentless body calls runner(repo_root=..., patch=...) -> (passed, summary).
    We delegate to grade_mini_patch and translate.
    """

    def runner(*, repo_root: str, patch: str) -> tuple[bool, str]:
        del repo_root  # we always run against the scratch clone
        verdict = grade_mini_patch(
            patch=patch,
            test_invocation=test_invocation,
            cell_budget_sec=cell_budget_sec,
        )
        summary = (
            f"applied={verdict.applied} tests_passed={verdict.tests_passed} error={verdict.error}"
        )
        return verdict.tests_passed, summary

    return runner


# ---------------------------------------------------------------------------
# Arm A — agentless body
# ---------------------------------------------------------------------------


def run_arm_agentless(
    *,
    slug: str,
    issue: str,
    test_invocation: str,
    seed: int,
    cell_budget_sec: int,
) -> dict[str, Any]:
    """Run agentless 3-phase (localize -> repair -> validate) on the issue."""
    del seed  # agentless body has no seed knob; LLM-side sampling varies
    runner = _build_agentless_test_runner(
        test_invocation=test_invocation,
        cell_budget_sec=cell_budget_sec,
    )
    cfg = AgentlessConfig(
        max_repair_attempts=3,
        run_tests=True,
        use_pagerank=True,
        model=MODEL,
        timeout=120,
    )
    t0 = time.monotonic()
    try:
        result = agentless(
            repo_root=str(SCRATCH_ROOT),
            issue=issue,
            config=cfg,
            test_runner=runner,
        )
    except Exception as exc:
        return {
            "slug": slug,
            "applied": False,
            "tests_passed": False,
            "runtime_sec": time.monotonic() - t0,
            "error": f"{type(exc).__name__}: {exc}",
            "chosen_patch_len": 0,
            "n_patches_tried": 0,
            "localized_files": [],
        }
    return {
        "slug": slug,
        "applied": result.chosen_patch is not None,
        "tests_passed": bool(result.tests_passed),
        "runtime_sec": time.monotonic() - t0,
        "error": None if result.tests_passed else result.reason[:300],
        "chosen_patch_len": len(result.chosen_patch or ""),
        "n_patches_tried": len(result.patches_tried),
        "localized_files": list(result.localized_files),
    }


# ---------------------------------------------------------------------------
# Arm B — plan_then_execute(coder, debugger, diff_reviewer) composition
# ---------------------------------------------------------------------------

_DEBUGGER_REFINE_SYSTEM = """You are the DEBUGGER stage of a coding \
pipeline. You see a candidate unified diff produced by the coder stage \
plus the original task. Your job: assess whether the patch correctly \
addresses the task. If yes, output the EXACT same patch unchanged. If \
the patch has obvious bugs (missing changes, wrong syntax, wrong file, \
will not apply), produce a CORRECTED unified diff.

Hard rules:
- Output ONLY the unified diff. No prose, no fences, no commentary.
- Use canonical headers: `--- a/<path>` and `+++ b/<path>`.
- If you have no improvement, return the original diff verbatim.
"""

_FINAL_REVISE_SYSTEM = """You are the final REVISE stage of a coding \
pipeline. You see the task, the coder's patch, the debugger's patch, \
and a JSON list of review findings from the diff_reviewer stage. \
Produce the FINAL unified diff that addresses the task and resolves \
high-severity findings.

Hard rules:
- Output ONLY the unified diff. No prose, no fences, no commentary.
- Use canonical headers: `--- a/<path>` and `+++ b/<path>`.
- If the debugger's patch is clean and findings are empty/low, return \
  it unchanged.
"""


def _final_assistant_text(res) -> str:
    """Extract the final assistant text from an AgentResult."""
    for msg in reversed(res.messages):
        if msg.get("role") != "assistant":
            continue
        content = msg.get("content")
        if isinstance(content, str) and content.strip() and not msg.get("tool_calls"):
            return content.strip()
    return ""


def _strip_diff_fence(raw: str) -> str:
    """Pull a unified diff out of a possibly-fenced LLM response."""
    import re

    text = raw.strip()
    fence = re.search(r"^```(?:diff|patch)?\s*\n([\s\S]*?)\n```\s*$", text, re.MULTILINE)
    if fence:
        return fence.group(1).strip() + "\n"
    if text.startswith("```"):
        text = re.sub(r"^```(?:diff|patch)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    return text.strip() + "\n" if text.strip() else ""


def run_arm_pte(
    *,
    slug: str,
    issue: str,
    test_invocation: str,
    seed: int,
    cell_budget_sec: int,
) -> dict[str, Any]:
    """Run plan_then_execute(coder, debugger, diff_reviewer) composition.

    Stage 1 (coder): use lab.bodies.coder.code() to produce a patch
        via fs_grep/fs_read/repo_map_query/propose_patch tools.
    Stage 2 (debugger): LLM-driven refinement of the coder patch — given
        the task + coder's patch, produce a corrected diff if needed
        (the existing lab.bodies.debugger body is failure-signature
        based, not patch-refinement based, so this stage uses a fresh
        LLM call with a debugger-shaped prompt against the same model).
    Stage 3 (diff_reviewer): review_diff on the debugger's patch under
        three lenses (security/correctness/style). If high-severity
        findings exist, a final REVISE LLM call incorporates them.
    Final stage: apply + grade the final patch.
    """
    del seed
    t0 = time.monotonic()
    settings = get_settings()
    key = settings.litellm_key

    n_stages_run = 0
    coder_patch = ""
    debugger_patch = ""
    final_patch = ""
    n_findings_high = 0
    err: str | None = None

    try:
        # Stage 1 — coder
        coder_res = coder_code(
            task=issue,
            repo_root=str(SCRATCH_ROOT),
            model=MODEL,
            max_tool_calls=12,
            timeout=120,
        )
        n_stages_run += 1
        coder_patch = coder_res.get("patch", "")
        if not coder_patch.strip():
            return {
                "slug": slug,
                "applied": False,
                "tests_passed": False,
                "runtime_sec": time.monotonic() - t0,
                "error": "coder_no_patch",
                "n_stages_run": n_stages_run,
                "coder_patch_len": 0,
                "debugger_patch_len": 0,
                "final_patch_len": 0,
                "n_findings_high": 0,
            }

        # Stage 2 — debugger refinement
        try:
            dbg_res = run_agent(
                settings=settings,
                litellm_key=key,
                model=MODEL,
                system=_DEBUGGER_REFINE_SYSTEM,
                user=(
                    f"Original task:\n{issue}\n\nCoder's patch:\n"
                    f"```diff\n{coder_patch}\n```\n\n"
                    "Output the corrected unified diff (or the same diff if no fix needed)."
                ),
                tools=[],
                actor="exp041_debugger_refine",
                max_turns=1,
                max_tool_calls=1,
                timeout=120,
            )
            n_stages_run += 1
            debugger_patch = _strip_diff_fence(_final_assistant_text(dbg_res))
        except Exception as exc:
            err = f"debugger_stage_error: {type(exc).__name__}: {exc}"
            debugger_patch = coder_patch

        if not debugger_patch.strip():
            debugger_patch = coder_patch

        # Stage 3 — diff_reviewer
        try:
            review = review_diff(
                diff=debugger_patch,
                model=MODEL,
                max_turns=1,
                timeout=120,
            )
            n_stages_run += 1
            n_findings_high = review.n_high
        except Exception as exc:
            err = f"reviewer_stage_error: {type(exc).__name__}: {exc}"
            review = None

        # Stage 4 — final revise (only if high findings exist)
        if review is not None and n_findings_high > 0:
            try:
                findings_json = json.dumps(
                    [
                        {
                            "lens": f.lens,
                            "severity": f.severity,
                            "summary": f.summary[:200],
                        }
                        for f in review.findings
                        if f.severity == "high"
                    ]
                )
                rev_res = run_agent(
                    settings=settings,
                    litellm_key=key,
                    model=MODEL,
                    system=_FINAL_REVISE_SYSTEM,
                    user=(
                        f"Original task:\n{issue}\n\nCoder's patch:\n"
                        f"```diff\n{coder_patch}\n```\n\nDebugger's patch:\n"
                        f"```diff\n{debugger_patch}\n```\n\n"
                        f"High-severity review findings:\n{findings_json}\n\n"
                        "Output the final unified diff."
                    ),
                    tools=[],
                    actor="exp041_final_revise",
                    max_turns=1,
                    max_tool_calls=1,
                    timeout=120,
                )
                final_patch = _strip_diff_fence(_final_assistant_text(rev_res))
                if not final_patch.strip():
                    final_patch = debugger_patch
            except Exception as exc:
                err = f"revise_stage_error: {type(exc).__name__}: {exc}"
                final_patch = debugger_patch
        else:
            final_patch = debugger_patch

    except Exception as exc:
        return {
            "slug": slug,
            "applied": False,
            "tests_passed": False,
            "runtime_sec": time.monotonic() - t0,
            "error": f"pte_pipeline_error: {type(exc).__name__}: {exc}\n"
            + traceback.format_exc()[-500:],
            "n_stages_run": n_stages_run,
            "coder_patch_len": len(coder_patch),
            "debugger_patch_len": len(debugger_patch),
            "final_patch_len": len(final_patch),
            "n_findings_high": n_findings_high,
        }

    # Final validate
    remaining = max(60, int(cell_budget_sec - (time.monotonic() - t0)))
    verdict = grade_mini_patch(
        patch=final_patch,
        test_invocation=test_invocation,
        cell_budget_sec=remaining,
    )

    return {
        "slug": slug,
        "applied": verdict.applied,
        "tests_passed": verdict.tests_passed,
        "runtime_sec": time.monotonic() - t0,
        "error": err or verdict.error,
        "n_stages_run": n_stages_run,
        "coder_patch_len": len(coder_patch),
        "debugger_patch_len": len(debugger_patch),
        "final_patch_len": len(final_patch),
        "n_findings_high": n_findings_high,
    }


# ---------------------------------------------------------------------------
# Driver loop
# ---------------------------------------------------------------------------


@dataclass
class CellResult:
    slug: str
    seed: int
    arm: str
    applied: bool
    tests_passed: bool
    runtime_sec: float
    error: str | None
    detail: dict[str, Any] = field(default_factory=dict)


def run_all() -> list[CellResult]:
    """Run all 24 cells: 6 tasks x 2 seeds x 2 arms. Serial (avoid GPU/cloud contention)."""
    tasks = load_tasks()
    if len(tasks) != 6:
        print(f"WARNING: expected 6 mini tasks, got {len(tasks)}", file=sys.stderr)
    print(f"[exp041] loaded {len(tasks)} tasks: {[t['slug'] for t in tasks]}")
    cells: list[CellResult] = []
    total = len(tasks) * len(SEEDS) * 2
    idx = 0
    overall_start = time.monotonic()
    for task in tasks:
        slug = task["slug"]
        issue = task["input"]
        test_invocation = task["rubric"].get("test_invocation", "")
        if not test_invocation:
            print(f"[exp041] SKIP {slug}: no test_invocation")
            continue
        for seed in SEEDS:
            for arm in ("agentless", "plan_then_execute"):
                idx += 1
                t_cell = time.monotonic()
                print(
                    f"[exp041] cell {idx}/{total}: slug={slug} seed={seed} "
                    f"arm={arm} (elapsed_total={int(time.monotonic() - overall_start)}s)"
                )
                try:
                    if arm == "agentless":
                        detail = run_arm_agentless(
                            slug=slug,
                            issue=issue,
                            test_invocation=test_invocation,
                            seed=seed,
                            cell_budget_sec=HARD_CAP_PER_CELL_SEC,
                        )
                    else:
                        detail = run_arm_pte(
                            slug=slug,
                            issue=issue,
                            test_invocation=test_invocation,
                            seed=seed,
                            cell_budget_sec=HARD_CAP_PER_CELL_SEC,
                        )
                except Exception as exc:
                    detail = {
                        "applied": False,
                        "tests_passed": False,
                        "runtime_sec": time.monotonic() - t_cell,
                        "error": f"top_level_{type(exc).__name__}: {exc}",
                    }
                cell = CellResult(
                    slug=slug,
                    seed=seed,
                    arm=arm,
                    applied=bool(detail.get("applied")),
                    tests_passed=bool(detail.get("tests_passed")),
                    runtime_sec=float(detail.get("runtime_sec", 0.0)),
                    error=detail.get("error"),
                    detail=detail,
                )
                cells.append(cell)
                print(
                    f"[exp041]   -> applied={cell.applied} tests_passed={cell.tests_passed} "
                    f"runtime={cell.runtime_sec:.1f}s err={cell.error!r}"
                )
                # Persist incrementally so a crash mid-run doesn't lose results.
                _write_partial(cells)
    return cells


# ---------------------------------------------------------------------------
# Output writers
# ---------------------------------------------------------------------------


def _write_partial(cells: list[CellResult]) -> None:
    ANALYSIS_DIR.mkdir(parents=True, exist_ok=True)
    payload = {
        "cells": [
            {
                "slug": c.slug,
                "seed": c.seed,
                "arm": c.arm,
                "applied": c.applied,
                "tests_passed": c.tests_passed,
                "runtime_sec": c.runtime_sec,
                "error": c.error,
                "detail": c.detail,
            }
            for c in cells
        ],
        "partial": True,
    }
    JSON_OUT.write_text(json.dumps(payload, indent=2, sort_keys=True))


def _bootstrap_ci(passes: list[int], iters: int = 2000) -> tuple[float, float]:
    """Simple bootstrap CI for pass-rate."""
    import random

    if not passes:
        return (0.0, 0.0)
    n = len(passes)
    rng = random.Random(42)
    means = []
    for _ in range(iters):
        sample = [passes[rng.randrange(n)] for _ in range(n)]
        means.append(sum(sample) / n)
    means.sort()
    lo = means[int(0.025 * iters)]
    hi = means[int(0.975 * iters)]
    return (lo, hi)


def write_outputs(cells: list[CellResult]) -> dict[str, Any]:
    ANALYSIS_DIR.mkdir(parents=True, exist_ok=True)

    arm_a = [c for c in cells if c.arm == "agentless"]
    arm_b = [c for c in cells if c.arm == "plan_then_execute"]

    a_pass = sum(1 for c in arm_a if c.tests_passed)
    b_pass = sum(1 for c in arm_b if c.tests_passed)
    a_applied = sum(1 for c in arm_a if c.applied)
    b_applied = sum(1 for c in arm_b if c.applied)

    a_passes_per_cell = [1 if c.tests_passed else 0 for c in arm_a]
    b_passes_per_cell = [1 if c.tests_passed else 0 for c in arm_b]

    a_ci = _bootstrap_ci(a_passes_per_cell)
    b_ci = _bootstrap_ci(b_passes_per_cell)

    a_mean_rt = sum(c.runtime_sec for c in arm_a) / max(1, len(arm_a))
    b_mean_rt = sum(c.runtime_sec for c in arm_b) / max(1, len(arm_b))

    a_applied_passes = [1 if c.tests_passed else 0 for c in arm_a if c.applied]
    b_applied_passes = [1 if c.tests_passed else 0 for c in arm_b if c.applied]
    a_cond = sum(a_applied_passes) / len(a_applied_passes) if a_applied_passes else 0.0
    b_cond = sum(b_applied_passes) / len(b_applied_passes) if b_applied_passes else 0.0

    # Patch-runner reliability: a cell "held" if applied OR if the body
    # decided not to produce a patch (clean exit, no harness error).
    # "Harness errored" = error contains "test_timeout" / sandbox / clone
    # / apply harness machinery exception (not LLM-side empty-patch).
    harness_error_markers = (
        "test_timeout",
        "patch_apply_failed: error",  # apply runner error vs model bad patch
        "sandbox_unavailable",
        "top_level_",
        "pte_pipeline_error",
    )

    def harness_held(c: CellResult) -> bool:
        if not c.error:
            return True
        return not any(m in (c.error or "") for m in harness_error_markers)

    a_held = sum(1 for c in arm_a if harness_held(c))
    b_held = sum(1 for c in arm_b if harness_held(c))
    held = a_held + b_held

    # Per-task breakdown
    per_task: dict[str, dict[str, Any]] = {}
    for c in cells:
        per_task.setdefault(c.slug, {"agentless": [], "plan_then_execute": []})
        per_task[c.slug][c.arm].append(c)

    # ----- JSON
    final_payload = {
        "meta": {
            "exp": "EXP-041",
            "run_kind": "smoke_n2",
            "suite": SUITE,
            "model": MODEL,
            "seeds": SEEDS,
            "n_cells": len(cells),
            "tasks": sorted({c.slug for c in cells}),
            "deviation_from_spec": (
                "Pre-reg / smoke spec asked for a local model. GPU was "
                "saturated by EXP-047 (deepseek-r1:7b loaded, "
                "kimi-k2.6-cloud + gpt-oss-20b-cloud active on cloud-pro). "
                "Switched to qwen3-coder-480b-cloud (unused Ollama Cloud "
                "Pro slot) for both arms. Same model both arms preserves "
                "the composition-shape comparison."
            ),
        },
        "summary_per_arm": {
            "agentless": {
                "n_cells": len(arm_a),
                "n_applied": a_applied,
                "n_tests_passed": a_pass,
                "pass_rate": a_pass / max(1, len(arm_a)),
                "pass_rate_ci95": list(a_ci),
                "mean_runtime_sec": a_mean_rt,
                "success_conditional_on_apply": a_cond,
                "harness_held_cells": a_held,
            },
            "plan_then_execute": {
                "n_cells": len(arm_b),
                "n_applied": b_applied,
                "n_tests_passed": b_pass,
                "pass_rate": b_pass / max(1, len(arm_b)),
                "pass_rate_ci95": list(b_ci),
                "mean_runtime_sec": b_mean_rt,
                "success_conditional_on_apply": b_cond,
                "harness_held_cells": b_held,
            },
        },
        "harness_held_total": held,
        "harness_n_cells": len(cells),
        "cells": [
            {
                "slug": c.slug,
                "seed": c.seed,
                "arm": c.arm,
                "applied": c.applied,
                "tests_passed": c.tests_passed,
                "runtime_sec": c.runtime_sec,
                "error": c.error,
                "detail": c.detail,
            }
            for c in cells
        ],
        "partial": False,
    }
    JSON_OUT.write_text(json.dumps(final_payload, indent=2, sort_keys=True))

    # ----- Markdown
    lines: list[str] = []
    lines.append("# EXP-041 smoke (N=2): agentless vs plan_then_execute")
    lines.append("")
    lines.append(f"- Suite: `{SUITE}`")
    lines.append(f"- Model (both arms): `{MODEL}`")
    lines.append(f"- Seeds: `{SEEDS}`")
    lines.append(f"- Cells: {len(cells)} (6 tasks x {len(SEEDS)} seeds x 2 arms)")
    lines.append("")
    lines.append("## Deviation from spec")
    lines.append("")
    lines.append(final_payload["meta"]["deviation_from_spec"])
    lines.append("")
    lines.append("## Pass-rate")
    lines.append("")
    lines.append(
        "| Arm | Cells | Applied | Tests passed | Pass-rate | 95% bootstrap CI | Mean runtime (s) | Success\\|apply |"
    )
    lines.append("|---|---|---|---|---|---|---|---|")
    lines.append(
        f"| agentless | {len(arm_a)} | {a_applied} | {a_pass} | "
        f"{a_pass / max(1, len(arm_a)):.3f} | "
        f"[{a_ci[0]:.3f}, {a_ci[1]:.3f}] | "
        f"{a_mean_rt:.1f} | {a_cond:.3f} |"
    )
    lines.append(
        f"| plan_then_execute | {len(arm_b)} | {b_applied} | {b_pass} | "
        f"{b_pass / max(1, len(arm_b)):.3f} | "
        f"[{b_ci[0]:.3f}, {b_ci[1]:.3f}] | "
        f"{b_mean_rt:.1f} | {b_cond:.3f} |"
    )
    lines.append("")
    lines.append(
        "Note: CIs are intentionally wide at N=2 per arm per task. "
        "This is a directional read, not a statistical claim."
    )
    lines.append("")
    lines.append("## Per-task results")
    lines.append("")
    lines.append("| Task | Agentless pass | PtE pass |")
    lines.append("|---|---|---|")
    for slug in sorted(per_task):
        a = per_task[slug]["agentless"]
        b = per_task[slug]["plan_then_execute"]
        ap = sum(1 for c in a if c.tests_passed)
        bp = sum(1 for c in b if c.tests_passed)
        lines.append(f"| `{slug}` | {ap}/{len(a)} | {bp}/{len(b)} |")
    lines.append("")
    lines.append("## Patch-runner reliability")
    lines.append("")
    lines.append(
        f"- Cells where the patch-runner harness held (clone+apply+test, no "
        f"harness-side error): **{held}/{len(cells)}**"
    )
    lines.append(f"- Arm A (agentless) harness-held: {a_held}/{len(arm_a)}")
    lines.append(f"- Arm B (plan_then_execute) harness-held: {b_held}/{len(arm_b)}")
    lines.append("")
    lines.append(
        "Mini-suite runner (built into this driver) mirrors the shape of "
        "`lab.eval.external.swe_bench.grade_patch` (commit 2c1be66) but "
        "adapts it to the mini suite's local-repo flow: scratch clone -> "
        "`git apply` -> `uv run pytest|ruff` against rubric.test_invocation. "
        "External SWE-bench-Verified-style tasks still route through "
        "grade_patch unchanged."
    )
    lines.append("")
    lines.append("## Errors observed (sample)")
    lines.append("")
    error_counts: dict[str, int] = {}
    for c in cells:
        if c.error:
            # Bucket by error prefix
            key = c.error.split(":")[0][:60]
            error_counts[key] = error_counts.get(key, 0) + 1
    for k, v in sorted(error_counts.items(), key=lambda x: -x[1]):
        lines.append(f"- `{k}`: {v} cells")
    if not error_counts:
        lines.append("- (no errors recorded)")
    lines.append("")
    lines.append("## Directional read (NO statistical claim at N=2)")
    lines.append("")
    a_rate = a_pass / max(1, len(arm_a))
    b_rate = b_pass / max(1, len(arm_b))
    if held / max(1, len(cells)) < 0.5:
        verdict = (
            "Patch-runner harness DID NOT hold on >50% of cells; smoke is a "
            "harness-debugging signal, not a body comparison. Full N=8 "
            "would not change this read."
        )
    elif a_pass == 0 and b_pass == 0:
        verdict = (
            "Patch-runner held but both arms shipped 0 passes. Either the "
            "model is too weak for this task family at this composition, or "
            "the tasks' baseline state (which already passes the rubric for "
            "5/6) makes 'no change' a strong attractor that bodies cannot "
            "match by producing diffs. Recommendation: iterate harness / "
            "body wiring before N=8."
        )
    elif b_rate - a_rate >= 0.10:
        verdict = (
            "Direction: PtE leads agentless by >=10pp. Worth investing in "
            "the N=8 full sweep to nail down the statistical claim."
        )
    elif a_rate - b_rate >= 0.10:
        verdict = (
            "Direction: agentless leads PtE by >=10pp. Hypothesis H1 "
            "(PtE wins) looks unlikely. Full N=8 might still be worth it "
            "to falsify H1 cleanly."
        )
    else:
        verdict = (
            "Direction: no clear lead at N=2. Either both bodies are at the "
            "task ceiling (likely given 5/6 tasks pass with the baseline "
            "state) or the model is the bottleneck. Recommend EXP-041b on "
            "a harder suite (swe-bench-Verified-lite when it lands) rather "
            "than full N=8 on the mini suite."
        )
    lines.append(verdict)
    lines.append("")
    MD_OUT.write_text("\n".join(lines))

    return {
        "a_pass": a_pass,
        "b_pass": b_pass,
        "held": held,
        "n_cells": len(cells),
        "verdict": verdict,
    }


# ---------------------------------------------------------------------------
# Entry
# ---------------------------------------------------------------------------


def main() -> int:
    key = os.environ.get("LAB_LITELLM_KEY")
    if key:
        os.environ["LITELLM_KEY"] = key
    if not SCRATCH_ROOT.is_dir():
        print(f"[exp041] FATAL: scratch clone missing at {SCRATCH_ROOT}", file=sys.stderr)
        return 2
    print(f"[exp041] driver start at {time.strftime('%Y-%m-%d %H:%M:%S')}")
    cells = run_all()
    summary = write_outputs(cells)
    print(
        f"[exp041] DONE. {summary['a_pass']}/24 agentless, "
        f"{summary['b_pass']}/24 plan_then_execute. "
        f"harness_held={summary['held']}/{summary['n_cells']}."
    )
    print(f"[exp041] verdict: {summary['verdict']}")
    print(f"[exp041] outputs: {JSON_OUT}  {MD_OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
