# CONTAINER_SPEC: conf/agents/text-only-litellm-with-lab.yaml
"""Daily steward morning brief — production entrypoint (EXP-024 / F-047).

Runs the read-only ``lab.bodies.steward`` ONCE and writes the markdown brief to
``analysis/steward/`` (the writable analysis bind-mount) plus stdout. Invoked
in-container by ``scripts/steward_daily_run.sh`` via ``lab_container_run.py`` —
so the lab's flagship deployable body runs inside the SAME gVisor sandbox the
experiments use (ADR-039 compliant; the model has a tool surface, so it is
contained even though every tool is read-only).

``report()`` defaults ``num_ctx`` to 8192 (F-047: the 4096 context ceiling
truncated the brief). This is a single-shot digest, not a sweep — no ExpRun /
labjobs wrapper is warranted.
"""

from __future__ import annotations

import os
import sys
from datetime import UTC, datetime
from pathlib import Path

# The steward's recent_findings tool reads LAB_CODE_ROOT (default
# /data/lab/code) at MODULE IMPORT time. In-container the repo is bind-mounted
# read-only at /lab/code (and /data/lab/code is NOT mounted), so point the
# steward at the in-container path BEFORE importing the body — otherwise
# recent_findings reports "directory not found" (mirrors the EXP-024 driver).
if not os.environ.get("LAB_CODE_ROOT") and Path("/lab/code/docs/findings").is_dir():
    os.environ["LAB_CODE_ROOT"] = "/lab/code"

from lab.bodies.steward import report


def main() -> int:
    try:
        res = report(model="gemma4-12b")
    except Exception as exc:  # infra/model failure — surface, don't hang the timer
        print(f"steward: report() failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1

    brief = (res.get("brief") or "").strip()
    if not brief:
        print("steward: empty brief (model or tool failure)", file=sys.stderr)
        return 1

    stamp = datetime.now(UTC).strftime("%Y-%m-%d")
    out_dir = Path("analysis/steward")
    out_dir.mkdir(parents=True, exist_ok=True)
    doc = f"# Lab morning brief — {stamp}\n\n{brief}\n"
    # Dated file (history) + stable pointer the host wrapper delivers from.
    (out_dir / f"brief-{stamp}.md").write_text(doc, encoding="utf-8")
    (out_dir / "brief-latest.md").write_text(doc, encoding="utf-8")
    print(doc)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
