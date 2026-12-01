"""Persistent RAG metrics: Valkey-backed skip/low-confidence counters + renderer.

The Valkey client is replaced with an in-memory fake so no server is needed; the
logic under test is (1) emit increments both process-local and persisted hashes,
(2) a failed write disables persistence without raising in the hot path, and
(3) the Prometheus renderer partitions by reason / KB.
"""

from __future__ import annotations

from typing import Any

import pytest

from lab.observability.rag_metrics import render_rag_metrics
from lab.rag import skip


class _FakeRedis:
    def __init__(self, *, fail: bool = False) -> None:
        self.h: dict[str, dict[str, int]] = {}
        self.fail = fail

    def hincrby(self, key: str, field: str, n: int) -> int:
        if self.fail:
            raise ConnectionError("valkey down")
        self.h.setdefault(key, {})[field] = self.h.setdefault(key, {}).get(field, 0) + n
        return self.h[key][field]

    def hgetall(self, key: str) -> dict[bytes, bytes]:
        return {k.encode(): str(v).encode() for k, v in self.h.get(key, {}).items()}


@pytest.fixture(autouse=True)
def _reset() -> Any:
    skip.reset_counters()
    yield
    skip.reset_counters()


def _install(fake: _FakeRedis) -> None:
    skip._REDIS_STATE["client"] = fake
    skip._REDIS_STATE["disabled"] = False


def test_emit_persists_and_reads_back() -> None:
    fake = _FakeRedis()
    _install(fake)
    skip._emit_skip_counter("small_kb")
    skip._emit_skip_counter("small_kb")
    skip._emit_low_confidence_counter("bash")
    assert skip.get_skip_counters() == {"small_kb": 2}
    assert skip.get_persistent_skip_counters() == {"small_kb": 2}
    assert skip.get_persistent_low_confidence_counters() == {"bash": 1}


def test_failed_write_disables_without_raising() -> None:
    fake = _FakeRedis(fail=True)
    _install(fake)
    # must not raise even though the backend errors
    skip._emit_skip_counter("small_kb")
    assert skip._REDIS_STATE["disabled"] is True
    # process-local counter still advanced
    assert skip.get_skip_counters() == {"small_kb": 1}


def test_renderer_partitions_by_reason_and_kb() -> None:
    fake = _FakeRedis()
    _install(fake)
    skip._emit_skip_counter("high_confidence_top1")
    skip._emit_skip_counter("small_candidate_set")
    skip._emit_low_confidence_counter("mathlib4")
    out = render_rag_metrics()
    assert 'lab_rag_rerank_skip_total{reason="high_confidence_top1"} 1' in out
    assert 'lab_rag_rerank_skip_total{reason="small_candidate_set"} 1' in out
    assert 'lab_rag_low_confidence_total{kb="mathlib4"} 1' in out


def test_renderer_empty_when_no_metrics() -> None:
    _install(_FakeRedis())
    assert "no persisted RAG metrics" in render_rag_metrics()
