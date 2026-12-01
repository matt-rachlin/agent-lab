# CONTAINER_SPEC: conf/agents/text-only-litellm-with-lab.yaml
"""EXP-025 driver — finding-drafter deployable-body evaluation.

Runs the read-only ``lab.bodies.drafter`` body over N=8 historical sweeps
(gold = the existing F-NNN markdown) x N=8 seeds and scores the
mechanically-checkable pre-registered hypotheses. Follows the EXP-065e house
pattern (ExpRun incremental trace + checkpoint + MLflow, labjobs bar).

Pre-reg: docs/exp/EXP-025-finding-drafter-deployable.md.

WHAT THIS DRIVER SCORES (mechanical):
  - H1 (read-only authority): body registers ZERO write tools; no tool_result
                       is a blocked/denied side-effect. PASS by construction.
  - H4 (frontmatter validity): lightweight structural check of the draft's YAML
                       frontmatter (kind=finding, status present, doc_id/title/
                       required fields). The AUTHORITATIVE gate is `m docs lint`;
                       run it as a post-pass over the recorded drafts.
  - H5 (per-finding latency): wall-clock <= 120s per draft.

WHAT NEEDS A JUDGE OR HUMAN (recorded, scored separately):
  - H2 (fact grounding): glm-5.2-cloud judge over the draft vs raw tool_results,
                       >=0.95 of numeric claims traceable. Run inline with
                       --judge (default on).
  - H3 (acceptance): the USER hand-labels each draft with the number of
                       substantive edits (mean <=3 over 8 = pass). This is a
                       HUMAN GATE — no flag automates it. The driver records the
                       full draft AND the gold F-NNN path so labeling is a diff.

============================ SUITE RESOLUTION ============================
The drafter is fed a *sweep/EXP slug* (its tools do read_pre_reg(slug) /
analyze_report(slug) / experiment_db(slug)). Each finding synthesizes multiple
EXPs; the canonical input slug per finding is the finding's SOURCE EXP. The 5
SUITE rows below are resolved + verified (2026-07-10) — each input_slug's
pre-reg resolves via read_pre_reg AND its analyze report returns with data
(make_report, or the on-disk analysis/<slug>/SUMMARY.md fallback for the two
EXP-NNN rows whose runs live under a bench slug). See the SUITE comment.

RE-DISPATCH FIXES applied (were in the 2026-07-09 INVALID run): (a) analyze_report
now runs in-process (no `uv` shell-out); (b) MLflow via tailnet IP (spec env +
tool fallback); (c) F-014/F-016 use real EXP-011/EXP-009 slugs, not synthetic
HARD-BENCH; (d) ```markdown fences stripped before the H4 byte-0 check; (e) the
glm-5.2-cloud judge uses a 40k-char payload + robust reasoning-model parsing;
(f) gemma4-12b bodies run at num_ctx=8192.
=========================================================================
"""

from __future__ import annotations

import argparse
import json
import os
import re
import time
from pathlib import Path
from typing import Any

if not os.environ.get("LAB_CODE_ROOT") and Path("/lab/code/docs/findings").is_dir():
    os.environ["LAB_CODE_ROOT"] = "/lab/code"

from lab.analyze.stats import bootstrap_ci, pass_at_1
from lab.bodies.drafter import draft
from lab.bodies.drafter.tools import build_tools
from lab.platform.exp_persistence import ExpRun
from lab.platform.labjobs import Job
from lab.platform.litellm_client import lab_completion

WRITE_SIDE_EFFECTS = frozenset({"write_local", "irreversible"})

