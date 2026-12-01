#!/usr/bin/env python3
# LAB_GATES: exempt=labjobs reason=durability cert; short valkey restart probe, no model/GPU
# EXP_PERSISTENCE_EXEMPT  # durability cert, not an experiment sweep
"""Memory-recovery cert — AgentMemory TTL-backed session recovery across a REAL
backend restart (the CF-08 pattern; analysis/layers-to-shipped-2026-07-16/cf08-memory-cert.md).

The claim (ADR-043, ``lab.platform.agent_memory``): the session-scoped todo tier
is durable across a body process restart because it lives in Valkey with the
session TTL — a crashed-and-restarted body recovers its todos. This cert proves it
against a **real restart of a real ``valkey-server``** (not a fresh client against
a still-running server): the backend process is actually killed and brought back on
the same port + data dir, and a fresh ``AgentMemory`` recovers the todos with the
TTL still intact.

Real observable (not a proxy):
  * the live session key ``agent_mem:<body>:<session>`` carries a real TTL in
    ``(0, SESSION_TTL_SECONDS]`` while the backend is up;
  * after the backend is KILLED and RESTARTED (a genuinely new PID), a fresh
    ``AgentMemory`` reads the todos + statuses back and the TTL survived.

FALSIFIABLE / NEGATIVE CONTROL: a session whose todos were written with the Valkey
tier DOWN (in-process fallback only) does NOT recover across the same restart — the
fresh ``AgentMemory`` reads ``None``. That proves recovery genuinely depends on the
durable session tier: if AgentMemory stopped mirroring to Valkey (the exact
regression), the recovery check would flip to False. The restart itself is proven
real by asserting the post-restart PID differs from the pre-restart PID (positive
control that the backend truly went away and came back).

Fail-closed: if no ``valkey-server`` binary exists, or the isolated server fails to
start, the cert result is ``passed=False, ran=False`` with a clear error — NEVER a
silent skip (guide req #5).

Safety: NEVER the shared host Valkey (:6379) or the lab-valkey container. Starts its
own throwaway ``valkey-server`` (AOF-persistent, ``appendfsync always`` so the write
survives the kill) on an ephemeral port in a temp dir, and kills it on exit.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import shutil
import socket
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
ARTIFACT = REPO_ROOT / "analysis" / "memory-recovery-cert.json"

_VALKEY_BIN = shutil.which("valkey-server") or shutil.which("redis-server")


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _start_valkey(port: int, workdir: str) -> subprocess.Popen[bytes]:
    """Start an AOF-persistent, no-auth valkey-server so writes survive a restart.

    ``appendfsync always`` fsyncs each write before the reply, so the mirrored
    session key + its TTL are on disk even if the process is hard-killed.
    """
    assert _VALKEY_BIN is not None
    return subprocess.Popen(
        [
            _VALKEY_BIN,
            "--port",
            str(port),
            "--dir",
            workdir,
            "--appendonly",
            "yes",
            "--appendfsync",
            "always",
            "--save",
            "",
            "--daemonize",
            "no",
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def _wait_ready(port: int, timeout: float = 10.0) -> Any:
    import redis

    client = redis.Redis(host="127.0.0.1", port=port, db=0, socket_timeout=2.0)
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            if client.ping():
                return client
        except Exception:
            time.sleep(0.1)
    raise RuntimeError(f"valkey-server on :{port} did not become ready within {timeout}s")


def _stop(proc: subprocess.Popen[bytes]) -> None:
    proc.terminate()
    with contextlib.suppress(subprocess.TimeoutExpired):
        proc.wait(timeout=5)
    if proc.poll() is None:
        proc.kill()
        with contextlib.suppress(subprocess.TimeoutExpired):
            proc.wait(timeout=5)


def run_cert() -> dict[str, Any]:
    if _VALKEY_BIN is None:
        return {
            "passed": False,
            "ran": False,
            "error": "no valkey-server/redis-server binary — cannot run the restart cert",
            "checks": {},
        }

    from lab.platform.agent_memory import SESSION_TTL_SECONDS, AgentMemory

    port = _free_port()
    workdir = tempfile.mkdtemp(prefix="memrecover-valkey-")
    mem_root = tempfile.mkdtemp(prefix="memrecover-fsroot-")
    os.environ["AGENT_MEMORY_ROOT"] = mem_root

    body, session = "cert", "recover-sess"
    neg_body, neg_session = "cert", "no-mirror-sess"
    detail: dict[str, Any] = {"port": port}
    proc: subprocess.Popen[bytes] | None = None

    try:
        # ---- 1. backend UP: write todos through the real session tier ----
        proc = _start_valkey(port, workdir)
        client = _wait_ready(port)
        pid_before = proc.pid

        m1 = AgentMemory(body=body, session_id=session)
        m1._redis = client
        m1._redis_attempted = True
        m1.update_todo("prove the lemma", status="in_progress")
        m1.update_todo("write the finding", status="open")

        key = f"agent_mem:{body}:{session}"
        live_exists = bool(client.exists(key))
        ttl_before = int(client.ttl(key))
        detail["ttl_before"] = ttl_before

        # NEGATIVE CONTROL: a session written with the tier DOWN (no client) —
        # goes only to the in-process fallback, nothing durable.
        m_neg = AgentMemory(body=neg_body, session_id=neg_session)
        m_neg._redis = None
        m_neg._redis_attempted = True  # skip the localhost:6379 auto-connect
        m_neg.update_todo("i will be lost", status="open")
        neg_key = f"agent_mem:{neg_body}:{neg_session}"
        neg_live_exists = bool(client.exists(neg_key))

        # ---- 2. REAL restart: kill the backend, bring it back same port+dir ----
        _stop(proc)
        # confirm the backend is genuinely down between kill and restart
        import redis

        down_confirmed = False
        try:
            redis.Redis(host="127.0.0.1", port=port, socket_timeout=1).ping()
        except Exception:
            down_confirmed = True
        detail["down_confirmed_between_restart"] = down_confirmed

        proc = _start_valkey(port, workdir)
        client2 = _wait_ready(port)
        pid_after = proc.pid
        detail["pid_before"], detail["pid_after"] = pid_before, pid_after

        # ---- 3. fresh AgentMemory recovers across the restart ----
        m2 = AgentMemory(body=body, session_id=session)
        m2._redis = client2
        m2._redis_attempted = True
        recovered = m2._load_session_todos()
        rec_items = {t.item for t in (recovered or [])}
        rec_status = {t.item: t.status for t in (recovered or [])}
        ttl_after = int(client2.ttl(key))
        detail["ttl_after"] = ttl_after

        # negative control after restart: the non-mirrored session recovers nothing
        m_neg2 = AgentMemory(body=neg_body, session_id=neg_session)
        m_neg2._redis = client2
        m_neg2._redis_attempted = True
        neg_recovered = m_neg2._load_session_todos()

        checks: dict[str, bool] = {
            "session_key_has_bounded_ttl": live_exists and 0 < ttl_before <= SESSION_TTL_SECONDS,
            "real_restart_new_pid": pid_before != pid_after and down_confirmed,
            "recovered_across_restart": rec_items == {"prove the lemma", "write the finding"},
            "statuses_preserved": rec_status
            == {"prove the lemma": "in_progress", "write the finding": "open"},
            "ttl_survived_restart": ttl_after > 0,
            # falsifiability / negative control: recovery REQUIRES the durable tier
            "negative_control_not_durable_without_mirror": (not neg_live_exists)
            and neg_recovered is None,
        }
        return {
            "passed": all(checks.values()),
            "ran": True,
            "checks": checks,
            "detail": detail,
            "session_ttl_seconds": SESSION_TTL_SECONDS,
        }
    except Exception as exc:
        return {"passed": False, "ran": False, "error": repr(exc), "checks": {}, "detail": detail}
    finally:
        if proc is not None:
            _stop(proc)
        shutil.rmtree(workdir, ignore_errors=True)
        shutil.rmtree(mem_root, ignore_errors=True)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", type=Path, default=ARTIFACT)
    args = ap.parse_args(argv)

    report = run_cert()
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=2, sort_keys=True))

    print(f"memory-recovery cert (valkey_bin={_VALKEY_BIN}):")
    if not report.get("ran", False):
        print(f"  DID NOT RUN — {report.get('error')}")
    for name, ok in report.get("checks", {}).items():
        print(f"  [{'PASS' if ok else 'FAIL'}] {name}")
    print(f"  => {'PASS' if report.get('passed') else 'FAIL'} (artifact={args.out})")
    return 0 if report.get("passed") else 1


if __name__ == "__main__":
    raise SystemExit(main())
