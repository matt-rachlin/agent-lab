#!/usr/bin/env python3
"""H3 proxy analysis from agent_logs.turns (READ-ONLY).

The real H3 test is trajectory_audit's narration / text_emitted_call classifier,
which NEVER RAN for ARCH-BENCH-001 (0 eval_results; no audit rows). agent_logs.turns
carries only structured per-turn telemetry (tool names, counts, budget flags,
score_breakdown) -- NOT the raw model text -- so narration cannot be detected directly.

Proxy signals computable from telemetry, per (model), over DONE cells:
  - stalled_giveup: final turn requested 0 tool calls while budget NOT exhausted and
    the run FAILED (score<1) -> model stopped acting and emitted text instead of
    continuing to use tools. This is the closest structural echo of an F-012
    "narration / gave-up-early" failure mode.
  - zero_tool_run: run made 0 tool calls across all turns and failed.
  - budget_exhausted_fail: failed after exhausting the turn/token budget (a
    different, non-F-012 failure shape -- ran out of room, not narration).
  - tool_error_seen: at least one tool call returned an error.

These are hypothesis-generating structural proxies, NOT the trajectory_audit metric.
"""

from __future__ import annotations

import csv
import json
from collections import defaultdict
from pathlib import Path

HERE = Path("/data/lab/code/analysis/exp-014-legacy")


def load_score(run_id: str, cache: dict) -> float | None:
    return cache.get(run_id)


def main() -> None:
    # pull pass/fail from the readout.json coverage? we need per-run score.
    # Re-derive from turns score_breakdown when present; else None.
    with (HERE / "turns_raw.csv").open() as _f:
        rows = list(csv.DictReader(_f))
    agg: dict[str, dict] = defaultdict(
        lambda: {
            "n": 0,
            "n_fail": 0,
            "stalled_giveup": 0,
            "zero_tool_run": 0,
            "budget_exhausted_fail": 0,
            "tool_error_seen": 0,
        }
    )
    examples: dict[str, list] = defaultdict(list)

    for r in rows:
        model = r["model"]
        turns_obj = json.loads(r["turns"])
        turns = turns_obj.get("turns", [])
        sb = turns_obj.get("score_breakdown", {})
        # overall pass = both end_state and budget_respected == 1 (score==1)
        es = sb.get("end_state", {}).get("value")
        br = sb.get("budget_respected", {}).get("value")
        passed = (es == 1.0) and (br in (1.0, None))
        if es is None:
            passed = None  # unknown

        a = agg[model]
        a["n"] += 1
        failed = passed is False
        if failed:
            a["n_fail"] += 1

        total_tool_calls = sum(t.get("tool_calls_requested", 0) for t in turns)
        any_budget_exhausted = any(t.get("budget_exhausted") for t in turns)
        any_tool_error = any(
            (tc.get("error") is not None) for t in turns for tc in t.get("tools", [])
        )
        last_req = turns[-1].get("tool_calls_requested", 0) if turns else 0

        if any_tool_error:
            a["tool_error_seen"] += 1
        if failed and total_tool_calls == 0:
            a["zero_tool_run"] += 1
        if failed and any_budget_exhausted:
            a["budget_exhausted_fail"] += 1
        if failed and (not any_budget_exhausted) and last_req == 0:
            a["stalled_giveup"] += 1
            if len(examples[model]) < 5:
                es_expl = sb.get("end_state", {}).get("explanation", "")
                examples[model].append(
                    {
                        "task": r["slug"],
                        "seed": r["seed"],
                        "actual_turns": r["actual_turns"],
                        "total_tool_calls": total_tool_calls,
                        "end_state_explanation": es_expl[:200],
                    }
                )

    out = {
        "note": (
            "H3 PROXY ONLY. trajectory_audit never ran for ARCH-BENCH-001; raw model "
            "text is not in agent_logs.turns, so narration / text_emitted_call cannot be "
            "detected directly. These are structural telemetry proxies."
        ),
        "per_model": dict(agg),
        "stalled_giveup_examples": dict(examples),
    }
    (HERE / "h3_proxy.json").write_text(json.dumps(out, indent=2))
    print(json.dumps(out, indent=2))


if __name__ == "__main__":
    main()
