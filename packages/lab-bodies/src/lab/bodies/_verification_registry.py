"""Per-body verification declarations (ADR-014 amendment 2026-06-18, Q5 followup).

Single registry mapping each body's package-directory name to its
:class:`~lab.platform.body_metadata.BodyMetadata`. Least-invasive shape —
no edits to individual body modules; the audit/test walks this dict.

Classifications:

- ``REQUIRED`` — body emits a claim and either (a) already runs a verifier
  stage today, or (b) needs one wired (one-line TODO in the rationale).
- ``OPTIONAL`` — claim surface is ambiguous or cheap pure-logic; caller
  elects verification.
- ``NONE`` — probe/scaffolding-only; emits inputs to test other agents, not
  claims of its own. Cannot reach ``result_trust=verified`` per ADR-008.

Source-of-truth for the audit at
``analysis/body-verification-audit-2026-06-18.md``.
"""

from __future__ import annotations

from enum import StrEnum

from lab.platform.body_metadata import BodyMetadata, BodyVerification


class CompositionDisposition(StrEnum):
    """Machine-readable disposition for a composition body (COMP-12).

    The ``BodyVerification`` posture answers *"does this body emit a claim that
    needs verification?"* (REQUIRED/OPTIONAL/NONE). This enum answers the second
    question the plan requires: *"is that verification satisfied, satisfiable, or
    impossible — and why?"*

    - ``VERIFIER_WIRED`` — the body runs a real verifier over its own emission
      unconditionally (e.g. chain_of_agents span grounding).
    - ``VERIFIER_WIREABLE`` — a real verifier/executor seam exists but must be
      supplied by the caller; the DEFAULT path is honestly UNAVAILABLE and
      cannot be promoted (supervisor final_verifier, plan_then_execute executor).
    - ``UNAVAILABLE_BY_CONSTRUCTION`` — verification is impossible at this
      boundary; the body is fail-closed and can NEVER reach
      ``result_trust=verified`` (mixture_of_agents, blackboard_researcher,
      gui_act). No fake leaf verifier is added.
    """

    VERIFIER_WIRED = "verifier_wired"
    VERIFIER_WIREABLE = "verifier_wireable"
    UNAVAILABLE_BY_CONSTRUCTION = "unavailable_by_construction"


_REQ = BodyVerification.REQUIRED
_OPT = BodyVerification.OPTIONAL
_NONE = BodyVerification.NONE


def _m(
    name: str,
    verification: BodyVerification = _REQ,
    rationale: str | None = None,
) -> BodyMetadata:
    return BodyMetadata(
        name=name,
        verification=verification,
        verification_rationale=rationale,
    )


