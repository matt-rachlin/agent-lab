"""lab.bodies.review_pipeline — steward → watchdog critic deployable.

Third production multi-agent deployable. Same shape as `finding_pipeline`
(LLM generator → pure-logic auditor) applied to lab state: the steward
produces a morning brief; the watchdog critic checks the brief for
required sections AND inspects the steward's raw tool_results for
alert conditions (queue failures over threshold, GPU temperature over
threshold, broken doc-deps over threshold, unauthored experiments older
than 7 days).

Exits non-zero when any alert trips — designed to wire into a
systemd-timer-style daily-watchdog: brief gets written either way, the
process exit code tells the operator (or follow-on automation) whether
to escalate.

Tier per ADR-026: critic is pure-logic, so body's tier = steward's tier.
Steward is locked tier-0 (in PRIVATE_ACTORS); therefore this body is
also tier-0, full stop. Cloud routing is structurally forbidden.
"""

from lab.bodies._archive.review_pipeline.pipeline_body import (
    LabHealthReview,
    audit_brief,
)

__all__ = ["LabHealthReview", "audit_brief"]
