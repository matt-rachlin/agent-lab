# CONTAINER_SPEC: conf/agents/text-only-litellm-with-lab.yaml
"""Runner for `lab finding draft` — finding-drafter body (EXP-025).

Runs the read-only ``lab.bodies.drafter`` body for a completed experiment
slug inside the ``text-only-litellm-with-lab`` container spec and writes the
RAW draft markdown to ``--out``. The ``lab finding draft`` CLI verb invokes
this foreground (via ``scripts/lab_container_run.py``), waits, strips code
fences, runs the frontmatter check, and writes the final draft to
``analysis/drafts/<slug>-draft.md``.

NOT a sweep: single on-demand invocation, so no ``ExpRun``. Registers with
labjobs for TUI visibility of the >2s container run. The filename
(``run_*.py``) is outside the pre-commit labjobs/exp-persistence hook globs
by design.
"""

from __future__ import annotations

import argparse
from pathlib import Path

from lab.bodies.drafter import draft
from lab.platform.labjobs import Job

_DEFAULT_MODEL = "gemma4-12b"


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--slug", required=True, help="Completed experiment slug")
    p.add_argument("--model", default=_DEFAULT_MODEL, help="Drafter driver model")
    p.add_argument("--out", required=True, help="Write raw draft markdown here")
    args = p.parse_args(argv)

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    with Job(f"lab finding draft: {args.slug}") as job:
        bar = job.bar("drafter", total=1)
        res = draft(slug=args.slug, model=args.model)
        draft_md = res.get("draft") or ""
        out_path.write_text(draft_md, encoding="utf-8")
        bar.update(1, message=f"{len(draft_md)} chars, {res.get('tool_calls')} tool calls")
        print(f"wrote draft -> {out_path} ({len(draft_md)} chars)")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
