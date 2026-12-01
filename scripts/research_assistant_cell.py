"""Shared per-cell execution for the EXP-053 drivers.

Runs the ``research_assistant`` body for one (question, arm) cell, optionally
runs the alignment/correctness judge, and returns a fully-scored,
trace-sized cell dict. Imported by the smoke, full-sweep, and
perturbed-twin drivers so the body-call + scoring shape is identical across
all three (only the question source + matrix differ).

Not matched by the sweep lint patterns — the drivers themselves carry the
``Job`` / ``ExpRun`` / ``record_cell`` the linters require.
"""

from __future__ import annotations

import json
import time
from typing import Any

from research_assistant_judge import judge_fact_coverage, judge_question
from research_assistant_scoring import (
    SuiteQuestion,
    extraction_recall,
    fact_recall,
    fp_rate,
    normalize_assessment,
    rubric_counts,
    verified_unassessable_rate,
    verifier_grounded_accuracy,
)

from lab.bodies.research_assistant import ResearchAssistantConfig, research_assistant

#: arm -> body-config overrides (per the frozen body API in the task brief).
ARMS: dict[str, dict[str, bool]] = {
    "arm-research-assistant": {"use_retrieval": True, "use_verifier_grounding": True},
    "arm-no-verifier": {"use_retrieval": True, "use_verifier_grounding": False},
    "arm-no-retrieval": {"use_retrieval": False, "use_verifier_grounding": True},
}


def citation_trust_args(choice: str | None) -> tuple[bool | None, str | None]:
    """Translate a ``--citation-trust {off,matcher,minicheck,bespoke}`` CLI
    choice into ``(citation_trust_enabled, citation_trust_backend)`` overrides.

    ``None`` (flag absent) -> ``(None, None)`` = leave the body config
    defaults untouched. ``"off"`` -> disabled. ``"matcher"`` / ``"minicheck"``
    / ``"bespoke"`` -> enabled with that backend.
    """

    if choice is None:
        return (None, None)
    if choice == "off":
        return (False, None)
    if choice in ("matcher", "minicheck", "bespoke"):
        return (True, choice)
    raise ValueError(f"unknown citation-trust choice: {choice!r}")


def config_for_arm(
    arm: str,
    model: str,
    draft_timeout_sec: int | None = None,
    extract_max_tokens: int | None = None,
    extract_think: bool | None = None,
    citation_trust_enabled: bool | None = None,
    citation_trust_backend: str | None = None,
    extractor_prompt_version: str | None = None,
) -> ResearchAssistantConfig:
    if arm not in ARMS:
        raise ValueError(f"unknown arm: {arm!r} (known: {sorted(ARMS)})")
    kwargs: dict = dict(ARMS[arm])
    if draft_timeout_sec is not None:
        kwargs["draft_timeout_sec"] = draft_timeout_sec
    if extract_max_tokens is not None:
        kwargs["extract_max_tokens"] = extract_max_tokens
    if extract_think is not None:
        kwargs["extract_think"] = extract_think
    if citation_trust_enabled is not None:
        kwargs["citation_trust_enabled"] = citation_trust_enabled
    if citation_trust_backend is not None:
        kwargs["citation_trust_backend"] = citation_trust_backend
    if extractor_prompt_version is not None:
        kwargs["extractor_prompt_version"] = extractor_prompt_version
    return ResearchAssistantConfig(model=model, **kwargs)


def _trim(s: Any, cap: int) -> Any:
    return s[:cap] if isinstance(s, str) and len(s) > cap else s


def _serialize_claim(claim: Any) -> dict[str, Any]:
    evidence = getattr(claim, "evidence", {}) or {}
    trimmed_ev = (
        {k: _trim(v, 2000) for k, v in evidence.items()} if isinstance(evidence, dict) else {}
    )
    return {
        "text": _trim(getattr(claim, "text", ""), 1000),
        "verifier": getattr(claim, "verifier", ""),
        "verdict": getattr(claim, "verdict", ""),
        "evidence": trimmed_ev,
    }


