"""lab.bodies.health_monitor — review_pipeline + debugger chained.

Body-of-bodies. Calls :mod:`lab.bodies.review_pipeline` to produce a
morning brief + alert list, then for each alert that references a
specific failed run id it calls :mod:`lab.bodies.debugger` to classify
the failure and emit a proposed fix.

The result is a single "what's broken AND what to do about it" report
the operator (or follow-on automation) can act on without context-
switching across multiple subcommands.

Tier per ADR-026: review_pipeline is steward-backed (tier-0 only), and
debugger is pure-logic (no model call). The whole body is therefore
tier-0; cloud routing is structurally forbidden.

The body itself contains no LLM call — it composes two existing bodies
and produces a structured `HealthReport`. The composition is hot-path
cheap: at most ``N_review_alerts + 1`` body invocations per call, none
parallel (the debugger is pure-logic so parallel is unnecessary).
"""

from lab.bodies._archive.health_monitor.monitor_body import (
    HealthReport,
    monitor,
)

__all__ = ["HealthReport", "monitor"]
