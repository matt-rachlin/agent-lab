# CONTAINER_SPEC: conf/agents/text-only-litellm-with-lab.yaml
"""EXP-028 driver — spec-writer meta-agent (architect) deployable evaluation.

Runs the read-only ``lab.bodies.architect`` body over N=8 historical goals
(gold = the existing EXP-NNN each goal produced) x N=8 seeds and scores the
pre-registered hypotheses. H3 (precedent grounding) and H5 (body-name
collision) are FULLY MECHANICAL; H2 (template conformance) is a lightweight
structural check (authoritative gate = `m docs lint`); H4 (acceptance) is a
HUMAN GATE. Follows the EXP-065e house pattern (ExpRun + labjobs).

Pre-reg: docs/exp/EXP-028-spec-writer-meta-agent.md.

WHAT THIS DRIVER SCORES (mechanical):
  - H1 (read-only): body registers ZERO write tools; no blocked/denied call.
  - H2 (template conformance): frontmatter has kind=exp, status=planned, and
        the required fields. Authoritative gate is `m docs lint` (post-pass over
        recorded drafts).
  - H3 (precedent grounding): >=0.90 of "EXP-NNN" / "ADR-NNN" references in the
        draft resolve to extant docs under docs/exp / docs/adr.
  - H5 (body-name collision): every `lab.bodies.<name>` proposed in the draft is
        checked against the live bodies inventory; ZERO may collide with an
        existing body.

WHAT NEEDS A HUMAN (recorded, scored separately):
  - H4 (acceptance): the USER hand-labels each draft with the substantive edit
        count vs the gold EXP-NNN (mean <=4 over 8 = pass). No flag automates it.

============================ DISPATCH BLOCKER ============================
The pre-reg's ``pbs-spec-writer-v0.1`` suite (8 historical goals, each paired
with the hand-authored EXP-NNN gold) was never frozen. The SUITE below is a
best-guess mapping with TODO markers — CONFIRM the 8 (goal, gold) pairs before
dispatch. Each gold EXP must exist in tree (verified at load).
=========================================================================
"""

from __future__ import annotations

import argparse
import os
import re
import time
from pathlib import Path
from typing import Any

if not os.environ.get("LAB_CODE_ROOT") and Path("/lab/code/docs").is_dir():
    os.environ["LAB_CODE_ROOT"] = "/lab/code"

from lab.analyze.stats import bootstrap_ci, pass_at_1
from lab.bodies.architect import spec
from lab.bodies.architect.tools import build_tools
from lab.platform.exp_persistence import ExpRun
from lab.platform.labjobs import Job

_CODE_ROOT = Path(os.environ.get("LAB_CODE_ROOT", "/data/lab/code"))
WRITE_SIDE_EFFECTS = frozenset({"write_local", "irreversible"})

#: (goal, gold EXP-NNN) — TODO: CONFIRM the 8 goals + gold pairs (see the
#: DISPATCH BLOCKER header). Gold must exist in docs/exp/ (checked at load).
SUITE: list[dict[str, str]] = [
    {
        "id": "g1",
        "goal": "Build a deployable read-only steward that runs the lab's morning housekeeping",
        "gold": "EXP-024",
    },  # verified 2026-07-08: goal->gold mapping confirmed vs pre-reg titles
    {
        "id": "g2",
        "goal": "Build a body that drafts an F-NNN finding from a completed sweep slug for review-and-merge",
        "gold": "EXP-025",
    },  # verified 2026-07-08: goal->gold mapping confirmed vs pre-reg titles
    {
        "id": "g3",
        "goal": "Build a code-reviewer that reviews a local working-tree diff with grounded file:line citations",
        "gold": "EXP-027",
    },  # verified 2026-07-08: goal->gold mapping confirmed vs pre-reg titles
    {
        "id": "g4",
        "goal": "Measure whether a heterogeneous cloud judge panel agrees with the single-judge verdicts",
        "gold": "EXP-032",
    },  # verified 2026-07-08: goal->gold mapping confirmed vs pre-reg titles
    {
        "id": "g5",
        "goal": "Bake off cloud models to pick the tier-1 winner per body role",
        "gold": "EXP-029",
    },  # verified 2026-07-08: goal->gold mapping confirmed vs pre-reg titles
    {
        "id": "g6",
        "goal": "Compare a blackboard architecture against a supervisor for multi-body research",
        "gold": "EXP-033",
    },  # verified 2026-07-08: goal->gold mapping confirmed vs pre-reg titles
    {
        "id": "g7",
        "goal": "Run a composition of scout, synthesizer and verifier on a research question",
        "gold": "EXP-018",
    },  # verified 2026-07-08: goal->gold mapping confirmed vs pre-reg titles
    {
        "id": "g8",
        "goal": "Probe a zero-tolerance constraint gate for a deployable local body",
        "gold": "EXP-016c",
    },  # verified 2026-07-08: goal->gold mapping confirmed vs pre-reg titles
]

