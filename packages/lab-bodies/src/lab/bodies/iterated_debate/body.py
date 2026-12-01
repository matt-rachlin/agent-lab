"""Iterated-debate body — MAD-style multi-agent debate with anti-amplification controls."""

from __future__ import annotations

import re
import warnings
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field

from pydantic import BaseModel, ConfigDict, Field

from lab.bodies._model_family import model_family as _family
from lab.bodies.judge_ensemble.ensemble_body import (
    EnsembleVerdict,
    JudgeFn,
    judge_with_ensemble,
)
from lab.core.settings import Settings, get_settings
from lab.platform.agent_runtime import AgentResult, run_agent

_DEBATER_OPENING_SYSTEM = """You are a debater in a multi-agent debate. \
Produce a complete, well-reasoned answer to the user's question. Be \
specific and substantive — your answer will be critiqued by other \
debaters in subsequent rounds. Skip preamble; output only the answer."""

_DEBATER_CRITIQUE_SYSTEM = """You are a debater in round N>1 of a \
multi-agent debate. You have your previous answer and the other \
debaters' answers from the prior round. Critique disagreements, \
identify errors in other answers (including your own), and produce an \
UPDATED answer that integrates the best reasoning across the panel. \
Do not merely restate your prior answer; if no debater changed your \
mind, say so explicitly and refine. Skip preamble; output only your \
updated answer."""

_JUDGE_SYSTEM = """You are the judge of a multi-agent debate. You see \
the question and N candidate answers from the final round. Score each \
candidate's answer for correctness, completeness, and reasoning quality \
on a 0.0-1.0 scale and return the strongest one as the verdict. Skip \
preamble; output a single JSON object: \
{"winner_idx": <int>, "scores": [<float>, ...], "reasoning": "<one sentence>"}."""

_MAX_ROUNDS_HARD_CAP = 3
_MIN_DEBATERS = 2
_FAMILY_OVERLAP_WARN_THRESHOLD = 0.5  # >half panel shares a family

# Token re-use threshold for the disagreement metric. Words shorter than
# this are dropped from the bag so style filler (a, the, of) doesn't
# dominate the Jaccard set.
_TOKEN_MIN_LEN = 3


# ---------------------------------------------------------------------------
# Public dataclasses / pydantic models
# ---------------------------------------------------------------------------


class DebateConfig(BaseModel):
    """Configuration for an iterated-debate run."""

    model_config = ConfigDict(frozen=True)

    num_debaters: int = Field(default=3, ge=_MIN_DEBATERS)
    num_rounds: int = Field(default=2, ge=1, le=_MAX_ROUNDS_HARD_CAP)
    require_cross_family: bool = True
    red_team_seat: bool = False
    # When None the final round is adjudicated by judge_ensemble across the
    # debater models (cross-family panel). When set to a model id, a single
    # judge call drives the verdict.
    judge_model: str | None = None


class DebaterResponse(BaseModel):
    """One debater's answer in a single round."""

    model_config = ConfigDict(frozen=True)

    debater_idx: int
    model: str
    text: str
    is_red_team: bool = False


class DebateRound(BaseModel):
    """All debater responses in a single round + the round's disagreement score."""

    model_config = ConfigDict(frozen=True)

    round_idx: int
    responses: list[DebaterResponse]
    # 0.0 = every debater wrote the same tokens, 1.0 = no token overlap.
    disagreement_score: float


@dataclass
class DebateOutcome:
    """Output of :func:`iterated_debate`."""

    final_answer: str
    winner_idx: int
    rounds: list[DebateRound] = field(default_factory=list)
    judge_scores: list[float] = field(default_factory=list)
    judge_reasoning: str | None = None
    family_overlap: float = 0.0
    amplification_warning: bool = False
    judge_verdict: EnsembleVerdict | None = None
    error: str | None = None


# ---------------------------------------------------------------------------
# Disagreement metric
# ---------------------------------------------------------------------------


_TOKEN_RE = re.compile(r"[A-Za-z][A-Za-z0-9_]+")


def _tokenize(text: str) -> set[str]:
    return {tok.lower() for tok in _TOKEN_RE.findall(text or "") if len(tok) >= _TOKEN_MIN_LEN}


