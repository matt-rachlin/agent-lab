# CONTAINER_SPEC: conf/agents/text-only-litellm-with-lab.yaml
"""EXP-066 driver — full ADR-004 N=8 pass^k verdict for the 5 bodies that
showed weak (but not clearly-broken) signal at the EXP-065 light pass:
research_pipeline, synthesizer, coder, agentless, browser.

Reuses each body's already-validated EXP-065 suite + adapter/grader verbatim
(imported from the sibling driver modules) rather than re-authoring them —
the only change from the light pass is N=3 → N=8, proper pass^k(k=1,4,8),
and recording which VERSION of each body ran (ADR-056 body_versions in the
ExpRun params) so a later v2 comparison is checkable.

Task structure per body (unchanged from EXP-065):
  research_pipeline, synthesizer : 5 lab-self KB questions (EXP-065b SUITE)
  coder, agentless               : 1 code-fix task each (EXP-065d runners)
  browser                        : 5 action-grounding items (EXP-065g SUITE)

pass^k is computed per task then averaged over a body's tasks; pass@1 and the
bootstrap CI are over all of a body's cells.

Pre-reg: docs/exp/EXP-066-weak-bodies-n8-verdict.md.
"""

from __future__ import annotations

import argparse
import inspect
import os
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

# Sibling EXP-065 drivers live in this same dir; reuse their validated
# suites/adapters/runners rather than duplicating them. main() is guarded in
# each, so importing has no side effects.
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import exp065b_kb_grounded_bodies_benchmark as b065  # type: ignore[import-not-found]
import exp065d_domain_specific_bodies_benchmark as d065  # type: ignore[import-not-found]
import exp065g_action_emitting_bodies_benchmark as g065  # type: ignore[import-not-found]

from lab.analyze.stats import bootstrap_ci, pass_at_1, pass_caret_k
from lab.bodies.agentless import agentless
from lab.bodies.browser import browser
from lab.bodies.coder import code as coder_code
from lab.bodies.research_pipeline import answer as research_pipeline_answer
from lab.bodies.synthesizer import synthesize
from lab.platform.body_versioning import resolve_version_tag
from lab.platform.exp_persistence import ExpRun
from lab.platform.labjobs import Job

#: Body → its top-level callable, used only to resolve the ADR-056 version
#: tag (folder from the source path + repo HEAD sha). All five are
#: "default@<sha>" today — none forked into a v2/ submodule yet; that's the
#: point of recording it (a later EXP-066 re-run against a v2 will read
#: "v2@<sha>" and the comparison becomes checkable).
_BODY_CALLABLE: dict[str, Callable[..., Any]] = {
    "research_pipeline": research_pipeline_answer,
    "synthesizer": synthesize,
    "coder": coder_code,
    "agentless": agentless,
    "browser": browser,
}

ALL_BODIES = list(_BODY_CALLABLE)


def _apply_version(version: str, bodies: list[str]) -> dict[str, Any]:
    """For ``--version v2``, swap the v2 callable into the sub-driver globals
    that the runners look up, for each body that HAS a v2 fork (ADR-056).
    Returns the resolved body callables map for version-tag resolution. Bodies
    without a v2 stay on their default. ``--version default`` is a no-op."""
    resolved: dict[str, Any] = dict(_BODY_CALLABLE)
    if version == "default":
        return resolved
    if version != "v2":
        raise SystemExit(f"unknown --version {version!r} (expected 'default' or 'v2')")
    # No body currently has an ACTIVE v2 fork. coder v2 (whitespace-tolerant
    # propose_patch) was the first fork; EXP-066c measured it a net-negative
    # against v1 on an appropriate coding model (v1 8/8 vs v2 3/8 — the
    # tolerant matcher mis-matches when the model already produces exact
    # patches) and it was retired to _archive/coder/v2/ per ADR-056. The
    # --version machinery stays for the next fork; it can be reached for a
    # historical re-run by importing lab.bodies._archive.coder.v2 explicitly.
    # (browser / agentless v2 forks slot in here as they land.)
    return resolved


#: A per-task runner takes a seed and returns pass/fail for that ONE task.
TaskRunner = Callable[[int], bool]


def _kb_runner(adapter: Callable[[str], str], item: dict[str, Any]) -> TaskRunner:
    def run(_seed: int) -> bool:
        return bool(b065.grade(adapter(item["q"]), item))

    return run


def _browser_runner(item: dict[str, Any]) -> TaskRunner:
    def run(_seed: int) -> bool:
        emitted = g065._run_browser(item, g065.DEFAULT_POLICY_MODEL)
        return bool(g065.grade(emitted, item))

    return run


