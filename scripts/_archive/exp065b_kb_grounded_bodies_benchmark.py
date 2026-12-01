# CONTAINER_SPEC: conf/agents/text-only-litellm-with-lab.yaml
"""EXP-065b driver — light-pass capability benchmark for the 3 KB-grounded
bodies that answer from the real `lab-self` knowledge base rather than
closed-form reasoning: research_assistant, synthesizer, research_pipeline.

Sibling to EXP-065a (the reasoning/composition cluster). Portfolio-review
follow-up to ADR-055 (Phase A archived 17 bodies by static inspection; this
establishes real capability evidence for the remaining 40, cluster by
cluster). Where EXP-065a's suite is synthetic closed-form puzzles, this
cluster RETRIEVES from the lab's own docs — so the 5 questions are real,
self-verifiable facts about THIS lab's documented state, each with a gold
answer checked by reading the source doc before freezing (see the pre-reg's
§ Suite for the doc-by-doc provenance).

Uses the shared, canonical lab.analyze.stats functions (pass_at_1,
bootstrap_ci) instead of reimplementing them inline.

Pre-reg: docs/exp/EXP-065b-kb-grounded-bodies-benchmark.md.
"""

from __future__ import annotations

import argparse
import os
import time
from pathlib import Path
from typing import Any

from lab.analyze.stats import bootstrap_ci, pass_at_1
from lab.bodies.research_assistant import research_assistant
from lab.bodies.research_pipeline import answer as research_pipeline_answer
from lab.bodies.synthesizer import synthesize
from lab.platform.exp_persistence import ExpRun
from lab.platform.labjobs import Job

# The assigned container spec (text-only-litellm-with-lab.yaml) bind-mounts
# the host KB at /db/kb but — unlike research-assistant.yaml — does NOT set
# LAB_KB_ROOT, so kb_query would otherwise resolve to ~/db/kb
# (/home/agent/db/kb, absent in-container) and every retrieval would soft-
# degrade to zero hits. Point it at the mount when that mount is present; a
# real env override still wins (setdefault), and on the host /db/kb is
# absent so the ~/db/kb default is preserved for local runs.
if os.path.isdir("/db/kb"):
    os.environ.setdefault("LAB_KB_ROOT", "/db/kb")

#: Suite (5 items). Every question is a real, checkable fact about THIS
#: lab's own documented state, spanning 5 different source docs so the run
#: is not testing recall of one obscure fact. Gold answers were verified by
#: reading the cited source doc before freezing — see the pre-reg § Suite
#: for the doc-by-doc provenance table. Grading is case-insensitive
#: substring match against any gold string.
SUITE: list[dict[str, Any]] = [
    {
        "id": "adr004_metric",
        "q": "According to ADR-004, what reliability metric did the lab adopt "
        "as its default — the metric giving the probability that all k "
        "attempts succeed?",
        "gold": ["pass^k"],
        "source": "docs/adr/ADR-004-reliability-discipline.md",
    },
    {
        "id": "adr055_archive_vs_delete",
        "q": "Under ADR-055's body-lifecycle policy, when a body is retired "
        "from the active portfolio, is it deleted or archived?",
        "gold": ["archive"],
        "source": "docs/adr/ADR-055-body-lifecycle-archival-policy.md",
    },
    {
        "id": "exp053_subject_body",
        "q": "Which body is the subject of experiment EXP-053?",
        "gold": ["research_assistant", "research assistant"],
        "source": "docs/exp/EXP-053-research-assistant-mvp.md",
    },
    {
        "id": "adr042_verdict_tags",
        "q": "In ADR-042's verifier-grounded emission contract, what tag does "
        "a body assign to a load-bearing claim that could not be matched to "
        "a verifier tool?",
        "gold": ["unverified"],
        "source": "docs/adr/ADR-042-verifier-grounded-emission.md",
    },
    {
        "id": "adr039_invariant",
        "q": "What does ADR-039 make a non-negotiable invariant for any code "
        "that gives a model access to tools?",
        "gold": ["containeriz"],
        "source": "docs/adr/ADR-039-agent-containerization-invariant.md",
    },
]


def _adapt_research_assistant(q: str) -> str:
    # research_assistant(question=...) -> ResearchAnswer; the plain answer
    # text is `.draft` (the free-form draft before per-claim grading).
    return research_assistant(question=q).draft


def _adapt_synthesizer(q: str) -> str:
    # synthesize(question=...) -> dict[str, Any]; the answer text is under
    # "answer" (Any-typed dict value, so coerce to str for the adapter ABI).
    return str(synthesize(question=q)["answer"])


def _adapt_research_pipeline(q: str) -> str:
    # research_pipeline.answer(question=...) -> PipelineAnswer; `.answer`.
    return research_pipeline_answer(question=q).answer


BODIES: dict[str, Any] = {
    "research_assistant": _adapt_research_assistant,
    "synthesizer": _adapt_synthesizer,
    "research_pipeline": _adapt_research_pipeline,
}


def grade(answer: str, item: dict[str, Any]) -> bool:
    a = (answer or "").lower()
    return any(g.lower() in a for g in item["gold"])


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--seeds", type=int, default=3)
    ap.add_argument("--out", type=Path, default=Path("analysis/exp-065b/results.json"))
    ap.add_argument(
        "--bodies", type=str, default="", help="comma-separated subset; default = all 3"
    )
    args = ap.parse_args()
    args.out.parent.mkdir(parents=True, exist_ok=True)
    bodies = (
        {k: BODIES[k] for k in args.bodies.split(",") if k in BODIES} if args.bodies else BODIES
    )

    total = len(bodies) * len(SUITE) * args.seeds
    per_body: dict[str, dict[str, list[bool]]] = {b: {it["id"]: [] for it in SUITE} for b in bodies}
    errors = 0

    with Job("EXP-065b kb-grounded-bodies benchmark") as job:
        bar = job.bar("cells", total=total)
        with ExpRun(
            exp_slug="EXP-065b",
            out_dir=args.out.parent,
            run_label=f"kb_grounded_bodies N={args.seeds} bodies={len(bodies)} suite={len(SUITE)}",
            params={
                "n_seeds": args.seeds,
                "suite_size": len(SUITE),
                "bodies": sorted(bodies),
                "pre_reg": "docs/exp/EXP-065b-kb-grounded-bodies-benchmark.md",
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

            summary: dict[str, Any] = {"exp": "EXP-065b", "n_cells": total, "errors": errors}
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
            print(f"EXP-065b summary: {summary}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
