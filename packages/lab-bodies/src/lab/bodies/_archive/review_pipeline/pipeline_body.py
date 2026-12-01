"""Review-pipeline body — steward (morning brief) → watchdog critic.

Watchdog critic checks (deterministic, no LLM):

  1. **queue_failures_over_threshold** — `pueue_status.recent_failures`
     length > `queue_failure_threshold` (default 0). Severity escalates
     by count (1-3 = warn, ≥4 = error).
  2. **gpu_temp_over_threshold** — `gpu_state.temp_c` >
     `gpu_temp_threshold_c` (default 80). Severity = warn at threshold,
     error at +10°C.
  3. **doc_graph_broken** — `doc_health.broken_deps_count` >
     `broken_deps_threshold` (default 5).
  4. **unauthored_experiments_stale** — `unauthored_experiments` entries
     where `completed_at` is older than 7 days. The author-gap is the
     lab's most common reason for forgotten work.
  5. **brief_missing_sections** — the brief markdown is expected to have
     5 sections (`## Queue`, `## GPU`, `## Doc graph`, `## MLflow / experiments`,
     `## Findings + author gap`); flag any missing.

The critic does NOT modify the brief. Returns `{brief, issues, alerts}`
where `alerts` is the subset of `issues` with severity ≥ warn — these
are the actionable items the operator (or follow-on automation) should
care about.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from lab.bodies.steward.steward import report as steward_report
from lab.platform.composition import PipelineResult, pipeline

#: Section headings the brief should contain. The steward's system
#: prompt enumerates them; missing one is a brief-quality regression.
_EXPECTED_SECTIONS: tuple[str, ...] = (
    "## Queue",
    "## GPU",
    "## Doc graph",
    "## MLflow",
    "## Findings",
)


@dataclass
class LabHealthReview:
    """Output of `review_pipeline.audit_brief`."""

    brief: str
    issues: list[dict[str, Any]] = field(default_factory=list)
    alerts: list[dict[str, Any]] = field(default_factory=list)
    steward_output: dict[str, Any] = field(default_factory=dict)
    pipeline_ok: bool = True
    error: str | None = None
    error_stage: str | None = None

    @property
    def has_alerts(self) -> bool:
        return bool(self.alerts)


def _tool_result(steward_output: dict[str, Any], name: str) -> dict[str, Any] | None:
    """Pick the latest result dict from steward's tool_results matching `name`."""
    for entry in reversed(steward_output.get("tool_results") or []):
        if isinstance(entry, dict) and entry.get("name") == name:
            result = entry.get("result")
            if isinstance(result, dict):
                return result
    return None


def _check_queue(steward_output: dict[str, Any], *, threshold: int) -> list[dict[str, Any]]:
    res = _tool_result(steward_output, "pueue_status")
    if res is None or not res.get("ok"):
        return [
            {
                "code": "queue_status_unavailable",
                "severity": "info",
                "detail": "steward did not call pueue_status or it failed",
            }
        ]
    failures = res.get("recent_failures") or []
    if len(failures) <= threshold:
        return []
    severity = "error" if len(failures) >= 4 else "warn"
    return [
        {
            "code": "queue_failures_over_threshold",
            "severity": severity,
            "detail": (
                f"{len(failures)} recent pueue failures (threshold {threshold}); "
                f"top: {[f.get('label') or '<no-label>' for f in failures[:3]]}"
            ),
        }
    ]


def _check_gpu(steward_output: dict[str, Any], *, temp_threshold_c: int) -> list[dict[str, Any]]:
    res = _tool_result(steward_output, "gpu_state")
    if res is None or not res.get("ok"):
        return []
    temp = res.get("temp_c")
    if not isinstance(temp, int):
        return []
    if temp <= temp_threshold_c:
        return []
    severity = "error" if temp >= temp_threshold_c + 10 else "warn"
    return [
        {
            "code": "gpu_temp_over_threshold",
            "severity": severity,
            "detail": f"GPU temp {temp}C above threshold {temp_threshold_c}C",
        }
    ]


def _check_doc_graph(
    steward_output: dict[str, Any], *, broken_deps_threshold: int
) -> list[dict[str, Any]]:
    res = _tool_result(steward_output, "doc_health")
    if res is None or not res.get("ok"):
        return []
    broken = res.get("broken_deps_count")
    if not isinstance(broken, int):
        return []
    if broken <= broken_deps_threshold:
        return []
    return [
        {
            "code": "doc_graph_broken",
            "severity": "warn",
            "detail": (
                f"{broken} broken doc-deps in the lab zone (threshold "
                f"{broken_deps_threshold}); see steward's top_broken_deps"
            ),
        }
    ]


def _check_unauthored_age(steward_output: dict[str, Any]) -> list[dict[str, Any]]:
    res = _tool_result(steward_output, "unauthored_experiments")
    if res is None or not res.get("ok"):
        return []
    cutoff = datetime.now(UTC) - timedelta(days=7)
    stale: list[str] = []
    for exp in res.get("experiments") or []:
        ca = exp.get("completed_at")
        if not isinstance(ca, str):
            continue
        try:
            dt = datetime.fromisoformat(ca.replace("Z", "+00:00"))
        except ValueError:
            continue
        if dt < cutoff:
            stale.append(str(exp.get("slug")))
    if not stale:
        return []
    return [
        {
            "code": "unauthored_experiments_stale",
            "severity": "warn",
            "detail": (
                f"{len(stale)} experiments completed >7 days ago without a "
                f"finding: {stale[:3]}{'...' if len(stale) > 3 else ''}"
            ),
        }
    ]


