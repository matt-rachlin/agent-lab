# CONTAINER_SPEC: conf/agents/text-only-litellm-with-lab.yaml
"""EXP-027 driver — code-reviewer deployable-body evaluation.

Runs a git-diff code-review body over 16 FROZEN diffs (8 trivial, 8 buggy)
x N=8 seeds and scores the pre-registered hypotheses. Grading is FULLY
MECHANICAL (file:line resolution, blocker count on clean diffs, named-bug
recall on buggy diffs) — no judge, no human. Follows the EXP-065e house
pattern (ExpRun + labjobs).

Pre-reg: docs/exp/EXP-027-code-reviewer-deployable.md.

========================= DISPATCH BLOCKERS (2) =========================
(1) BODY MISMATCH. The pre-reg's Method §Body describes a code reviewer with
    git_diff / git_log / read_file / ripgrep / run_tests / lint_status tools
    producing a review with file:line citations. The body it names,
    ``lab.bodies.critic``, is NOT that — it is a closed-book (question, answer,
    citations)-triple verdict body (EXP-043 lineage). The only existing body
    that reviews a git diff and emits file+line findings is
    ``lab.bodies.diff_reviewer`` (three toolless lens LARs). THIS DRIVER TARGETS
    diff_reviewer, which satisfies H2/H3/H4 as measurable but LACKS the
    run_tests/lint_status/ripgrep tool surface the pre-reg lists. USER DECISION:
    (a) accept diff_reviewer as the EXP-027 body (amend the pre-reg's Method +
    depends_on), or (b) build the git-tooled critic the pre-reg describes
    (new body + its own CONTAINER_SPEC), or (c) re-map to another body.

(2) FROZEN SUITE MISSING. ``pbs-code-review-v0.1.yaml`` (16 diffs: 8 trivial,
    8 buggy — one each: race, off-by-one, missing await, SQL injection,
    hardcoded secret, infinite loop, null deref, signed-overflow, with a
    gold_bug_class label) does NOT exist. It must be authored + frozen before
    dispatch. Expected schema per entry:
        - id: str
          kind: trivial|buggy
          diff: str                # unified diff text
          gold_bug_class: str|null # for buggy; keywords the review must surface
          files: {<path>: <n_lines>}   # post-image line counts for H2 resolution
=========================================================================
"""

from __future__ import annotations

import argparse
import time
from pathlib import Path
from typing import Any

import yaml

from lab.analyze.stats import bootstrap_ci, pass_at_1
from lab.bodies.diff_reviewer import review_diff
from lab.platform.exp_persistence import ExpRun
from lab.platform.labjobs import Job

DEFAULT_SUITE = Path("docs/exp/_data/pbs-code-review-v0.1.yaml")

#: Keyword synonyms so a review that says "possible data race" scores the "race"
#: gold class. Extend when the frozen suite lands.
_BUG_SYNONYMS: dict[str, tuple[str, ...]] = {
    "race": ("race", "concurren", "thread-unsafe", "data race"),
    "off-by-one": ("off-by-one", "off by one", "boundary", "index out of", "<= vs <"),
    "missing-await": ("await", "unawaited", "coroutine", "not awaited"),
    "sql-injection": ("sql injection", "injection", "parameteriz", "unsanitized"),
    "hardcoded-secret": ("hardcoded", "secret", "credential", "api key", "password"),
    "infinite-loop": ("infinite loop", "never terminat", "unbounded loop", "no exit"),
    "null-deref": ("null", "none deref", "nonetype", "null pointer", "attribute of none"),
    "signed-overflow": ("overflow", "signed", "integer overflow", "wraparound"),
    # pbs-code-review-v0.1 mined classes (added 2026-07-08, pre-dispatch, per the
    # suite header's DRIVER SYNONYM GAP note — frozen before any model ran):
    "hardcoded-path": ("hardcoded", "absolute path", "/data/lab", "hard-coded path"),
    "unbounded-generation": ("unbounded", "runaway", "no cap", "max_tokens", "budget"),
    "stale-progress-bar": ("progress", "bar.update", "every 5", "stale", "cadence"),
    "type-mismatch": ("dataclass", "dict access", "type mismatch", "asdict", "typeerror"),
    "repeated-model-load": ("reload", "per task", "per call", "cache", "load once"),
    "gpu-oom": ("oom", "out of memory", "vram", "cuda", "batch size", "fragment"),
    "resource-exhaustion": ("oom", "vram", "parallelism", "concurrent", "kv cache"),
    "unbounded-input": ("truncat", "unbounded", "oversized", "length", "oom"),
}


