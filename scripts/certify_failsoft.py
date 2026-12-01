#!/usr/bin/env python3
# LAB_GATES: exempt=labjobs reason=durability cert; short valkey chaos probes, no model/GPU
# EXP_PERSISTENCE_EXEMPT  # durability cert, not an experiment sweep
"""Fail-soft chaos cert — the lab's "durable + fail-soft live layer" claim.

The claim (ADR-077 labjobs, the approval broker, agent_memory's session tier):
each ``lab.platform`` client that speaks to Valkey treats it as a **best-effort
live accelerator**, never a hard dependency. When Valkey is DOWN the operation
must DEGRADE gracefully — return/fall back within a bounded time — instead of
raising to the caller or hanging.

This cert exercises the REAL client code (never a stub) with the backend pointed
at a DOWN endpoint (a port with nothing listening) and asserts, for each of three
lab.platform Valkey surfaces:

  * ``labjobs._live.Live``      — the job-board live layer (ADR-077)
  * ``approvals.BrokerApprover``— the human-in-the-loop wake fast-path
  * ``agent_memory.AgentMemory``— the session-scoped todo tier

that every op **completes without raising and without hanging** (each call is
run under a hard watchdog: a hang is a FAIL, not an infinite wait).

POSITIVE CONTROL (guide req #4): the same op is run against an **UP** isolated
``valkey-server`` this cert starts + kills itself, and asserted to actually do
work (a real round-trip). That proves the DOWN-path's empty/None result is
genuine degradation, not a dead no-op that would "pass" against anything.

FALSIFIABLE (guide req #3): the *raw* redis op against the same DOWN endpoint is
probed and asserted to RAISE within the bound — that is the exact regression
(fail-soft removed) the cert guards, and the driver records
``raw_down_path_raises=True``. The bounded-no-raise checker is proven to flip to
False on a raising op by ``packages/lab-platform/tests/test_failsoft_cert.py``.

Fail-closed: if the ``valkey-server`` binary is absent (no positive control
possible) the cert FAILS (``passed=False``, ``ran=False``) — never a silent skip.

Safety: this NEVER touches the shared host Valkey (:6379) or the lab-valkey
container. It starts its own throwaway ``valkey-server`` on an ephemeral port in a
temp dir and kills it, and points the client env at that instance (UP) or at a
guaranteed-unbound ephemeral port (DOWN).
"""

from __future__ import annotations

import argparse
import contextlib
import dataclasses
import json
import os
import shutil
import socket
import subprocess
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
ARTIFACT = REPO_ROOT / "analysis" / "failsoft-cert.json"

# A generous per-call watchdog: fail-soft paths degrade in well under a second
# (immediate ECONNREFUSED, or a single ~1s poll fallback). Anything past this is a
# hang, which is the failure mode the cert exists to catch.
_WATCHDOG_S = 8.0

_VALKEY_BIN = shutil.which("valkey-server") or shutil.which("redis-server")


# --------------------------------------------------------------------------- #
# Bounded execution — a hang is an observable FAIL, never an infinite wait.
# --------------------------------------------------------------------------- #
@dataclasses.dataclass
class Bounded:
    """Outcome of running a callable under a hard watchdog."""

    completed: bool  # returned within the watchdog window (no hang)
    raised: bool  # raised an exception
    elapsed: float
    error: str | None = None
    value: Any = None

    @property
    def graceful(self) -> bool:
        """Fail-soft success: finished in time AND did not raise."""
        return self.completed and not self.raised


def run_bounded(fn: Any, timeout: float = _WATCHDOG_S) -> Bounded:
    """Run ``fn()`` in a daemon thread; a watchdog turns a hang into a FAIL."""
    box: dict[str, Any] = {}

    def _target() -> None:
        t0 = time.monotonic()
        try:
            box["value"] = fn()
        except BaseException as exc:  # a raise IS the observable this cert asserts on
            box["error"] = repr(exc)
        finally:
            box["elapsed"] = time.monotonic() - t0

    th = threading.Thread(target=_target, daemon=True)
    started = time.monotonic()
    th.start()
    th.join(timeout)
    if th.is_alive():
        return Bounded(
            completed=False,
            raised=False,
            elapsed=time.monotonic() - started,
            error=f"HANG: did not return within {timeout}s",
        )
    err = box.get("error")
    return Bounded(
        completed=True,
        raised=err is not None,
        elapsed=float(box.get("elapsed", 0.0)),
        error=err,
        value=box.get("value"),
    )


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _down_port() -> int:
    """An ephemeral port that is bound-then-released, so a connect gets a prompt
    ECONNREFUSED (nothing listening) — the DOWN endpoint."""
    return _free_port()


