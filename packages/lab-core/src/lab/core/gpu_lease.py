"""Valkey-backed GPU lease.

A single 12 GB GPU can't serve two big models at once. This is the bouncer:
acquire a lease before loading; release on exit. Lease has a TTL so a crashed
process can't deadlock the GPU forever — but the default 30-min TTL was bitten
by 2026-06-15 incident "stale lease from killed sweep blocked next sweep ~10
min". The acquire loop now ALSO detects dead local holders and reclaims the
lease atomically (compare-and-delete on the observed tag).

A holder can optionally declare ``vram_threshold_mb``; this is stored in a
companion key with the same TTL/heartbeat so that state probes and schedulers
can treat the reserved envelope as busy even when ``nvidia-smi`` hasn't yet
shown the new load.

Usage:

    with gpu_lease("qwen3:14b-q4", ttl_sec=3600):
        # ... do GPU work ...
"""

from __future__ import annotations

import logging
import os
import socket
import threading
import time
import uuid
from collections.abc import Iterator
from contextlib import contextmanager

import redis

from lab.core.settings import get_settings

logger = logging.getLogger(__name__)

LEASE_KEY = "lab:gpu:lease"
VRAM_KEY = "lab:gpu:lease:vram"

# Lua script: compare-and-delete. Releases the lease + its VRAM metadata ONLY if
# the current value matches the expected tag. Prevents a stale-lease cleanup
# from clobbering a freshly-acquired lease in the gap between observe and delete.
_RELEASE_IF_HOLDER_SCRIPT = (
    "if redis.call('GET', KEYS[1]) == ARGV[1] then "
    "redis.call('DEL', KEYS[1]); redis.call('DEL', KEYS[2]); return 1 "
    "else return 0 end"
)

# Lua script: compare-and-extend. Refreshes the TTL of the lease (and its VRAM
# companion key, if present) ONLY if we still own the lease (current value
# matches our tag). A takeover that reclaimed the lease is never clobbered.
# Returns 1 if extended, 0 if we no longer hold it.
_EXTEND_IF_HOLDER_SCRIPT = (
    "if redis.call('GET', KEYS[1]) == ARGV[1] then "
    "redis.call('EXPIRE', KEYS[1], ARGV[2]); "
    "if redis.call('EXISTS', KEYS[2]) == 1 then "
    "redis.call('EXPIRE', KEYS[2], ARGV[2]) end; "
    "return 1 else return 0 end"
)


class LeaseTimeout(RuntimeError):
    """Raised when the GPU lease could not be acquired in the given window."""


def _client() -> redis.Redis[str]:
    return redis.Redis.from_url(get_settings().redis_url, decode_responses=True)


def _holder_tag(owner: str) -> str:
    return f"{socket.gethostname()}:{os.getpid()}:{owner}:{uuid.uuid4().hex[:8]}"


def _parse_holder_tag(tag: str) -> tuple[str, int] | None:
    """Return ``(host, pid)`` from a holder tag, or None if it isn't parseable.

    Holder tag format: ``host:pid:owner:uuid8``. The ``owner`` may itself
    contain colons (e.g. ``sweep:FT-EVAL-BFCL-001-N8:qwen3-4b``), but ``host``
    and ``pid`` are always the first two colon-separated tokens.
    """
    parts = tag.split(":", 2)
    if len(parts) < 2:
        return None
    host = parts[0]
    try:
        pid = int(parts[1])
    except ValueError:
        return None
    return host, pid


def _holder_is_dead(tag: str) -> bool:
    """True iff the tag names a process on THIS host that no longer exists.

    Cross-host tags return False (we can't know without RPC; let TTL handle it).
    """
    parsed = _parse_holder_tag(tag)
    if parsed is None:
        return False
    host, pid = parsed
    if host != socket.gethostname():
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return True
    except PermissionError:
        # Process exists but we can't signal it; treat as alive.
        return False
    return False


class _Heartbeat:
    """Daemon thread that keeps a held lease alive by extending its TTL.

    The original design set a fixed TTL at acquire time and never renewed it;
    any GPU sweep that ran longer than ``ttl_sec`` silently lost exclusivity —
    the key expired and a second holder could grab the GPU mid-run. This
    renews the TTL every ``interval_sec`` (default ``ttl_sec / 3``) via a
    compare-and-extend so a legitimate takeover (after we were presumed dead)
    is never clobbered. If the extend reports we no longer hold the lease, the
    heartbeat logs and stops rather than fighting the new owner.
    """

    def __init__(
        self,
        r: redis.Redis[str],
        tag: str,
        ttl_sec: int,
        interval_sec: float,
        vram_key: str | None = None,
    ) -> None:
        self._r = r
        self._tag = tag
        self._ttl_sec = ttl_sec
        self._interval_sec = interval_sec
        self._vram_key = vram_key
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name="gpu-lease-heartbeat", daemon=True)

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._thread.join(timeout=self._interval_sec + 5.0)

    def _run(self) -> None:
        while not self._stop.wait(self._interval_sec):
            try:
                extended = self._r.eval(  # type: ignore[no-untyped-call]
                    _EXTEND_IF_HOLDER_SCRIPT,
                    2,
                    LEASE_KEY,
                    self._vram_key or "",
                    self._tag,
                    self._ttl_sec,
                )
            except Exception as exc:  # transient Valkey blip — retry next tick
                logger.warning("gpu lease heartbeat extend failed (%s); will retry", exc)
                continue
            if not extended:
                # We no longer own the lease (expired + reclaimed, or force-released).
                logger.warning(
                    "gpu lease %s no longer held by %s; heartbeat stopping", LEASE_KEY, self._tag
                )
                return