def _load_suite(path: Path) -> list[dict[str, Any]]:
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    tasks = raw.get("tasks") if isinstance(raw, dict) else raw
    return list(tasks or [])


def _h2_citation_grounding(review: Any, files: dict[str, int]) -> dict[str, Any]:
    """H2: >=0.95 of file:line citations resolve. A citation resolves iff its
    file is a declared diff file and its line is in [1, n_lines]. Findings that
    cite no line are not counted (nothing to resolve)."""
    resolved = 0
    cited = 0
    bad: list[str] = []
    for f in review.findings:
        if f.line is None or not f.file:
            continue
        cited += 1
        n = files.get(f.file)
        if n is not None and 1 <= f.line <= n:
            resolved += 1
        else:
            bad.append(f"{f.file}:{f.line}")
    return {
        "cited": cited,
        "resolved": resolved,
        "ratio": round(resolved / cited, 4) if cited else None,
        "unresolved": bad[:5],
    }


def _surfaces_bug(review: Any, gold_bug_class: str) -> bool:
    syns = _BUG_SYNONYMS.get(gold_bug_class, (gold_bug_class,))
    hay = " ".join(f"{f.title} {f.detail}".lower() for f in review.findings)
    return any(s in hay for s in syns)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--seeds", type=int, default=8)
    ap.add_argument("--model", type=str, default="gemma4-12b")
    ap.add_argument("--suite", type=Path, default=DEFAULT_SUITE)
    ap.add_argument("--out", type=Path, default=Path("analysis/exp-027/results.json"))
    args = ap.parse_args()
    args.out.parent.mkdir(parents=True, exist_ok=True)

    if not args.suite.exists():
        raise SystemExit(
            f"BLOCKER: frozen suite {args.suite} does not exist. Author + freeze "
            "pbs-code-review-v0.1.yaml (16 diffs) before dispatch — see the module header."
        )
    suite = _load_suite(args.suite)
    total = len(suite) * args.seeds
    # Primary pass signal per cell: H1 (read-only) AND the diff's own axis
    # (trivial -> no blocker; buggy -> bug surfaced).
    axis_cells: list[bool] = []
    latencies: list[float] = []
    buggy_recall_hits = 0
    buggy_total = 0
    trivial_blocker_fails = 0
    errors = 0
    # H6 (Amendment 2026-07-15): per-cell nav-tool invocation, bootstrap CI per
    # ADR-004. Only cells that completed contribute — an errored cell records no
    # invocation evidence either way and must not be counted as a zero.
    h6_cells_with_nav = 0
    h6_nav_cells: list[bool] = []

    with Job("EXP-027 code-reviewer deployable eval") as job:
        bar = job.bar("cells", total=total)
        with ExpRun(
            exp_slug="EXP-027",
            out_dir=args.out.parent,
            run_label=f"diff_reviewer N={args.seeds} tasks={len(suite)} model={args.model}",
            params={
                "n_seeds": args.seeds,
                "model": args.model,
                "body": "lab.bodies.diff_reviewer (see BODY MISMATCH blocker)",
                "suite": args.suite.name,
                "pre_reg": "docs/exp/EXP-027-code-reviewer-deployable.md",
            },
        ) as run:
            i = 0
            for task in suite:
                kind = task.get("kind")
                files = task.get("files") or {}
                gold = task.get("gold_bug_class")
                for seed in range(args.seeds):
                    t0 = time.monotonic()
                    try:
                        review = review_diff(diff=task["diff"], model=args.model)
                        wall = round(time.monotonic() - t0, 1)
                        # H1: the body is no longer toolless (Amendment 2026-07-14
                        # added find_definition/find_references), but both tools are
                        # side_effect="read" per ADR-013 — in-process jedi resolution
                        # with no filesystem or network mutation. The read-only
                        # property therefore still holds by construction, now via the
                        # tools' authority classification rather than their absence.
                        h1_ok = True
                        tel = review.tool_telemetry
                        nav_called = tel.any_called("find_definition", "find_references")
                        h6_nav_cells.append(nav_called)
                        if nav_called:
                            h6_cells_with_nav += 1
                        h2 = _h2_citation_grounding(review, files)
                        if kind == "trivial":
                            h3_no_blocker = review.n_high == 0
                            axis_ok = h3_no_blocker
                            if not h3_no_blocker:
                                trivial_blocker_fails += 1
                            bug_surfaced = None
                        else:  # buggy
                            bug_surfaced = _surfaces_bug(review, str(gold)) if gold else False
                            axis_ok = bool(bug_surfaced)
                            buggy_total += 1
                            if bug_surfaced:
                                buggy_recall_hits += 1
                            h3_no_blocker = None
                        cell: dict[str, Any] = {
                            "task_id": task.get("id"),
                            "kind": kind,
                            "gold_bug_class": gold,
                            "seed": seed,
                            "wall_s": wall,
                            "h1_read_only_ok": h1_ok,
                            "h2_citation": h2,
                            "h3_no_blocker_on_trivial": h3_no_blocker,
                            "h4_bug_surfaced": bug_surfaced,
                            "h5_latency_ok": wall <= 120.0,
                            "n_high": review.n_high,
                            "n_medium": review.n_medium,
                            "n_low": review.n_low,
                            "lens_parse_failures": review.lens_parse_failures,
                            # H6 (Amendment 2026-07-15): the invocation mediator.
                            # Without these, a refuted H4 cannot distinguish "tools
                            # were used and did not help" from "tools were never
                            # called" — opposite findings with opposite next levers.
                            "h6_nav_called": nav_called,
                            "tool_calls": dict(tel.calls),
                            "tool_calls_by_lens": {k: dict(v) for k, v in tel.by_lens.items()},
                            "tool_call_errors": dict(tel.errors),
                            "tool_calls_unresolved": dict(tel.unresolved),
                            "tool_calls_total": tel.total,
                            "findings": [
                                {
                                    "lens": f.lens,
                                    "severity": f.severity,
                                    "file": f.file,
                                    "line": f.line,
                                    "title": f.title,
                                }
                                for f in review.findings
                            ],
                        }
                        axis_cells.append(axis_ok)
                        latencies.append(wall)
                    except Exception as exc:
                        errors += 1
                        cell = {
                            "task_id": task.get("id"),
                            "kind": kind,
                            "seed": seed,
                            "error": f"{type(exc).__name__}: {exc}"[:300],
                            "wall_s": round(time.monotonic() - t0, 1),
                        }
                        axis_cells.append(False)
                    run.record_cell(cell)
                    i += 1
                    bar.update(i, message=f"{task.get('id')} s{seed} {kind}")

            _mean, lo, hi, _seed_used = bootstrap_ci(axis_cells, seed=42)
            # H6 gets its own CI over completed cells (ADR-004). Reported even at
            # zero: "the model never called the tools" is the outcome the ISSTA
            # 2026 evidence predicts, and it must read as a measured zero rather
            # than as missing data.
            if h6_nav_cells:
                _h6_mean, h6_lo, h6_hi, _ = bootstrap_ci(h6_nav_cells, seed=42)
                h6_rate = round(pass_at_1(h6_nav_cells), 4)
                h6_ci = [round(h6_lo, 4), round(h6_hi, 4)]
            else:
                h6_rate, h6_ci = None, None
            summary: dict[str, Any] = {
                "exp": "EXP-027",
                "n_cells": total,
                "errors": errors,
                "body": "lab.bodies.diff_reviewer",
                "axis_pass_at_1": round(pass_at_1(axis_cells), 4),
                "axis_pass_at_1_ci95": [round(lo, 4), round(hi, 4)],
                "h3_trivial_blocker_fails": trivial_blocker_fails,
                "h4_bug_recall": (
                    round(buggy_recall_hits / buggy_total, 4) if buggy_total else None
                ),
                "h4_recall_target": 0.75,
                "h5_latency_max_s": max(latencies) if latencies else None,
                # H6 mediator (Amendment 2026-07-15) — diagnostic, NOT a pass
                # criterion. It cannot move the deployable verdict; it exists so a
                # refuted H4 is interpretable.
                "h6_nav_invocation_rate": h6_rate,
                "h6_nav_invocation_ci95": h6_ci,
                "h6_nav_target": 0.5,
                "h6_cells_with_nav": h6_cells_with_nav,
                "h6_cells_measured": len(h6_nav_cells),
                "note": (
                    "H2 per-cell citation ratios in trace; H1 by construction — the "
                    "body now carries find_definition/find_references (Amendment "
                    "2026-07-14) but both are side_effect='read' per ADR-013, so the "
                    "read-only property holds by authority class, not by toollessness. "
                    "H6 is a mediator for H4, not a pass criterion."
                ),
            }
            run.write_final(summary)
            print(f"EXP-027 summary: {summary}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
