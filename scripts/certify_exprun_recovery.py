#!/usr/bin/env python3
# LAB_GATES: exempt=labjobs reason=CPU cert orchestrator; the real driver uses ExpRun
"""Real-path crash-recovery cert for the ExpRun persistence invariant.

The lab's single most load-bearing experiment-integrity claim (CLAUDE.md, ADR on
``ExpRun``): a sweep wrapped in :class:`lab.platform.exp_persistence.ExpRun`
SURVIVES a mid-run kill. Specifically:

1. **incremental persistence** — every ``record_cell`` fsyncs a trace line, so a
   ``pueue kill`` / OOM / power blip after cell *k* leaves cells ``0..k`` on disk;
2. **atomic checkpoint** — the checkpoint JSON is written tmp+rename+fsync, so a
   crash mid-write can never leave a torn/half-parseable file; and
3. **resumability** — a driver can scan the durable trace and continue from where
   it died without losing or silently redoing the flushed cells.

Nothing asserted this end-to-end. This cert proves it on the REAL path: it runs a
genuine ``ExpRun``-wrapped driver as a subprocess, lets it flush >=2 cells, sends a
real ``SIGKILL`` (not a clean exit) while it stalls mid-sweep, then asserts on the
real on-disk observables — the flushed cells survived, the checkpoint parses, and a
resumed run completes the remainder exactly once.

Falsifiability is built in two ways:

* an in-driver NEGATIVE CONTROL — the same kill against a ``--broken`` driver that
  buffers cells in memory instead of flushing per cell LOSES every "processed" cell
  (proves the environment could show the failure; standard #4);
* :func:`certify` with ``simulate_regression=True`` runs the healthy path itself on
  the broken driver, so the cert's key check flips to False and ``passed`` is False
  — the pytest asserts exactly that (standard #3). The buffered driver is the real
  regression this invariant exists to prevent.

Usage:
    python scripts/certify_exprun_recovery.py            # run the cert, write artifact
    python scripts/certify_exprun_recovery.py driver ... # internal subprocess entry
"""

from __future__ import annotations

import argparse
import json
import os
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
ARTIFACT = REPO_ROOT / "analysis" / "exprun-recovery-cert.json"

#: How long a stalled driver sleeps waiting to be SIGKILLed. Large — the parent
#: kills it the instant it sees the STALLED marker, so this is just an upper bound
#: that must comfortably exceed the parent's poll timeout.
_STALL_SECONDS = 300
_STALLED_MARKER = "STALLED"
_TOTAL_CELLS = 5
_STALL_CELL = 2  # driver flushes cells 0,1 then stalls before cell 2

_EXP_SLUG = "CERT-EXPRUN-RECOVERY"


# ----------------------------------------------------------------------------
# The driver under test — a genuine ExpRun-wrapped, no-GPU cell loop.
# ----------------------------------------------------------------------------


def _recorded_cell_ids(out_dir: Path) -> list[int]:
    """Every ``cell_id`` durably present across ALL trace files in ``out_dir``.

    This is the real anti-amnesia surface: the append-only, per-cell-fsync'd
    ``trace-*.jsonl``. A resumed run has its own ``run_id`` (hence its own trace
    file), so recovery reads the UNION over every trace file. Duplicates are kept
    (not deduped) so a caller can detect a silently-redone cell.
    """
    ids: list[int] = []
    for trace in sorted(out_dir.glob("trace-*.jsonl")):
        for line in trace.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                rec = json.loads(line)
            except ValueError:
                continue
            if rec.get("_event") in {"run_start", "run_end"}:
                continue
            cid = rec.get("cell_id")
            if isinstance(cid, int):
                ids.append(cid)
    return ids


