"""lab.bodies.debugger — diagnose a failing lab run + propose a fix.

Two-stage pipeline:

    [classify]   pure-logic failure-mode classifier reading the run's
                 experiment_runs row + (optionally) trace markdown +
                 recent commits touching the relevant module
        → [propose]  pure-logic proposed-fix renderer that, per failure
                     class, emits a runbook-style next-action checklist

Both stages are deterministic — no LLM. The body is therefore tier-0,
free, fast, and idempotent: run it twice on the same row, get the same
diagnosis. The operator (or follow-on automation) applies the fix.

Recognized failure classes:
- ``preflight_overlap`` — ADR-009 dataset-overlap gate fired
- ``preflight_tier_authority`` — ADR-026 tier authority refusal
- ``litellm_400`` — LiteLLM returned 4xx on a tools/chat call
- ``stage_error_researcher`` / ``stage_error_verifier`` — composition pipeline
- ``stage_resolution_unknown_stage`` — composition_cell unknown stage name
- ``tasks_not_found_suite`` — pbs- suite never registered (EXP-018 gotcha)
- ``unknown`` — none of the above signatures matched

Sixth deployable multi-agent body; sister of `review_pipeline` (one is
proactive watchdog, this one is reactive debugger).
"""

from lab.bodies.debugger.debugger_body import (
    AgentlessDiagnosis,
    Diagnosis,
    agentless_diagnose,
    diagnose_run,
)

__all__ = ["AgentlessDiagnosis", "Diagnosis", "agentless_diagnose", "diagnose_run"]
