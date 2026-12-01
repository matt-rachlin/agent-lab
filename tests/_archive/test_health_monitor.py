"""Unit tests for `lab.bodies.health_monitor`."""

from __future__ import annotations

from typing import Any

from lab.bodies.debugger.debugger_body import Diagnosis
from lab.bodies._archive.health_monitor.monitor_body import (
    HealthReport,
    _build_action_list,
    _extract_run_ids,
    _max_severity,
    monitor,
)
from lab.bodies._archive.review_pipeline import LabHealthReview


def _audit_stub(*, alerts: list[dict[str, Any]], brief: str = "BRIEF") -> Any:
    def _stub(**_kwargs: Any) -> LabHealthReview:
        return LabHealthReview(brief=brief, alerts=alerts, issues=alerts)

    return _stub


def _diagnose_stub(failure_class: str, fix_steps: list[str]) -> Any:
    def _stub(*, run_id: str | None = None, **_: Any) -> Diagnosis:
        return Diagnosis(
            run_id=run_id,
            failure_class=failure_class,
            matched_signature="(stub)",
            error_excerpt="(stub)",
            proposed_fix=list(fix_steps),
        )

    return _stub


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def test_extract_run_ids_returns_hex_tokens() -> None:
    alert = {
        "detail": (
            "queue failed: ids 8aca84337774f023896e82f4 and f0853708841f79b9d3c22cf8 both errored"
        )
    }
    ids = _extract_run_ids(alert)
    assert "8aca84337774f023896e82f4" in ids
    assert "f0853708841f79b9d3c22cf8" in ids


def test_extract_run_ids_dedupes_and_keeps_order() -> None:
    alert = {"detail": "x abc1234567890def y abc1234567890def z"}
    assert _extract_run_ids(alert) == ["abc1234567890def"]


def test_extract_run_ids_ignores_short_tokens() -> None:
    alert = {"detail": "see commit abc1234 or in 2026"}  # 7 chars and a year
    assert _extract_run_ids(alert) == []


def test_max_severity_ranks_error_above_warn() -> None:
    assert (
        _max_severity([{"severity": "warn"}, {"severity": "error"}, {"severity": "info"}])
        == "error"
    )


def test_max_severity_empty_is_ok() -> None:
    assert _max_severity([]) == "ok"


# ---------------------------------------------------------------------------
# _build_action_list
# ---------------------------------------------------------------------------


def test_action_list_ranks_error_first() -> None:
    alerts = [
        {
            "code": "queue_failures_over_threshold",
            "severity": "error",
            "detail": "run abc1234567890def",
        },
        {"code": "doc_graph_broken", "severity": "warn", "detail": "no run id here"},
    ]
    diagnoses = [
        Diagnosis(
            run_id="abc1234567890def",
            failure_class="litellm_400",
            matched_signature="(stub)",
            error_excerpt="(stub)",
            proposed_fix=["fix 1"],
        )
    ]
    actions = _build_action_list(alerts, diagnoses)
    assert actions[0]["severity"] == "error"
    assert actions[0]["failure_class"] == "litellm_400"
    # The non-run-id alert appears too (without a per-step expansion).
    assert any(a["failure_class"] == "doc_graph_broken" for a in actions)


def test_action_list_dedupes_same_step_across_runs() -> None:
    alerts = [
        {"code": "x", "severity": "warn", "detail": "run abc1234567890def"},
        {"code": "y", "severity": "warn", "detail": "run def4567890abcdef"},
    ]
    same_fix = ["step A"]
    diagnoses = [
        Diagnosis(
            run_id="abc1234567890def",
            failure_class="litellm_400",
            matched_signature="(stub)",
            error_excerpt="(stub)",
            proposed_fix=same_fix,
        ),
        Diagnosis(
            run_id="def4567890abcdef",
            failure_class="litellm_400",  # same class
            matched_signature="(stub)",
            error_excerpt="(stub)",
            proposed_fix=same_fix,  # same step
        ),
    ]
    actions = _build_action_list(alerts, diagnoses)
    step_a_count = sum(1 for a in actions if a["step"] == "step A")
    assert step_a_count == 1


# ---------------------------------------------------------------------------
# monitor — pipeline integration
# ---------------------------------------------------------------------------


def test_monitor_returns_clean_report_when_no_alerts() -> None:
    out = monitor(audit_brief_fn=_audit_stub(alerts=[], brief="ALL GOOD"))
    assert isinstance(out, HealthReport)
    assert out.severity == "ok"
    assert out.action_list == []
    assert out.has_actions is False
    assert out.brief == "ALL GOOD"


def test_monitor_chains_review_then_debug_per_run_id() -> None:
    alerts = [
        {
            "code": "queue_failures_over_threshold",
            "severity": "error",
            "detail": "run abc1234567890def crashed",
        }
    ]
    diagnose_fn = _diagnose_stub("litellm_auth_error", ["check master key", "restart litellm"])
    out = monitor(
        audit_brief_fn=_audit_stub(alerts=alerts),
        diagnose_run_fn=diagnose_fn,
    )
    assert out.severity == "error"
    assert len(out.diagnoses) == 1
    assert out.diagnoses[0].failure_class == "litellm_auth_error"
    # Action list includes the diagnostic steps.
    steps = {a["step"] for a in out.action_list}
    assert "check master key" in steps
    assert "restart litellm" in steps


def test_monitor_surfaces_review_pipeline_failure() -> None:
    def _failing_audit(**_kwargs: Any) -> LabHealthReview:
        return LabHealthReview(brief="", pipeline_ok=False, error="steward crashed")

    out = monitor(audit_brief_fn=_failing_audit)
    assert out.review_pipeline_ok is False
    assert "steward crashed" in (out.error or "")
    assert out.severity == "ok"  # default; no alerts to rank