def run_driver(*, out_dir: Path, total: int, stall_cell: int | None, broken: bool) -> None:
    """A trivial CPU-only sweep wrapped in the REAL :class:`ExpRun`.

    Resumable by construction: it scans prior trace files and skips cells already
    on disk, so re-invoking it after a kill continues from the durable frontier.

    ``broken=True`` is the negative control: cells are buffered in memory and only
    handed to ``record_cell`` after the whole loop finishes, so a mid-sweep kill
    loses every buffered cell — the exact regression the invariant forbids.
    """
    from lab.platform.exp_persistence import ExpRun

    out_dir.mkdir(parents=True, exist_ok=True)
    done = set(_recorded_cell_ids(out_dir))

    with ExpRun(
        exp_slug=_EXP_SLUG,
        out_dir=out_dir,
        run_label="crash-recovery cert driver",
        params={"total": total, "broken": broken},
        checkpoint_every=1,  # checkpoint after every cell so the anchor tracks the trace
        # Contain MLflow's local file store inside the ephemeral work dir so the
        # cert never touches the real tracking server or litters a cwd mlruns/.
        mlflow_tracking_uri=str(out_dir / "mlruns"),
    ) as run:
        buffer: list[dict[str, Any]] = []
        for i in range(total):
            if i in done:
                continue
            if stall_cell is not None and i == stall_cell:
                # Announce the stall AFTER cells < stall_cell are durably flushed,
                # then sleep so the parent can land a real SIGKILL here.
                (out_dir / _STALLED_MARKER).write_text(str(i), encoding="utf-8")
                time.sleep(_STALL_SECONDS)
            cell = {
                "task_slug": f"cell-{i}",
                "cell_id": i,
                "seed": 0,
                "verified": True,
                "status": "ok",
                "value": i * i,
            }
            if broken:
                buffer.append(cell)  # BUG: in-memory only — lost on a mid-run kill
            else:
                run.record_cell(cell)  # real path: fsync'd trace line + atomic checkpoint
        # A broken driver only persists anything if it reaches this clean exit.
        for cell in buffer:
            run.record_cell(cell)
        run.write_final({"completed": True, "total": total})


# ----------------------------------------------------------------------------
# Orchestration — spawn, kill, assert, resume, and the negative control.
# ----------------------------------------------------------------------------


def _spawn_driver(
    *, out_dir: Path, total: int, stall_cell: int | None, broken: bool
) -> subprocess.Popen[str]:
    argv = [
        sys.executable,
        str(Path(__file__).resolve()),
        "driver",
        "--out-dir",
        str(out_dir),
        "--total",
        str(total),
    ]
    if stall_cell is not None:
        argv += ["--stall-cell", str(stall_cell)]
    if broken:
        argv.append("--broken")
    # Inherit the environment (PYTHONPATH → the worktree's packages; LAB_OFFLINE_TESTS
    # → labjobs stays out of production) so the child imports the code under test.
    return subprocess.Popen(argv, cwd=REPO_ROOT, text=True, env=os.environ.copy())


def _wait_until(pred: Any, *, timeout: float, poll: float = 0.05) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if pred():
            return True
        time.sleep(poll)
    return bool(pred())