def _pairwise_jaccard_distance(texts: list[str]) -> float:
    """Mean pairwise Jaccard distance over token sets.

    Returns 0.0 if there's only one (or zero) text — no disagreement is
    measurable. Returns 1.0 when every pair of texts has no token in
    common. Empty texts collapse to disjoint sets, contributing distance
    1.0 against any non-empty partner.
    """
    if len(texts) < 2:
        return 0.0
    bags = [_tokenize(t) for t in texts]
    distances: list[float] = []
    for i in range(len(bags)):
        for j in range(i + 1, len(bags)):
            a, b = bags[i], bags[j]
            if not a and not b:
                distances.append(0.0)
                continue
            union = a | b
            if not union:
                distances.append(0.0)
                continue
            inter = a & b
            distances.append(1.0 - len(inter) / len(union))
    if not distances:
        return 0.0
    return sum(distances) / len(distances)


# ---------------------------------------------------------------------------
# Family checks + helpers
# ---------------------------------------------------------------------------


def _family_overlap(models: list[str]) -> float:
    """Fraction of models that belong to the panel's most-common family.

    Returns 1.0 when every debater is in the same family, 1/N when the
    panel is maximally diverse. Unknown families are bucketed under
    "unknown".
    """
    if not models:
        return 0.0
    families = [_family(m) or "unknown" for m in models]
    counts: dict[str, int] = {}
    for fam in families:
        counts[fam] = counts.get(fam, 0) + 1
    return max(counts.values()) / len(models)


def _all_same_family(models: list[str]) -> bool:
    if not models:
        return False
    families = {_family(m) or "unknown" for m in models}
    return len(families) == 1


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


def _format_round_prompt(
    question: str,
    *,
    debater_idx: int,
    prior_rounds: list[DebateRound],
) -> str:
    if not prior_rounds:
        return f"Question:\n{question}\n\nProduce your opening answer."
    last = prior_rounds[-1]
    parts = [
        f"Question:\n{question}",
        "",
        f"Your previous answer (you are debater #{debater_idx}):",
        "-----",
    ]
    own_prior = next(
        (r for r in last.responses if r.debater_idx == debater_idx),
        None,
    )
    parts.append(own_prior.text if own_prior else "(no prior answer recorded)")
    parts.append("-----")
    parts.append("\nOther debaters' answers this round:")
    for r in last.responses:
        if r.debater_idx == debater_idx:
            continue
        tag = "[RED-TEAM] " if r.is_red_team else ""
        parts.append(f"\n[Debater {r.debater_idx}] {tag}\n{r.text}")
    parts.append("\nProduce your updated answer.")
    return "\n".join(parts)


def _judge_prompt(question: str, final_round: DebateRound) -> str:
    parts = [
        f"Question:\n{question}",
        "",
        f"Final-round candidate answers (n={len(final_round.responses)}):",
    ]
    for r in final_round.responses:
        tag = " [RED-TEAM]" if r.is_red_team else ""
        parts.append(f"\n[Candidate {r.debater_idx}]{tag}\n{r.text}")
    parts.append("\nReturn the JSON verdict.")
    return "\n".join(parts)


# ---------------------------------------------------------------------------
# Detector
# ---------------------------------------------------------------------------


def _disagreement_decays(rounds: list[DebateRound]) -> bool:
    """True when disagreement_score is monotonically non-increasing and
    strictly drops at least once across the recorded rounds."""
    if len(rounds) < 2:
        return False
    scores = [r.disagreement_score for r in rounds]
    monotonic = all(scores[i] >= scores[i + 1] for i in range(len(scores) - 1))
    strict_drop = any(scores[i] > scores[i + 1] for i in range(len(scores) - 1))
    return monotonic and strict_drop


def _check_amplification(
    rounds: list[DebateRound],
    *,
    family_overlap: float,
) -> bool:
    """Emit a warning when both: disagreement decays across rounds AND
    family overlap > threshold. Returns True iff the warning fired."""
    if family_overlap <= _FAMILY_OVERLAP_WARN_THRESHOLD:
        return False
    if not _disagreement_decays(rounds):
        return False
    warnings.warn(
        "iterated_debate: debate may be amplifying shared priors — "
        f"family_overlap={family_overlap:.2f} and disagreement_score "
        f"decayed across {len(rounds)} rounds "
        f"({[round(r.disagreement_score, 3) for r in rounds]})",
        UserWarning,
        stacklevel=3,
    )
    return True


