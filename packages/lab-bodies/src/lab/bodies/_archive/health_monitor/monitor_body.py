"""Health monitor body — chain review_pipeline → debugger.

Produces a structured `HealthReport` carrying:

- ``brief`` — the steward's morning brief (rendered by review_pipeline)
- ``alerts`` — the review_pipeline alerts (issues with severity ≥ warn)
- ``diagnoses`` — debugger output for each alert that references a
  specific failed run id (parsed from the alert detail)
- ``action_list`` — ranked, de-duped action items synthesized from the
  diagnoses (per-failure-class proposed fixes)
- ``severity`` — the maximum severity across alerts (``"ok"`` if none)

The body is pure-composition: it doesn't itself decide WHAT the fix
should be — it lets debugger do that. It only decides WHICH alerts get
diagnostic follow-up (today: anything whose alert detail contains a
parseable run id; the regex is intentionally conservative).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from lab.bodies.debugger import diagnose_run
from lab.bodies.debugger.debugger_body import Diagnosis
from lab.bodies._archive.review_pipeline import LabHealthReview, audit_brief

#: Regex for run_id-shaped tokens in alert details. Run ids are 16-32
#: lowercase hex strings (synthesizer / runner generate them that way).
_RUN_ID_RE = re.compile(r"\b([0-9a-f]{16,32})\b")

#: Map from review_pipeline issue severity to a sort weight for action
#: ranking. Higher = more urgent.
_SEVERITY_RANK = {"error": 2, "warn": 1, "info": 0}


@dataclass
class HealthReport:
    """Output of `health_monitor.monitor`."""

    brief: str
    alerts: list[dict[str, Any]] = field(default_factory=list)
    diagnoses: list[Diagnosis] = field(default_factory=list)
    action_list: list[dict[str, Any]] = field(default_factory=list)
    severity: str = "ok"
    review_pipeline_ok: bool = True
    error: str | None = None

    @property
    def has_actions(self) -> bool:
        return bool(self.action_list)


def _extract_run_ids(alert: dict[str, Any]) -> list[str]:
    """Pick run-id-shaped tokens out of `alert['detail']`."""
    detail = str(alert.get("detail") or "")
    return list(dict.fromkeys(_RUN_ID_RE.findall(detail)))  # ordered dedupe


def _max_severity(alerts: list[dict[str, Any]]) -> str:
    if not alerts:
        return "ok"
    best: str = max(
        (a.get("severity", "warn") for a in alerts),
        key=lambda s: _SEVERITY_RANK.get(s, 0),
    )
    return best


def _build_action_list(
    alerts: list[dict[str, Any]],
    diagnoses: list[Diagnosis],
) -> list[dict[str, Any]]:
    """Rank and de-duplicate the diagnosis fix steps into a flat action list.

    Each action carries:
      - ``severity`` (from the originating alert; or ``"warn"`` if the
        alert wasn't linked)
      - ``failure_class`` (from the diagnosis)
      - ``step`` (the fix-step string)
      - ``source`` (the run_id or alert code that produced it)

    Steps are deduped by (failure_class, step) so the operator doesn't see
    the same line twice when two run-ids share a failure mode.
    """
    seen: set[tuple[str, str]] = set()
    actions: list[dict[str, Any]] = []
    # First, alert-level actions (alerts without a parseable run_id).
    alerts_with_runs = {rid: a for a in alerts for rid in _extract_run_ids(a)}
    for alert in alerts:
        rids = _extract_run_ids(alert)
        if rids:
            continue
        # No run-id; surface the alert detail as a single action.
        key = (alert.get("code", "alert"), alert.get("detail", ""))
        if key not in seen:
            seen.add(key)
            actions.append(
                {
                    "severity": alert.get("severity", "warn"),
                    "failure_class": alert.get("code", "unclassified"),
                    "step": alert.get("detail", ""),
                    "source": f"alert:{alert.get('code', '?')}",
                }
            )
    # Then, per-diagnosis fix steps.
    for diag in diagnoses:
        rid = diag.run_id or "?"
        sev = "warn"
        # Carry severity from the matching alert when we can find it.
        for alert in alerts:
            if rid in _extract_run_ids(alert):
                sev = alert.get("severity", "warn")
                break
        _ = alerts_with_runs  # documented for the reader; alerts_with_runs
        # could be used for richer source tagging later
        for step in diag.proposed_fix:
            key = (diag.failure_class, step)
            if key not in seen:
                seen.add(key)
                actions.append(
                    {
                        "severity": sev,
                        "failure_class": diag.failure_class,
                        "step": step,
                        "source": f"run:{rid}",
                    }
                )
    # Rank: error > warn > info.
    actions.sort(key=lambda a: _SEVERITY_RANK.get(a["severity"], 0), reverse=True)
    return actions


def monitor(
    *,
    steward_model: str = "gemma4-12b",
    queue_failure_threshold: int = 0,
    gpu_temp_threshold_c: int = 80,
    broken_deps_threshold: int = 5,
    timeout: int = 90,
    litellm_key: str | None = None,
    diagnose_run_fn: Any = diagnose_run,
    audit_brief_fn: Any = audit_brief,
) -> HealthReport:
    """Produce the steward brief, then debug each alerted failure.

    ``diagnose_run_fn`` and ``audit_brief_fn`` are injectable for tests.
    The defaults bind to the real bodies.

    Tier per ADR-026: this body is tier-0 (steward is private). Even if
    the caller passes a cloud `steward_model`, the runtime gate refuses.
    """
    review: LabHealthReview = audit_brief_fn(
        steward_model=steward_model,
        queue_failure_threshold=queue_failure_threshold,
        gpu_temp_threshold_c=gpu_temp_threshold_c,
        broken_deps_threshold=broken_deps_threshold,
        timeout=timeout,
        litellm_key=litellm_key,
    )
    if not review.pipeline_ok:
        return HealthReport(
            brief="",
            review_pipeline_ok=False,
            error=review.error or "review_pipeline failed",
        )

    # Walk alerts; for each, diagnose any run-id mentioned.
    diagnoses: list[Diagnosis] = []
    for alert in review.alerts:
        for rid in _extract_run_ids(alert):
            diagnoses.append(diagnose_run_fn(run_id=rid))

    action_list = _build_action_list(list(review.alerts), diagnoses)
    severity = _max_severity(list(review.alerts))
    return HealthReport(
        brief=review.brief,
        alerts=list(review.alerts),
        diagnoses=diagnoses,
        action_list=action_list,
        severity=severity,
    )


__all__ = ["HealthReport", "monitor"]
