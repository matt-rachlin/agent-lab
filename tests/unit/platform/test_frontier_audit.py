"""Unit tests for `lab.platform.frontier_audit`.

Per ADR-035, the soft gate warns by default, raises only under
LAB_FRONTIER_STRICT=1. is_frontier classifies model IDs against the
pattern list. record_frontier_call appends JSONL audit lines.
summarize_audit_log aggregates the audit log.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from lab.platform.frontier_audit import (
    FRONTIER_MODEL_PATTERNS,
    FrontierDispatchBlocked,
    assert_frontier_allowed,
    is_frontier,
)

# ---------- is_frontier classification ----------


def test_claude_models_are_frontier() -> None:
    assert is_frontier("claude-opus-4-7") is True
    assert is_frontier("claude-sonnet-4-6") is True
    assert is_frontier("claude-haiku-4-5-20251001") is True
    assert is_frontier("claude-fable-5") is True


def test_gpt5_is_frontier() -> None:
    assert is_frontier("gpt-5-turbo") is True
    assert is_frontier("gpt-5") is True


def test_gemini_2_and_3_are_frontier() -> None:
    assert is_frontier("gemini-2.5-pro") is True
    assert is_frontier("gemini-3-flash") is True


def test_o1_o3_reasoning_models_are_frontier() -> None:
    assert is_frontier("o1-preview") is True
    assert is_frontier("o3-mini") is True


def test_expensive_open_source_is_frontier() -> None:
    """qwen3-coder-480b-cloud is L3 because of its cost despite being open."""
    assert is_frontier("qwen3-coder-480b-cloud") is True
    assert is_frontier("deepseek-r1-671b") is True


def test_l2_models_not_frontier() -> None:
    """The Ollama Cloud open-source pool is L2, not frontier."""
    assert is_frontier("kimi-k2.6-cloud") is False
    assert is_frontier("minimax-m3-cloud") is False
    assert is_frontier("gpt-oss-20b-cloud") is False
    assert is_frontier("gpt-oss-120b-cloud") is False
    assert is_frontier("glm-5.1-cloud") is False


def test_l1_local_models_not_frontier() -> None:
    """Local 12 GB-fitting models are L1, not frontier."""
    assert is_frontier("qwen3-14b-q4") is False
    assert is_frontier("gemma4-12b") is False
    assert is_frontier("deepseek-r1-7b") is False
    assert is_frontier("llama-3.3-8b-q4") is False


def test_unknown_model_not_frontier() -> None:
    """Conservative: unknown models default to not-frontier (caller is responsible)."""
    assert is_frontier("acme-model-2026") is False
    assert is_frontier("") is False


# ---------- assert_frontier_allowed soft gate ----------


def test_soft_gate_warns_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    """No env vars set: gate warns + returns, does NOT raise."""
    monkeypatch.delenv("LAB_FRONTIER_STRICT", raising=False)
    # Should not raise
    assert_frontier_allowed("test-actor", model_id="claude-opus-4-7")


def test_strict_mode_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    """LAB_FRONTIER_STRICT=1: gate raises FrontierDispatchBlocked."""
    monkeypatch.setenv("LAB_FRONTIER_STRICT", "1")
    with pytest.raises(FrontierDispatchBlocked) as exc_info:
        assert_frontier_allowed("test-actor", model_id="gpt-5")
    assert "test-actor" in str(exc_info.value)


def test_strict_off_explicit(monkeypatch: pytest.MonkeyPatch) -> None:
    """LAB_FRONTIER_STRICT=0 same as unset: soft mode."""
    monkeypatch.setenv("LAB_FRONTIER_STRICT", "0")
    assert_frontier_allowed("test-actor", model_id="gemini-2.5")


# ---------- record_frontier_call ----------


def test_record_returns_false_on_non_frontier(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """L1 and L2 calls don't fire the audit (return False)."""
    monkeypatch.setenv("LAB_FRONTIER_AUDIT_LOG", str(tmp_path / "audit.jsonl"))
    # Reimport module so it picks up the new audit path
    from lab.platform import frontier_audit

    result = frontier_audit.record_frontier_call(
        model_id="kimi-k2.6-cloud",
        actor="test-actor",
        purpose="L2 call should not fire audit",
        cost_usd=0.01,
    )
    assert result is False
    assert not (tmp_path / "audit.jsonl").exists()


