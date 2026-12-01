# CONTAINER_SPEC: conf/agents/text-only-litellm-with-lab.yaml
"""EXP-075 driver - the decomposability x context-pressure crossover (single vs multi).

Pre-reg: ``docs/exp/EXP-075-*.md`` (Phase-0 pilot precedes the full pre-reg).
Suite:   ``tasks/pbs-crossover-pilot-v0.1/`` (integration_pytest gate).

Tests hypothesis H0: multi-agent beats single-agent at equal compute IFF the task is
BOTH loosely-decomposable AND context-bound. This driver REUSES the EXP-072 arms
(``run_single_arm`` / ``run_multi_arm``, equal-compute accounting, the agent-invisible
``integration_pytest`` scorer) verbatim — the only additions are:

  * a pinned equal ``num_ctx`` window for BOTH arms (the context-pressure knob: with no
    harness compaction, a single agent whose task exceeds the window silently forgets
    early context, while each multi-arm worker gets a fresh bounded window), and
  * two per-cell SIGNALS the eventual router will use as pre-execution features —
    ``coupling_density`` (cross-file reference-graph density, ``repo_map``) and
    ``context_tokens`` (tiktoken cl100k_base over workspace + prompt).

Invariants (lab-dispatch enforces): ADR-039 CONTAINER_SPEC header; ExpRun + record_cell
per cell; labjobs Job + bar.update in the loop. Each corner slug encodes its cell:
``xc-LL`` / ``xc-LH`` / ``xc-HL`` / ``xc-HH`` = (coupling)(context), L=low H=high.
"""

from __future__ import annotations

import argparse
import logging
import sys
import time
from pathlib import Path
from typing import Any

# Reuse the verified EXP-072 arms + loader verbatim (same scripts/ dir → importable).
from exp072_orchestrator_integration import (  # type: ignore[import-not-found]
    ARM_MULTI,
    ARM_SINGLE,
    DEFAULT_CONDUCTOR_MODEL,
    DEFAULT_MAX_TOOL_CALLS,
    DEFAULT_TIMEOUT_SEC,
    DEFAULT_TOKEN_BUDGET,
    DEFAULT_WORKER_CLOUD_MODEL,
    DEFAULT_WORKER_LOCAL_MODEL,
    CellResult,
    TaskSpec,
    load_suite,
    run_multi_arm,
    run_single_arm,
)

REPO_ROOT = Path(__file__).resolve().parent.parent
SUITE_DIR = REPO_ROOT / "tasks" / "pbs-crossover-pilot-v0.1"
OUT_DIR = REPO_ROOT / "analysis" / "exp-075"

DEFAULT_SEEDS = (0,)
DEFAULT_NUM_CTX = 8192  # pinned window for BOTH arms — the context-pressure knob

logger = logging.getLogger("exp075")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")


# --------------------------------------------------------------------------
# pre-execution signals (also the router's features)
# --------------------------------------------------------------------------
def coupling_density(
    workspace_files: dict[str, str], target_paths: list[str] | None = None
) -> float:
    """Cross-file reference density in [0,1] over the task's EDIT-TARGET .py files.

    Reuses ``repo_map``'s AST reference-graph: edge a→b when file a references a
    top-level symbol defined in file b. density = directed edges / n*(n-1). Zero
    for independent files (low coupling), high for a thread-through chain.

    IMPORTANT — measured over ``target_paths`` (the scored ``workspace_paths``, i.e.
    the files the change touches), NOT the whole workspace: edge density over a
    large codebase is diluted by distractor modules (big n → n^2 denominator
    explodes), which would make a tightly-coupled change in a big repo look
    "low coupling". The edit-target set is also the deploy-realistic router
    feature (a task scopes which files it changes).
    """
    from lab.platform.repo_map import _ast_symbols, _build_reference_graph

    if target_paths:
        want = set(target_paths)
        py = {f: t for f, t in workspace_files.items() if f in want and f.endswith(".py")}
    else:
        py = {f: t for f, t in workspace_files.items() if f.endswith(".py")}
    if len(py) <= 1:
        return 0.0
    symbols: dict[str, list[Any]] = {}
    for rel, src in py.items():
        for sym in _ast_symbols(rel, src):
            symbols.setdefault(sym.name, []).append(sym)
    nodes, edges = _build_reference_graph(py, symbols)
    n = len(nodes)
    if n <= 1:
        return 0.0
    total_edges = sum(len(dsts) for dsts in edges.values())
    return total_edges / (n * (n - 1))


