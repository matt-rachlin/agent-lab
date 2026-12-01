"""Shared verifier_stage wiring for claim-emitting bodies (ADR-014 §5, ADR-042).

The 2026-06-18 ADR-014 amendment makes ``verifier_stage`` required-by-default
for any ``REQUIRED`` body: a pipeline that emits the body's claim MUST run a
downstream ``verifier_stage`` before that claim can reach
``result_trust=verified`` (ADR-008). The compose-time gate that enforces this
is :func:`lab.platform.composition.check_pipeline_verification`.

Two integration points feed that gate:

- The **sweep runner** (:mod:`lab.sweep.runner.composition_cell`) maps sweep
  stage roles → body names via ``STAGE_TO_BODY`` and gates the mapped
  pipeline. Bodies that only ever run as sweep stages are covered there.
- A **body that runs its own internal pipeline** (like
  :mod:`lab.bodies.research_pipeline`) is NOT seen by the sweep runner, so it
  must run the gate itself. This module is the body-side wiring for that case.

A body adopting this module:

1. declares its pipeline stage list, ending in :data:`VERIFIER_STAGE`, and
   calls :func:`assert_verifier_wired` at entry (fail-fast if a caller strips
   the verifier — the same ``IncompatibleCompositionError`` the sweep runner
   raises);
2. builds the platform-layer ``verifier_stage`` with a body-specific backend
   via :func:`verify_emission` and surfaces the :class:`Verdict` on its result.

The backend is where the bodies differ — ADR-042 §"Claim-shape → tool table"
is explicit that verification is claim-shape-specific, not a single decorator:

- ``theorem_prover``   → ``lean_check`` (the emitted proof compiles);
- ``agentless`` / ``coder`` → test-execution (the emitted patch's tests pass);
- ``diff_reviewer``    → cited-location grounding (each finding cites a real
  diff line);
- ``steward``          → source grounding (each reported count traces to a
  tool result — the EXP-024 H2 no-fabrication discipline).
"""

from __future__ import annotations

from typing import cast

from lab.bodies._verification_registry import disposition_of
from lab.bodies.registry import posture_map
from lab.platform.composition import (
    Verdict,
    VerifierBackend,
    check_pipeline_verification,
    make_verifier_stage,
)

#: Platform-layer generic verifier stage role — the key registered in
#: :data:`lab.platform.composition.STAGE_REGISTRY` and a member of
#: :data:`lab.platform.composition.VERIFIER_STAGE_NAMES`. Placing this name
#: AFTER a REQUIRED body in a stage list satisfies the gate's
#: downstream-verifier rule.
VERIFIER_STAGE = "verifier_stage"


def assert_verifier_wired(*, body_name: str, stages: list[str]) -> None:
    """Compose-time gate: fail fast unless ``stages`` runs a ``verifier_stage``
    after the claim-emitting ``body_name``.

    Threads the live posture for ``body_name`` (REQUIRED for every body that
    adopts this module) into
    :func:`lab.platform.composition.check_pipeline_verification`. Raises
    :class:`lab.platform.composition.IncompatibleCompositionError` if the
    body's claim-emitting stage has no downstream verifier — identical to the
    error the sweep runner raises when a sweep YAML forgets the verifier stage.

    This is the assertion that makes the gate *real* for a self-composing
    body: strip the ``verifier_stage`` from ``stages`` and the body refuses to
    run rather than emitting an ungated (and therefore un-verifiable) claim.
    """
    check_pipeline_verification(stages, body_postures=posture_map([body_name]))


def verify_emission(*, backend: VerifierBackend, claim: str, context: str = "") -> Verdict:
    """Run the platform-layer ``verifier_stage`` (built from ``backend``) on a
    single emission and return its :class:`Verdict` (``valid`` + ``reason``).

    Goes through :func:`lab.platform.composition.make_verifier_stage` so the
    body uses the same single-claim stage contract any composition author gets
    from ``STAGE_REGISTRY["verifier_stage"]`` — the backend is the only
    body-specific part.
    """
    stage = make_verifier_stage(backend=backend)
    # `Stage` is typed `Callable[[Any], Any]`; the verifier_stage always
    # returns the backend's `Verdict`.
    return cast("Verdict", stage({"claim": claim, "context": context}))


def unverifiable_emission(*, body_name: str, reason: str = "") -> Verdict:
    """Explicit **fail-closed** verdict for an unverifiable-by-construction body.

    COMP-12: the shared helper previously only supported a *wired* verifier. A
    body whose composition disposition is ``UNAVAILABLE_BY_CONSTRUCTION`` (e.g.
    ``mixture_of_agents``, ``blackboard_researcher``, ``gui_act``) must fail
    closed — it returns ``Verdict(valid=False, ...)`` so a caller can never read
    an absent verifier as a pass. Calling this for a body that IS verifiable is a
    programming error and raises.
    """
    disposition = disposition_of(body_name)
    if disposition is None:
        # Not one of the reconciled exclusions — refuse to fabricate a verdict.
        raise ValueError(
            f"unverifiable_emission({body_name!r}) has no composition disposition; "
            "this helper is only for the reconciled exclusion bodies (COMP-12)."
        )
    from lab.bodies._verification_registry import CompositionDisposition

    if disposition is not CompositionDisposition.UNAVAILABLE_BY_CONSTRUCTION:
        raise ValueError(
            f"body {body_name!r} disposition is {disposition.value!r}, not "
            "unavailable_by_construction; wire its real verifier instead of "
            "returning a fail-closed verdict."
        )
    detail = f": {reason}" if reason else ""
    return Verdict(valid=False, reason=f"unverifiable_by_construction[{body_name}]{detail}")


__all__ = [
    "VERIFIER_STAGE",
    "assert_verifier_wired",
    "unverifiable_emission",
    "verify_emission",
]
