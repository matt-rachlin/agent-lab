"""Unit tests for the GPU-lease TTL heartbeat (lab.core.gpu_lease).

The lease had a fixed TTL and nothing renewed it, so a sweep longer than the
TTL silently lost exclusivity. The heartbeat extends the TTL while the context
is held, via a compare-and-extend that never clobbers a takeover. These tests
use a tiny in-process Redis stub — no real Valkey needed.
"""

from __future__ import annotations

import time
from typing import Any

from lab.core.gpu_lease import LEASE_KEY, _Heartbeat, gpu_lease


class _StubRedis:
    """Minimal Redis stub: SET(nx,ex), GET, and eval of our two Lua scripts."""

    def __init__(self) -> None:
        self.store: dict[str, str] = {}
        self.ttls: dict[str, int] = {}
        self.expire_calls: list[tuple[str, int]] = []
        self.del_calls: list[str] = []

    def set(self, key: str, val: str, nx: bool = False, ex: int | None = None) -> bool | None:
        if nx and key in self.store:
            return None
        self.store[key] = val
        if ex is not None:
            self.ttls[key] = ex
        return True

    def get(self, key: str) -> str | None:
        return self.store.get(key)

    def eval(self, script: str, numkeys: int, *keys_and_args: Any) -> int:
        # Lua layout: KEYS[1..numkeys], ARGV[1..]. The original script used one key +
        # one arg; the VRAM companion-key scripts use two keys + one or two args.
        keys = keys_and_args[:numkeys]
        args = keys_and_args[numkeys:]
        key = keys[0] if keys else ""
        current = self.store.get(key)
        if "EXPIRE" in script:  # compare-and-extend
            if current == args[0]:
                ttl = int(args[1])
                for k in keys:
                    self.ttls[k] = ttl
                self.expire_calls.append((key, ttl))
                return 1
            return 0
        if "DEL" in script:  # compare-and-delete
            if current == args[0]:
                for k in keys:
                    self.store.pop(k, None)
                    self.ttls.pop(k, None)
                self.del_calls.append(key)
                return 1
            return 0
        return 0


def test_heartbeat_extends_ttl_while_held() -> None:
    stub = _StubRedis()
    tag = "m-box:1:owner:abcd"
    stub.set(LEASE_KEY, tag, ex=100)
    hb = _Heartbeat(stub, tag, ttl_sec=100, interval_sec=0.02)  # type: ignore[arg-type]
    hb.start()
    time.sleep(0.1)
    hb.stop()
    assert stub.expire_calls, "heartbeat should have extended the TTL at least once"
    assert all(ttl == 100 for _, ttl in stub.expire_calls)


def test_heartbeat_does_not_clobber_takeover() -> None:
    """If another holder reclaimed the lease, compare-and-extend is a no-op
    and the heartbeat stops rather than fighting the new owner."""
    stub = _StubRedis()
    stub.set(LEASE_KEY, "new-owner:tag", ex=100)  # someone else holds it now
    hb = _Heartbeat(stub, "our-old:tag", ttl_sec=100, interval_sec=0.02)  # type: ignore[arg-type]
    hb.start()
    time.sleep(0.1)
    hb.stop()
    # We never extended (tag mismatch) and never overwrote the new owner.
    assert stub.expire_calls == []
    assert stub.store[LEASE_KEY] == "new-owner:tag"


def test_heartbeat_survives_transient_eval_error() -> None:
    """A Valkey blip during extend is logged and retried, not fatal."""
    calls = {"n": 0}

    class _FlakyRedis(_StubRedis):
        def eval(self, script: str, numkeys: int, *keys_and_args: Any) -> int:
            calls["n"] += 1
            if calls["n"] == 1 and "EXPIRE" in script:
                raise RuntimeError("connection reset")
            return super().eval(script, numkeys, *keys_and_args)

    stub = _FlakyRedis()
    tag = "m-box:1:owner:abcd"
    stub.set(LEASE_KEY, tag, ex=100)
    hb = _Heartbeat(stub, tag, ttl_sec=100, interval_sec=0.02)  # type: ignore[arg-type]
    hb.start()
    time.sleep(0.12)
    hb.stop()
    assert stub.expire_calls, "heartbeat should recover after a transient error"


def test_gpu_lease_context_acquires_and_releases_with_heartbeat() -> None:
    """End-to-end over the stub: acquire sets the tag, exit releases it, and a
    heartbeat thread runs (default heartbeat=True) without leaking."""
    import threading

    import lab.core.gpu_lease as gl

    stub = _StubRedis()
    orig_client = gl._client
    gl._client = lambda: stub  # type: ignore[assignment]
    before = threading.active_count()
    try:
        with gpu_lease("unit-test", ttl_sec=3, wait_sec=1.0) as tag:
            assert stub.store[LEASE_KEY] == tag
        assert LEASE_KEY not in stub.store, "lease should be released on exit"
    finally:
        gl._client = orig_client  # type: ignore[assignment]
    # Heartbeat thread joined cleanly.
    assert threading.active_count() <= before
