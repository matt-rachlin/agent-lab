# LABJOBS_EXEMPT: single-shot status query, <1s
# LAB_COMPLETION_EXEMPT: no LLM calls
"""``lab status`` one-stop snapshot.

Pulls together what's running / queued / recently-done across the lab:

- pueue tasks (running + queued + last 3 done)
- labjobs Redis state (filters out stale / TTL'd entries)
- last 8 commits on the current branch
- pending EXPs from ``lab exp list`` (top 5 by priority)
- frontier audit log summary (calls today)

Designed for ``alias ls=lab_status`` aesthetic — terse, dense, no
multi-screen output. The other lab TUIs (``runs``, ``expctl``, ``vram``)
are the deep-dive surfaces; this is the wake-up survey.

Usage:

    python scripts/lab_status.py
    python scripts/lab_status.py --json   # programmatic consumers
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
PUEUE_BIN = "/home/user/.local/bin/pueue"


def _pueue_state() -> dict[str, Any]:
    try:
        out = subprocess.check_output(
            [PUEUE_BIN, "status", "--json"], stderr=subprocess.DEVNULL, timeout=5
        )
        data = json.loads(out)
    except Exception:
        return {"running": [], "queued": [], "recent_done": []}
    tasks = data.get("tasks") or {}
    if isinstance(tasks, dict):
        items = [{"id": int(k), **v} for k, v in tasks.items()]
    else:
        items = [dict(t) for t in tasks]
    running, queued, recent_done = [], [], []
    for t in items:
        st = t.get("status")
        status_key = next(iter(st.keys())) if isinstance(st, dict) else str(st or "")
        cmd_short = str(t.get("command", "")).split("/")[-1][:60]
        entry = {"id": t.get("id"), "cmd": cmd_short, "status": status_key}
        if status_key == "Running":
            running.append(entry)
        elif status_key in ("Queued", "Stashed"):
            queued.append(entry)
        elif status_key in ("Done", "Failed", "Killed"):
            recent_done.append(entry)
    recent_done = recent_done[-5:]
    return {"running": running, "queued": queued, "recent_done": recent_done}


def _labjobs_state() -> list[dict[str, Any]]:
    try:
        import redis

        r = redis.Redis.from_url("redis://127.0.0.1:6379/0", decode_responses=True)
        members = list(r.smembers("labjobs:jobs"))
        out: list[dict[str, Any]] = []
        for m in members:
            h = r.hgetall(f"labjobs:job:{m}")
            if not h.get("label"):
                continue
            out.append(
                {
                    "job_id": m[:8],
                    "label": h.get("label"),
                    "status": h.get("status"),
                    "pid": h.get("pid", ""),
                }
            )
        return sorted(out, key=lambda x: (x["status"] != "running", x["label"]))
    except Exception:
        return []


def _git_recent_commits(n: int = 8) -> list[dict[str, str]]:
    try:
        out = subprocess.check_output(
            ["git", "-C", str(REPO_ROOT), "log", "--oneline", f"-{n}"],
            stderr=subprocess.DEVNULL,
            timeout=5,
        )
        out_str = out.decode(errors="replace").strip()
        lines = out_str.split("\n") if out_str else []
        return [{"sha": line.split()[0], "msg": " ".join(line.split()[1:])[:80]} for line in lines]
    except Exception:
        return []


def _lab_exp_pending() -> list[dict[str, str]]:
    try:
        out = subprocess.check_output(
            [
                "/home/user/lab/code/.venv/bin/lab",
                "exp",
                "list",
                "--status",
                "planned",
                "--limit",
                "5",
            ],
            stderr=subprocess.DEVNULL,
            timeout=10,
        )
        lines = out.decode(errors="replace").strip().split("\n")[:10]
        return [{"line": line[:100]} for line in lines if line.strip()]
    except Exception:
        return []


def _labjobs_health() -> dict[str, Any]:
    """labjobs v2 substrate health (ADR-077): PG registry + Valkey live + daemon.

    Replaces the v1 ghost-TUI/mirror health probe (``scripts/lab_labjobs_health.py``,
    deleted): the durable registry + ``labjobsd`` obsolete the pub/sub-liveness
    split the old check diagnosed. Reports failures/warnings the same shape the
    dashboard renderer expects.
    """
    result: dict[str, Any] = {
        "failures": [],
        "warnings": [],
        "total_jobs": 0,
        "stale_jobs": 0,
    }
    try:
        sys.path.insert(0, str(REPO_ROOT / "packages" / "lab-platform" / "src"))
        sys.path.insert(0, str(REPO_ROOT / "packages" / "lab-core" / "src"))
        from lab.platform.labjobs import _store
        from lab.platform.labjobs._live import Live
    except Exception as exc:
        return {"error": str(exc)}

    try:
        jobs = _store.running_jobs()
        result["total_jobs"] = len(jobs)
        now = datetime.now(UTC)
        stale = sum(
            1 for j in jobs if j.last_hb is None or (now - j.last_hb).total_seconds() > 60.0
        )
        result["stale_jobs"] = stale
        if stale:
            result["warnings"].append(
                f"{stale}/{len(jobs)} running jobs have a stale heartbeat (>60s)"
            )
    except Exception as exc:
        result["failures"].append(f"Postgres (job registry) unreachable: {str(exc)[:80]}")

    if not Live().enabled:
        result["warnings"].append("Valkey live layer down (board degrades to PG-poll, not fatal)")

    try:
        active = subprocess.run(
            ["systemctl", "--user", "is-active", "labjobsd.service"],
            capture_output=True,
            text=True,
            timeout=3,
            check=False,
        ).stdout.strip()
        if active != "active":
            result["failures"].append(
                f"labjobsd not active ({active}) — transitions/callbacks stalled"
            )
    except Exception:
        pass

    return result


def _frontier_audit_summary() -> dict[str, Any]:
    try:
        sys.path.insert(0, str(REPO_ROOT / "packages" / "lab-platform" / "src"))
        from lab.platform.frontier_audit import summarize_audit_log

        return summarize_audit_log()
    except Exception:
        return {"total_calls": 0, "total_cost_usd": 0.0}


def _verifier_stack_health() -> dict[str, str]:
    """Smoke each of the 4 verifier-stack tools. Returns {tool: status}."""
    sys.path.insert(0, str(REPO_ROOT / "packages" / "lab-agent" / "src"))
    health: dict[str, str] = {}
    # 1. Lean
    try:
        from lab.agent.tools.lean_check import lean_check

        r = lean_check(theorem="theorem t : 1 + 1 = 2 := by rfl", proof="", timeout_sec=10)
        health["lean_check"] = "ok" if r.get("verified") else r.get("status", "?")
    except Exception as exc:
        health["lean_check"] = f"error: {type(exc).__name__}"
    # 2. Z3
    try:
        from lab.agent.tools.z3_solve import z3_solve

        r = z3_solve(
            smtlib="(declare-const x Int) (assert (> x 0)) (assert (< x 0)) (check-sat)",
            timeout_sec=5,
        )
        # Unsat is the correct verdict for contradictory constraints
        sat = r.get("sat")
        health["z3_solve"] = "ok" if sat is False else f"sat={sat}"
    except Exception as exc:
        health["z3_solve"] = f"error: {type(exc).__name__}"
    # 3. SymPy
    try:
        from lab.agent.tools.sympy_eval import sympy_eval

        r = sympy_eval("(x-1)*(x+1)", operation="expand")
        health["sympy_eval"] = "ok" if r.get("result") == "x**2 - 1" else "unexpected result"
    except Exception as exc:
        health["sympy_eval"] = f"error: {type(exc).__name__}"
    # 4. Hypothesis
    try:
        from lab.agent.tools.hypothesis_check import hypothesis_check

        r = hypothesis_check(
            function_source="def double(x): return x + x",
            property_body="assert double(x) == 2 * x",
            arg_names="x",
            n_examples=20,
            timeout_sec=5,
        )
        health["hypothesis_check"] = "ok" if r.get("status") == "held" else r.get("status", "?")
    except Exception as exc:
        health["hypothesis_check"] = f"error: {type(exc).__name__}"
    return health


def _render(state: dict[str, Any]) -> str:
    out_lines = []
    out_lines.append(f"=== lab status — {datetime.now(UTC).isoformat(timespec='seconds')} ===")
    out_lines.append("")

    out_lines.append("[pueue]")
    pq = state["pueue"]
    if pq["running"]:
        for t in pq["running"]:
            out_lines.append(f"  RUN  #{t['id']:<4} {t['cmd']}")
    else:
        out_lines.append("  (no running tasks)")
    if pq["queued"]:
        for t in pq["queued"]:
            out_lines.append(f"  QUE  #{t['id']:<4} {t['cmd']}")
    if pq["recent_done"]:
        out_lines.append("  recent:")
        for t in pq["recent_done"]:
            out_lines.append(f"    {t['status']:<6} #{t['id']:<4} {t['cmd']}")
    out_lines.append("")

    out_lines.append("[labjobs]")
    if state["labjobs"]:
        for j in state["labjobs"]:
            pid_str = f" pid={j['pid']}" if j["pid"] else ""
            out_lines.append(f"  {j['status']:<8} {j['label']}{pid_str}")
    else:
        out_lines.append("  (no labjobs registered)")
    out_lines.append("")

    out_lines.append("[recent commits]")
    for c in state["commits"]:
        out_lines.append(f"  {c['sha']}  {c['msg']}")
    out_lines.append("")

    if state["pending_exps"]:
        out_lines.append("[planned EXPs (top 5)]")
        for e in state["pending_exps"]:
            out_lines.append(f"  {e['line']}")
        out_lines.append("")

    fa = state["frontier_audit"]
    out_lines.append(
        f"[frontier] {fa.get('total_calls', 0)} L3 calls logged "
        f"(total ${fa.get('total_cost_usd', 0.0):.4f})"
    )
    out_lines.append("")

    lh = state.get("labjobs_health") or {}
    if not lh.get("error"):
        failures = lh.get("failures") or []
        warnings = lh.get("warnings") or []
        if failures:
            out_lines.append("[labjobs health] ⚠ FAILURES:")
            for f in failures:
                out_lines.append(f"  ✗ {f}")
        elif warnings:
            out_lines.append("[labjobs health] degraded:")
            for w in warnings:
                out_lines.append(f"  ⚠ {w}")
        else:
            out_lines.append(
                f"[labjobs health] ok ({lh.get('total_jobs', 0)} jobs, "
                f"{lh.get('stale_jobs', 0)} stale, "
                f"pubsub: {lh.get('pubsub_counts', {})})"
            )
    out_lines.append("")

    vh = state.get("verifier_health") or {}
    if vh:
        out_lines.append("[verifier stack health]")
        for tool, status in vh.items():
            emoji = "✓" if status == "ok" else "✗"
            out_lines.append(f"  {emoji} {tool:<20} {status}")

    return "\n".join(out_lines)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--json", action="store_true", help="emit JSON instead of plaintext")
    p.add_argument(
        "--skip-verifier",
        action="store_true",
        help="skip the verifier-stack health smoke (~3-5s)",
    )
    args = p.parse_args(argv)
    state = {
        "pueue": _pueue_state(),
        "labjobs": _labjobs_state(),
        "labjobs_health": _labjobs_health(),
        "commits": _git_recent_commits(),
        "pending_exps": _lab_exp_pending(),
        "frontier_audit": _frontier_audit_summary(),
        "verifier_health": _verifier_stack_health() if not args.skip_verifier else {},
    }
    if args.json:
        print(json.dumps(state, indent=2, sort_keys=True))
    else:
        print(_render(state))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
