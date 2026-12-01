#!/usr/bin/env python3
# LAB_GATES: exempt=all reason=one-shot DB backfill over analysis/*/ ExpRun artifacts; sub-second, no LLM/sweep
# EXP_PERSISTENCE_EXEMPT  # backfill utility, not an experiment sweep
"""Backfill ``exprun_runs`` markers from on-disk ExpRun artifacts (DB-sync gap fix).

ExpRun-driven experiments (interp / diffusion / agent / NLI) never registered a
row in the LLM-eval-shaped ``experiment_runs`` table, so ``lab exp list`` shows
them ``planned / 0 runs`` forever even after they finished. Migration 029 adds
the ontology-free ``exprun_runs`` marker; this script reconstructs one marker per
COMPLETED ExpRun run from the durable artifacts every family already writes under
``analysis/<exp>/``:

    trace-<run_id>.jsonl      -> run_start (exp_slug, started_at, git_sha) +
                                 run_end   (ended_at, n_cells, exception)
    checkpoint-<run_id>.json  -> n_verified (+ fallbacks for the above)

A run counts as *complete* when its trace carries a ``run_end`` event; status is
``done`` when that footer's ``exception`` is null, else ``error``. Runs that were
hard-killed (no ``run_end``) are skipped by default (``--include-incomplete`` to
emit them as ``error``). Unlike the parked per-CELL backfill — which REFUSED
every non-model-x-task shape because it needed a ``model_id``/``task_id`` — this
marker fits all families uniformly.

Dry-run by default (prints the plan, touches nothing). Pass ``--apply`` to UPSERT.
Idempotent: ``exprun_runs`` UPSERTs on ``run_id`` and the ``experiments`` status
flip only lifts non-terminal rows, so re-running is a no-op.

    # preview what would be written for three experiments
    python scripts/backfill_exprun_markers.py --slug EXP-082 --slug EXP-074 --slug EXP-075

    # write them
    python scripts/backfill_exprun_markers.py --apply
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass, field
from pathlib import Path

from lab.core.settings import get_settings
from lab.platform.exp_persistence import record_exprun_marker


@dataclass
class RunMarker:
    run_id: str
    exp_slug: str
    out_dir: str
    n_cells: int | None = None
    n_verified: int | None = None
    status: str = "done"
    git_sha: str | None = None
    started_at: str | None = None
    completed_at: str | None = None
    # Diagnostic only (never written): how the run was classified.
    _source: str = field(default="trace", compare=False)


def _prov_git_sha(params: object) -> str | None:
    if isinstance(params, dict):
        prov = params.get("provenance")
        if isinstance(prov, dict) and prov.get("git_sha"):
            return str(prov["git_sha"])
    return None


def _scan_dir(exp_dir: Path, *, include_incomplete: bool) -> list[RunMarker]:
    """Reconstruct completed-run markers for one ``analysis/<exp>/`` directory."""
    out_dir = str(exp_dir)
    # run_id -> partial marker fields gathered from trace, then checkpoint.
    runs: dict[str, RunMarker] = {}

    for trace in sorted(exp_dir.glob("trace-*.jsonl")):
        run_id = trace.name[len("trace-") : -len(".jsonl")]
        exp_slug: str | None = None
        started_at: str | None = None
        completed_at: str | None = None
        n_cells: int | None = None
        git_sha: str | None = None
        has_end = False
        errored = False
        try:
            text = trace.read_text(errors="replace")
        except OSError:
            continue
        for line in text.splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                rec = json.loads(line)
            except ValueError:
                continue  # torn tail from a hard kill — skip
            if not isinstance(rec, dict):
                continue
            ev = rec.get("_event")
            if ev == "run_start":
                exp_slug = rec.get("exp_slug") or exp_slug
                started_at = rec.get("started_at") or started_at
                git_sha = _prov_git_sha(rec.get("params")) or git_sha
            elif ev == "run_end":
                has_end = True
                completed_at = rec.get("ended_at") or completed_at
                n_cells = rec.get("n_cells", n_cells)
                exp_slug = rec.get("exp_slug") or exp_slug
                if rec.get("exception"):
                    errored = True
        if not has_end and not include_incomplete:
            continue
        if not exp_slug:
            continue
        runs[run_id] = RunMarker(
            run_id=run_id,
            exp_slug=exp_slug,
            out_dir=out_dir,
            n_cells=n_cells,
            status=("error" if (errored or not has_end) else "done"),
            git_sha=git_sha,
            started_at=started_at,
            completed_at=completed_at,
            _source="trace" if has_end else "trace-incomplete",
        )

    # Fold in n_verified (and any missing fields) from the matching checkpoint.
    for ckpt in sorted(exp_dir.glob("checkpoint-*.json")):
        run_id = ckpt.name[len("checkpoint-") : -len(".json")]
        marker = runs.get(run_id)
        if marker is None:
            continue
        try:
            data = json.loads(ckpt.read_text(errors="replace"))
        except (OSError, ValueError):
            continue
        if not isinstance(data, dict):
            continue
        if marker.n_verified is None and data.get("n_verified") is not None:
            marker.n_verified = int(data["n_verified"])
        if marker.n_cells is None and data.get("n_cells") is not None:
            marker.n_cells = int(data["n_cells"])
        if marker.started_at is None:
            marker.started_at = data.get("started_at")
        if marker.git_sha is None:
            marker.git_sha = _prov_git_sha(data.get("params"))

    return list(runs.values())


def _discover(
    analysis_root: Path, slugs: list[str], *, include_incomplete: bool
) -> list[RunMarker]:
    markers: list[RunMarker] = []
    for exp_dir in sorted(p for p in analysis_root.iterdir() if p.is_dir()):
        found = _scan_dir(exp_dir, include_incomplete=include_incomplete)
        if slugs:
            found = [m for m in found if any(s.lower() in m.exp_slug.lower() for s in slugs)]
        markers.extend(found)
    return markers


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument(
        "--analysis-root",
        type=Path,
        default=get_settings().code_root / "analysis",
        help="directory of analysis/<exp>/ dirs (default: <code_root>/analysis)",
    )
    ap.add_argument(
        "--slug",
        action="append",
        default=[],
        dest="slugs",
        help="only backfill runs whose recorded exp_slug contains this (repeatable)",
    )
    ap.add_argument(
        "--include-incomplete",
        action="store_true",
        help="also emit markers (status=error) for runs with no run_end footer",
    )
    ap.add_argument(
        "--apply",
        action="store_true",
        help="write markers (default: dry-run, prints the plan and touches nothing)",
    )
    args = ap.parse_args(argv)

    root = args.analysis_root
    if not root.is_dir():
        print(f"analysis root not found: {root}", file=sys.stderr)
        return 2

    markers = _discover(root, args.slugs, include_incomplete=args.include_incomplete)
    if not markers:
        print("no completed ExpRun runs found for the given filter")
        return 0

    mode = "APPLY" if args.apply else "DRY-RUN"
    print(f"[{mode}] {len(markers)} marker(s) reconstructed:")
    for m in sorted(markers, key=lambda r: (r.exp_slug, r.run_id)):
        print(
            f"  {m.exp_slug:<28} run={m.run_id}  status={m.status:<5} "
            f"cells={m.n_cells} verified={m.n_verified} "
            f"git={(m.git_sha or '')[:8]:<8} out={m.out_dir}"
        )

    if not args.apply:
        print("\ndry-run: nothing written. Re-run with --apply to UPSERT.")
        return 0

    import psycopg

    written = 0
    with psycopg.connect(get_settings().pg_dsn) as conn:
        for m in markers:
            record_exprun_marker(
                conn,
                run_id=m.run_id,
                exp_slug=m.exp_slug,
                out_dir=m.out_dir,
                n_cells=m.n_cells,
                n_verified=m.n_verified,
                status=m.status,
                mlflow_run_id=None,
                git_sha=m.git_sha,
                started_at=m.started_at,
                completed_at=m.completed_at,
            )
            written += 1
        conn.commit()
    print(f"\napplied: UPSERT {written} marker(s) + flipped soft-linked experiments to done")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