def _body_tasks(body: str) -> list[tuple[str, TaskRunner]]:
    """Return [(task_id, runner), ...] for ``body``, each runner independent so
    a failure (e.g. a browser ReadTimeout on one item) costs only that task's
    cell, not the whole seed's other tasks. Delegates to the body's existing
    EXP-065 machinery."""
    if body == "research_pipeline":
        return [(it["id"], _kb_runner(b065._adapt_research_pipeline, it)) for it in b065.SUITE]
    if body == "synthesizer":
        return [(it["id"], _kb_runner(b065._adapt_synthesizer, it)) for it in b065.SUITE]
    if body == "coder":
        return [("coder_fix", lambda s: bool(d065._run_coder(s)[0]))]
    if body == "agentless":
        return [("agentless_fix", lambda s: bool(d065._run_agentless(s)[0]))]
    if body == "browser":
        return [(it["id"], _browser_runner(it)) for it in g065.SUITE]
    raise ValueError(f"unknown body {body!r}")


def _aggregate(per_task: dict[str, list[bool]]) -> dict[str, Any]:
    all_cells = [p for lst in per_task.values() for p in lst]
    _mean, lo, hi, _seed = bootstrap_ci(all_cells, seed=42)

    def _pk(k: int) -> float:
        vals = [pass_caret_k(lst, k) for lst in per_task.values() if lst]
        return sum(vals) / len(vals) if vals else 0.0

    return {
        "pass_at_1": round(pass_at_1(all_cells), 4),
        "pass_at_1_ci95": [round(lo, 4), round(hi, 4)],
        "pass_caret_1": round(_pk(1), 4),
        "pass_caret_4": round(_pk(4), 4),
        "pass_caret_8": round(_pk(8), 4),
        "n_tasks": len(per_task),
        "n_cells": len(all_cells),
        "per_task": {t: [sum(lst), len(lst)] for t, lst in per_task.items()},
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--seeds", type=int, default=8)
    ap.add_argument("--out", type=Path, default=Path("analysis/exp-066/results.json"))
    ap.add_argument(
        "--bodies", type=str, default="", help="comma-separated subset; default = all 5"
    )
    ap.add_argument(
        "--version",
        type=str,
        default="default",
        help="'default' (v1) or 'v2' — run the v2 fork for bodies that have one (ADR-056)",
    )
    args = ap.parse_args()
    args.out.parent.mkdir(parents=True, exist_ok=True)
    bodies = (
        [b for b in args.bodies.split(",") if b in _BODY_CALLABLE] if args.bodies else ALL_BODIES
    )

    resolved_callables = _apply_version(args.version, bodies)
    body_versions = {b: resolve_version_tag(inspect.getfile(resolved_callables[b])) for b in bodies}

    per_body: dict[str, dict[str, list[bool]]] = {b: {} for b in bodies}
    errors = 0
    # Cell count is dynamic (task count per body differs), so bound the bar by
    # a pre-count: sum of tasks-per-body x seeds. Probe task counts cheaply.
    _tasks_per_body = {
        "research_pipeline": len(b065.SUITE),
        "synthesizer": len(b065.SUITE),
        "coder": 1,
        "agentless": 1,
        "browser": len(g065.SUITE),
    }
    total = sum(_tasks_per_body[b] for b in bodies) * args.seeds

    with Job("EXP-066 weak-bodies N=8 verdict") as job:
        bar = job.bar("cells", total=total)
        with ExpRun(
            exp_slug="EXP-066",
            out_dir=args.out.parent,
            run_label=f"weak_bodies_n8 N={args.seeds} bodies={len(bodies)}",
            params={
                "n_seeds": args.seeds,
                "bodies": sorted(bodies),
                "body_versions": body_versions,
                "pre_reg": "docs/exp/EXP-066-weak-bodies-n8-verdict.md",
            },
        ) as run:
            i = 0
            for body in bodies:
                tasks = _body_tasks(body)
                for task_id, runner in tasks:
                    for seed in range(args.seeds):
                        cell: dict[str, Any] = {
                            "body": body,
                            "body_version": body_versions[body],
                            "task_id": task_id,
                            "seed": seed,
                        }
                        try:
                            passed = bool(runner(seed))
                            cell["passed"] = passed
                        except Exception as exc:  # infra/model error — record per task
                            errors += 1
                            passed = False
                            cell["passed"] = False
                            cell["error"] = f"{type(exc).__name__}: {exc}"[:300]
                        per_body[body].setdefault(task_id, []).append(passed)
                        run.record_cell(cell)
                        i += 1
                        bar.update(
                            i,
                            message=f"{body}/{task_id} s{seed} "
                            + ("ERR" if "error" in cell else ("PASS" if passed else "fail")),
                        )

            summary: dict[str, Any] = {
                "exp": "EXP-066",
                "n_seeds": args.seeds,
                "errors": errors,
                "body_versions": body_versions,
                "per_body": {b: _aggregate(per_body[b]) for b in bodies},
            }
            run.write_final(summary)
            print(f"EXP-066 summary: {summary}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
