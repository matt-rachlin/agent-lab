#!/usr/bin/env python3
"""Runtime gate for the daily steward brief (audit X-1 / P1).

Runs between the container's brief write and delivery. Reads the brief (and the
optional tool-results JSON the container now persists), evaluates
``lab.platform.runtime_gate``, and:

- BLOCK (scaffold leak / empty): quarantine — move the brief to
  ``brief-QUARANTINED-<date>.md``, delete ``brief-latest.md`` so the wrapper does
  NOT deliver a corrupted brief, alert via ntfy, exit 2.
- WARN only (tool errors / low grounding): prepend a caveat banner to the brief
  so the operator sees it, exit 0 (deliver).
- clean: exit 0.

Usage: steward_gate.py <brief-latest.md> [--tool-results <json>] [--stamp YYYY-MM-DD]
"""

# LABJOBS_EXEMPT: sub-second post-run check
# LAB_COMPLETION_EXEMPT: tier-0 has no LLM; tier-1 judge is opt-in and local-only
from __future__ import annotations

import argparse
import contextlib
import datetime
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

from lab.platform.runtime_gate import GateResult, evaluate


def _notify(title: str, message: str, *, tags: str = "warning", priority: str = "high") -> None:
    url = os.environ.get("NTFY_URL", "http://127.0.0.1:8090").rstrip("/")
    topic = os.environ.get("NTFY_TOPIC", "lab-alerts")
    token = os.environ.get("NTFY_TOKEN", "")
    headers = {"Title": title, "Priority": priority, "Tags": tags}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(  # fixed loopback ntfy URL
        f"{url}/{topic}", data=message.encode("utf-8"), headers=headers, method="POST"
    )
    with contextlib.suppress(urllib.error.URLError, OSError):
        urllib.request.urlopen(req, timeout=10).close()


def _log_ledger(out_dir: Path, stamp: str, result: GateResult, action: str) -> None:
    rec = {
        "ts": datetime.datetime.now().astimezone().isoformat(),
        "stamp": stamp,
        "action": action,
        "passed": result.passed,
        "blocks": [f"{f.check}:{f.detail}" for f in result.blocks],
        "warns": [f"{f.check}:{f.detail}" for f in result.warns],
        "tier1_ran": result.tier1_ran,
    }
    try:
        with (out_dir / "gate-ledger.jsonl").open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec) + "\n")
    except OSError:
        pass


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("brief", type=Path, help="path to brief-latest.md")
    ap.add_argument("--tool-results", type=Path, default=None, help="tool-results JSON (optional)")
    ap.add_argument("--stamp", default=datetime.date.today().isoformat())
    args = ap.parse_args(argv)

    brief_path: Path = args.brief
    if not brief_path.exists():
        print(f"steward-gate: brief not found: {brief_path}", file=sys.stderr)
        return 1
    brief = brief_path.read_text(encoding="utf-8")
    out_dir = brief_path.parent

    tool_results = None
    if args.tool_results and args.tool_results.exists():
        try:
            tool_results = json.loads(args.tool_results.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            tool_results = None

    # tier-1 judge is opt-in + LOCAL only (D2). Left unwired here by default;
    # steward_daily can pass a local-judge callable in a future iteration. The
    # deterministic tier-0 is the always-on must-have.
    result = evaluate(brief, tool_results=tool_results, judge=None)

    if not result.passed:
        # Quarantine: preserve the corrupted brief for inspection, pull the
        # delivery pointer so the wrapper delivers nothing.
        quarantine = out_dir / f"brief-QUARANTINED-{args.stamp}.md"
        try:
            quarantine.write_text(brief, encoding="utf-8")
            brief_path.unlink(missing_ok=True)
        except OSError as exc:
            print(f"steward-gate: quarantine write failed: {exc}", file=sys.stderr)
        detail = "; ".join(f"{f.check}: {f.detail}" for f in result.blocks)
        _notify(
            f"steward brief QUARANTINED ({args.stamp})",
            f"Runtime gate blocked delivery — {detail}. Brief held at {quarantine.name}.",
            tags="rotating_light",
            priority="high",
        )
        _log_ledger(out_dir, args.stamp, result, "quarantined")
        print(f"steward-gate: QUARANTINED — {detail}", file=sys.stderr)
        return 2

    if result.warns:
        # Deliver with a prepended caveat banner.
        banner = result.banner()
        if banner and not brief.startswith(banner):
            brief_path.write_text(banner + brief, encoding="utf-8")
        _log_ledger(out_dir, args.stamp, result, "delivered-with-warning")
        print(
            "steward-gate: PASS (with " + f"{len(result.warns)} warning(s); banner prepended)",
        )
        return 0

    _log_ledger(out_dir, args.stamp, result, "clean")
    print("steward-gate: clean")
    return 0


if __name__ == "__main__":
    sys.exit(main())