def _check_brief_sections(brief: str) -> list[dict[str, Any]]:
    if not brief.strip():
        return [
            {
                "code": "brief_empty",
                "severity": "error",
                "detail": "steward produced no brief markdown",
            }
        ]
    missing = []
    for section in _EXPECTED_SECTIONS:
        if not re.search(rf"^\s*{re.escape(section)}", brief, re.MULTILINE | re.IGNORECASE):
            missing.append(section)
    if missing:
        return [
            {
                "code": "brief_missing_sections",
                "severity": "warn",
                "detail": f"brief missing expected sections: {missing}",
            }
        ]
    return []


_SEVERITY_ORDER = {"info": 0, "warn": 1, "error": 2}


def _watchdog_check(
    steward_output: dict[str, Any],
    *,
    queue_failure_threshold: int,
    gpu_temp_threshold_c: int,
    broken_deps_threshold: int,
) -> dict[str, Any]:
    """Pure-logic watchdog stage. Returns `{brief, issues, alerts}`."""
    brief = steward_output.get("brief") or ""
    issues: list[dict[str, Any]] = []
    issues.extend(_check_brief_sections(brief))
    issues.extend(_check_queue(steward_output, threshold=queue_failure_threshold))
    issues.extend(_check_gpu(steward_output, temp_threshold_c=gpu_temp_threshold_c))
    issues.extend(_check_doc_graph(steward_output, broken_deps_threshold=broken_deps_threshold))
    issues.extend(_check_unauthored_age(steward_output))
    alerts = [i for i in issues if _SEVERITY_ORDER.get(i.get("severity", "warn"), 1) >= 1]
    return {"brief": brief, "issues": issues, "alerts": alerts}


def _wrap_steward(
    *,
    model: str,
    max_tool_calls: int,
    timeout: int,
    litellm_key: str | None,
) -> Any:
    """Stage callable: ignore `initial_input`, call steward.report."""

    def stage(_: Any) -> dict[str, Any]:
        return steward_report(
            model=model,
            max_tool_calls=max_tool_calls,
            timeout=timeout,
            litellm_key=litellm_key,
        )

    return stage


def _wrap_watchdog(
    *,
    queue_failure_threshold: int,
    gpu_temp_threshold_c: int,
    broken_deps_threshold: int,
) -> Any:
    def stage(steward_output: Any) -> dict[str, Any]:
        if not isinstance(steward_output, dict):
            raise TypeError(
                f"watchdog expected steward_output dict; got {type(steward_output).__name__}"
            )
        return _watchdog_check(
            steward_output,
            queue_failure_threshold=queue_failure_threshold,
            gpu_temp_threshold_c=gpu_temp_threshold_c,
            broken_deps_threshold=broken_deps_threshold,
        )

    return stage


def audit_brief(
    *,
    steward_model: str = "gemma4-12b",
    max_tool_calls: int = 12,
    timeout: int = 90,
    queue_failure_threshold: int = 0,
    gpu_temp_threshold_c: int = 80,
    broken_deps_threshold: int = 5,
    litellm_key: str | None = None,
) -> LabHealthReview:
    """Produce a steward brief and watchdog-audit it.

    Returns :class:`LabHealthReview`. ``review.has_alerts`` is True iff any
    issue is ≥ warn severity; that's the watchdog signal.

    Tier per ADR-026: the steward actor is in PRIVATE_ACTORS, so this body
    cannot route cloud regardless of `steward_model`. A tier-1 model id
    here will be refused by the runtime gate.
    """
    stages = [
        (
            "steward",
            _wrap_steward(
                model=steward_model,
                max_tool_calls=max_tool_calls,
                timeout=timeout,
                litellm_key=litellm_key,
            ),
        ),
        (
            "watchdog",
            _wrap_watchdog(
                queue_failure_threshold=queue_failure_threshold,
                gpu_temp_threshold_c=gpu_temp_threshold_c,
                broken_deps_threshold=broken_deps_threshold,
            ),
        ),
    ]
    pr: PipelineResult = pipeline(stages, initial_input=None)
    steward_output = pr.stage_outputs[0] if pr.stage_outputs else {}
    if not pr.ok:
        return LabHealthReview(
            brief="",
            steward_output=steward_output if isinstance(steward_output, dict) else {},
            pipeline_ok=False,
            error=pr.error,
            error_stage=pr.error_stage_name,
        )
    watchdog = pr.stage_outputs[1] if len(pr.stage_outputs) > 1 else {}
    if not isinstance(watchdog, dict):
        watchdog = {}
    return LabHealthReview(
        brief=watchdog.get("brief", ""),
        issues=list(watchdog.get("issues") or []),
        alerts=list(watchdog.get("alerts") or []),
        steward_output=steward_output if isinstance(steward_output, dict) else {},
        pipeline_ok=True,
    )


__all__ = ["LabHealthReview", "_watchdog_check", "audit_brief"]