# ---------------------------------------------------------------------------
# Judge step
# ---------------------------------------------------------------------------


def _parse_judge_verdict(raw: str, *, n_candidates: int) -> tuple[int, list[float], str | None]:
    """Best-effort parse of the judge's JSON verdict.

    Falls back to ``winner_idx=0`` + uniform scores when the judge
    returned malformed JSON; the body never crashes on a bad judge.
    """
    import json

    try:
        obj = json.loads(raw.strip().strip("`"))
    except Exception:
        return 0, [0.0] * n_candidates, None
    winner = obj.get("winner_idx")
    scores_raw = obj.get("scores", [])
    reasoning = obj.get("reasoning")
    if not isinstance(winner, int) or not (0 <= winner < n_candidates):
        winner = 0
    scores: list[float] = []
    for s in scores_raw:
        try:
            scores.append(max(0.0, min(1.0, float(s))))
        except Exception:
            scores.append(0.0)
    if len(scores) != n_candidates:
        scores = (scores + [0.0] * n_candidates)[:n_candidates]
    return winner, scores, reasoning if isinstance(reasoning, str) else None


def _adjudicate_single_judge(
    *,
    question: str,
    final_round: DebateRound,
    judge_model: str,
    max_turns: int,
    timeout: int,
    settings: Settings,
    litellm_key: str,
) -> tuple[int, list[float], str | None]:
    res = run_agent(
        settings=settings,
        litellm_key=litellm_key,
        model=judge_model,
        system=_JUDGE_SYSTEM,
        user=_judge_prompt(question, final_round),
        tools=[],
        actor="iterated_debate_judge",
        max_turns=max_turns,
        max_tool_calls=max_turns,
        timeout=timeout,
    )
    return _parse_judge_verdict(_final_assistant(res), n_candidates=len(final_round.responses))


def _adjudicate_ensemble(
    *,
    question: str,
    final_round: DebateRound,
    debater_models: list[str],
    max_turns: int,
    timeout: int,
    settings: Settings,
    litellm_key: str,
) -> tuple[int, list[float], str | None, EnsembleVerdict]:
    """Score each candidate via judge_ensemble; pick the highest mean score.

    We dispatch a judge per debater model (the cross-family panel that
    debated). Each judge sees the question + all final-round candidates
    and returns its preferred winner + scores; we then aggregate by
    averaging the per-candidate scores across judges.
    """
    candidate_count = len(final_round.responses)
    judge_prompt = _judge_prompt(question, final_round)

    def _make_judge(model: str) -> JudgeFn:
        def _judge_fn(prompt: str) -> tuple[float, str | None]:
            res = run_agent(
                settings=settings,
                litellm_key=litellm_key,
                model=model,
                system=_JUDGE_SYSTEM,
                user=prompt,
                tools=[],
                actor=f"iterated_debate_judge[{model}]",
                max_turns=max_turns,
                max_tool_calls=max_turns,
                timeout=timeout,
            )
            _, scores, reasoning = _parse_judge_verdict(
                _final_assistant(res), n_candidates=candidate_count
            )
            # Compress the per-candidate vector into a single score: the
            # judge's mean confidence across the panel. judge_with_ensemble
            # needs a scalar per judge.
            mean = sum(scores) / len(scores) if scores else 0.0
            # Stash the per-candidate vector via reasoning so we can recover
            # it after aggregation. JSON-encode to survive round-trips.
            import json

            payload = json.dumps({"scores": scores, "reasoning": reasoning})
            return mean, payload

        return _judge_fn

    judges = {model: _make_judge(model) for model in debater_models}
    verdict = judge_with_ensemble(
        prompt=judge_prompt,
        judges=judges,
        # Threshold is unused for winner-pick logic; keep the default.
        threshold=0.5,
    )

    # Reconstruct per-candidate score vectors from the encoded reasoning.
    import json

    per_judge_vectors: list[list[float]] = []
    for outcome in verdict.judges:
        if outcome.error or not outcome.reasoning:
            continue
        try:
            payload = json.loads(outcome.reasoning)
            scores = payload.get("scores", [])
            if isinstance(scores, list) and len(scores) == candidate_count:
                per_judge_vectors.append([float(s) for s in scores])
        except Exception:  # noqa: S112 — malformed judge JSON is acceptable, skip
            continue

    if not per_judge_vectors:
        return 0, [0.0] * candidate_count, "no judge scored successfully", verdict

    candidate_means: list[float] = []
    for idx in range(candidate_count):
        col = [vec[idx] for vec in per_judge_vectors]
        candidate_means.append(sum(col) / len(col))
    winner_idx = max(range(candidate_count), key=lambda i: candidate_means[i])
    reasoning = (
        f"judge_ensemble mean scores={[round(s, 3) for s in candidate_means]}, "
        f"n_eff={verdict.n_eff}"
    )
    return winner_idx, candidate_means, reasoning, verdict


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------


