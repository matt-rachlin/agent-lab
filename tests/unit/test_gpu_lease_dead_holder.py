"""Unit tests for the dead-holder cleanup in gpu_lease.

2026-06-15: when pueue killed a sweep mid-run, the sweep died holding the
GPU lease — the next sweep then waited up to 30 min for the TTL to expire.
The acquire loop now detects dead local holders and atomically reclaims
the lease. These tests cover the parse helper and the dead-detection
helper directly (the full acquire loop is exercised in the integration
suite against real Valkey).
"""

from __future__ import annotations

import os
import socket
from unittest.mock import patch

from lab.core.gpu_lease import _holder_is_dead, _holder_tag, _parse_holder_tag


def test_parse_holder_tag_simple_owner() -> None:
    tag = "m-box:12345:qwen3-4b:abc12345"
    parsed = _parse_holder_tag(tag)
    assert parsed == ("m-box", 12345)


def test_parse_holder_tag_owner_contains_colons() -> None:
    # The sweep-runner format encodes its own structure: sweep:<slug>:<model>
    tag = "m-box:2580389:sweep:FT-EVAL-BFCL-001-N8:qwen3-4b:fe7c55af"
    parsed = _parse_holder_tag(tag)
    assert parsed == ("m-box", 2580389)


def test_parse_holder_tag_unparseable_returns_none() -> None:
    assert _parse_holder_tag("not-a-tag") is None
    assert _parse_holder_tag("host:not-a-pid:owner") is None
    assert _parse_holder_tag("") is None


def test_holder_tag_format_is_parseable_back() -> None:
    # The tag we WRITE must always parse to (this host, this pid).
    tag = _holder_tag("test-owner")
    parsed = _parse_holder_tag(tag)
    assert parsed == (socket.gethostname(), os.getpid())


def test_holder_is_dead_returns_false_for_live_current_process() -> None:
    # PID 1 is always alive on Linux (init); use the current pid for portability.
    tag = f"{socket.gethostname()}:{os.getpid()}:owner:abc12345"
    assert _holder_is_dead(tag) is False


def test_holder_is_dead_returns_true_for_dead_pid_on_this_host() -> None:
    # Reuse a very-high PID we believe is not allocated. The kernel's pid_max
    # is typically ~4M; a PID near 2^31 - 1 is essentially never live.
    dead_pid = 2**31 - 100
    tag = f"{socket.gethostname()}:{dead_pid}:owner:abc12345"
    assert _holder_is_dead(tag) is True


def test_holder_is_dead_returns_false_for_remote_host() -> None:
    # Cross-host: we can't know without RPC; the lease TTL is the safety net.
    tag = f"other-host:1:owner:abc12345"  # noqa: F541
    assert _holder_is_dead(tag) is False


def test_holder_is_dead_returns_false_for_unparseable_tag() -> None:
    assert _holder_is_dead("garbage") is False
    assert _holder_is_dead("") is False


def test_holder_is_dead_treats_permission_error_as_alive() -> None:
    """A process we don't own (root, etc.) should be treated as alive."""
    tag = f"{socket.gethostname()}:1:owner:abc12345"

    def raise_perm(_pid: int, _sig: int) -> None:
        raise PermissionError("not permitted")

    with patch("os.kill", side_effect=raise_perm):
        assert _holder_is_dead(tag) is False