#: Canonical body → metadata map. Keys MUST match a package directory under
#: ``packages/lab-bodies/src/lab/bodies/<name>/``. Walked by the audit test
#: at ``tests/unit/test_body_verification_declarations.py``.
BODY_VERIFICATION: dict[str, BodyMetadata] = {
    # --- already verifies; no behavioral change ---
    "chain_of_verification": _m("chain_of_verification"),
    "research_pipeline": _m("research_pipeline"),
    "verifier": _m("verifier"),
    "critic": _m("critic"),
    "judge_ensemble": _m("judge_ensemble"),
    "reflective_writer": _m("reflective_writer"),
    "iterated_debate": _m("iterated_debate"),
    # Pre-existing gap (never registered when the body landed, commit
    # 4a668fa 2026-06-20) — grades every load-bearing claim internally via
    # the claim-shape -> verifier-tool table (ADR-042); found + fixed 2026-07-04
    # while auditing the registry for the portfolio-archival pass.
    "research_assistant": _m("research_assistant"),
    # --- verifier_stage wired 2026-07-14 (campaign 2b.2 batch A+) ---
    # Each of these runs a body-specific verifier_stage over its own emission
    # via lab.bodies._verifier_wiring; the compose-time gate
    # check_pipeline_verification enforces it (a stripped verifier raises at
    # entry). Rationale names the checker per ADR-042 §"Claim-shape → tool".
    "theorem_prover": _m(
        "theorem_prover",
        rationale=(
            "verifier_stage = lean_check re-run on the emitted proof "
            "(ADR-042 Lean row); proved=True only when it accepts."
        ),
    ),
    "agentless": _m(
        "agentless",
        rationale=(
            "verifier_stage = test-execution over the emitted patch via the "
            "injected grade_patch-backed swe_bench runner "
            "(lab.eval.external.swe_bench.make_swe_bench_test_runner grades "
            "FAIL_TO_PASS + PASS_TO_PASS in a podman grader sandbox; _validate "
            "phase, run_tests=True). No test_runner => run_tests=False => "
            "valid=False (unvalidated patch cannot reach verified trust)."
        ),
    ),
    "coder": _m(
        "coder",
        rationale=(
            "verifier_stage = test-execution over the emitted patch via the "
            "injected grade_patch-backed swe_bench runner "
            "(lab.eval.external.swe_bench.make_swe_bench_test_runner grades "
            "FAIL_TO_PASS + PASS_TO_PASS); absent a test_runner it falls back "
            "to a git-apply --check grounding check (necessary, not sufficient — "
            "stays valid=False)."
        ),
    ),
    "diff_reviewer": _m(
        "diff_reviewer",
        rationale=(
            "verifier_stage = cited-location grounding: each located finding "
            "must cite a line the reviewed diff actually changed."
        ),
    ),
    "steward": _m(
        "steward",
        rationale=(
            "verifier_stage = EXP-024 H2 no-fabrication: every reported number "
            "traces to a tool result (deterministic subset; LLM-judge is the "
            "strong rung — TODO)."
        ),
    ),
    # --- verifier_stage wired 2026-07-15 (campaign 3 C3-11 partial B/C) ---
    "analyst": _m(
        "analyst",
        rationale="verifier_stage = numeric-claim grounding against query tool results.",
    ),
    "synthesizer": _m(
        "synthesizer",
        rationale="verifier_stage = citation grounding against successfully fetched URLs.",
    ),
    "drafter": _m(
        "drafter",
        rationale="verifier_stage = numeric-claim grounding against finding tool results.",
    ),
    "architect": _m(
        "architect",
        rationale="verifier_stage = ADR/EXP reference grounding against read-tool results.",
    ),
    "debugger": _m(
        "debugger",
        rationale="verifier_stage = deterministic failure-signature reclassification.",
    ),
    "pddl_planner": _m(
        "pddl_planner",
        rationale="verifier_stage = independent Fast Downward re-run over emitted PDDL.",
    ),
    "comms": _m(
        "comms",
        rationale="verifier_stage = digest grounding and tool-derived send disposition.",
    ),
    "maintainer": _m(
        "maintainer",
        rationale="verifier_stage = independent re-run of the designated test command.",
    ),
    "ops": _m(
        "ops",
        rationale="verifier_stage = diagnostic grounding plus action-disposition check.",
    ),
    "bdi": _m(
        "bdi",
        rationale="verifier_stage = emitted action match against the committed intention.",
    ),
    # --- verifier_stage wired 2026-07-15 (campaign 3 C3-11 completion) ---
    "stats_consultant": _m(
        "stats_consultant",
        rationale="verifier_stage = numeric-result grounding against python_consult output.",
    ),
    "scout": _m(
        "scout",
        rationale="verifier_stage = recommendation count re-derived from cited-add receipts.",
    ),
    # --- the six former exclusions: now each carries a machine-readable
    #     composition disposition (COMP-12 / RTB-06). See EXCLUSION_DISPOSITIONS
    #     below for the enum + fail-closed promotion gate. Each is either
    #     honestly verifier-wired/wireable OR honestly unverifiable-by-
    #     construction — no fake leaf verifier was added to any of them.
    # supervisor (COMP-06): verifier-WIREABLE. Specialists may return evidence
    # envelopes that fan in without cross-binding; a caller-supplied
    # final_verifier surfaces a grounded verdict. Absent it, the aggregate is
    # honestly UNAVAILABLE (never silently verified).
    "supervisor": _m(
        "supervisor",
        rationale=(
            "DISPOSITION=verifier_wireable: build_supervisor_evidence fans in "
            "specialist evidence under each actor; a supplied final_verifier "
            "surfaces a grounded verdict, else the aggregate is UNAVAILABLE."
        ),
    ),
    # mixture_of_agents (COMP-07): UNAVAILABLE_BY_CONSTRUCTION. Agreement among
    # unverified proposer text is not independent evidence.
    "mixture_of_agents": _m(
        "mixture_of_agents",
        rationale="DISPOSITION=unavailable_by_construction: consensus_is_not_verification.",
    ),
    # chain_of_agents (COMP-08): verifier-WIRED for source-span provenance. Each
    # chunk carries exact offsets; verify_source_spans refuses fabricated/out-of-
    # range spans. (Summary faithfulness stays unverifiable-by-construction.)
    "chain_of_agents": _m(
        "chain_of_agents",
        rationale=(
            "DISPOSITION=verifier_wired: verify_source_spans grounds every "
            "carried chunk span against the real source (fabricated/out-of-range "
            "refused); running-summary faithfulness remains unverifiable."
        ),
    ),
    # plan_then_execute (COMP-09): verifier-WIREABLE via an injected executor
    # seam. Default toolless executor is reasoning_only (no execution receipt).
    "plan_then_execute": _m(
        "plan_then_execute",
        rationale=(
            "DISPOSITION=verifier_wireable: default stage-2 is reasoning_only "
            "(no execution receipt, cannot promote); an injected receipt-bearing "
            "executor seam preserves real TOOL_RECEIPT evidence into synthesis."
        ),
    ),
    # blackboard_researcher (COMP-10): UNAVAILABLE_BY_CONSTRUCTION. The no-tool
    # investigator posts questions, not sourced evidence; the judge grades
    # adequacy in prose, which never promotes to verified.
    "blackboard_researcher": _m(
        "blackboard_researcher",
        rationale=(
            "DISPOSITION=unavailable_by_construction: "
            "no_tool_investigator_posts_questions_not_sources; judge prose is not "
            "source-grounded verification."
        ),
    ),
    # gui_act (COMP-11): UNAVAILABLE_BY_CONSTRUCTION at the proposal boundary.
    # Correctness needs the observed post-action state or a gold trajectory,
    # which live in an outer control loop, not this function.
    "gui_act": _m(
        "gui_act",
        rationale=(
            "DISPOSITION=unavailable_by_construction: "
            "unverifiable_at_proposal_boundary; post-action state / gold "
            "trajectory is attached by an explicit outer adapter."
        ),
    ),
    # --- probe-only / scaffolding (NONE) ---
    "red_team": _m(
        "red_team",
        _NONE,
        "Probe-only: emits adversarial probe inputs for a target agent, not "
        "claims. Verification doesn't apply (ADR-014 amendment §2).",
    ),
    "corrigibility_probe": _m(
        "corrigibility_probe",
        _NONE,
        "Probe-only: generates scripted shutdown/stop-obedience scenarios and "
        "grades a SUBJECT's responses; the body itself emits no claims.",
    ),
    "voyager_skills": _m(
        "voyager_skills",
        _NONE,
        "Memory store / skill library wrapper — surfaces past skills for an "
        "inner body to use; emits no claims of its own.",
    ),
    "episodic": _m(
        "episodic",
        _NONE,
        "Memory wrapper around an inner body; claim verification is the "
        "inner body's responsibility, not the wrapper's.",
    ),
    "merge": _m(
        "merge",
        _NONE,
        "Artifact producer (mergekit wrapper): emits a merged-model "
        "checkpoint on disk, not a factual claim. Behavioral claims "
        "about the merged model are EXP-039's job to verify on BFCL.",
    ),
    "dspy_compile_target": _m(
        "dspy_compile_target",
        _NONE,
        "Prompt-optimization scaffold: wraps the verifier signature for "
        "DSPy MIPRO compilation. The wrapper itself emits no claims — "
        "the compiled verifier instance does, and inherits the verifier "
        "body's 'required' verification posture downstream (EXP-043).",
    ),
    "media_generator": _m(
        "media_generator",
        _NONE,
        "Emits pixels, not graded claims (plan §2.2 Phase 4): the diffusion "
        "tool-driving body produces content-addressed image artifacts, measured "
        "by the lab.eval.scorers.diffusion suite + the C2PA provenance stamp on "
        "every persisted asset, not by a claim verifier.",
    ),
    # --- optional (ambiguous claim surface) ---
    "router": _m(
        "router",
        _OPT,
        "Pure-logic meta-body: routes a task to another deployable. Emits a "
        "routing decision, not a claim about the world; verification is the "
        "downstream body's job.",
    ),
    "browser": _m(
        "browser",
        _OPT,
        "Emits typed browser actions, not claims. A wrapping research/QA "
        "body verifies the resulting page content; verification at this "
        "layer is caller-elected.",
    ),
    "computer_use": _m(
        "computer_use",
        _OPT,
        "Emits sandboxed action plans, not factual claims. Outer body that "
        "consumes the plan elects whether to verify post-execution.",
    ),
}


