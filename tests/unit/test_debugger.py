"""Unit tests for `lab.bodies.debugger`."""

from __future__ import annotations

from typing import Any

from lab.bodies.debugger.debugger_body import (
    Diagnosis,
    _classify_error,
    diagnose_run,
)

# ---------------------------------------------------------------------------
# Signature classification
# ---------------------------------------------------------------------------


def test_classify_preflight_overlap() -> None:
    err = (
        "PreflightError: Dataset-overlap gate failed: FT model 'qwen3-4b-ft' "
        "grades against suite 'pbs-agent-hard-v0.1' (slug_overlap=32)."
    )
    cls, sig = _classify_error(err)
    assert cls == "preflight_overlap"
    assert "Dataset-overlap" in (sig or "")


def test_classify_tier_authority() -> None:
    err = "tier-authority: actor='steward' is forbidden from tier-1 per ADR-026 §what-stays-local."
    cls, _ = _classify_error(err)
    assert cls == "preflight_tier_authority"


def test_classify_tasks_not_found_suite() -> None:
    err = "ValueError: no tasks found in suite='pbs-comp-research-v0.1'"
    cls, _ = _classify_error(err)
    assert cls == "tasks_not_found_suite"


def test_classify_unknown_stage() -> None:
    err = "UnknownStageError: composition_pipeline: unknown stage 'scout'"
    cls, _ = _classify_error(err)
    assert cls == "stage_resolution_unknown_stage"


def test_classify_stage_error_researcher() -> None:
    err = "composition_pipeline stage[0]='researcher': RuntimeError: timeout"
    cls, _ = _classify_error(err)
    assert cls == "stage_error_researcher"


def test_classify_stage_error_verifier() -> None:
    err = "composition_pipeline stage[1]='verifier': TypeError: bad input"
    cls, _ = _classify_error(err)
    assert cls == "stage_error_verifier"


def test_classify_litellm_400() -> None:
    err = (
        "HTTPStatusError: Client error '400 Bad Request' for url "
        "'http://localhost:4000/v1/chat/completions'"
    )
    cls, _ = _classify_error(err)
    assert cls == "litellm_400"


def test_classify_litellm_auth_error() -> None:
    err = "Authentication Error, No api key passed in."
    cls, _ = _classify_error(err)
    assert cls == "litellm_auth_error"


def test_classify_litellm_timeout() -> None:
    err = "httpx.ReadTimeout: The read operation timed out."
    cls, _ = _classify_error(err)
    assert cls == "litellm_timeout"


def test_classify_unknown_falls_through() -> None:
    err = "some weird never-seen-before failure"
    cls, sig = _classify_error(err)
    assert cls == "unknown"
    assert sig is None


def test_classify_empty_error_is_unknown() -> None:
    cls, sig = _classify_error("")
    assert cls == "unknown"
    assert sig is None


# ---------------------------------------------------------------------------
# diagnose_run — proposed fix mapping
# ---------------------------------------------------------------------------


def test_diagnose_includes_fix_steps() -> None:
    d = diagnose_run(error="Dataset-overlap gate failed: ...")
    assert isinstance(d, Diagnosis)
    assert d.failure_class == "preflight_overlap"
    assert any("contamination_disclosed" in step for step in d.proposed_fix)


def test_diagnose_tier_authority_fix_mentions_actor_options() -> None:
    d = diagnose_run(error="tier-authority: actor='steward' is forbidden from tier-1")
    assert d.failure_class == "preflight_tier_authority"
    assert any("PRIVATE_ACTORS" in step for step in d.proposed_fix)


def test_diagnose_attaches_related_paths() -> None:
    d = diagnose_run(error="composition_pipeline stage[0]='researcher': RuntimeError")
    assert d.failure_class == "stage_error_researcher"
    assert any("synthesizer" in p for p in d.related_paths)


# ---------------------------------------------------------------------------
# Live-mode with injected fetcher
# ---------------------------------------------------------------------------


def test_diagnose_run_uses_injected_fetcher() -> None:
    def _fake(run_id: str) -> dict[str, Any] | None:
        assert run_id == "RUN-X"
        return {"status": "error", "error": "Dataset-overlap gate failed: ..."}

    d = diagnose_run(run_id="RUN-X", fetch_row=_fake)
    assert d.run_id == "RUN-X"
    assert d.failure_class == "preflight_overlap"


def test_diagnose_run_no_row_emits_clear_unknown() -> None:
    def _no_row(_run_id: str) -> None:
        return None

    d = diagnose_run(run_id="MISSING", fetch_row=_no_row)
    assert d.failure_class == "unknown"
    assert "no experiment_runs row" in d.error_excerpt


def test_diagnose_run_synthetic_error_wins_over_run_id() -> None:
    d = diagnose_run(run_id="RUN-X", error="Authentication Error")
    assert d.failure_class == "litellm_auth_error"


def test_diagnose_run_neither_arg_returns_unknown() -> None:
    d = diagnose_run()
    assert d.failure_class == "unknown"


def test_diagnose_run_warns_when_status_not_error() -> None:
    d = diagnose_run(
        error="Client error '400 Bad Request' for url 'http://localhost:4000/v1/chat",
        status="done",
    )
    assert any("non-error rows" in n for n in d.notes)
