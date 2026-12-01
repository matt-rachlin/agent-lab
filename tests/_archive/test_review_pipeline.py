"""Unit tests for `lab.bodies.review_pipeline` (steward → watchdog body)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from lab.bodies._archive.review_pipeline.pipeline_body import (
    LabHealthReview,
    _watchdog_check,
    audit_brief,
)

_CLEAN_BRIEF = """## Queue
- 12 done, 0 failures.
## GPU
- 38% util, 70C.
## Doc graph
- 2 broken refs (within threshold).
## MLflow / experiments
- 2 experiments finalized today.
## Findings + author gap
- 0 stale experiments.
"""


def _steward_stub(*, brief: str, tool_results: list[dict[str, Any]]) -> Any:
    def _stub(**kwargs: Any) -> dict[str, Any]:
        return {
            "brief": brief,
            "tool_results": tool_results,
            "tool_calls": 6,
            "stop": "stop",
        }

    return _stub


# ---------------------------------------------------------------------------
# clean state → no alerts
# ---------------------------------------------------------------------------


def test_watchdog_clean_lab() -> None:
    steward_out = {
        "brief": _CLEAN_BRIEF,
        "tool_results": [
            {"name": "pueue_status", "args": {}, "result": {"ok": True, "recent_failures": []}},
            {"name": "gpu_state", "args": {}, "result": {"ok": True, "temp_c": 70}},
            {"name": "doc_health", "args": {}, "result": {"ok": True, "broken_deps_count": 2}},
            {
                "name": "unauthored_experiments",
                "args": {},
                "result": {"ok": True, "experiments": []},
            },
        ],
    }
    out = _watchdog_check(
        steward_out,
        queue_failure_threshold=0,
        gpu_temp_threshold_c=80,
        broken_deps_threshold=5,
    )
    assert out["issues"] == []
    assert out["alerts"] == []


# ---------------------------------------------------------------------------
# queue failures
# ---------------------------------------------------------------------------


def test_watchdog_flags_queue_failures_warn() -> None:
    steward_out = {
        "brief": _CLEAN_BRIEF,
        "tool_results": [
            {
                "name": "pueue_status",
                "args": {},
                "result": {
                    "ok": True,
                    "recent_failures": [
                        {"label": "x", "id": 1},
                        {"label": "y", "id": 2},
                    ],
                },
            }
        ],
    }
    out = _watchdog_check(
        steward_out,
        queue_failure_threshold=0,
        gpu_temp_threshold_c=80,
        broken_deps_threshold=5,
    )
    codes = {i["code"]: i["severity"] for i in out["issues"]}
    assert codes["queue_failures_over_threshold"] == "warn"


def test_watchdog_flags_queue_failures_error_when_many() -> None:
    steward_out = {
        "brief": _CLEAN_BRIEF,
        "tool_results": [
            {
                "name": "pueue_status",
                "args": {},
                "result": {
                    "ok": True,
                    "recent_failures": [{"label": str(i)} for i in range(5)],
                },
            }
        ],
    }
    out = _watchdog_check(
        steward_out,
        queue_failure_threshold=0,
        gpu_temp_threshold_c=80,
        broken_deps_threshold=5,
    )
    qf = next(i for i in out["issues"] if i["code"] == "queue_failures_over_threshold")
    assert qf["severity"] == "error"


# ---------------------------------------------------------------------------
# GPU
# ---------------------------------------------------------------------------


def test_watchdog_flags_gpu_temp_warn() -> None:
    steward_out = {
        "brief": _CLEAN_BRIEF,
        "tool_results": [{"name": "gpu_state", "args": {}, "result": {"ok": True, "temp_c": 85}}],
    }
    out = _watchdog_check(
        steward_out,
        queue_failure_threshold=0,
        gpu_temp_threshold_c=80,
        broken_deps_threshold=5,
    )
    g = next(i for i in out["issues"] if i["code"] == "gpu_temp_over_threshold")
    assert g["severity"] == "warn"


def test_watchdog_flags_gpu_temp_error_when_critical() -> None:
    steward_out = {
        "brief": _CLEAN_BRIEF,
        "tool_results": [{"name": "gpu_state", "args": {}, "result": {"ok": True, "temp_c": 92}}],
    }
    out = _watchdog_check(
        steward_out,
        queue_failure_threshold=0,
        gpu_temp_threshold_c=80,
        broken_deps_threshold=5,
    )
    g = next(i for i in out["issues"] if i["code"] == "gpu_temp_over_threshold")
    assert g["severity"] == "error"


# ---------------------------------------------------------------------------
# Doc graph
# ---------------------------------------------------------------------------


def test_watchdog_flags_broken_doc_deps() -> None:
    steward_out = {
        "brief": _CLEAN_BRIEF,
        "tool_results": [
            {"name": "doc_health", "args": {}, "result": {"ok": True, "broken_deps_count": 12}}
        ],
    }
    out = _watchdog_check(
        steward_out,
        queue_failure_threshold=0,
        gpu_temp_threshold_c=80,
        broken_deps_threshold=5,
    )
    codes = {i["code"] for i in out["issues"]}
    assert "doc_graph_broken" in codes


# ---------------------------------------------------------------------------
# Stale unauthored experiments
# ---------------------------------------------------------------------------


def test_watchdog_flags_stale_unauthored_experiments() -> None:
    old = (datetime.now(UTC) - timedelta(days=14)).isoformat()
    fresh = (datetime.now(UTC) - timedelta(days=2)).isoformat()
    steward_out = {
        "brief": _CLEAN_BRIEF,
        "tool_results": [
            {
                "name": "unauthored_experiments",
                "args": {},
                "result": {
                    "ok": True,
                    "experiments": [
                        {"slug": "STALE-001", "completed_at": old},
                        {"slug": "FRESH-001", "completed_at": fresh},
                    ],
                },
            }
        ],
    }
    out = _watchdog_check(
        steward_out,
        queue_failure_threshold=0,
        gpu_temp_threshold_c=80,
        broken_deps_threshold=5,
    )
    stale = next((i for i in out["issues"] if i["code"] == "unauthored_experiments_stale"), None)
    assert stale is not None
    assert "STALE-001" in stale["detail"]
    assert "FRESH-001" not in stale["detail"]


# ---------------------------------------------------------------------------
# Brief sections
# ---------------------------------------------------------------------------


def test_watchdog_flags_missing_sections() -> None:
    bad_brief = "## Queue\n- ok\n"  # only 1 of 5 sections
    steward_out = {"brief": bad_brief, "tool_results": []}
    out = _watchdog_check(
        steward_out,
        queue_failure_threshold=0,
        gpu_temp_threshold_c=80,
        broken_deps_threshold=5,
    )
    missing = next(i for i in out["issues"] if i["code"] == "brief_missing_sections")
    assert "## GPU" in missing["detail"]


def test_watchdog_flags_empty_brief() -> None:
    out = _watchdog_check(
        {"brief": "", "tool_results": []},
        queue_failure_threshold=0,
        gpu_temp_threshold_c=80,
        broken_deps_threshold=5,
    )
    empty = next(i for i in out["issues"] if i["code"] == "brief_empty")
    assert empty["severity"] == "error"


# ---------------------------------------------------------------------------
# audit_brief — full pipeline
# ---------------------------------------------------------------------------


def test_audit_brief_happy_path(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "lab.bodies.review_pipeline.pipeline_body.steward_report",
        _steward_stub(
            brief=_CLEAN_BRIEF,
            tool_results=[
                {"name": "pueue_status", "args": {}, "result": {"ok": True, "recent_failures": []}},
                {"name": "gpu_state", "args": {}, "result": {"ok": True, "temp_c": 70}},
            ],
        ),
    )
    out = audit_brief()
    assert isinstance(out, LabHealthReview)
    assert out.pipeline_ok is True
    assert out.has_alerts is False
    assert "## Queue" in out.brief


def test_audit_brief_steward_crash(monkeypatch: pytest.MonkeyPatch) -> None:
    def _boom(**kwargs: Any) -> dict[str, Any]:
        raise RuntimeError("steward timed out")

    monkeypatch.setattr("lab.bodies.review_pipeline.pipeline_body.steward_report", _boom)
    out = audit_brief()
    assert out.pipeline_ok is False
    assert out.error_stage == "steward"
    assert "timed out" in (out.error or "")