@contextlib.contextmanager
def isolated_valkey() -> Any:
    """Start a throwaway ``valkey-server`` (no auth) on an ephemeral port; kill it
    on exit. NEVER the shared :6379 instance."""
    assert _VALKEY_BIN is not None
    import redis

    port = _free_port()
    workdir = tempfile.mkdtemp(prefix="failsoft-valkey-")
    proc = subprocess.Popen(
        [
            _VALKEY_BIN,
            "--port",
            str(port),
            "--save",
            "",
            "--appendonly",
            "no",
            "--dir",
            workdir,
            "--daemonize",
            "no",
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    client = redis.Redis(host="127.0.0.1", port=port, db=0, socket_timeout=2.0)
    try:
        deadline = time.time() + 10
        while time.time() < deadline:
            try:
                if client.ping():
                    break
            except Exception:
                time.sleep(0.1)
        else:
            raise RuntimeError("isolated valkey-server did not become ready within 10s")
        yield {"port": port, "url": f"redis://127.0.0.1:{port}/0", "client": client}
    finally:
        with contextlib.suppress(Exception):
            client.shutdown(nosave=True)
        proc.terminate()
        with contextlib.suppress(subprocess.TimeoutExpired):
            proc.wait(timeout=5)
        if proc.poll() is None:
            proc.kill()
        shutil.rmtree(workdir, ignore_errors=True)


# --------------------------------------------------------------------------- #
# Probe 1 — labjobs live layer (ADR-077)
# --------------------------------------------------------------------------- #
def probe_labjobs_down(down_url: str) -> dict[str, Any]:
    """The Live client, constructed against a DOWN Valkey, must degrade: disabled,
    all writes no-op (None), all reads return their empty default — never raise."""
    from lab.platform.labjobs._live import Live

    os.environ["LABJOBS_REDIS_URL"] = down_url

    def _exercise() -> dict[str, Any]:
        live = Live()  # pings once at construction; a down endpoint disables it
        # writes: must return None (no-op) not raise
        live.publish("labjobs:events", {"kind": "cert", "n": 1})
        live.hset("labjobs:job:cert", {"state": "running"}, ttl=60)
        live.sadd("labjobs:active", "cert")
        live.rpush_capped("labjobs:log:cert", "line", cap=10, ttl=60)
        # reads: must return the empty default
        return {
            "enabled": live.enabled,
            "hgetall": live.hgetall("labjobs:job:cert"),
            "exists": live.exists("labjobs:job:cert"),
            "smembers": list(live.smembers("labjobs:active")),
            "lrange": live.lrange("labjobs:log:cert", 0, -1),
            "tui_alive": live.tui_alive(),
        }

    b = run_bounded(_exercise)
    ok = b.graceful and isinstance(b.value, dict)
    v = b.value if isinstance(b.value, dict) else {}
    return {
        "graceful_no_raise_no_hang": ok,
        "degraded_disabled": ok and v.get("enabled") is False,
        "reads_empty_default": ok
        and v.get("hgetall") == {}
        and v.get("exists") is False
        and v.get("smembers") == []
        and v.get("lrange") == []
        and v.get("tui_alive") is False,
        "elapsed_s": round(b.elapsed, 4),
        "error": b.error,
    }


def probe_labjobs_up(up: dict[str, Any]) -> dict[str, Any]:
    """POSITIVE CONTROL: with Valkey UP the same client actually round-trips a
    write — proving the DOWN empties above are degradation, not a dead no-op."""
    from lab.platform.labjobs._live import Live

    os.environ["LABJOBS_REDIS_URL"] = up["url"]
    key = "labjobs:job:cert-positive"

    def _exercise() -> dict[str, Any]:
        live = Live()
        live.hset(key, {"state": "running", "title": "cert"}, ttl=60)
        return {"enabled": live.enabled, "roundtrip": live.hgetall(key)}

    b = run_bounded(_exercise)
    v = b.value if isinstance(b.value, dict) else {}
    round_ok = v.get("roundtrip", {}).get("state") == "running"
    with contextlib.suppress(Exception):
        up["client"].delete(key)
    return {
        "up_enabled": b.graceful and v.get("enabled") is True,
        "up_write_read_roundtrip": b.graceful and round_ok,
        "elapsed_s": round(b.elapsed, 4),
        "error": b.error,
    }


# --------------------------------------------------------------------------- #
# Probe 2 — approvals wake fast-path
# --------------------------------------------------------------------------- #
def probe_approvals_down(down_url: str) -> dict[str, Any]:
    """The Valkey wake path (``_publish_pending`` + ``_wait_wake``) is a latency
    optimization; the PG poll loop is authoritative. With Valkey DOWN both must
    return (the wake falling back to a bounded sleep) — never raise, never hang."""
    from lab.platform.approvals import BrokerApprover

    os.environ["LAB_REDIS_URL"] = down_url
    os.environ.pop("LABJOBS_REDIS_URL", None)
    broker = BrokerApprover(run_ref="cert")

    pub = run_bounded(lambda: broker._publish_pending(1))  # best-effort nudge
    wake = run_bounded(lambda: broker._wait_wake(1))  # falls back to a ~1s sleep
    return {
        "publish_graceful_no_raise_no_hang": pub.graceful,
        "wait_wake_graceful_no_raise_no_hang": wake.graceful,
        "publish_elapsed_s": round(pub.elapsed, 4),
        "wait_wake_elapsed_s": round(wake.elapsed, 4),
        "error": pub.error or wake.error,
    }


def probe_approvals_up(up: dict[str, Any]) -> dict[str, Any]:
    """POSITIVE CONTROL: with Valkey UP and a wake key already pushed, ``_wait_wake``
    consumes it via BLPOP and returns fast (< the 1s poll fallback) — proving the
    wake path really reads Valkey, so the DOWN fallback is genuine degradation."""
    from lab.platform.approvals import BrokerApprover, _wake_key

    os.environ["LAB_REDIS_URL"] = up["url"]
    os.environ.pop("LABJOBS_REDIS_URL", None)
    rid = 4242
    up["client"].rpush(_wake_key(rid), "approved")
    broker = BrokerApprover(run_ref="cert")

    wake = run_bounded(lambda: broker._wait_wake(rid))
    remaining = up["client"].llen(_wake_key(rid))
    with contextlib.suppress(Exception):
        up["client"].delete(_wake_key(rid))
    return {
        "up_wake_consumed_key": wake.graceful and remaining == 0,
        # BLPOP-woke returns well under the 1s poll fallback; a no-op sleep would not.
        "up_wake_fast_path": wake.graceful and wake.elapsed < 0.9,
        "elapsed_s": round(wake.elapsed, 4),
        "error": wake.error,
    }


# --------------------------------------------------------------------------- #
# Probe 3 — agent_memory session tier
# --------------------------------------------------------------------------- #
def probe_agent_memory_down(down_host: str, down_port: int) -> dict[str, Any]:
    """AgentMemory's session tier mirrors todos to Valkey but MUST soft-degrade to
    the in-process fallback when the write/read raises — the todo stays usable."""
    import redis
    from redis.backoff import NoBackoff
    from redis.retry import Retry

    from lab.platform.agent_memory import AgentMemory

    def _exercise() -> dict[str, Any]:
        m = AgentMemory(body="cert", session_id="down-sess")
        # Inject a REAL client pointed at the DOWN endpoint. Short timeouts + no
        # redis-py retry backoff = a realistic "unreachable backend" client that
        # fails promptly; every op raises internally and agent_memory catches it.
        m._redis = redis.Redis(
            host=down_host,
            port=down_port,
            db=0,
            socket_timeout=0.5,
            socket_connect_timeout=0.5,
            retry=Retry(NoBackoff(), 0),
        )
        m._redis_attempted = True
        m.update_todo("survive the outage", status="in_progress")  # mirror raises -> fallback
        recovered = m._load_session_todos()  # get raises -> fallback dict
        return {
            "items": [t.item for t in (recovered or [])],
            "statuses": [t.status for t in (recovered or [])],
        }

    b = run_bounded(_exercise)
    v = b.value if isinstance(b.value, dict) else {}
    return {
        "graceful_no_raise_no_hang": b.graceful,
        "fallback_recovers_todo": b.graceful
        and v.get("items") == ["survive the outage"]
        and v.get("statuses") == ["in_progress"],
        "elapsed_s": round(b.elapsed, 4),
        "error": b.error,
    }


def probe_agent_memory_up(up: dict[str, Any]) -> dict[str, Any]:
    """POSITIVE CONTROL: with Valkey UP the mirror is real — a fresh AgentMemory
    (a "restarted" process) recovers the todo from the live session key."""
    from lab.platform.agent_memory import AgentMemory

    body, session = "cert", "up-sess"

    def _exercise() -> dict[str, Any]:
        m1 = AgentMemory(body=body, session_id=session)
        m1._redis = up["client"]
        m1._redis_attempted = True
        m1.update_todo("mirror me", status="open")
        key = m1._redis_key()
        live_present = bool(up["client"].exists(key))
        # "restart": a brand-new object against the same live server recovers it
        m2 = AgentMemory(body=body, session_id=session)
        m2._redis = up["client"]
        m2._redis_attempted = True
        recovered = m2._load_session_todos()
        return {"live_present": live_present, "items": [t.item for t in (recovered or [])]}

    b = run_bounded(_exercise)
    v = b.value if isinstance(b.value, dict) else {}
    with contextlib.suppress(Exception):
        up["client"].delete(f"agent_mem:{body}:{session}")
    return {
        "up_live_key_written": b.graceful and v.get("live_present") is True,
        "up_recovers_across_restart": b.graceful and v.get("items") == ["mirror me"],
        "elapsed_s": round(b.elapsed, 4),
        "error": b.error,
    }


# --------------------------------------------------------------------------- #
# Falsifiability — the raw op against the DOWN endpoint DOES raise (bounded).
# --------------------------------------------------------------------------- #
def probe_raw_down_raises(down_url: str) -> dict[str, Any]:
    """The exact regression fail-soft guards: a *raw* redis op against the DOWN
    endpoint raises within the bound. Establishes the DOWN endpoint is really
    broken (so the graceful lab-client results above are genuine fail-soft, not a
    dead environment) and pins the baseline the ``Bounded.graceful`` checker
    discriminates against."""
    import redis

    def _raw() -> Any:
        return redis.Redis.from_url(down_url, socket_timeout=2).ping()

    b = run_bounded(_raw)
    return {
        # completed within bound (no hang) AND raised — that is the guarded failure.
        "raw_down_path_raises": b.completed and b.raised,
        "elapsed_s": round(b.elapsed, 4),
        "error": b.error,
    }


def run_cert() -> dict[str, Any]:
    if _VALKEY_BIN is None:
        return {
            "passed": False,
            "ran": False,
            "error": "no valkey-server/redis-server binary — cannot run the positive control",
            "checks": {},
        }
    report: dict[str, Any] = {"valkey_bin": _VALKEY_BIN, "sections": {}}
    down_url = f"redis://127.0.0.1:{_down_port()}/0"
    down_host, down_port = "127.0.0.1", _down_port()

    try:
        with isolated_valkey() as up:
            report["sections"]["labjobs_down"] = probe_labjobs_down(down_url)
            report["sections"]["labjobs_up"] = probe_labjobs_up(up)
            report["sections"]["approvals_down"] = probe_approvals_down(down_url)
            report["sections"]["approvals_up"] = probe_approvals_up(up)
            report["sections"]["agent_memory_down"] = probe_agent_memory_down(down_host, down_port)
            report["sections"]["agent_memory_up"] = probe_agent_memory_up(up)
            report["sections"]["falsifiability"] = probe_raw_down_raises(down_url)
    except Exception as exc:  # infra failure (couldn't start valkey) → fail closed
        return {"passed": False, "ran": False, "error": repr(exc), "checks": {}}

    s = report["sections"]
    checks: dict[str, bool] = {
        # --- DOWN path degrades gracefully (the core claim) ---
        "labjobs_degrades_no_raise_no_hang": bool(s["labjobs_down"]["graceful_no_raise_no_hang"]),
        "labjobs_disabled_reads_empty": bool(
            s["labjobs_down"]["degraded_disabled"] and s["labjobs_down"]["reads_empty_default"]
        ),
        "approvals_wake_degrades_no_raise_no_hang": bool(
            s["approvals_down"]["publish_graceful_no_raise_no_hang"]
            and s["approvals_down"]["wait_wake_graceful_no_raise_no_hang"]
        ),
        "agent_memory_degrades_no_raise_no_hang": bool(
            s["agent_memory_down"]["graceful_no_raise_no_hang"]
        ),
        "agent_memory_fallback_recovers": bool(s["agent_memory_down"]["fallback_recovers_todo"]),
        # --- POSITIVE CONTROLS (backend UP -> the op is real, not a no-op) ---
        "pc_labjobs_roundtrip": bool(
            s["labjobs_up"]["up_enabled"] and s["labjobs_up"]["up_write_read_roundtrip"]
        ),
        "pc_approvals_wake_reads_valkey": bool(
            s["approvals_up"]["up_wake_consumed_key"] and s["approvals_up"]["up_wake_fast_path"]
        ),
        "pc_agent_memory_recovers": bool(
            s["agent_memory_up"]["up_live_key_written"]
            and s["agent_memory_up"]["up_recovers_across_restart"]
        ),
        # --- FALSIFIABILITY (raw op on the same DOWN endpoint really raises) ---
        "falsifiability_raw_down_raises": bool(s["falsifiability"]["raw_down_path_raises"]),
    }
    report["checks"] = checks
    report["passed"] = all(checks.values())
    report["ran"] = True
    return report


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", type=Path, default=ARTIFACT)
    args = ap.parse_args(argv)

    report = run_cert()
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=2, sort_keys=True))

    print(f"fail-soft chaos cert (valkey_bin={report.get('valkey_bin')}):")
    if not report.get("ran", False):
        print(f"  DID NOT RUN — {report.get('error')}")
    for name, ok in report.get("checks", {}).items():
        print(f"  [{'PASS' if ok else 'FAIL'}] {name}")
    print(f"  => {'PASS' if report.get('passed') else 'FAIL'} (artifact={args.out})")
    return 0 if report.get("passed") else 1


if __name__ == "__main__":
    raise SystemExit(main())
