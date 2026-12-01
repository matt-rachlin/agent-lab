"""Theorem-prover body — Lean 4 tactic-search loop (ADR-029).

Wraps :func:`lab.agent.tools.lean_check.lean_check` with retrieval +
try-then-backtrack tactic search. The body never writes to disk and
never raises on missing infrastructure — ``lean`` not on PATH yields
``proved=False`` with the soft-degrade reason surfaced upstream
(matches the Phase 0 #7 contract).

Phase 2 scope: the retrieval step is a stub (Mathlib KB not vendored
yet); the tactic-search loop is real. When the lab gains a Mathlib KB,
:func:`_retrieve_premises` is the seam.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel, ConfigDict, Field

from lab.agent.tools.lean_check import lean_check
from lab.bodies._verifier_wiring import VERIFIER_STAGE, assert_verifier_wired, verify_emission
from lab.core.settings import Settings, get_settings
from lab.platform.agent_runtime import AgentResult, run_agent
from lab.platform.composition import Verdict, VerifierBackend

if TYPE_CHECKING:
    # ADR-017 DAG: lab-eval sits ABOVE lab-bodies, so a runtime import would be a
    # forbidden upward edge (ARCH-1). `Judge` is used only as a type annotation
    # (`from __future__ import annotations` makes it a string), so import it under
    # TYPE_CHECKING — no runtime dependency, and the import-linter contract is
    # configured with exclude_type_checking_imports.
    from lab.eval.framework import Judge

logger = logging.getLogger(__name__)

_DEFAULT_MODEL = "qwen3-4b-ft-toolcall-q4-latest"

#: ADR-014 §5 pipeline: the prover emits a proof, then a ``verifier_stage``
#: re-checks it (ADR-042 row "Lean 4 theorem + proof" → ``lean_check``). The
#: body runs :func:`assert_verifier_wired` over this list at entry so a caller
#: cannot strip the verifier and still emit a "proved" claim.
_PIPELINE_STAGES = ["theorem_prover", VERIFIER_STAGE]

_SYSTEM = """You are the THEOREM-PROVER phase of a Lean 4 tactic-search \
loop. You see a Lean 4 theorem statement, an optional list of retrieved \
Mathlib lemma names you may cite, and the diagnostics from any prior \
failed proof attempts. Produce ONE candidate proof.