@contextmanager
def gpu_lease(
    owner: str,
    *,
    vram_threshold_mb: int | None = None,
    ttl_sec: int = 1800,
    wait_sec: float = 600.0,
    poll_sec: float = 1.0,
    heartbeat: bool = True,
) -> Iterator[str]:
    """Acquire the GPU lease for the duration of the context.

    Args:
        owner: human label for the lease holder (model name, sweep id, etc.).
        vram_threshold_mb: optional reservation size (MB) written to a
            companion key with the same TTL/heartbeat. Probes/schedulers can
            read this via :func:`current_lease` to know how much VRAM is spoken
            for before the model has even finished loading.
        ttl_sec: how long the lease lives between renewals; auto-released on context exit.
        wait_sec: max time to wait for an existing lease to free up.
        poll_sec: how often to retry while waiting.
        heartbeat: if True (default), a daemon thread extends the TTL every
            ``ttl_sec / 3`` while the context is held, so a sweep longer than
            ``ttl_sec`` keeps exclusivity. Disable only for short deterministic
            round-trips (e.g. self-tests).

    Yields:
        the unique holder tag.

    Raises:
        LeaseTimeout if we can't acquire within `wait_sec`.
    """
    r = _client()
    tag = _holder_tag(owner)
    deadline = time.monotonic() + wait_sec

    while True:
        ok = r.set(LEASE_KEY, tag, nx=True, ex=ttl_sec)
        if ok:
            break
        # Couldn't grab it; check whether the current holder is dead, and if so,
        # atomically release-and-retry. Compare-and-delete by the OBSERVED tag
        # so a fresh acquirer that came in between observe and delete is safe.
        current = r.get(LEASE_KEY)
        if current is not None and _holder_is_dead(current):
            r.eval(_RELEASE_IF_HOLDER_SCRIPT, 2, LEASE_KEY, VRAM_KEY, current)  # type: ignore[no-untyped-call]
            continue  # immediate retry without sleeping
        if time.monotonic() >= deadline:
            held_by = current or "<expired>"
            raise LeaseTimeout(f"could not acquire GPU lease in {wait_sec:.0f}s; held by {held_by}")
        time.sleep(poll_sec)

    if vram_threshold_mb is not None:
        r.set(VRAM_KEY, str(vram_threshold_mb), ex=ttl_sec)

    hb: _Heartbeat | None = None
    if heartbeat:
        interval = max(1.0, ttl_sec / 3.0)
        hb = _Heartbeat(
            r, tag, ttl_sec, interval, vram_key=VRAM_KEY if vram_threshold_mb is not None else None
        )
        hb.start()
    try:
        yield tag
    finally:
        if hb is not None:
            hb.stop()
        # Release only if we still own it (don't release another holder's lease)
        r.eval(_RELEASE_IF_HOLDER_SCRIPT, 2, LEASE_KEY, VRAM_KEY, tag)  # type: ignore[no-untyped-call]


def current_lease() -> tuple[str | None, int, int | None]:
    """Return ``(holder_tag, ttl_seconds, vram_threshold_mb)``.

    ``holder_tag`` is ``None`` when no lease is held. ``vram_threshold_mb`` is
    ``None`` when the holder did not declare a reservation size. ``ttl_seconds``
    is ``-1`` when the lease is free.
    """
    r = _client()
    holder = r.get(LEASE_KEY)
    ttl = r.ttl(LEASE_KEY) if holder else -1
    vram_raw = r.get(VRAM_KEY)
    vram_threshold_mb: int | None = None
    if vram_raw is not None:
        try:
            vram_threshold_mb = int(vram_raw)
        except ValueError:
            vram_threshold_mb = None
    return holder, ttl, vram_threshold_mb


def status() -> tuple[str | None, int]:
    """Return (current holder tag or None, TTL seconds remaining or -1)."""
    r = _client()
    holder = r.get(LEASE_KEY)
    ttl = r.ttl(LEASE_KEY) if holder else -1
    return holder, ttl


def force_release() -> bool:
    """Forcibly clear the lease + VRAM metadata. Use only when you're sure no one is using it."""
    r = _client()
    with r.pipeline() as pipe:
        pipe.delete(LEASE_KEY)
        pipe.delete(VRAM_KEY)
        results = pipe.execute()
    return bool(results[0])


def main() -> None:
    """`uv run python -m lab.gpu_lease --test` — round-trip a lease."""
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("--test", action="store_true")
    parser.add_argument("--status", action="store_true")
    parser.add_argument("--release", action="store_true")
    args = parser.parse_args()

    if args.release:
        released = force_release()
        print(f"force release: {'cleared' if released else 'was already free'}")
        return
    if args.status:
        holder, ttl = status()
        print(f"holder: {holder}  ttl: {ttl}s")
        return
    if args.test:
        with gpu_lease("self-test", ttl_sec=30) as tag:
            holder, ttl = status()
            assert holder == tag, f"expected {tag}, got {holder}"
            print(f"acquired lease: {tag} (ttl {ttl}s)")
        holder, _ = status()
        assert holder is None, f"expected released, still held by {holder}"
        print("released OK")


if __name__ == "__main__":
    main()
