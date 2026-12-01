"""lab.bodies.reflective_writer — cyclical write→critique→revise (ADR-014 §4).

Tenth deployable multi-agent body. First production use of the cyclical /
quality-gated composition shape: a writer agent drafts; a critic agent
returns `{satisfied: bool, feedback: str}`; if not satisfied, the
writer revises with the critic's feedback in-context; loop until
satisfied OR `max_revisions` exhausted.

The loop is pure orchestration (no extra primitives) on top of
:func:`lab.platform.agent_runtime.run_agent`. Both writer and critic
run as toolless LARs — the writer for prose, the critic for structured
JSON. Useful as the lab's general-purpose writing assistant: findings,
ADRs, runbook drafts, email replies.

Tier per ADR-026: both sub-calls take a model id independently, so
callers can run a tier-0 writer with a tier-1 critic (or vice versa)
when they want a cheap drafter graded by a stronger judge. Actor name
is ``reflective_writer`` (not in PRIVATE_ACTORS).
"""

from lab.bodies.reflective_writer.body import (
    ReflectionResult,
    reflective_write,
)

__all__ = ["ReflectionResult", "reflective_write"]