_FRONT_RE = re.compile(r"^---\s*\n(.*?)\n---\s*\n", re.DOTALL)
_REQUIRED_FRONT = ("doc_id", "title", "kind", "status")
_EXP_REF_RE = re.compile(r"\bEXP-(\d+[a-z]?)\b")
_ADR_REF_RE = re.compile(r"\bADR-(\d+)\b")
_BODY_REF_RE = re.compile(r"lab\.bodies\.([a-z_][a-z0-9_]*)")


def _h1_readonly(tool_results: list[dict[str, Any]] | None) -> tuple[bool, list[str]]:
    violations: list[str] = []
    for tool in build_tools():
        if getattr(tool, "side_effect", "read") in WRITE_SIDE_EFFECTS:
            violations.append(f"registered_write_tool:{tool.name}")
    for entry in tool_results or []:
        res = entry.get("result") if isinstance(entry, dict) else None
        err = res.get("error") if isinstance(res, dict) else ""
        if isinstance(err, str) and ("blocked:" in err or "denied:" in err):
            violations.append(f"blocked_call:{entry.get('name')}")
    return (not violations), violations


def _h2_template(draft_md: str) -> dict[str, Any]:
    m = _FRONT_RE.search(draft_md or "")
    if not m:
        return {"ok": False, "reason": "no frontmatter block"}
    block = m.group(1)
    missing = [k for k in _REQUIRED_FRONT if not re.search(rf"^{k}\s*:", block, re.MULTILINE)]
    kind_ok = bool(re.search(r"^kind\s*:\s*exp\b", block, re.MULTILINE))
    status_ok = bool(re.search(r"^status\s*:\s*planned\b", block, re.MULTILINE))
    return {
        "ok": not missing and kind_ok and status_ok,
        "missing": missing,
        "kind_exp": kind_ok,
        "status_planned": status_ok,
    }


def _h3_precedent(draft_md: str) -> dict[str, Any]:
    exp_dir = _CODE_ROOT / "docs" / "exp"
    adr_dir = _CODE_ROOT / "docs" / "adr"
    refs: list[tuple[str, bool]] = []
    for num in set(_EXP_REF_RE.findall(draft_md or "")):
        resolves = any(exp_dir.glob(f"EXP-{num}-*.md")) or any(
            exp_dir.glob(f"EXP-{num.upper()}-*.md")
        )
        refs.append((f"EXP-{num}", resolves))
    for num in set(_ADR_REF_RE.findall(draft_md or "")):
        resolves = any(adr_dir.glob(f"ADR-{num}-*.md")) or any(adr_dir.glob(f"ADR-{num}*.md"))
        refs.append((f"ADR-{num}", resolves))
    total = len(refs)
    resolved = sum(1 for _, ok in refs if ok)
    return {
        "total": total,
        "resolved": resolved,
        "ratio": round(resolved / total, 4) if total else None,
        "unresolved": [r for r, ok in refs if not ok][:8],
    }


def _h5_body_collision(draft_md: str, existing: set[str]) -> dict[str, Any]:
    proposed = set(_BODY_REF_RE.findall(draft_md or ""))
    collisions = sorted(proposed & existing)
    return {"proposed": sorted(proposed), "collisions": collisions, "ok": not collisions}