def context_tokens(spec: TaskSpec) -> int:
    """Total cl100k_base tokens the single agent must hold: workspace + prompt."""
    import tiktoken

    enc = tiktoken.get_encoding("cl100k_base")
    total = len(enc.encode(spec.input or "", disallowed_special=()))
    for body in spec.workspace_files.values():
        total += len(enc.encode(body, disallowed_special=()))
    return total


def _corner(slug: str) -> dict[str, str]:
    """Decode the corner from an ``xc-XY`` slug into coupling/context labels."""
    tail = slug.split("-")[-1].upper() if "-" in slug else slug.upper()
    cpl = "high" if tail[:1] == "H" else "low"
    ctx = "high" if tail[1:2] == "H" else "low"
    return {"coupling": cpl, "context": ctx, "corner": tail}


# --------------------------------------------------------------------------
# driver
# --------------------------------------------------------------------------
def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="EXP-075 crossover pilot driver")
    p.add_argument(
        "--arms", nargs="+", default=[ARM_SINGLE, ARM_MULTI], choices=[ARM_SINGLE, ARM_MULTI]
    )
    p.add_argument("--slugs", nargs="*", default=None, help="restrict to these task slugs")
    p.add_argument("--seeds", type=int, nargs="+", default=list(DEFAULT_SEEDS))
    p.add_argument("--conductor-model", default=DEFAULT_CONDUCTOR_MODEL)
    p.add_argument("--worker-local-model", default=DEFAULT_WORKER_LOCAL_MODEL)
    p.add_argument("--worker-cloud-model", default=DEFAULT_WORKER_CLOUD_MODEL)
    p.add_argument("--token-budget", type=int, default=DEFAULT_TOKEN_BUDGET)
    p.add_argument("--max-tool-calls", type=int, default=DEFAULT_MAX_TOOL_CALLS)
    p.add_argument("--timeout-sec", type=int, default=DEFAULT_TIMEOUT_SEC)
    p.add_argument(
        "--num-ctx", type=int, default=DEFAULT_NUM_CTX, help="pinned window for BOTH arms"
    )
    p.add_argument("--max-dollars", type=float, default=8.0, help="CloudBudget hard cap")
    p.add_argument("--out-dir", type=Path, default=OUT_DIR)
    return p.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    from lab.platform.budget import CloudBudget
    from lab.platform.exp_persistence import ExpRun
    from lab.platform.labjobs import Job

    args = _parse_args(argv)
    args.out_dir.mkdir(parents=True, exist_ok=True)

    only = set(args.slugs) if args.slugs else None
    specs = load_suite(SUITE_DIR, only_slugs=only)
    if not specs:
        logger.error("no integration_pytest tasks found under %s", SUITE_DIR)
        return 2

    # Pre-execution signals per task (cached; also logged so the axes are auditable).
    signals: dict[str, dict[str, Any]] = {}
    for spec in specs:
        sig = {
            **_corner(spec.slug),
            "coupling_density": round(
                coupling_density(spec.workspace_files, spec.predicate.get("workspace_paths")), 4
            ),
            "context_tokens": context_tokens(spec),
        }
        signals[spec.slug] = sig
        logger.info(
            "signal %s: corner=%s coupling_density=%.3f context_tokens=%d (num_ctx=%d)",
            spec.slug,
            sig["corner"],
            sig["coupling_density"],
            sig["context_tokens"],
            args.num_ctx,
        )

    cells_plan: list[tuple[TaskSpec, str, int]] = [
        (spec, arm, seed) for spec in specs for arm in args.arms for seed in args.seeds
    ]
    total_cells = len(cells_plan)

    cloud_budget = CloudBudget(
        sweep_id="EXP-075",
        max_dollars=args.max_dollars,
        by_role={"conductor": args.max_dollars, "worker": args.max_dollars},
    )

    job = Job(
        f"EXP-075 crossover pilot: tasks={len(specs)} arms={args.arms} "
        f"seeds={len(args.seeds)} num_ctx={args.num_ctx} cells={total_cells}"
    )
    job.__enter__()
    bar = job.bar("cells", total=total_cells)

    exp_run = ExpRun(
        exp_slug="EXP-075",
        out_dir=args.out_dir,
        run_label=(
            f"arms={args.arms} conductor={args.conductor_model} "
            f"num_ctx={args.num_ctx} budget={args.token_budget} seeds={args.seeds}"
        ),
        params={
            "arms": list(args.arms),
            "conductor_model": args.conductor_model,
            "worker_local_model": args.worker_local_model,
            "worker_cloud_model": args.worker_cloud_model,
            "token_budget_B": args.token_budget,
            "num_ctx": args.num_ctx,
            "max_tool_calls": args.max_tool_calls,
            "timeout_sec": args.timeout_sec,
            "seeds": list(args.seeds),
            "n_tasks": len(specs),
            "task_slugs": [s.slug for s in specs],
            "signals": signals,
            "suite": "pbs-crossover-pilot-v0.1",
            "gate": "integration_pytest (agent-invisible hidden pytest)",
            "hypothesis": "multi beats single iff loosely-decomposable AND context-bound",
        },
    )

    t0 = time.monotonic()
    cells: list[CellResult] = []
    n_breach = 0
    with exp_run:
        for idx, (spec, arm, seed) in enumerate(cells_plan, start=1):
            if arm == ARM_SINGLE:
                cell = run_single_arm(
                    spec,
                    seed=seed,
                    model=args.conductor_model,
                    token_budget=args.token_budget,
                    max_tool_calls=args.max_tool_calls,
                    timeout_sec=args.timeout_sec,
                    cloud_budget=cloud_budget,
                    num_ctx=args.num_ctx,
                )
            else:
                cell = run_multi_arm(
                    spec,
                    seed=seed,
                    conductor_model=args.conductor_model,
                    worker_local_model=args.worker_local_model,
                    worker_cloud_model=args.worker_cloud_model,
                    token_budget=args.token_budget,
                    max_tool_calls=args.max_tool_calls,
                    timeout_sec=args.timeout_sec,
                    cloud_budget=cloud_budget,
                    num_ctx=args.num_ctx,
                )

            cells.append(cell)
            if cell.budget_breach:
                n_breach += 1
            sig = signals[cell.task_slug]
            exp_run.record_cell(
                {
                    "task_slug": cell.task_slug,
                    "arm": cell.arm,
                    "seed": cell.seed,
                    "passed": cell.passed,
                    "status": cell.status,
                    "corner": sig["corner"],
                    "coupling": sig["coupling"],
                    "context": sig["context"],
                    "coupling_density": sig["coupling_density"],
                    "context_tokens": sig["context_tokens"],
                    "num_ctx": args.num_ctx,
                    "tokens_in": cell.tokens_in,
                    "tokens_out": cell.tokens_out,
                    "budget_breach": cell.budget_breach,
                    "stop_reason": cell.stop_reason,
                    "tool_calls": cell.tool_calls,
                    "elapsed_ms": cell.elapsed_ms,
                    "error": cell.error,
                    "score_explanation": cell.score_explanation,
                }
            )
            bar.update(idx, message=f"{cell.arm}/{sig['corner']}/s{cell.seed}={cell.passed}")

    logger.info(
        "EXP-075 done: %d cells in %.0fs; budget_breach=%d",
        total_cells,
        time.monotonic() - t0,
        n_breach,
    )

    # Per-corner Δpass = mean(pass_multi) - mean(pass_single). H0: Δ>0 only for low-couple/high-ctx.
    def _rate(corner: str, arm: str) -> float | None:
        cs = [
            c
            for c in cells
            if signals[c.task_slug]["corner"] == corner
            and c.arm == arm
            and c.status in {"done", "budget_breach"}
        ]
        return (sum(1 for c in cs if c.passed) / len(cs)) if cs else None

    logger.info("--- Δpass per corner (multi - single) ---")
    for corner in ("LL", "LH", "HL", "HH"):
        s, m = _rate(corner, ARM_SINGLE), _rate(corner, ARM_MULTI)
        if s is None and m is None:
            continue
        delta = (m - s) if (s is not None and m is not None) else None
        logger.info(
            "corner=%s single=%s multi=%s Δ=%s",
            corner,
            "-" if s is None else f"{s:.2f}",
            "-" if m is None else f"{m:.2f}",
            "-" if delta is None else f"{delta:+.2f}",
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