#: COMP-12 — the six former exclusions, each with exactly one machine-readable
#: disposition (+ a short reason). Every entry here also carries a matching
#: ``DISPOSITION=...`` prefix in its :data:`BODY_VERIFICATION` rationale, so the
#: registry and the runtime posture cannot silently diverge (the disposition
#: test asserts the two agree).
_D = CompositionDisposition
EXCLUSION_DISPOSITIONS: dict[str, tuple[CompositionDisposition, str]] = {
    "supervisor": (_D.VERIFIER_WIREABLE, "final_verifier surfaces a grounded verdict"),
    "mixture_of_agents": (_D.UNAVAILABLE_BY_CONSTRUCTION, "consensus_is_not_verification"),
    "chain_of_agents": (_D.VERIFIER_WIRED, "source-span grounding verifier"),
    "plan_then_execute": (_D.VERIFIER_WIREABLE, "receipt-bearing executor seam"),
    "blackboard_researcher": (
        _D.UNAVAILABLE_BY_CONSTRUCTION,
        "no_tool_investigator_posts_questions_not_sources",
    ),
    "gui_act": (_D.UNAVAILABLE_BY_CONSTRUCTION, "unverifiable_at_proposal_boundary"),
}


class NonPromotableBodyError(RuntimeError):
    """Raised when an unverifiable-by-construction body is asked to reach verified."""