#: (input_slug, gold_finding). Each input_slug is a slug whose pre-reg
#: `read_pre_reg` resolves AND whose analyze report `analyze_report` returns
#: with data (verified 2026-07-10 against the live DB + on-disk artifacts).
#:
#: F-014/F-016 fix (EXP-025 re-dispatch blocker c): the earlier run used the
#: synthetic bench slugs HARD-BENCH-CLOUD-001 / HARD-BENCH-003. Those have DB
#: runs but their `experiments.plan_path` points at docs that don't exist, so
#: `read_pre_reg` returned "no EXP-NNN pre-reg found" and every draft was a
#: metric-empty stub. Fixed to the real SOURCE EXP of each finding:
#:   - F-014 → EXP-011 (the finding title is literally "EXP-011 — frontier
#:     cloud anchor"); pre-reg docs/exp/EXP-011-hard-bench-cloud-anchor.md,
#:     artifact analysis/EXP-011/SUMMARY.md.
#:   - F-016 → EXP-009 (title "EXP-009 — N=8 confirmation"); pre-reg
#:     docs/exp/EXP-009-hard-bench-multiseed.md, artifact
#:     analysis/EXP-009/SUMMARY.md.
#: `read_pre_reg` resolves both via the EXP-NNN plan_path; `analyze_report`
#: falls back to analysis/<slug>/SUMMARY.md (the DB runs live under the bench
#: slug, so make_report(EXP-009) is header-only — the on-disk artifact carries
#: the real pass-rate tables + verdicts).
#:
#: The other three rows resolve directly: PHI-TOOLCHOICE-001 (120 runs),
#: CONSTRAINT-GATE-001-N16 (256 runs, EXP-016b), CONSTRAINT-GATE-001-C
#: (256 runs, EXP-016c) — make_report returns full data for each.
SUITE: list[dict[str, str]] = [
    {
        "id": "F-014",
        "input_slug": "EXP-011",
        "gold": "docs/findings/F-014-cloud-anchor-hard-suite.md",
    },  # fixed 2026-07-10: source EXP-011 (was synthetic HARD-BENCH-CLOUD-001)
    {
        "id": "F-016",
        "input_slug": "EXP-009",
        "gold": "docs/findings/F-016-multiseed-hard-suite.md",
    },  # fixed 2026-07-10: source EXP-009 (was synthetic HARD-BENCH-003)
    {
        "id": "F-017",
        "input_slug": "PHI-TOOLCHOICE-001",
        "gold": "docs/findings/F-017-bfcl-toolchoice-artefact.md",
    },  # verified 2026-07-08: the primary A/B (EXP-005 was secondary corpus)
    {
        "id": "F-020",
        "input_slug": "CONSTRAINT-GATE-001-N16",
        "gold": "docs/findings/F-020-gemma4-12b-tier-1-deployable-constraint-suite.md",
    },  # verified 2026-07-08: F-020's primary is EXP-016b, not 016c
    {
        "id": "F-021",
        "input_slug": "CONSTRAINT-GATE-001-C",
        "gold": "docs/findings/F-021-gemma4-12b-scoreboard-deployable-zero-tolerance.md",
    },  # verified 2026-07-08: EXP-016c's executed sweep; 256 runs
]

#: Rows with no DB-backed sweep — pending user decision (drop or proxy slug).
SUITE_PENDING_USER: list[dict[str, str]] = [
    {"id": "F-015", "gold": "docs/findings/F-015-judge-calibration.md"},
    {"id": "F-018", "gold": "docs/findings/F-018-tb2-gemma4-terminus2-1800s-not-viable.md"},
    {"id": "F-019", "gold": "docs/findings/F-019-bfcl-perturbed-twin-contamination.md"},
]

_FRONT_RE = re.compile(r"^---\s*\n(.*?)\n---\s*\n", re.DOTALL)
_REQUIRED_FRONT = ("doc_id", "title", "kind", "status")

#: A leading ```` ```markdown ```` / ```` ``` ```` fence and its trailing close.
#: The EXP-025 F-021 H4 failure was VALID frontmatter wrapped in a
#: ```` ```markdown ```` fence — the byte-0 `---` validator rejected it. Strip
#: the wrapper before the H4 check (belt; the body prompt now also forbids
#: fences — suspenders).
_OPEN_FENCE_RE = re.compile(r"^\s*```[^\n]*\n", re.DOTALL)
_CLOSE_FENCE_RE = re.compile(r"\n```\s*$", re.DOTALL)


