#!/usr/bin/env python3
"""Retag MLflow runs derived from contaminated-suite evals (audit P4.12).

**Queued — do NOT run from the audit shell.** Execution requires MLflow
credentials that may or may not be present in the environment that
authored the audit.  Run by the user once MLflow access is verified.

What it does
------------

Walks MLflow runs from:

- experiment ``EXP-013-R3`` (hard-suite N>=8 against
  ``qwen3-4b-ft-toolcall-q4-latest``)
- any RAG-suite (``pbs-agent-rag-v0.1``) eval against
  ``qwen3-4b-ft-toolcall-q4-latest``
- any baseline-suite (``pbs-agent-v0.1``) eval against the same model

For each matching run, adds tags:

- ``contamination=memorization-ceiling``
- ``audit=A4-2026-06-15``
- ``scoreboard_tier=informational_memorization``

These align the MLflow tag plane with the ADR-009 amendment so that the
``bench`` TUI's scoreboard view and any downstream MLflow searches treat
these rows as ``informational_memorization`` rather than ``verified``.

Usage::

    python scripts/retag_scoreboard_contaminated_runs.py \\
        --tracking-uri http://localhost:5000 \\
        [--dry-run]

The script is idempotent: re-tagging an already-tagged run is a no-op.

Authored 2026-06-15 audit P4.12.  Queued.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Iterable
from typing import Any

CONTAMINATED_EXPERIMENTS = (
    "EXP-013-R3",  # hard-suite N>=8
    "EXP-013-r3-hard-n8",
)
TARGET_MODEL_TAGS = (
    "qwen3-4b-ft-toolcall-q4-latest",
    "qwen3-4b-ft-toolcall-q4",
    "qwen3-4b-ft-toolcall",
)
CONTAMINATED_SUITES = (
    "pbs-agent-hard-v0.1",
    "pbs-agent-rag-v0.1",
    "pbs-agent-v0.1",
)
RETAG = {
    "contamination": "memorization-ceiling",
    "audit": "A4-2026-06-15",
    "scoreboard_tier": "informational_memorization",
}


def _matches(tags: dict[str, str]) -> bool:
    """A run matches if its model tag is the FT model AND its suite tag is
    one of the contaminated suites — OR it's in a contaminated experiment
    by name.
    """
    model = tags.get("model") or tags.get("model_litellm_id") or ""
    suite = tags.get("suite") or tags.get("task_suite") or ""
    return model in TARGET_MODEL_TAGS and suite in CONTAMINATED_SUITES


def _iter_runs(client: Any, experiment_names: Iterable[str]) -> Iterable[Any]:
    for name in experiment_names:
        try:
            exp = client.get_experiment_by_name(name)
        except Exception:
            exp = None
        if exp is None:
            continue
        for run in client.search_runs([exp.experiment_id], max_results=10000):
            yield run
    # Also broad-search by model tag — catches RAG/baseline runs that
    # didn't get their own experiment.
    try:
        all_exps = client.search_experiments(max_results=5000)
    except Exception:
        return
    for exp in all_exps:
        if exp.name in experiment_names:
            continue
        try:
            for run in client.search_runs(
                [exp.experiment_id],
                filter_string=(
                    "tags.model = 'qwen3-4b-ft-toolcall-q4-latest' OR "
                    "tags.model_litellm_id = 'qwen3-4b-ft-toolcall-q4-latest'"
                ),
                max_results=10000,
            ):
                yield run
        except Exception:
            continue


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--tracking-uri",
        default=None,
        help="MLflow tracking URI (default: env MLFLOW_TRACKING_URI).",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="List runs that would be retagged; make no API calls to set tags.",
    )
    args = parser.parse_args(argv)

    try:
        import mlflow  # type: ignore[import-not-found]
        from mlflow.tracking import MlflowClient  # type: ignore[import-not-found]
    except ImportError:
        print("error: mlflow is not installed in this environment.", file=sys.stderr)
        return 2

    if args.tracking_uri:
        mlflow.set_tracking_uri(args.tracking_uri)
    client = MlflowClient()

    seen: set[str] = set()
    matched = 0
    for run in _iter_runs(client, CONTAMINATED_EXPERIMENTS):
        run_id = run.info.run_id
        if run_id in seen:
            continue
        seen.add(run_id)
        tags = (
            {t.key: t.value for t in run.data.tags.items()}
            if hasattr(run.data.tags, "items")
            else dict(run.data.tags)
        )
        if not _matches(tags):
            continue
        matched += 1
        print(
            f"{'[dry-run] ' if args.dry_run else ''}retag run={run_id} "
            f"suite={tags.get('suite', tags.get('task_suite', '?'))} "
            f"model={tags.get('model', tags.get('model_litellm_id', '?'))}"
        )
        if args.dry_run:
            continue
        for k, v in RETAG.items():
            try:
                client.set_tag(run_id, k, v)
            except Exception as exc:
                print(f"  warn: failed to set tag {k}={v}: {exc}", file=sys.stderr)

    print(f"\ntotal matched: {matched}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