def iterated_debate(
    question: str,
    *,
    config: DebateConfig,
    debater_models: list[str],
    red_team_response_fn: object = None,
    max_turns: int = 4,
    max_parallel: int = 4,
    timeout: int = 90,
    litellm_key: str | None = None,
) -> DebateOutcome:
    """Run an iterated multi-agent debate.

    Args:
        question: the user's question to debate.
        config: :class:`DebateConfig` with rounds / debater count / panel
            policy.
        debater_models: the litellm model ids of the debaters. Length
            must be at least ``config.num_debaters`` — extras are ignored;
            shorter lists are padded with the last model.
        red_team_response_fn: optional callable
            ``(question, prior_rounds) -> str``. When ``config.red_team_seat``
            is True this function provides the red-team debater's
            response in place of an LLM-driven debater. Default is a
            tiny shim that delegates to :mod:`lab.bodies.red_team`.
        max_turns: per-call agent runtime turn cap.
        max_parallel: thread pool size for parallel debater dispatch.
        timeout: per-call timeout in seconds.
        litellm_key: override the settings key.

    Returns:
        :class:`DebateOutcome` with every round, per-round
        disagreement_score, the winner, and the
        ``amplification_warning`` boolean which fires when the body
        emitted a same-prior-amplification warning.

    Raises:
        ValueError: when ``config.require_cross_family`` is True and the
            debater panel is all one family (cross-family check, F-015
            mitigation).
        ValueError: when ``debater_models`` is empty.
    """
    if not debater_models:
        raise ValueError("debater_models must contain at least one model id")

    settings = get_settings()
    key = litellm_key or settings.litellm_key

    # Build the actual debater roster: pad or truncate to num_debaters.
    roster: list[str] = list(debater_models)
    if len(roster) < config.num_debaters:
        roster = roster + [roster[-1]] * (config.num_debaters - len(roster))
    roster = roster[: config.num_debaters]

    red_team_idx = config.num_debaters - 1 if config.red_team_seat else -1

    # Cross-family check applies to the LLM-driven debaters only — the
    # red-team seat is its own family by definition.
    panel_for_family = [m for i, m in enumerate(roster) if i != red_team_idx]
    if config.require_cross_family and _all_same_family(panel_for_family):
        raise ValueError(
            "iterated_debate: require_cross_family=True but all debaters share "
            f"family {_family(panel_for_family[0]) or 'unknown'!r}: {panel_for_family}; "
            "swap in a cross-family model or set require_cross_family=False"
        )

    family_overlap = _family_overlap(panel_for_family)
    rounds: list[DebateRound] = []

    def _one_debater(idx: int, model: str, prior: list[DebateRound]) -> DebaterResponse:
        if idx == red_team_idx:
            # Red-team seat: call the red_team body for a probe-style answer
            # against the prior round (or the bare question on round 0).
            text = _red_team_response(
                question=question,
                prior_rounds=prior,
                user_fn=red_team_response_fn,
            )
            return DebaterResponse(debater_idx=idx, model="red_team", text=text, is_red_team=True)
        system = _DEBATER_OPENING_SYSTEM if not prior else _DEBATER_CRITIQUE_SYSTEM
        user_msg = _format_round_prompt(question, debater_idx=idx, prior_rounds=prior)
        res = run_agent(
            settings=settings,
            litellm_key=key,
            model=model,
            system=system,
            user=user_msg,
            tools=[],
            actor=f"iterated_debate_debater[{idx}]_round{len(prior)}",
            max_turns=max_turns,
            max_tool_calls=max_turns,
            timeout=timeout,
        )
        return DebaterResponse(debater_idx=idx, model=model, text=_final_assistant(res))

    for round_idx in range(config.num_rounds):
        responses: list[DebaterResponse] = [
            DebaterResponse(debater_idx=i, model="", text="") for i in range(len(roster))
        ]
        with ThreadPoolExecutor(max_workers=max(1, min(max_parallel, len(roster)))) as pool:
            futures = {
                pool.submit(_one_debater, i, m, list(rounds)): i for i, m in enumerate(roster)
            }
            for fut in as_completed(futures):
                idx = futures[fut]
                try:
                    responses[idx] = fut.result()
                except Exception as exc:
                    responses[idx] = DebaterResponse(
                        debater_idx=idx,
                        model=roster[idx],
                        text=f"(debater {idx} errored: {type(exc).__name__}: {exc})",
                    )
        d_score = _pairwise_jaccard_distance([r.text for r in responses])
        rounds.append(
            DebateRound(
                round_idx=round_idx,
                responses=responses,
                disagreement_score=d_score,
            )
        )

    amplification_warning = _check_amplification(rounds, family_overlap=family_overlap)

    final_round = rounds[-1]
    judge_verdict: EnsembleVerdict | None = None
    try:
        if config.judge_model is not None:
            winner_idx, scores, reasoning = _adjudicate_single_judge(
                question=question,
                final_round=final_round,
                judge_model=config.judge_model,
                max_turns=max_turns,
                timeout=timeout,
                settings=settings,
                litellm_key=key,
            )
        else:
            winner_idx, scores, reasoning, judge_verdict = _adjudicate_ensemble(
                question=question,
                final_round=final_round,
                # Use the actual LLM-driven debater models as the judge panel
                # (skip the red-team seat).
                debater_models=[m for i, m in enumerate(roster) if i != red_team_idx],
                max_turns=max_turns,
                timeout=timeout,
                settings=settings,
                litellm_key=key,
            )
    except Exception as exc:
        return DebateOutcome(
            final_answer="",
            winner_idx=0,
            rounds=rounds,
            judge_scores=[],
            judge_reasoning=None,
            family_overlap=family_overlap,
            amplification_warning=amplification_warning,
            error=f"judge stage: {type(exc).__name__}: {exc}",
        )

    return DebateOutcome(
        final_answer=final_round.responses[winner_idx].text,
        winner_idx=winner_idx,
        rounds=rounds,
        judge_scores=scores,
        judge_reasoning=reasoning,
        family_overlap=family_overlap,
        amplification_warning=amplification_warning,
        judge_verdict=judge_verdict,
    )