def _serialize_hits(hits: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    """Keep hit id + score; trim passage text to keep the trace sane."""
    out: list[dict[str, Any]] = []
    for h in hits or []:
        if not isinstance(h, dict):
            continue
        rec: dict[str, Any] = {}
        for k, v in h.items():
            if isinstance(v, str) and k.lower() in {"text", "passage", "content", "chunk", "body"}:
                rec[k] = _trim(v, 200)
            else:
                rec[k] = v
        out.append(rec)
    return out


def _is_unavailable(claim: dict[str, Any]) -> bool:
    """Applicable claim whose verifier reported unavailable (soft-degrade).

    ``applicable`` = the body assigned a real verifier (not ``none``). The
    body soft-degrades to ``verdict="unverified"`` and surfaces the reason
    in ``evidence``; we look for the ``unavailable`` marker there.
    """
    verifier = str(claim.get("verifier", "")).lower()
    if verifier in {"", "none"}:
        return False
    ev = claim.get("evidence") or {}
    blob = json.dumps(ev, default=str).lower()
    status = str(ev.get("status", "")).lower() if isinstance(ev, dict) else ""
    return status == "unavailable" or "unavailable" in blob


def run_cell(
    *,
    question_text: str,
    suite_q: SuiteQuestion,
    arm: str,
    seed: int,
    model: str,
    judge_model: str,
    run_judge: bool,
    draft_timeout_sec: int | None = None,
    extract_max_tokens: int | None = None,
    extract_think: bool | None = None,
    citation_trust_enabled: bool | None = None,
    citation_trust_backend: str | None = None,
    extractor_prompt_version: str | None = None,
    gold_facts: list[str] | None = None,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Execute one cell and return a scored, trace-sized dict.

    ``question_text`` is what the body actually sees (may be a perturbed
    paraphrase); ``suite_q`` carries the stable annotations + ground truth.
    Infra errors are caught and recorded (never crash the sweep); a judge
    parse failure degrades to ``None`` scores, not an exception.

    ``gold_facts`` is this question's FROZEN atomic gold-fact list (from
    ``analysis/exp-053f/gold-facts.json``). When non-empty AND the body
    produced claims, a SEPARATE :func:`judge_fact_coverage` pass runs after
    the legacy judge and threads ``recovered_facts`` / ``n_facts`` /
    ``h5b_fact_recall`` into the cell (EXP-053f H5b); when ``None`` / empty
    those keys are ``None``.
    """
    cfg = config_for_arm(
        arm,
        model,
        draft_timeout_sec,
        extract_max_tokens,
        extract_think,
        citation_trust_enabled,
        citation_trust_backend,
        extractor_prompt_version,
    )
    t0 = time.monotonic()
    try:
        ans = research_assistant(question=question_text, config=cfg)
    except Exception as exc:  # infra/model error — record, don't crash the sweep
        return {
            "arm": arm,
            "question_id": suite_q.id,
            "category": suite_q.category,
            "verifier": suite_q.verifier,
            "seed": seed,
            "question_text": question_text,
            "wall_s": round(time.monotonic() - t0, 2),
            "error": f"{type(exc).__name__}: {exc}"[:300],
            "n_claims": 0,
            "unavailable_applicable": 0,
            "applicable_claims": 0,
            "extractor_prompt_version": cfg.extractor_prompt_version,
            "citation_trust": (cfg.citation_trust_backend if cfg.citation_trust_enabled else "off"),
            **(extra or {}),
        }
    wall = round(time.monotonic() - t0, 2)

    claims = [_serialize_claim(c) for c in (ans.claims or [])]
    applicable = sum(1 for c in claims if str(c.get("verifier", "")).lower() not in {"", "none"})
    unavailable = sum(1 for c in claims if _is_unavailable(c))

    annotated = [{"claim": c.claim, "ground_truth": c.ground_truth} for c in suite_q.claims]

    judge: dict[str, Any] = {"deferred": "judge off"}
    assessments: list[dict[str, Any]] = []
    if run_judge and claims:
        try:
            judge = judge_question(
                question=question_text,
                draft=ans.draft or "",
                body_claims=[{"text": c["text"], "verdict": c["verdict"]} for c in claims],
                annotated_claims=annotated,
                model=judge_model,
            )
        except Exception as exc:  # judge INFRA error — record, keep the body cell
            judge = {"error": f"{type(exc).__name__}: {exc}"[:200]}
        jca = judge.get("claim_assessments") if isinstance(judge, dict) else None
        jca = jca if isinstance(jca, list) else []
        # Body verdict is authoritative; take the three-way assessment (+ its
        # legacy actually_correct) from the judge, aligned by claim order.
        for i, c in enumerate(claims):
            entry = jca[i] if i < len(jca) and isinstance(jca[i], dict) else {}
            assessments.append(
                {
                    "verdict": c["verdict"],
                    "actually_correct": entry.get("actually_correct"),
                    "assessment": entry.get("assessment"),
                }
            )

    rc = rubric_counts(assessments)
    recovered = judge.get("recovered") if isinstance(judge, dict) else None
    recall = (
        extraction_recall(int(recovered), suite_q.n_annotated)
        if isinstance(recovered, int)
        else None
    )
    # H5b (EXP-053f): fact-level coverage — a SEPARATE judge pass over the
    # FROZEN atomic gold facts (never inline in the byte-identical legacy
    # judge). Runs only when this question has frozen gold facts and the body
    # emitted claims; a parse/infra failure degrades to None, never crashes.
    fact_coverage: dict[str, Any] | None = None
    recovered_facts: int | None = None
    n_facts: int | None = None
    if claims and gold_facts:
        try:
            fact_coverage = judge_fact_coverage(
                question=question_text,
                gold_facts=gold_facts,
                claims=[{"text": c["text"], "verdict": c["verdict"]} for c in claims],
                model=judge_model,
            )
        except Exception as exc:  # judge INFRA error — record, keep the cell
            fact_coverage = {"error": f"{type(exc).__name__}: {exc}"[:200]}
        rf = fact_coverage.get("recovered_facts") if isinstance(fact_coverage, dict) else None
        nf = fact_coverage.get("n_facts") if isinstance(fact_coverage, dict) else None
        recovered_facts = rf if isinstance(rf, int) else None
        n_facts = nf if isinstance(nf, int) else None
    fact_rec = (
        fact_recall(int(recovered_facts), int(n_facts))
        if isinstance(recovered_facts, int) and isinstance(n_facts, int)
        else None
    )

    # Per-claim boolean streams for the aggregate bootstrap (graded claims
    # only: correct = TP or TN). Ungraded stream = per-claim unverified flag.
    # ``graded_assessment`` (kept ALONGSIDE ``graded_correct`` for compat)
    # carries the three-way label of every graded-verdict claim so the driver
    # can recompute the verified-unassessable mass, not just accuracy.
    graded_correct: list[bool] = []
    graded_assessment: list[dict[str, Any]] = []
    for a in assessments:
        verdict = str(a.get("verdict", "")).lower()
        if verdict == "unverified":
            continue
        label, correct = normalize_assessment(a)
        if label is not None:
            graded_assessment.append({"verdict": verdict, "assessment": label})
        if correct is None:
            continue
        acb = bool(correct)
        graded_correct.append((verdict == "verified" and acb) or (verdict == "refuted" and not acb))
    ungraded_flags = [str(a.get("verdict", "")).lower() == "unverified" for a in assessments]

    cell: dict[str, Any] = {
        "arm": arm,
        "question_id": suite_q.id,
        "category": suite_q.category,
        "verifier": suite_q.verifier,
        "seed": seed,
        "question_text": question_text,
        "wall_s": wall,
        "draft": _trim(ans.draft or "", 8000),
        "claims": claims,
        "retrieval_hits": _serialize_hits(ans.retrieval_hits),
        "n_claims": len(claims),
        "applicable_claims": applicable,
        "unavailable_applicable": unavailable,
        # Provenance for the EXP-053e A/B (extractor version + citation
        # backend) so each trace row records which arm produced it.
        "extractor_prompt_version": cfg.extractor_prompt_version,
        "citation_trust": (cfg.citation_trust_backend if cfg.citation_trust_enabled else "off"),
        # Body-native counts / rate (H1.b ungraded-claim rate).
        "verified_count": ans.verified_count,
        "refuted_count": ans.refuted_count,
        "unverified_count": ans.unverified_count,
        "ungraded_claim_rate": ans.ungraded_claim_rate,
        # Judge outputs (H1 lookup correctness + H5 recall).
        "judge": judge,
        "answer_correct": (judge.get("answer_correct") if isinstance(judge, dict) else None),
        "recovered": recovered,
        "n_annotated": suite_q.n_annotated,
        "h5_recall": recall,
        # H5b fact-level coverage (EXP-053f H5-invariance instrument) — a
        # separate judge pass over the frozen atomic gold facts.
        "recovered_facts": recovered_facts,
        "n_facts": n_facts,
        "h5b_fact_recall": fact_rec,
        "fact_coverage": fact_coverage,
        # Rubric (H1.a accuracy + H2 FP rate + three-way unassessable mass).
        "rubric": {
            "tp": rc.tp,
            "fp": rc.fp,
            "tn": rc.tn,
            "fn": rc.fn,
            "unverified": rc.unverified,
            "verified_unassessable": rc.verified_unassessable,
        },
        "cell_accuracy": verifier_grounded_accuracy(rc),
        "cell_fp_rate": fp_rate(rc),
        "cell_verified_unassessable_rate": verified_unassessable_rate(rc),
        "graded_correct": graded_correct,
        "graded_assessment": graded_assessment,
        "ungraded_flags": ungraded_flags,
    }
    if extra:
        cell.update(extra)
    return cell