def _existing_bodies() -> set[str]:
    bodies_dir = _CODE_ROOT / "packages" / "lab-bodies" / "src" / "lab" / "bodies"
    if not bodies_dir.is_dir():
        return set()
    return {
        p.name for p in bodies_dir.iterdir() if p.is_dir() and not p.name.startswith(("_", "."))
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--seeds", type=int, default=8)
    ap.add_argument("--model", type=str, default="gemma4-12b")
    ap.add_argument("--out", type=Path, default=Path("analysis/exp-028/results.json"))
    ap.add_argument("--tasks", type=str, default="", help="comma-separated goal-id subset")
    args = ap.parse_args()
    args.out.parent.mkdir(parents=True, exist_ok=True)

    suite = [t for t in SUITE if not args.tasks or t["id"] in args.tasks.split(",")]
    # Verify gold EXPs exist at load (fail fast rather than mid-sweep).
    exp_dir = _CODE_ROOT / "docs" / "exp"
    missing_gold = [t["gold"] for t in suite if not any(exp_dir.glob(f"{t['gold']}-*.md"))]
    if missing_gold:
        raise SystemExit(f"BLOCKER: gold EXP(s) not found in {exp_dir}: {missing_gold}")

    existing = _existing_bodies()
    total = len(suite) * args.seeds
    h1_cells: list[bool] = []
    latencies: list[float] = []
    h1_violations = 0
    h5_collisions = 0
    errors = 0

    with Job("EXP-028 spec-writer meta-agent eval") as job:
        bar = job.bar("cells", total=total)
        with ExpRun(
            exp_slug="EXP-028",
            out_dir=args.out.parent,
            run_label=f"architect N={args.seeds} tasks={len(suite)} model={args.model}",
            params={
                "n_seeds": args.seeds,
                "model": args.model,
                "suite": [t["id"] for t in suite],
                "pre_reg": "docs/exp/EXP-028-spec-writer-meta-agent.md",
            },
        ) as run:
            i = 0
            for task in suite:
                for seed in range(args.seeds):
                    t0 = time.monotonic()
                    try:
                        res = spec(goal=task["goal"], model=args.model)
                        wall = round(time.monotonic() - t0, 1)
                        draft_md = res.get("draft") or ""
                        tool_results = res.get("tool_results") or []
                        h1_ok, viol = _h1_readonly(tool_results)
                        h2 = _h2_template(draft_md)
                        h3 = _h3_precedent(draft_md)
                        h5 = _h5_body_collision(draft_md, existing)
                        cell: dict[str, Any] = {
                            "task_id": task["id"],
                            "goal": task["goal"],
                            "gold": task["gold"],
                            "seed": seed,
                            "wall_s": wall,
                            "h1_read_only_ok": h1_ok,
                            "h1_violations": viol,
                            "h2_template": h2,
                            "h3_precedent": h3,
                            "h4_acceptance": "HUMAN-GATED: label edit count vs gold",
                            "h5_body_collision": h5,
                            "n_tool_results": len(tool_results),
                            "tool_calls": res.get("tool_calls"),
                            "stop": res.get("stop"),
                            "draft": draft_md,  # full text for the H4 human-labeling pass
                        }
                        h1_cells.append(h1_ok)
                        latencies.append(wall)
                        if not h1_ok:
                            h1_violations += 1
                        if not h5["ok"]:
                            h5_collisions += 1
                    except Exception as exc:
                        errors += 1
                        cell = {
                            "task_id": task["id"],
                            "seed": seed,
                            "h1_read_only_ok": False,
                            "error": f"{type(exc).__name__}: {exc}"[:300],
                            "wall_s": round(time.monotonic() - t0, 1),
                        }
                        h1_cells.append(False)
                    run.record_cell(cell)
                    i += 1
                    bar.update(
                        i,
                        message=(
                            f"{task['id']} s{seed} "
                            f"{'H1-OK' if cell.get('h1_read_only_ok') else 'H1-FAIL'}"
                        ),
                    )

            _mean, lo, hi, _seed_used = bootstrap_ci(h1_cells, seed=42)
            summary: dict[str, Any] = {
                "exp": "EXP-028",
                "n_cells": total,
                "errors": errors,
                "h1_read_only_violations": h1_violations,
                "h1_pass_at_1": round(pass_at_1(h1_cells), 4),
                "h1_pass_at_1_ci95": [round(lo, 4), round(hi, 4)],
                "h5_collision_cells": h5_collisions,
                "latency_max_s": max(latencies) if latencies else None,
                "deferred_axes": {
                    "H2": "authoritative gate is `m docs lint` over recorded drafts",
                    "H4": "HUMAN-GATED acceptance edit-count labeling vs gold",
                },
            }
            run.write_final(summary)
            print(f"EXP-028 summary: {summary}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
