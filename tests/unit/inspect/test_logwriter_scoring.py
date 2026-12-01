"""Unit tests for the logwriter's score-selection + compaction adaptation.

These pin the *pure* adaptation helpers in :mod:`lab.inspect_bridge.logwriter`
that decide which Inspect score becomes the run's headline value and how the
per-scorer breakdown / per-turn tool records are compacted for Postgres. No
MinIO or Postgres is touched — every function under test is pure over its
inputs.

Gap note: as of this file's authoring the sibling ``tests/unit/test_logwriter.py``
covered token aggregation, trajectory bytes and ``write_run`` but NOT the
primary-score preference ordering, the breakdown normalisation, the tool-call
compaction, or the sandbox-hash read. Those are the adaptation seams this file
fills.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from inspect_ai.scorer import NOANSWER, Score

from lab.inspect_bridge import logwriter as lw_mod
from lab.inspect_bridge.logwriter import (
    _build_score_breakdown,
    _compact_tool_call,
    _read_sandbox_hash,
    _select_primary_score,
)

# ---------------------------------------------------------------------------
# _select_primary_score — which scorer's value drives the runs table
# ---------------------------------------------------------------------------


def test_primary_score_follows_preference_order() -> None:
    """`end_state` outranks `budget_respected` even though both are meaningful.

    The runs table carries one headline value; the preference tuple in
    logwriter puts end_state first, so a passing end_state must win over an
    equally-passing budget_respected.
    """
    scores = {
        "budget_respected": Score(value=1.0, explanation="within budget"),
        "end_state": Score(value=0.0, explanation="file missing"),
    }
    chosen = _select_primary_score(scores)
    assert chosen is scores["end_state"]
    assert chosen is not None
    assert chosen.value == 0.0


def test_primary_score_skips_noanswer_preferred_scorer() -> None:
    """A NOANSWER on a higher-ranked scorer is passed over, not selected.

    `tool_correctness` outranks `budget_respected` in the preference tuple,
    but a NOANSWER (non-tool-call task) must not become the headline — the
    real budget_respected score should.
    """
    scores = {
        "tool_correctness": Score(value=NOANSWER, explanation="not a tool_call rubric"),
        "budget_respected": Score(value=1.0, explanation="within budget"),
    }
    chosen = _select_primary_score(scores)
    assert chosen is scores["budget_respected"]


def test_primary_score_rag_recall_outranks_tool_correctness() -> None:
    """On a RAG cell `recall_at_k` is the headline over `tool_correctness`.

    Documents the ordering the adapter's `_select_scorers` docstring relies
    on: recall@k is the pass/fail metric for retrieval tasks.
    """
    scores = {
        "tool_correctness": Score(value=1.0, explanation="tool matched"),
        "recall_at_k": Score(value=0.5, explanation="1/2 chunks"),
        "budget_respected": Score(value=1.0, explanation="ok"),
    }
    chosen = _select_primary_score(scores)
    assert chosen is scores["recall_at_k"]


def test_primary_score_falls_back_to_first_meaningful_unknown_name() -> None:
    """A scorer name absent from the preference tuple is still selectable.

    None of the preferred names are present/meaningful, so the fallback loop
    returns the first meaningful score regardless of name.
    """
    scores = {
        "custom_metric": Score(value=0.7, explanation="bespoke"),
    }
    assert _select_primary_score(scores) is scores["custom_metric"]


def test_primary_score_all_noanswer_returns_first_value_not_none() -> None:
    """When every score is NOANSWER, fall back to the first value, not None.

    The caller still wants *a* Score object to read; only a truly empty
    mapping yields None.
    """
    first = Score(value=NOANSWER, explanation="n/a A")
    scores = {
        "tool_correctness": first,
        "faithfulness": Score(value=NOANSWER, explanation="n/a B"),
    }
    assert _select_primary_score(scores) is first


def test_primary_score_empty_mapping_is_none() -> None:
    """No scores at all → None (the runs table score column stays NULL)."""
    assert _select_primary_score({}) is None


# ---------------------------------------------------------------------------
# _build_score_breakdown — per-scorer {value, explanation} for agent_logs
# ---------------------------------------------------------------------------


def test_breakdown_normalises_noanswer_to_none() -> None:
    """The NOANSWER sentinel ('N') is stored as JSON null, not the string."""
    breakdown = _build_score_breakdown(
        {"tool_correctness": Score(value=NOANSWER, explanation="n/a")}
    )
    assert breakdown["tool_correctness"] == {"value": None, "explanation": "n/a"}


def test_breakdown_coerces_numeric_value_to_float() -> None:
    """A numeric score is stored as a float for downstream metric math."""
    breakdown = _build_score_breakdown({"end_state": Score(value=1, explanation="pass")})
    assert breakdown["end_state"]["value"] == 1.0
    assert isinstance(breakdown["end_state"]["value"], float)


def test_breakdown_passes_through_non_numeric_non_sentinel_value() -> None:
    """A categorical string value (not 'N') survives verbatim.

    float() raises on it, and the code deliberately falls back to the raw
    value rather than dropping it.
    """
    breakdown = _build_score_breakdown({"grade": Score(value="C", explanation="ok")})
    assert breakdown["grade"]["value"] == "C"


# ---------------------------------------------------------------------------
# _compact_tool_call — per-tool record retained in agent_logs.turns
# ---------------------------------------------------------------------------


def test_compact_tool_call_keeps_core_fields() -> None:
    """tool / latency_ms / error survive; verbose args+result are dropped."""
    compact = _compact_tool_call(
        {
            "tool": "fs_read",
            "latency_ms": 12,
            "error": None,
            "args": {"path": "/x"},
            "result": "big blob",
        }
    )
    assert compact == {"tool": "fs_read", "latency_ms": 12, "error": None}
    assert "args" not in compact
    assert "result" not in compact


def test_compact_tool_call_preserves_fault_marker() -> None:
    """The fault_injected marker is the only audit trail that a fault fired.

    It is tiny and must survive compaction so analysis can verify a scheduled
    fault fired without pulling the full MinIO trajectory.
    """
    marker = {"mode": "timeout", "tool": "fs_read", "call_index": 1}
    compact = _compact_tool_call(
        {"tool": "fs_read", "latency_ms": 5, "error": None, "fault_injected": marker}
    )
    assert compact["fault_injected"] == marker


def test_compact_tool_call_omits_absent_fault_marker() -> None:
    """No fault_injected key on the source → none synthesised on the compact."""
    compact = _compact_tool_call({"tool": "fs_read", "latency_ms": 5, "error": None})
    assert "fault_injected" not in compact


# ---------------------------------------------------------------------------
# _read_sandbox_hash — provenance stamp, absent in unit runs
# ---------------------------------------------------------------------------


def test_read_sandbox_hash_returns_stripped_content(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A present hash file is read and whitespace-stripped."""
    p = tmp_path / "sandbox-image.sha"
    p.write_text("  deadbeefcafe\n")
    monkeypatch.setattr(lw_mod, "_SANDBOX_HASH_PATH", p)
    assert _read_sandbox_hash() == "deadbeefcafe"


def test_read_sandbox_hash_missing_file_is_none(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No hash file (typical unit run) → None, not an exception."""
    monkeypatch.setattr(lw_mod, "_SANDBOX_HASH_PATH", tmp_path / "does-not-exist.sha")
    assert _read_sandbox_hash() is None


def test_read_sandbox_hash_empty_file_is_none(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An empty/whitespace hash file reads as None, not the empty string."""
    p = tmp_path / "sandbox-image.sha"
    p.write_text("   \n")
    monkeypatch.setattr(lw_mod, "_SANDBOX_HASH_PATH", p)
    assert _read_sandbox_hash() is None
