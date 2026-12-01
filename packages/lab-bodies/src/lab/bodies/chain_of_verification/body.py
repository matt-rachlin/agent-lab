"""Chain-of-Verification body — answer → plan-verify → verify → revise."""

from __future__ import annotations

import json
import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field

from lab.bodies._episodic_types import PriorMemory, format_prior_memory_preamble
from lab.core.settings import get_settings
from lab.platform.agent_runtime import AgentResult, run_agent

_WRITER_SYSTEM = """You are the lab's drafter. Given a question, write \
your best attempt at a complete answer. Be specific — include concrete \
facts, dates, numbers, names — even if you're not 100% sure. The \
verification stage will check them. Don't hedge excessively; a \
confident draft is easier to verify than a hedged one. Skip preamble."""

_PLANNER_SYSTEM = """You are the lab's verification planner. You'll \
see a question and an initial draft answer. Your job is to identify \
the SPECIFIC factual claims in the draft that should be independently \
verified, and emit verification questions for each.

Return EXACTLY one JSON object as your entire response:

{"questions": [
  "What is <specific fact 1>?",
  "Did <specific event 2> happen in <claimed time>?",
  ...
]}

Rules:
- 2 to 6 questions. Fewer is fine if the draft has few verifiable claims.
- Each question must be SELF-CONTAINED — the verifier sees ONLY the \
question (no draft, no other questions). It cannot reference "the \
above" or "this claim."
- Focus on FACTUAL claims (numbers, dates, named entities, causal \
relations). Skip subjective claims and obvious truisms.
- Phrase as direct questions, not as "verify that ..." prompts."""

_VERIFIER_SYSTEM = """You are the lab's fact verifier. Answer the \
user's question to the best of your ability. Be brief. If you're not \
sure, say so plainly ("I don't know" / "I'm not confident"). DO NOT \
hedge with multiple possibilities — pick the most likely answer and \
state it. If the question contains a false premise, say so."""

_REVISER_SYSTEM = """You are the lab's reviser. You'll see (a) the \
original question, (b) the writer's initial draft, and (c) a list of \
verification Q/A pairs. Each verification answer was produced \
INDEPENDENTLY — the verifier didn't see the draft, so its answers are \
not biased toward agreeing.

Your job: produce the final answer to the original question, USING \
the verification answers as ground truth. If a verification answer \
contradicts the draft, FIX THE DRAFT. If a verifier said "I don't \
know," remove the unsupported claim or hedge it explicitly. If \
verifications confirm the draft, keep it. Skip preamble — just write \
the revised answer."""

_JSON_OBJECT_RE = re.compile(r"\{[\s\S]*\}")


@dataclass
class VerificationQA:
    """One verification question + its independent answer."""

    question: str
    answer: str
    ok: bool = True
    error: str | None = None


@dataclass
class CoVeResult:
    """Output of :func:`chain_of_verification`."""

    final_answer: str
    initial_draft: str = ""
    verifications: list[VerificationQA] = field(default_factory=list)
    planner_parse_ok: bool = True
    stop_writer: str = ""
    stop_planner: str = ""
    stop_reviser: str = ""


def _final_assistant(res: AgentResult) -> str:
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


def _parse_questions(raw: str) -> tuple[list[str], bool]:
    """Parse the planner's JSON questions array."""
    text = raw.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    candidates = [text]
    match = _JSON_OBJECT_RE.search(text)
    if match:
        candidates.append(match.group(0))
    for cand in candidates:
        try:
            obj = json.loads(cand)
        except (json.JSONDecodeError, ValueError):
            continue
        if not isinstance(obj, dict):
            continue
        qs = obj.get("questions")
        if not isinstance(qs, list):
            continue
        out = [str(q).strip() for q in qs if isinstance(q, str) and q.strip()]
        if out:
            return out[:6], True
    return [], False


def _run_one_verifier(
    *,
    settings: object,
    litellm_key: str,
    model: str,
    question: str,
    timeout: int,
) -> VerificationQA:
    try:
        res = run_agent(
            settings=settings,  # type: ignore[arg-type]
            litellm_key=litellm_key,
            model=model,
            system=_VERIFIER_SYSTEM,
            user=question,
            tools=[],
            actor="cove_verifier",
            max_turns=2,
            max_tool_calls=2,
            timeout=timeout,
        )
        return VerificationQA(question=question, answer=_final_assistant(res), ok=True)
    except Exception as exc:
        return VerificationQA(
            question=question,
            answer=f"[error] {type(exc).__name__}: {exc}",
            ok=False,
            error=f"{type(exc).__name__}: {exc}",
        )