Hard rules:
- Output ONLY the Lean 4 proof body. No prose, no fenced markdown, no \
commentary.
- Begin the proof with `:= by` for tactic mode or `:=` for a proof term. \
The lean_check tool concatenates your output directly after the \
theorem statement, so the leading `:=` is REQUIRED.
- Do NOT restate the theorem. Output the proof body only.
- Prefer concise tactic blocks: `rfl`, `decide`, `simp`, `norm_num`, \
`ring`, `linarith`, `omega`, `exact ...`, `intro ... ; ...`. Combine \
with `<;>` and `;` where useful.
- Avoid `sorry`. We treat `sorry`-containing proofs as failures.
- If prior attempts failed, READ the kernel diagnostics and pick a \
different tactic. Do not repeat a failed proof verbatim."""


# ---------------------------------------------------------------------------
# Models
# ---------------------------------------------------------------------------


class TheoremProverConfig(BaseModel):
    """Configuration for a :func:`theorem_prover` run."""

    model_config = ConfigDict(frozen=True)

    max_tactic_attempts: int = Field(default=8, ge=1, le=64)
    lean_timeout_sec: int = Field(default=30, ge=1, le=120)
    use_retrieval: bool = True
    model: str = _DEFAULT_MODEL
    timeout: int = Field(default=120, ge=10)


class ProofAttempt(BaseModel):
    """One LLM-proposed proof plus the Lean kernel's verdict.

    ``tactics_tried`` is a list per the Phase 2 API spec — we store the
    candidate proof as a single-element list (``[full_proof_text]``).
    The list shape leaves room for future per-tactic decomposition
    (LeanDojo-style step replay) without breaking the public surface.
    """

    model_config = ConfigDict(frozen=True)

    tactics_tried: list[str] = Field(
        default_factory=list,
        description="Candidate proof text for this attempt (single-element list today).",
    )
    lean_check_status: str = Field(
        description=(
            "Mirror of lean_check status: accepted | rejected | partial | "
            "timed_out | unavailable | error. Surfaced verbatim to keep "
            "the soft-degrade contract auditable."
        )
    )
    reason: str = Field(
        default="",
        description="Kernel diagnostic (rejected/timed_out) or soft-degrade reason (unavailable).",
    )


class TheoremProverResult(BaseModel):
    """Output of :func:`theorem_prover`."""

    model_config = ConfigDict(frozen=True)

    theorem_statement: str
    attempts: list[ProofAttempt] = Field(default_factory=list)
    proved: bool = False
    final_proof: str | None = None
    retrieval_premises: list[str] = Field(default_factory=list)
    #: Verdict of the downstream ``verifier_stage`` (ADR-014 §5). ``valid`` is
    #: True iff an independent :func:`lean_check` accepts the emitted
    #: ``final_proof``; ``None`` only when the body was constructed before the
    #: verifier ran (never on a returned result). A ``proved`` result whose
    #: ``verifier_verdict.valid`` is False must NOT be treated as verified.
    verifier_verdict: Verdict | None = None

    # ADR-029-aligned aliases for two cases that callers will probe.
    @property
    def proved_status(self) -> str:
        """Convenience: final status string (the last attempt's status,
        or ``no_attempts`` when the loop never ran).
        """

        if not self.attempts:
            return "no_attempts"
        return self.attempts[-1].lean_check_status


# ---------------------------------------------------------------------------
# Retrieval — Phase 2 stub
# ---------------------------------------------------------------------------


def _retrieve_premises(theorem: str) -> list[str]:
    """Return candidate Mathlib lemma names for ``theorem``.

    Phase 2 stub: returns an empty list and logs a warning so callers
    know retrieval is currently no-op. The signature is stable —
    when the lab gains a Mathlib KB this function is the wiring point
    for a LeanDojo-style retriever.

    TODO: wire LeanDojo / Mathlib KB. Until then, the prover runs on
    whatever tactics the LLM can pull from its own weights; retrieval-
    augmented proving is the next milestone (see EXP-046 follow-ups).
    """

    del theorem  # accepted for the future-stable signature; unused today.
    logger.warning(
        "theorem_prover: premise retrieval is a Phase 2 stub (no Mathlib KB). "
        "Returning empty premise list; LLM will rely on its own weights."
    )
    return []


# ---------------------------------------------------------------------------
# LLM call
# ---------------------------------------------------------------------------


def _final_assistant(res: AgentResult) -> str:
    """Pluck the last non-empty assistant message. Mirrors logic_lm."""

    for msg in reversed(res.messages):
        if msg.get("role") != "assistant":
            continue
        content = msg.get("content")
        if isinstance(content, str) and content.strip() and not msg.get("tool_calls"):
            return content.strip()
    for msg in reversed(res.messages):
        if msg.get("role") == "assistant":
            content = msg.get("content")
            if isinstance(content, str) and content.strip():
                return content.strip()
    return ""


def _build_user_prompt(
    *,
    theorem_statement: str,
    premises: list[str],
    prior_attempts: list[ProofAttempt],
) -> str:
    """Build the per-attempt user prompt.

    Includes the theorem, the retrieved premise list (if any), and the
    full diagnostic from every prior failed attempt so the model can
    avoid repeating the same tactic and can react to the kernel's
    feedback.
    """

    parts: list[str] = [
        "Lean 4 theorem to prove:",
        "```lean",
        theorem_statement.rstrip(),
        "```",
        "",
    ]
    if premises:
        parts.append("Retrieved Mathlib premises (you may cite these):")
        parts.append("\n".join(f"  - {p}" for p in premises))
        parts.append("")
    else:
        parts.append("Retrieved Mathlib premises: (none — retrieval unavailable)")
        parts.append("")
    if prior_attempts:
        parts.append(f"Prior failed attempts ({len(prior_attempts)}):")
        for i, att in enumerate(prior_attempts, start=1):
            diag = att.reason.strip() or "(no diagnostic)"
            proof_text = "\n".join(att.tactics_tried).rstrip()
            parts.append(f"--- attempt {i} ({att.lean_check_status}) ---")
            parts.append("Proof tried:")
            parts.append(proof_text)
            parts.append("Kernel diagnostic:")
            parts.append(diag[:600])
            parts.append("")
        parts.append("Pick a DIFFERENT tactic for this attempt.")
        parts.append("")
    parts.append("Output the proof body only, beginning with `:= by` or `:=`.")
    return "\n".join(parts)


def _llm_call(
    *,
    settings: Settings,
    litellm_key: str,
    user: str,
    actor: str,
    model: str,
    timeout: int,
) -> AgentResult:
    """Toolless single-turn LLM call via :func:`run_agent`."""

    return run_agent(
        settings=settings,
        litellm_key=litellm_key,
        model=model,
        system=_SYSTEM,
        user=user,
        tools=[],
        actor=actor,
        max_turns=1,
        max_tool_calls=1,
        timeout=timeout,
    )


# ---------------------------------------------------------------------------
# lean_check status → loop verdict
# ---------------------------------------------------------------------------


def _normalize_status(raw: Any) -> str:
    """Map the lean_check status string into the body's vocabulary.

    The Phase-2 API spec uses ``'proved' | 'rejected' | 'unavailable' |
    'timeout'``; ``lean_check`` itself emits ``'accepted' | 'rejected' |
    'partial' | 'timed_out' | 'unavailable' | 'error'``. We keep
    ``lean_check_status`` faithful to the tool (auditable surface area)
    but map equivalents into the loop control flow below.
    """

    if not isinstance(raw, str):
        return "error"
    return raw


# ---------------------------------------------------------------------------
# verifier_stage backend (ADR-042 row "Lean 4 theorem + proof")
# ---------------------------------------------------------------------------


def _lean_verifier_backend(cfg: TheoremProverConfig) -> VerifierBackend:
    """Backend for the ``verifier_stage``: re-run :func:`lean_check` on the
    emitted proof and map its status to a :class:`Verdict`.

    ``claim`` is the theorem statement; ``context`` is the emitted proof body.
    An empty proof (the body proved nothing) short-circuits to
    ``valid=False`` with no Lean call. Otherwise the proof is independently
    re-checked — ``accepted`` → ``valid=True``; anything else (rejected /
    timed_out / unavailable / error) → ``valid=False`` with the status in the
    reason. Soft-degrade per ADR-042: a host without ``lean`` yields
    ``unavailable`` → ``valid=False`` (unverified), never a raise.
    """

    def backend(claim: str, context: str) -> Verdict:
        proof = context.strip()
        if not proof:
            return Verdict(valid=False, reason="no proof emitted; nothing to verify")
        result = lean_check(theorem=claim, proof=context, timeout_sec=cfg.lean_timeout_sec)
        status = str(result.get("status", "error"))
        if status == "accepted":
            return Verdict(valid=True, reason="lean_check accepted the emitted proof")
        detail = str(result.get("reason") or result.get("output") or "").strip()[:200]
        return Verdict(valid=False, reason=f"lean_check status={status}: {detail}")

    return backend


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


def theorem_prover(
    *,
    theorem_statement: str,
    config: TheoremProverConfig | None = None,
    judge: Judge | None = None,
    litellm_key: str | None = None,
) -> TheoremProverResult:
    """Run the retrieve → propose → lean_check loop on ``theorem_statement``.

    Args:
        theorem_statement: A Lean 4 theorem declaration, e.g.
            ``"theorem ex1 : 1 + 1 = 2"``. The ``:= ...`` proof body is
            generated by the loop and must NOT be included here.
        config: :class:`TheoremProverConfig`. Defaults applied when
            ``None``.
        judge: Reserved for future audit hooks (mirrors
            :func:`lab.bodies.logic_lm.logic_lm`); currently unused but
            kept in the signature so symbolic-bdi compositions don't
            have to special-case this body.
        litellm_key: Override the configured LiteLLM key.

    Returns:
        :class:`TheoremProverResult` with the theorem, every attempt
        (proof + kernel status + diagnostic), the ``proved`` joint,
        the final accepted proof (or ``None``), and the retrieved
        premises (empty in the Phase 2 stub).

    Notes:
        - ``status="accepted"`` from ``lean_check`` stops the loop with
          ``proved=True``. ``"rejected"`` / ``"partial"`` / ``"timed_out"``
          feed back into the next attempt with the kernel's diagnostic
          in the prompt. ``"unavailable"`` exits immediately with
          ``proved=False`` (soft-degrade; Lean not on this box).
        - ``"partial"`` (a ``sorry``-containing proof) is treated as a
          failed attempt — the loop keeps trying because we want a
          fully-verified proof, not a placeholder.
        - The body never raises on missing infrastructure. A host
          without ``lean`` returns a single attempt with
          ``lean_check_status="unavailable"`` and a soft-degrade reason.
    """

    cfg = config or TheoremProverConfig()
    settings = get_settings()
    key = litellm_key if litellm_key is not None else settings.litellm_key
    _ = judge  # reserved hook; see docstring.

    # Compose-time gate (ADR-014 §5): fail fast unless a verifier_stage runs
    # after this REQUIRED body. See _PIPELINE_STAGES.
    assert_verifier_wired(body_name="theorem_prover", stages=_PIPELINE_STAGES)

    premises: list[str] = _retrieve_premises(theorem_statement) if cfg.use_retrieval else []
    attempts: list[ProofAttempt] = []
    proved = False
    final_proof: str | None = None

    for attempt_idx in range(cfg.max_tactic_attempts):
        user_prompt = _build_user_prompt(
            theorem_statement=theorem_statement,
            premises=premises,
            prior_attempts=attempts,
        )
        llm_res = _llm_call(
            settings=settings,
            litellm_key=key,
            user=user_prompt,
            actor="theorem_prover",
            model=cfg.model,
            timeout=cfg.timeout,
        )
        candidate = _final_assistant(llm_res)

        check = lean_check(
            theorem=theorem_statement,
            proof=candidate,
            timeout_sec=cfg.lean_timeout_sec,
        )
        status = _normalize_status(check.get("status"))
        reason_raw = check.get("reason") or check.get("output") or ""
        reason = str(reason_raw).strip()

        attempts.append(
            ProofAttempt(
                tactics_tried=[candidate],
                lean_check_status=status,
                reason=reason[:1000],
            )
        )

        if status == "accepted":
            logger.debug(
                "theorem_prover: accepted on attempt %d/%d",
                attempt_idx + 1,
                cfg.max_tactic_attempts,
            )
            proved = True
            final_proof = candidate
            break

        if status == "unavailable":
            logger.info(
                "theorem_prover: lean unavailable on this host — soft-degrade exit. reason=%s",
                reason,
            )
            break

        # status in {"rejected", "partial", "timed_out", "error"} — try again.

    # verifier_stage (ADR-042): independently re-check the emitted proof. A
    # proof the body believes accepted is re-run through lean_check; a run
    # with no proof (unavailable / exhausted attempts) yields valid=False.
    verdict = verify_emission(
        backend=_lean_verifier_backend(cfg),
        claim=theorem_statement,
        context=final_proof or "",
    )
    # Guard: never report proved=True if the independent verifier disagrees
    # (e.g. a nondeterministic Lean host). The verifier is authoritative.
    if proved and not verdict.valid:
        logger.warning(
            "theorem_prover: loop claimed proved but verifier_stage rejected: %s",
            verdict.reason,
        )
        proved = False

    return TheoremProverResult(
        theorem_statement=theorem_statement,
        attempts=attempts,
        proved=proved,
        final_proof=final_proof if proved else None,
        retrieval_premises=premises,
        verifier_verdict=verdict,
    )


__all__ = [
    "ProofAttempt",
    "TheoremProverConfig",
    "TheoremProverResult",
    "theorem_prover",
]