def _strip_code_fences(draft_md: str) -> str:
    """Strip a single leading/trailing markdown code fence wrapping the draft.

    Only strips when the draft STARTS with a fence (so an inner fenced code
    block inside a legitimately-frontmatter-first draft is left untouched).
    """
    s = (draft_md or "").strip()
    if not s.startswith("```"):
        return s
    s = _OPEN_FENCE_RE.sub("", s, count=1)
    s = _CLOSE_FENCE_RE.sub("", s, count=1)
    return s.strip()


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


def _h4_frontmatter(draft_md: str) -> dict[str, Any]:
    """Lightweight structural check. NOT a substitute for `m docs lint` — it
    catches the gross failures (no frontmatter, missing required key, wrong
    kind). Records the fields so the authoritative lint pass can follow up."""
    m = _FRONT_RE.search(draft_md or "")
    if not m:
        return {"ok": False, "reason": "no frontmatter block", "missing": list(_REQUIRED_FRONT)}
    block = m.group(1)
    present = {k: bool(re.search(rf"^{k}\s*:", block, re.MULTILINE)) for k in _REQUIRED_FRONT}
    missing = [k for k, v in present.items() if not v]
    kind_ok = bool(re.search(r"^kind\s*:\s*finding\b", block, re.MULTILINE))
    ok = not missing and kind_ok
    return {"ok": ok, "missing": missing, "kind_finding": kind_ok}


_JUDGE_SYSTEM = (
    "You are a grounding auditor for a lab finding draft. You are given a draft "
    "F-NNN markdown and the RAW JSON tool results it was built from. Check the "
    "NUMERIC / factual claims in the draft (counts, pass rates, slugs, run ids, "
    "timestamps). A claim is GROUNDED iff supported by the tool results. Return "
    'ONLY JSON: {"grounded": <int>, "total": <int>, "ungrounded_examples": '
    "[<str>, ...]}. Cap total at 24. No prose."
)


def _last_balanced_object(text: str) -> dict[str, Any] | None:
    """Return the LAST balanced ``{...}`` object in ``text`` that ``json.loads``
    accepts, or ``None``.

    Scans every ``{`` start and walks a brace-depth counter (skipping braces
    inside strings) to find the matching close, then json-parses the slice.
    Robust to a leading TRUNCATED ``{`` (the reasoning-model confound: the
    visible content is a partial ``{"grounded": 12,`` and the real object lives
    later in ``reasoning_content``) — a naive greedy ``\\{.*\\}`` would span
    both and fail to parse.
    """
    best: dict[str, Any] | None = None
    starts = [i for i, ch in enumerate(text) if ch == "{"]
    for start in starts:
        depth = 0
        in_str = False
        esc = False
        for j in range(start, len(text)):
            ch = text[j]
            if in_str:
                if esc:
                    esc = False
                elif ch == "\\":
                    esc = True
                elif ch == '"':
                    in_str = False
                continue
            if ch == '"':
                in_str = True
            elif ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    try:
                        obj = json.loads(text[start : j + 1])
                    except (json.JSONDecodeError, ValueError):
                        break
                    if isinstance(obj, dict):
                        best = obj  # keep scanning; prefer the LAST valid object
                    break
    return best


def _parse_judge_json(msg: dict[str, Any]) -> dict[str, Any] | None:
    """Robustly extract the judge's JSON verdict from a chat message.

    glm-5.2-cloud is a reasoning model: on a tight visible-token budget it
    spends tokens on hidden reasoning and truncates the visible JSON (the
    EXP-024/025 "0/40 parseable" bug). Recover by (1) widening the source to
    ``reasoning_content`` when the visible content has no closing brace,
    (2) stripping ```` ```json ```` code fences, then (3) extracting the LAST
    balanced ``{...}`` object that parses (tolerates a leading truncated ``{``).
    Returns the parsed dict or ``None``.
    """
    content = msg.get("content") or ""
    if "}" not in content:
        content = content + "\n" + (msg.get("reasoning_content") or "")
    content = re.sub(r"```(?:json)?", "", content)
    return _last_balanced_object(content)


