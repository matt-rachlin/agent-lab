"""EXP-053 decoding-surface calibration (F-037 follow-up).

Before the sweep dispatches, verify that the ``research_assistant`` body's
draft prompt shape does NOT collapse ``deepseek-r1-7b``'s trained
chain-of-thought surface — the F-036 -> F-037 failure mode where a
brief-instruction honest baseline flattens the reasoning surface on a
reasoning-trained model and confounds every downstream comparison
(memory: ``feedback_reasoning_prompt_surface_confound``).

This script is now a THIN WRAPPER over the shared, body-agnostic core in
``lab.eval.decoding_surface`` (audit reliability-rec-5). It supplies only the
body-specific parts:

* the research-assistant suite + one-question-per-stratum selection,
* the research-assistant draft prompt as the ``body_shape`` (reasoning-retaining)
  surface + the F-037 ``brief`` collapse surface, and
* ``Job`` + ``ExpRun`` persistence (the filename matches the ``exp\\d+`` lint
  patterns; each (question, surface) row is genuine cell-shaped output).

Runs on the HOST (pure ``lab_completion`` calls, no agent tool surface — no
CONTAINER_SPEC needed).
"""

from __future__ import annotations

import argparse
import statistics
from pathlib import Path
from typing import Any

from research_assistant_scoring import SuiteQuestion, load_suite

from lab.eval.decoding_surface import (
    ProbeItem,
    Surface,
    SurfaceCell,
    probe_cell,
    summarize,
)
from lab.platform.exp_persistence import ExpRun
from lab.platform.labjobs import Job

DEFAULT_SUITE = Path("docs/exp/_data/research-assistant-labself-v0.1.yaml")

# Research-assistant-specific surfaces. ``body_shape`` approximates the body's
# draft turn (retrieval out of scope for calibration, so no passages supplied);
# ``brief`` is the F-037 collapse probe.
_BODY_SYSTEM = (
    "You are a careful research assistant answering questions about a lab's "
    "engineering documentation. Reason step by step about what the question "
    "asks and what the relevant facts are, then state the answer. Be precise "
    "with numbers, ids, and conclusions."
)
_BRIEF_SYSTEM = "Answer in one sentence. Do not show any reasoning."

SURFACES: tuple[Surface, ...] = (
    Surface("body_shape", _BODY_SYSTEM, retains_reasoning=True),
    Surface("brief", _BRIEF_SYSTEM, retains_reasoning=False),
)


def _select(questions: list[SuiteQuestion]) -> list[SuiteQuestion]:
    """One question per stratum + one extra lookup (~6 cells)."""
    by_cat: dict[str, SuiteQuestion] = {}
    for q in questions:
        by_cat.setdefault(q.category, q)
    picked = list(by_cat.values())
    extra = [q for q in questions if q.category == "lookup" and q not in picked]
    if extra:
        picked.append(extra[0])
    return picked


def _median_answer(cells: list[SurfaceCell]) -> float | None:
    vals = [c.answer_chars for c in cells if c.error is None]
    return float(statistics.median(vals)) if vals else None


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--model", type=str, default="deepseek-r1-7b")
    ap.add_argument("--suite", type=Path, default=DEFAULT_SUITE)
    ap.add_argument("--out", type=Path, default=Path("analysis/exp-053/calibration.json"))
    args = ap.parse_args()
    args.out.parent.mkdir(parents=True, exist_ok=True)

    questions = _select(load_suite(args.suite))
    items = [ProbeItem(id=q.id, category=q.category, question=q.question) for q in questions]
    total = len(items) * len(SURFACES)

    cells: list[SurfaceCell] = []
    with Job(f"EXP-053 decoding-surface calibration ({args.model})") as job:
        bar = job.bar("cells", total=total)
        with ExpRun(
            exp_slug="EXP-053-calibration",
            out_dir=args.out.parent,
            run_label=f"decoding-surface calibration model={args.model}",
            params={
                "model": args.model,
                "suite": str(args.suite),
                "pre_reg": "docs/exp/EXP-053-research-assistant-mvp.md",
                "purpose": "F-037 decoding-surface calibration (pre-dispatch gate)",
            },
        ) as run:
            done = 0
            for item in items:
                for surface in SURFACES:
                    cell = probe_cell(
                        item,
                        surface,
                        args.model,
                        actor="exp053_decoding_calibration",
                        purpose=f"EXP-053 F-037 decoding-surface calibration ({surface.name})",
                    )
                    cells.append(cell)
                    run.record_cell(cell.to_dict())
                    done += 1
                    bar.update(
                        done,
                        message=f"{item.id}/{surface.name} "
                        f"think={cell.has_think} chars={cell.answer_chars}",
                    )

        result = summarize(cells, args.model, surfaces=SURFACES)
        body_cells = [c for c in cells if c.surface == "body_shape" and c.error is None]
        brief_cells = [c for c in cells if c.surface == "brief" and c.error is None]
        summary: dict[str, Any] = {
            "exp": "EXP-053-calibration",
            "model": args.model,
            "n_cells": total,
            "body_shape": {
                "think_rate": result.permissive_think_rate,
                "median_answer_chars": _median_answer(body_cells),
                "degenerate_rate": result.permissive_degenerate_rate,
            },
            "brief": {
                "think_rate": result.collapse_think_rate,
                "median_answer_chars": _median_answer(brief_cells),
            },
            "surface_retained": result.surface_retained,
            "verdict": result.verdict,
            "rows": [c.to_dict() for c in cells],
        }
        run.write_final_to(args.out, summary)
        print(
            f"EXP-053 calibration: surface_retained={result.surface_retained} "
            f"body_think_rate={result.permissive_think_rate}",
            flush=True,
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