def _latest_checkpoint(out_dir: Path) -> dict[str, Any] | None:
    ckpts = sorted(out_dir.glob("checkpoint-*.json"), key=lambda p: p.stat().st_mtime)
    if not ckpts:
        return None
    try:
        doc = json.loads(ckpts[-1].read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return doc if isinstance(doc, dict) else None


def _kill_after_stall(proc: subprocess.Popen[str], out_dir: Path, *, timeout: float) -> bool:
    """Wait for the driver to reach its mid-sweep stall, then SIGKILL it.

    The STALLED marker is the correct stall signal for BOTH the healthy and the
    broken driver: it is written only after every cell < ``stall_cell`` has been
    handled, so by the time it appears the healthy driver has durably flushed those
    cells (and the broken one has buffered them). Returns True iff the process was
    actually killed by SIGKILL mid-run.
    """
    stalled = _wait_until((out_dir / _STALLED_MARKER).exists, timeout=timeout)
    if not stalled:
        # The driver never reached the stall (e.g. it crashed on import). Reap it so
        # we never leak a still-sleeping child, and report the miss.
        with_suppress_wait(proc)
        return False
    proc.send_signal(signal.SIGKILL)
    try:
        proc.wait(timeout=15)
    except subprocess.TimeoutExpired:
        return False
    return proc.returncode == -signal.SIGKILL


def certify(workdir: Path, *, simulate_regression: bool = False) -> dict[str, Any]:
    """Run the crash-recovery cert. Returns ``{"passed", "checks", "detail"}``.

    With ``simulate_regression=True`` the healthy path is run against the BROKEN
    (buffered) driver, so the survival/resume checks fail and ``passed`` is False —
    the proof that this cert goes red on the exact regression it guards.
    """
    checks: dict[str, bool] = {}
    detail: dict[str, Any] = {}

    # --- Positive path: a real ExpRun driver survives a SIGKILL and resumes. -----
    healthy_dir = workdir / "healthy"
    healthy_dir.mkdir(parents=True, exist_ok=True)
    proc = _spawn_driver(
        out_dir=healthy_dir, total=_TOTAL_CELLS, stall_cell=_STALL_CELL, broken=simulate_regression
    )
    killed = _kill_after_stall(proc, healthy_dir, timeout=60)
    checks["killed_by_sigkill_midrun"] = killed

    survivors = sorted(_recorded_cell_ids(healthy_dir))
    detail["survivors_after_kill"] = survivors
    # (1) incremental persistence: the cells flushed before the kill are on disk.
    checks["flushed_cells_survived_kill"] = survivors == [0, 1]

    # (2) atomic checkpoint: the last checkpoint parses cleanly and is consistent.
    ckpt = _latest_checkpoint(healthy_dir)
    checks["checkpoint_parseable"] = ckpt is not None
    checks["checkpoint_reflects_flushed_cells"] = bool(
        ckpt is not None
        and ckpt.get("n_cells") == 2
        and isinstance(ckpt.get("cells"), list)
        and len(ckpt["cells"]) == 2
    )
    detail["checkpoint_n_cells"] = None if ckpt is None else ckpt.get("n_cells")

    # (3) resume: re-run the driver; it must complete cells 2..4 without redoing 0,1.
    resume_completed = False
    resume_no_redo = False
    resume_result = False
    if killed and survivors == [0, 1]:
        resume = _spawn_driver(
            out_dir=healthy_dir, total=_TOTAL_CELLS, stall_cell=None, broken=False
        )
        try:
            resume.wait(timeout=90)
        except subprocess.TimeoutExpired:
            resume.send_signal(signal.SIGKILL)
        final_ids = _recorded_cell_ids(healthy_dir)
        detail["cells_after_resume"] = sorted(final_ids)
        resume_completed = sorted(set(final_ids)) == [0, 1, 2, 3, 4]
        resume_no_redo = len(final_ids) == len(set(final_ids)) == 5  # each cell exactly once
        result_path = healthy_dir / "result.json"
        if result_path.is_file():
            try:
                resume_result = bool(json.loads(result_path.read_text())["completed"])
            except (OSError, ValueError, KeyError):
                resume_result = False
    checks["resume_completed_all_cells"] = resume_completed
    checks["resume_did_not_redo_flushed_cells"] = resume_no_redo
    checks["resume_wrote_final_result"] = resume_result

    # --- Negative control: the SAME kill against a BUFFERED driver loses cells. --
    # Proves the environment could have shown the failure (standard #4). Skipped in
    # the simulate_regression run, which is itself the buffered failure.
    if not simulate_regression:
        broken_dir = workdir / "broken_control"
        broken_dir.mkdir(parents=True, exist_ok=True)
        bproc = _spawn_driver(
            out_dir=broken_dir, total=_TOTAL_CELLS, stall_cell=_STALL_CELL, broken=True
        )
        # The broken driver still writes the STALLED marker; wait on that alone
        # (it flushes zero cells, so the cell-count predicate would never pass).
        _wait_until((broken_dir / _STALLED_MARKER).exists, timeout=60)
        bproc.send_signal(signal.SIGKILL)
        with_suppress_wait(bproc)
        broken_survivors = sorted(_recorded_cell_ids(broken_dir))
        detail["broken_control_survivors"] = broken_survivors
        # The control is only meaningful if it truly buffered (0 cells survived) — a
        # buffered driver that somehow persisted would make the cert vacuous.
        checks["negative_control_buffered_driver_loses_cells"] = broken_survivors == []

    passed = all(checks.values())
    return {"passed": passed, "checks": checks, "detail": detail}


def with_suppress_wait(proc: subprocess.Popen[str]) -> None:
    try:
        proc.wait(timeout=15)
    except subprocess.TimeoutExpired:
        proc.send_signal(signal.SIGKILL)


def _main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="cmd")

    d = sub.add_parser("driver", help="internal subprocess entry: the ExpRun driver")
    d.add_argument("--out-dir", type=Path, required=True)
    d.add_argument("--total", type=int, default=_TOTAL_CELLS)
    d.add_argument("--stall-cell", type=int, default=None)
    d.add_argument("--broken", action="store_true")

    args = parser.parse_args(argv)

    if args.cmd == "driver":
        run_driver(
            out_dir=args.out_dir,
            total=args.total,
            stall_cell=args.stall_cell,
            broken=args.broken,
        )
        return 0

    # Default: run the cert in an ephemeral work dir and write the durable artifact.
    with tempfile.TemporaryDirectory(prefix="exprun-cert-") as tmp:
        verdict = certify(Path(tmp))
    ARTIFACT.parent.mkdir(parents=True, exist_ok=True)
    ARTIFACT.write_text(json.dumps(verdict, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(verdict, indent=2, sort_keys=True))
    return 0 if verdict["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(_main())
