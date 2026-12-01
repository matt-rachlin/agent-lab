"""lab.bodies.router — pick the right deployable for a task hint.

Pure-logic meta-body. Given a task hint (e.g. ``"research"``,
``"finding"``, ``"review"``, ``"debug"``, ``"fanout"``, ``"judge"``)
plus the task's primary input, route to the matching deployable
multi-agent body and return its native output.

Lookup table:

  hint           → body                          input arg name
  ---------------------------------------------------------------
  research       → research_pipeline.answer      question
  fanout         → research_fanout.fanout_answer question
  finding        → finding_pipeline.draft_and_review  slug
  review         → review_pipeline.audit_brief   (no input)
  debug          → debugger.diagnose_run         run_id (or error=)
  judge          → judge_ensemble.judge_with_ensemble  prompt + judges

Unknown hints fall to ``"research"`` (most general) with an info note.

Sole purpose: give the operator ONE command (`lab router run`) that
dispatches to whichever body fits, instead of memorizing six different
subcommands. The router does NOT itself reason about which body fits —
the hint comes from the caller (a higher-level body or human). For LLM-
driven hint inference, add a single-call classifier in front.

Orthogonal to the hint axis, the ADR-070 ``strategy="orchestration"`` seam
routes single-vs-multi-agent via the frozen ``should_orchestrate`` contract.
Deployed callers route under :data:`DEPLOYED_ROUTER_CONFIG` (provably
DEFAULT-SINGLE, EXP-072 KILL); the multi branch is reachable only behind an
explicit escalating ``RouterConfig`` (the in-EXP path).
"""

from lab.bodies.router.router_body import (
    DEPLOYED_ROUTER_CONFIG,
    RouterResult,
    route,
    signals_from_task_spec,
)

__all__ = [
    "DEPLOYED_ROUTER_CONFIG",
    "RouterResult",
    "route",
    "signals_from_task_spec",
]