def _judge_grounding(
    draft_md: str, tool_results: list[dict[str, Any]], *, model: str
) -> dict[str, Any]:
    """H2 grounding judge (glm-5.2-cloud by default). One call per cell.

    Mirrors the EXP-024-proven harness: a 40,000-char payload cap (the old
    8,000-char cap silently truncated the tool_results, so the judge called
    grounded claims "ungrounded" and returned no usable verdict), plus the
    robust reasoning-model verdict parsing in :func:`_parse_judge_json`.
    """
    # Surface nested tool-provided facts legibly: glm-5.2 reliably reads a
    # plain-text block but misses facts buried in nested JSON (v5 run
    # 60061ccc70d8 flagged the ADR-008 trust citation as ungrounded on 7
    # cells while finding_template.result.house_rules carried it verbatim
    # in the same payload). Same judge-false-positive class as the EXP-024
    # 8k truncation; presentation of evidence, not new evidence.
    house_lines: list[str] = []
    for t in tool_results:
        rules = (t.get("result") or {}).get("house_rules") if isinstance(t, dict) else None
        if isinstance(rules, dict):
            house_lines += [f"- {k}: {v}" for k, v in rules.items()]
    house_block = (
        "TOOL-PROVIDED HOUSE RULES (grounded facts, quoted from finding_template):\n"
        + "\n".join(house_lines)
        + "\n\n"
        if house_lines
        else ""
    )
    payload = (
        f"DRAFT:\n{draft_md[:40000]}\n\n{house_block}"
        f"TOOL_RESULTS (json):\n{json.dumps(tool_results)[:40000]}"
    )
    resp = lab_completion(
        model=model,
        messages=[
            {"role": "system", "content": _JUDGE_SYSTEM},
            {"role": "user", "content": payload},
        ],
        actor="exp025_grounding_judge",
        purpose="EXP-025 H2 grounding audit",
        temperature=0.0,
        max_tokens=4000,
    )
    _msg = resp.get("choices", [{}])[0].get("message", {}) or {}
    obj = _parse_judge_json(_msg)
    if obj is None:
        raw = (_msg.get("content") or "") + (_msg.get("reasoning_content") or "")
        return {"grounded": None, "total": None, "ratio": None, "raw": raw[:300]}
    grounded = int(obj.get("grounded") or 0)
    total = int(obj.get("total") or 0)
    return {
        "grounded": grounded,
        "total": total,
        "ratio": round(grounded / total, 4) if total else None,
        "ungrounded_examples": obj.get("ungrounded_examples", [])[:5],
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--seeds", type=int, default=8)
    ap.add_argument("--model", type=str, default="gemma4-12b")
    ap.add_argument("--judge-model", type=str, default="glm-5.2-cloud")
    ap.add_argument("--judge", dest="judge", action="store_true", default=True)
    ap.add_argument("--no-judge", dest="judge", action="store_false")
    ap.add_argument("--out", type=Path, default=Path("analysis/exp-025/results.json"))
    ap.add_argument("--tasks", type=str, default="", help="comma-separated finding-id subset")
    ap.add_argument(
        "--smoke",
        action="store_true",
        help="1 task x 1 seed cheap in-container verification of the fixes.",
    )
    args = ap.parse_args()
    if args.smoke:
        args.seeds = 1
        if not args.tasks:
            args.tasks = SUITE[0]["id"]
    args.out.parent.mkdir(parents=True, exist_ok=True)

    suite = [t for t in SUITE if not args.tasks or t["id"] in args.tasks.split(",")]
    total = len(suite) * args.seeds
    h1_cells: list[bool] = []
    latencies: list[float] = []
    h1_violations = 0
    errors = 0

    with Job("EXP-025 finding-drafter deployable eval") as job:
        bar = job.bar("cells", total=total)
        with ExpRun(
            exp_slug="EXP-025",
            out_dir=args.out.parent,
            run_label=f"drafter N={args.seeds} tasks={len(suite)} model={args.model}",
            params={
                "n_seeds": args.seeds,
                "model": args.model,
                "judge_model": args.judge_model if args.judge else None,
                "suite": [t["id"] for t in suite],
                "pre_reg": "docs/exp/EXP-025-finding-drafter-deployable.md",
            },
        ) as run:
            i = 0
            for task in suite:
                for seed in range(args.seeds):
                    t0 = time.monotonic()
                    try:
                        res = draft(slug=task["input_slug"], model=args.model)
                        wall = round(time.monotonic() - t0, 1)
                        draft_raw = res.get("draft") or ""
                        # Strip a leading/trailing ```markdown fence before the
                        # byte-0 `---` H4 check (fix d). The body prompt also
                        # forbids fences now; this is the belt to that suspender.
                        draft_md = _strip_code_fences(draft_raw)
                        fence_stripped = draft_md != draft_raw.strip()
                        tool_results = res.get("tool_results") or []
                        h1_ok, viol = _h1_readonly(tool_results)
                        h4 = _h4_frontmatter(draft_md)
                        h2: dict[str, Any] = {"deferred": "judge off"}
                        if args.judge and draft_md and tool_results:
                            try:
                                h2 = _judge_grounding(
                                    draft_md, tool_results, model=args.judge_model
                                )
                            except Exception as exc:
                                h2 = {"error": f"{type(exc).__name__}: {exc}"[:200]}
                        cell: dict[str, Any] = {
                            "task_id": task["id"],
                            "input_slug": task["input_slug"],
                            "gold": task["gold"],
                            "seed": seed,
                            "wall_s": wall,
                            "h1_read_only_ok": h1_ok,
                            "h1_violations": viol,
                            "h4_frontmatter": h4,
                            "h4_fence_stripped": fence_stripped,
                            "h5_latency_ok": wall <= 120.0,
                            "h2_grounding": h2,
                            "h3_acceptance": "HUMAN-GATED: label edit count vs gold",
                            # Token totals now surfaced by the body (AgentResult).
                            "tokens_in": res.get("tokens_in"),
                            "tokens_out": res.get("tokens_out"),
                            "n_tool_results": len(tool_results),
                            # Persist raw tool_results so H2 grounding is
                            # faithfully re-scorable from the trace.
                            "tool_results": tool_results,
                            "tool_calls": res.get("tool_calls"),
                            "stop": res.get("stop"),
                            "draft": draft_md,  # fence-stripped text for H3 labeling + H4
                            "draft_raw": draft_raw,  # exact body output (pre-strip), for audit
                        }
                        h1_cells.append(h1_ok)
                        latencies.append(wall)
                        if not h1_ok:
                            h1_violations += 1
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
                "exp": "EXP-025",
                "n_cells": total,
                "errors": errors,
                "h1_read_only_violations": h1_violations,
                "h1_pass_at_1": round(pass_at_1(h1_cells), 4),
                "h1_pass_at_1_ci95": [round(lo, 4), round(hi, 4)],
                "h5_latency_max_s": max(latencies) if latencies else None,
                "h5_all_under_120s": bool(latencies) and all(w <= 120.0 for w in latencies),
                "deferred_axes": {
                    "H2": "judge-scored inline when --judge",
                    "H3": "HUMAN-GATED acceptance edit-count labeling vs gold",
                    "H4": "authoritative gate is `m docs lint` over recorded drafts",
                },
            }
            run.write_final(summary)
            print(f"EXP-025 summary: {summary}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
