# CONTAINER_SPEC: conf/agents/text-only-litellm-with-lab.yaml
"""EXP-065a driver — light-pass capability benchmark for 8 reasoning/
composition bodies that share a call shape (question/task in, reasoned
final_answer out): blackboard_researcher, chain_of_verification,
plan_then_execute, reflective_writer, mixture_of_agents, iterated_debate,
supervisor, chain_of_agents.

Portfolio-review follow-up to ADR-055 (Phase A archived 17 bodies by static
inspection; this establishes real capability evidence for the remaining 40,
cluster by cluster). Uses the shared, canonical lab.analyze.stats functions
(pass_at_1, bootstrap_ci) instead of reimplementing them inline.

Pre-reg: docs/exp/EXP-065a-composition-bodies-reasoning-benchmark.md.
"""

from __future__ import annotations

import argparse
import time
from pathlib import Path
from typing import Any

from lab.analyze.stats import bootstrap_ci, pass_at_1
from lab.bodies.blackboard_researcher import blackboard_research
from lab.bodies.chain_of_agents import chain_of_agents
from lab.bodies.chain_of_verification import chain_of_verification
from lab.bodies.iterated_debate import DebateConfig, iterated_debate
from lab.bodies.mixture_of_agents import mixture_of_agents
from lab.bodies.plan_then_execute import plan_then_execute
from lab.bodies.reflective_writer import reflective_write
from lab.bodies.supervisor import supervise
from lab.platform.exp_persistence import ExpRun
from lab.platform.labjobs import Job
from lab.platform.litellm_client import lab_completion

SUITE: list[dict[str, Any]] = [
    {
        "id": "arithmetic",
        "q": "A store has 84 apples. They sell 27 in the morning and 19 in the "
        "afternoon. How many apples are left?",
        "gold": ["38"],
    },
    {
        "id": "logic_order",
        "q": "Alice is taller than Bob. Bob is taller than Carol. Who is the shortest?",
        "gold": ["carol"],
    },
    {
        "id": "day_of_week",
        "q": "If today is Wednesday, what day of the week will it be in 10 days?",
        "gold": ["saturday"],
    },
    {
        "id": "fraction_compare",
        "q": "Which is larger: 7/8 or 5/6? Answer with the larger fraction.",
        "gold": ["7/8"],
    },
    {
        "id": "trick_question",
        "q": "A farmer has 17 sheep. All but 9 die. How many are left?",
        "gold": ["9"],
    },
]

CROSS_FAMILY_3 = ["kimi-k2.6-cloud", "deepseek-v4-pro-cloud", "glm-5.1-cloud"]
CROSS_FAMILY_2 = ["kimi-k2.6-cloud", "deepseek-v4-pro-cloud"]


def _generic_specialist(task: str) -> str:
    """A trivial specialist for supervisor(): forwards the sub-task to a
    plain completion. Supervisor tests decompose/dispatch/aggregate, not
    specialist sophistication, so a single generic worker is sufficient."""
    resp = lab_completion(
        model="qwen3-4b-ft-toolcall-q4-latest",
        messages=[{"role": "user", "content": task}],
        actor="exp065a_generic_specialist",
        purpose="EXP-065a supervisor specialist stub",
        temperature=0.0,
        max_tokens=300,
    )
    return resp.get("choices", [{}])[0].get("message", {}).get("content", "") or ""


def _adapt_blackboard(q: str) -> str:
    return blackboard_research(question=q).final_answer


def _adapt_cove(q: str) -> str:
    return chain_of_verification(question=q).final_answer


def _adapt_pte(q: str) -> str:
    return plan_then_execute(task=q).final_answer


def _adapt_reflective(q: str) -> str:
    return reflective_write(task=q).final_draft


def _adapt_moa(q: str) -> str:
    return mixture_of_agents(prompt=q, proposer_models=CROSS_FAMILY_3).final_answer


def _adapt_debate(q: str) -> str:
    out = iterated_debate(
        q,
        config=DebateConfig(num_debaters=2, num_rounds=1),
        debater_models=CROSS_FAMILY_2,
    )
    return out.final_answer


