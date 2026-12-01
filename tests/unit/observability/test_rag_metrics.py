"""Unit tests for the Prometheus RAG-metrics renderer (rag_metrics.py).

Mocks the lab.rag.skip counter accessors and asserts the exposition-format
output: HELP/TYPE headers, deterministic label ordering, and the fail-soft
comment line when Valkey is empty/unreachable.
"""

from __future__ import annotations

import sys
import types

import pytest

from lab.observability import rag_metrics


def test_emit_sorts_samples_and_formats_labels() -> None:
    out = rag_metrics._emit(
        "lab_rag_rerank_skip_total",
        "skips by reason",
        [({"reason": "zebra"}, 3), ({"reason": "alpha"}, 7)],
    )
    lines = out.strip().splitlines()
    assert lines[0] == "# HELP lab_rag_rerank_skip_total skips by reason"
    assert lines[1] == "# TYPE lab_rag_rerank_skip_total counter"
    # Sorted by label items -> alpha before zebra.
    assert lines[2] == 'lab_rag_rerank_skip_total{reason="alpha"} 7'
    assert lines[3] == 'lab_rag_rerank_skip_total{reason="zebra"} 3'


def _patch_skip(
    monkeypatch: pytest.MonkeyPatch,
    skip: dict[str, int],
    low_conf: dict[str, int],
) -> None:
    fake = types.ModuleType("lab.rag.skip")
    fake.get_persistent_skip_counters = lambda: skip  # type: ignore[attr-defined]
    fake.get_persistent_low_confidence_counters = lambda: low_conf  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "lab.rag.skip", fake)


def test_render_empty_returns_comment_not_error(monkeypatch: pytest.MonkeyPatch) -> None:
    _patch_skip(monkeypatch, {}, {})
    out = rag_metrics.render_rag_metrics()
    assert out.startswith("# no persisted RAG metrics")


def test_render_includes_both_metric_families(monkeypatch: pytest.MonkeyPatch) -> None:
    _patch_skip(monkeypatch, {"stale_cache": 5}, {"kb_docs": 2})
    out = rag_metrics.render_rag_metrics()
    assert 'lab_rag_rerank_skip_total{reason="stale_cache"} 5' in out
    assert 'lab_rag_low_confidence_total{kb="kb_docs"} 2' in out


def test_render_skip_only_omits_low_conf_family(monkeypatch: pytest.MonkeyPatch) -> None:
    _patch_skip(monkeypatch, {"reason_x": 1}, {})
    out = rag_metrics.render_rag_metrics()
    assert "lab_rag_rerank_skip_total" in out
    assert "lab_rag_low_confidence_total" not in out
