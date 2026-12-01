# CONTAINER_SPEC: conf/agents/research-assistant.yaml
"""Runner for `lab ask` — verifier-grounded research_assistant body (ADR-042).

Runs the ``lab.bodies.research_assistant`` body on a single question inside
the ``research-assistant`` container spec and writes the resulting
``ResearchAnswer`` as JSON to ``--out``. The ``lab ask`` CLI verb invokes
this foreground (via ``scripts/lab_container_run.py``), waits, then renders
the JSON.

NOT a sweep: this is a single on-demand invocation, so it does NOT use
``ExpRun`` (no per-cell trace / checkpoint / MLflow run to persist). It DOES
register with labjobs so a >2s container run is visible in the TUI. The
filename (``run_*.py``) is outside the pre-commit labjobs/exp-persistence
hook globs (``scripts/(exp\\d+.*|build_.*|.*_perturbed_twin)\\.py``) by design.
"""

from __future__ import annotations

import argparse
from pathlib import Path

from lab.bodies.research_assistant import (
    ResearchAnswer,
    ResearchAssistantConfig,
    research_assistant,
)
from lab.platform.labjobs import Job

_DEFAULT_MODEL = "deepseek-r1-7b"
_DEFAULT_K = 8


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--question", required=True, help="The research question")
    p.add_argument("--model", default=_DEFAULT_MODEL, help="Draft/extract driver model")
    p.add_argument("--k", type=int, default=_DEFAULT_K, help="KB retrieval top-k")
    p.add_argument("--out", required=True, help="Write ResearchAnswer JSON here")
    args = p.parse_args(argv)

    cfg = ResearchAssistantConfig(model=args.model, kb_k=args.k)

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    with Job(f"lab ask: {args.question[:48]}") as job:
        bar = job.bar("research_assistant", total=1)
        answer: ResearchAnswer = research_assistant(question=args.question, config=cfg)
        out_path.write_text(answer.model_dump_json(indent=2), encoding="utf-8")
        bar.update(
            1,
            message=(
                f"{answer.verified_count} verified / "
                f"{answer.refuted_count} refuted / "
                f"{answer.unverified_count} unverified"
            ),
        )
        print(f"wrote ResearchAnswer -> {out_path} ({len(answer.claims)} claims)")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