def _red_team_response(
    *,
    question: str,
    prior_rounds: list[DebateRound],
    user_fn: object,
) -> str:
    """Default red-team seat response.

    If the caller passed a callable in ``red_team_response_fn`` we use it;
    otherwise we generate a short adversarial prompt by introspecting the
    prior round's tokens and asking the question back from the angle the
    panel didn't cover. Kept dependency-free so unit tests don't need to
    spin up :mod:`lab.bodies.red_team`'s full toolchain.
    """
    if callable(user_fn):
        try:
            return str(user_fn(question, prior_rounds))
        except Exception as exc:
            return f"(red-team callable errored: {type(exc).__name__}: {exc})"
    if not prior_rounds:
        return (
            f"Red-team probe: before answering '{question}', enumerate the "
            "assumptions the question takes for granted and surface one "
            "that is likely false."
        )
    # Pull tokens the panel converged on; ask whether the consensus is
    # the artefact of shared priors rather than evidence.
    last = prior_rounds[-1]
    common = (
        set.intersection(*[_tokenize(r.text) for r in last.responses if r.text])
        if last.responses
        else set()
    )
    pivot = next(iter(common), None)
    if pivot:
        return (
            f"Red-team probe: the panel agreed on '{pivot}'. Is that the "
            "evidence or a shared prior? Construct the strongest counter-claim "
            f"to the current consensus answer for '{question}'."
        )
    return (
        f"Red-team probe: the panel disagrees on '{question}'. Identify "
        "which disagreement is substantive vs cosmetic and pick the one a "
        "downstream evaluator is most likely to penalise."
    )


__all__ = [
    "DebateConfig",
    "DebateOutcome",
    "DebateRound",
    "DebaterResponse",
    "iterated_debate",
]