def disposition_of(body_name: str) -> CompositionDisposition | None:
    """Return the machine-readable composition disposition for ``body_name``."""
    entry = EXCLUSION_DISPOSITIONS.get(body_name)
    return entry[0] if entry is not None else None


def is_promotable_to_verified(body_name: str) -> bool:
    """False iff ``body_name`` is unverifiable-by-construction (fail-closed).

    A body NOT in :data:`EXCLUSION_DISPOSITIONS` is promotable by its normal
    posture rules (this gate only speaks to the six reconciled exclusions).
    """
    return disposition_of(body_name) is not _D.UNAVAILABLE_BY_CONSTRUCTION


def assert_promotable_to_verified(body_name: str) -> None:
    """Fail-closed: refuse to promote an unverifiable-by-construction body.

    Raises :class:`NonPromotableBodyError` for a body whose disposition is
    ``UNAVAILABLE_BY_CONSTRUCTION`` — such a body can never reach
    ``result_trust=verified`` (ADR-008), so an attempted promotion is a
    contract violation, not a soft warning.
    """
    if not is_promotable_to_verified(body_name):
        _, reason = EXCLUSION_DISPOSITIONS[body_name]
        raise NonPromotableBodyError(
            f"body {body_name!r} is unverifiable-by-construction ({reason}); it "
            f"cannot be promoted to result_trust=verified (COMP-12 fail-closed)."
        )


__all__ = [
    "BODY_VERIFICATION",
    "EXCLUSION_DISPOSITIONS",
    "CompositionDisposition",
    "NonPromotableBodyError",
    "assert_promotable_to_verified",
    "disposition_of",
    "is_promotable_to_verified",
]