def _adapt_supervisor(q: str) -> str:
    return supervise(task=q, specialists={"general": _generic_specialist}).final_answer


def _adapt_chain_of_agents(q: str) -> str:
    return chain_of_agents(question=q, source_text=q).final_answer


BODIES: dict[str, Any] = {
    "blackboard_researcher": _adapt_blackboard,
    "chain_of_verification": _adapt_cove,
    "plan_then_execute": _adapt_pte,
    "reflective_writer": _adapt_reflective,
    "mixture_of_agents": _adapt_moa,
    "iterated_debate": _adapt_debate,
    "supervisor": _adapt_supervisor,
    "chain_of_agents": _adapt_chain_of_agents,
}


def grade(answer: str, item: dict[str, Any]) -> bool:
    a = (answer or "").lower()
    return any(g.lower() in a for g in item["gold"])


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--seeds", type=int, default=3)
    ap.add_argument("--out", type=Path, default=Path("analysis/exp-065a/results.json"))
    ap.add_argument(
        "--bodies", type=str, default="", help="comma-separated subset; default = all 8"
    )
    args = ap.parse_args()
    args.out.parent.mkdir(parents=True, exist_ok=True)
    bodies = (
        {k: BODIES[k] for k in args.bodies.split(",") if k in BODIES} if args.bodies else BODIES
    )

    total = len(bodies) * len(SUITE) * args.seeds
    per_body: dict[str, dict[str, list[bool]]] = {b: {it["id"]: [] for it in SUITE} for b in bodies}
    errors = 0

    with Job("EXP-065a composition-bodies reasoning benchmark") as job:
        bar = job.bar("cells", total=total)
        with ExpRun(
            exp_slug="EXP-065a",
            out_dir=args.out.parent,
            run_label=f"composition_bodies N={args.seeds} bodies={len(bodies)} suite={len(SUITE)}",
            params={
                "n_seeds": args.seeds,
                "suite_size": len(SUITE),
                "bodies": sorted(bodies),
                "pre_reg": "docs/exp/EXP-065a-composition-bodies-reasoning-benchmark.md",
            },
        ) as run:
            i = 0
            for body_name, adapter in bodies.items():
                for item in SUITE:
                    for seed in range(args.seeds):
                        t0 = time.monotonic()
                        try:
                            answer = adapter(item["q"])
                            passed = grade(answer, item)
                            cell = {
                                "body": body_name,
                                "question_id": item["id"],
                                "seed": seed,
                                "passed": passed,
                                "answer": (answer or "")[:300],
                                "wall_s": round(time.monotonic() - t0, 1),
                            }
                            per_body[body_name][item["id"]].append(passed)
                        except Exception as exc:  # infra/model error - record, don't crash
                            errors += 1
                            cell = {
                                "body": body_name,
                                "question_id": item["id"],
                                "seed": seed,
                                "passed": False,
                                "error": f"{type(exc).__name__}: {exc}"[:300],
                                "wall_s": round(time.monotonic() - t0, 1),
                            }
                            per_body[body_name][item["id"]].append(False)
                        run.record_cell(cell)
                        i += 1
                        bar.update(
                            i,
                            message=f"{body_name}/{item['id']} s{seed} "
                            f"{'PASS' if cell.get('passed') else 'fail'}",
                        )

            summary: dict[str, Any] = {"exp": "EXP-065a", "n_cells": total, "errors": errors}
            per_body_summary: dict[str, Any] = {}
            for body_name, per_q in per_body.items():
                all_cells = [c for v in per_q.values() for c in v]
                _mean, lo, hi, _seed_used = bootstrap_ci(all_cells, seed=42)
                pass_hat_k = sum(1 for v in per_q.values() if v and all(v)) / len(per_q)
                per_body_summary[body_name] = {
                    "pass_at_1": round(pass_at_1(all_cells), 4),
                    "pass_at_1_ci95": [round(lo, 4), round(hi, 4)],
                    "pass_hat_k_at_n": round(pass_hat_k, 4),
                    "per_question": {q: [sum(v), len(v)] for q, v in per_q.items()},
                }
            summary["per_body"] = per_body_summary
            run.write_final(summary)
            print(f"EXP-065a summary: {summary}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