def chain_of_verification(
    *,
    question: str,
    writer_model: str = "qwen3-4b-ft-toolcall-q4-latest",
    planner_model: str = "qwen3-4b-ft-toolcall-q4-latest",
    verifier_model: str = "qwen3-4b-ft-toolcall-q4-latest",
    reviser_model: str = "qwen3-4b-ft-toolcall-q4-latest",
    timeout: int = 90,
    max_parallel_verifiers: int = 4,
    litellm_key: str | None = None,
    apply_verification: bool = True,
    prior_memory: PriorMemory = None,
) -> CoVeResult:
    """Answer ``question`` via the Chain-of-Verification pattern.

    Each of the four stages takes an independent model id; a common
    pattern is cheap-local-writer + strong-cloud-planner +
    strong-cloud-verifier + cheap-local-reviser (the cloud model is
    used where hallucination-detection matters most).

    Verification questions are answered in parallel via a
    ThreadPoolExecutor capped at ``max_parallel_verifiers``.

    **Scope guard.** Dhuliawala et al.'s factored variant
    (arXiv:2309.11495, ACL Findings 2024) is empirically defensible
    for **factual / longform generation**. Applied to reasoning or
    code-correctness claims, intrinsic verification has been shown
    net-negative on accuracy (Huang et al. 2024 arXiv:2310.01798;
    Olausson et al. ICLR'24 arXiv:2306.09896; Zhang et al. 2024
    arXiv:2412.14959). Callers using this body for reasoning/code
    correctness should pair with retrieval-grounded or test-grounded
    verification, not intrinsic self-verification alone.

    ``apply_verification`` is the **EXP-031 no-verify control flag**.
    When False, the body returns the writer's draft as
    ``final_answer`` without planning, verifying, or revising. Use as
    the control arm to measure whether verification helps or hurts
    on a given task type.

    ``prior_memory`` follows the ``lab.bodies._episodic_types`` convention:
    ``None`` / empty → byte-identical to the pre-convention body;
    non-empty → prepend the standard preamble to the **writer** user
    prompt only (the writer's draft is what the rest of the pipeline
    consumes, so seeding the writer is the highest-leverage injection
    point). Planner / verifier / reviser stages keep their prompts
    untouched — verification must remain a fresh look.
    """
    settings = get_settings()
    key = litellm_key or settings.litellm_key

    preamble = format_prior_memory_preamble(prior_memory)
    writer_user = f"{preamble}{question}" if preamble else question

    # Stage 1 — writer drafts the answer.
    w_res = run_agent(
        settings=settings,
        litellm_key=key,
        model=writer_model,
        system=_WRITER_SYSTEM,
        user=writer_user,
        tools=[],
        actor="cove_writer",
        max_turns=2,
        max_tool_calls=2,
        timeout=timeout,
    )
    draft = _final_assistant(w_res)

    if not apply_verification:
        # EXP-031 control arm: return the writer's draft as the final
        # answer. No planning, verification, or revision. The
        # CoVeResult ships through unchanged shape so callers can
        # compare with-verification vs without on identical machinery.
        return CoVeResult(
            final_answer=draft,
            initial_draft=draft,
            verifications=[],
            planner_parse_ok=True,
            stop_writer=w_res.stop_reason,
            stop_planner="(planner skipped: apply_verification=False)",
            stop_reviser="(reviser skipped: apply_verification=False)",
        )

    # Stage 2 — planner emits verification questions.
    p_res = run_agent(
        settings=settings,
        litellm_key=key,
        model=planner_model,
        system=_PLANNER_SYSTEM,
        user=(
            f"Original question:\n{question}\n\n"
            f"Initial draft:\n-----\n{draft}\n-----\n\n"
            "Return the JSON verification-questions object."
        ),
        tools=[],
        actor="cove_planner",
        max_turns=2,
        max_tool_calls=2,
        timeout=timeout,
    )
    questions, parse_ok = _parse_questions(_final_assistant(p_res))

    # Stage 3 — verifier answers each question in isolation, in parallel.
    verifications: list[VerificationQA] = []
    if questions:
        with ThreadPoolExecutor(
            max_workers=max(1, min(max_parallel_verifiers, len(questions)))
        ) as pool:
            futures = [
                pool.submit(
                    _run_one_verifier,
                    settings=settings,
                    litellm_key=key,
                    model=verifier_model,
                    question=q,
                    timeout=timeout,
                )
                for q in questions
            ]
            for fut in as_completed(futures):
                verifications.append(fut.result())
        # Preserve the planner's order for the reviser prompt.
        order = {q: i for i, q in enumerate(questions)}
        verifications.sort(key=lambda v: order.get(v.question, 999))

    # Stage 4 — reviser produces the final answer.
    if verifications:
        verify_block = "\n\n".join(
            f"Q: {v.question}\nA: {v.answer}" + (" [verifier errored]" if not v.ok else "")
            for v in verifications
        )
        reviser_user = (
            f"Original question:\n{question}\n\n"
            f"Initial draft:\n-----\n{draft}\n-----\n\n"
            f"Independent verifications:\n-----\n{verify_block}\n-----\n\n"
            "Write the final revised answer."
        )
    else:
        reviser_user = (
            f"Original question:\n{question}\n\n"
            f"Initial draft (no verification questions were generated):\n"
            f"-----\n{draft}\n-----\n\n"
            "Write the final revised answer (or restate the draft if it stands)."
        )

    r_res = run_agent(
        settings=settings,
        litellm_key=key,
        model=reviser_model,
        system=_REVISER_SYSTEM,
        user=reviser_user,
        tools=[],
        actor="cove_reviser",
        max_turns=2,
        max_tool_calls=2,
        timeout=timeout,
    )

    return CoVeResult(
        final_answer=_final_assistant(r_res),
        initial_draft=draft,
        verifications=verifications,
        planner_parse_ok=parse_ok,
        stop_writer=w_res.stop_reason,
        stop_planner=p_res.stop_reason,
        stop_reviser=r_res.stop_reason,
    )


__all__ = ["CoVeResult", "VerificationQA", "chain_of_verification"]
