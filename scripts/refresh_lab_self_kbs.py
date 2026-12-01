# EXP_PERSISTENCE_EXEMPT  # wrapper, not a cell-loop sweep
"""Refresh both lab-self KBs (flat + contextual) under one gpu_lease.

The existing builders (build_lab_self_kb.py + build_lab_self_contextual_kb.py)
don't have gpu_lease integration, so dispatching them straight would
race a running sweep (EXP-046c pueue 297 is the canonical conflict at
the time of authoring). This wrapper:

1. Waits for the GPU to drop below ``threshold_mb`` (default 500 MB,
   tighter than the 2000 default since Ollama's qwen3-embedding:8b-q8_0
   is ~10 GB and we don't want to compete with any in-flight embedder).
2. Runs ``build_lab_self_kb.py``.
3. Runs ``build_lab_self_contextual_kb.py``.

If either builder exits non-zero, the wrapper exits with that code and
the second one is skipped. labjobs progress bar emits two stages.

Usage:

    python scripts/refresh_lab_self_kbs.py [--gpu-timeout-min 3600]
"""

from __future__ import annotations

import argparse
import subprocess
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
PY = REPO_ROOT / ".venv" / "bin" / "python"


def _wait_for_gpu(timeout_sec: int, threshold_mb: int) -> None:
    try:
        from lab.platform.gpu_probe import gpu_busy, wait_for_gpu_free
    except ImportError:
        print("[refresh] gpu_lease unavailable; skipping wait", flush=True)
        return
    if not gpu_busy(threshold_mb=threshold_mb):
        return
    minutes = timeout_sec // 60
    print(
        f"[refresh] GPU busy; waiting up to {minutes} min (threshold={threshold_mb} MB)...",
        flush=True,
    )
    if not wait_for_gpu_free(threshold_mb=threshold_mb, timeout_sec=timeout_sec):
        raise SystemExit(f"GPU still busy after {minutes} min wait; aborting refresh")
    print("[refresh] GPU free; proceeding", flush=True)


def _run_builder(script: str, label: str) -> int:
    print(f"[refresh] === {label} ===", flush=True)
    t0 = time.monotonic()
    rc = subprocess.run(
        [str(PY), str(REPO_ROOT / "scripts" / script)],
        cwd=REPO_ROOT,
        check=False,
    ).returncode
    wall = time.monotonic() - t0
    print(f"[refresh] {label} exited rc={rc} after {wall:.0f}s", flush=True)
    return rc


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "--gpu-timeout-min",
        type=int,
        default=30,
        help="Minutes to wait for GPU to free before aborting (default 30).",
    )
    p.add_argument(
        "--gpu-threshold-mb",
        type=int,
        default=500,
        help="Treat GPU as busy if used memory exceeds this (default 500).",
    )
    args = p.parse_args(argv)

    try:
        from lab.platform.labjobs import Job
    except Exception:
        Job = None  # type: ignore[misc,assignment]

    labjob = Job("lab-self KB refresh (flat + contextual)") if Job is not None else None
    if labjob is not None:
        labjob.__enter__()

    try:
        stages = [
            ("build_lab_self_kb.py", "lab-self (flat)"),
            ("build_lab_self_contextual_kb.py", "lab-self-contextual"),
        ]
        bar = labjob.bar("stage", total=len(stages)) if labjob is not None else None
        _wait_for_gpu(args.gpu_timeout_min * 60, args.gpu_threshold_mb)

        rc = 0
        for idx, (script, label) in enumerate(stages, 1):
            rc = _run_builder(script, label)
            if bar is not None:
                bar.update(idx, message=f"{label} done (rc={rc})")
            if rc != 0:
                return rc
        return rc
    finally:
        if labjob is not None:
            labjob.__exit__(None, None, None)


if __name__ == "__main__":
    raise SystemExit(main())