def test_record_writes_audit_line(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """L3 calls write a JSONL audit line + return True."""
    audit_path = tmp_path / "audit.jsonl"
    monkeypatch.setenv("LAB_FRONTIER_AUDIT_LOG", str(audit_path))
    # Reimport with new path
    from lab.platform import frontier_audit

    result = frontier_audit.record_frontier_call(
        model_id="claude-opus-4-7",
        actor="test-actor",
        purpose="test audit entry",
        cost_usd=0.025,
    )
    assert result is True
    assert audit_path.exists()
    line = audit_path.read_text(encoding="utf-8").strip()
    record = json.loads(line)
    assert record["model_id"] == "claude-opus-4-7"
    assert record["actor"] == "test-actor"
    assert record["purpose"] == "test audit entry"
    assert record["cost_usd"] == 0.025


def test_summarize_audit_log(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """summarize_audit_log aggregates calls + cost correctly."""
    audit_path = tmp_path / "audit.jsonl"
    monkeypatch.setenv("LAB_FRONTIER_AUDIT_LOG", str(audit_path))
    from lab.platform import frontier_audit

    # Three L3 calls
    frontier_audit.record_frontier_call(
        model_id="claude-opus-4-7", actor="actor-a", purpose="x", cost_usd=0.01
    )
    frontier_audit.record_frontier_call(
        model_id="gpt-5", actor="actor-a", purpose="y", cost_usd=0.05
    )
    frontier_audit.record_frontier_call(
        model_id="claude-opus-4-7", actor="actor-b", purpose="z", cost_usd=0.02
    )
    agg = frontier_audit.summarize_audit_log()
    assert agg["total_calls"] == 3
    assert agg["total_cost_usd"] == pytest.approx(0.08, rel=1e-3)
    assert agg["by_actor"]["actor-a"]["calls"] == 2
    assert agg["by_actor"]["actor-b"]["calls"] == 1
    assert agg["by_model_id"]["claude-opus-4-7"]["calls"] == 2


def test_summarize_empty_log(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """summarize_audit_log returns zero-counts on an empty/missing log."""
    monkeypatch.setenv("LAB_FRONTIER_AUDIT_LOG", str(tmp_path / "nonexistent.jsonl"))
    from lab.platform import frontier_audit

    agg = frontier_audit.summarize_audit_log()
    assert agg["total_calls"] == 0
    assert agg["total_cost_usd"] == 0.0


# ---------- FRONTIER_MODEL_PATTERNS regex coverage ----------


def test_pattern_list_is_frozen() -> None:
    """The pattern list should be a tuple (not list); regex objects compiled."""
    assert isinstance(FRONTIER_MODEL_PATTERNS, tuple)
    assert all(hasattr(p, "search") for p in FRONTIER_MODEL_PATTERNS)
    assert len(FRONTIER_MODEL_PATTERNS) >= 6  # claude / gpt-5 / gemini / o1 / o3 / qwen-coder + ...


# ---------- HARD tier-2 admission guard (EXEC-05, enforced) ----------
# NOTE: reference the module dynamically (import lab.platform.frontier_audit as
# fa) — an earlier test in this file reload()s the module, rebinding the
# FrontierDispatchBlocked class object, so the top-level imports go stale.


def test_frontier_admission_refuses_tier2_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    """The shipped default (no provider configured) HARD-refuses tier-2 routing."""
    import lab.platform.frontier_audit as fa

    monkeypatch.delenv("LAB_FRONTIER_PROVIDER", raising=False)
    monkeypatch.delenv("LAB_FRONTIER_ACTORS", raising=False)
    assert fa.frontier_provider_configured() is False
    with pytest.raises(fa.FrontierDispatchBlocked, match="no Tier-2 provider configured"):
        fa.assert_frontier_admission(actor="researcher", model_id="claude-opus-frontier", tier=2)


def test_frontier_admission_allows_tier_below_2(monkeypatch: pytest.MonkeyPatch) -> None:
    """A tier-1 model tagged layer=frontier (e.g. qwen3-coder-480b-cloud) is NOT
    blocked — the guard keys on tier, not layer."""
    import lab.platform.frontier_audit as fa

    monkeypatch.delenv("LAB_FRONTIER_PROVIDER", raising=False)
    # tier 0 and tier 1 must pass through with no exception.
    fa.assert_frontier_admission(actor="researcher", model_id="qwen3-coder-480b-cloud", tier=1)
    fa.assert_frontier_admission(actor="researcher", model_id="qwen3-14b-q4", tier=0)


def test_frontier_admission_refuses_unallowlisted_actor(monkeypatch: pytest.MonkeyPatch) -> None:
    """Even with a provider env flag set, an actor off the allowlist is refused
    (and a provider is only 'configured' when a live enabled tier-2 route also
    exists, which the inert default lacks)."""
    import lab.platform.frontier_audit as fa

    monkeypatch.setenv("LAB_FRONTIER_PROVIDER", "some-vendor")
    monkeypatch.delenv("LAB_FRONTIER_ACTORS", raising=False)
    # No enabled tier-2 route in the live catalog => still not configured => refuse.
    with pytest.raises(fa.FrontierDispatchBlocked):
        fa.assert_frontier_admission(actor="researcher", model_id="claude-opus-frontier", tier=2)
