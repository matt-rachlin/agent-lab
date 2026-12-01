# EXP_PERSISTENCE_EXEMPT — one-shot frozen-artifact builder, not a sweep. TODO: migrate to ExpRun if it ever grows a loop worth checkpointing.
"""EXP-053f gold-facts builder — the ONE-SHOT frozen decomposition (H5b).

Decomposes every annotated gold claim in the EXP-053 suite into its atomic
facts with a SINGLE glm-5.2-cloud temperature-0 call per question, and writes
the result ONCE to ``analysis/exp-053f/gold-facts.json``. This artifact is the
FROZEN denominator for the fact-level recall instrument (H5b): the per-cell
:func:`research_assistant_judge.judge_fact_coverage` pass only decides coverage
against these facts, never re-decomposes — so the denominator is auditable and
stable across the smoke / pilot / record ladder, not a per-cell judge choice.

Atomicity rules (mirroring stage-1 extraction): each fact is short, standalone,
and self-contained; conditionals are preserved (never split "A iff B" into two
independent facts); a claim is NOT exploded into trivia; a claim that is
already atomic yields exactly itself as its single fact.

Refuses to overwrite an existing ``--out`` unless ``--force`` — the artifact is
frozen once written (per the pre-reg operator-spot-audit-then-freeze workflow).

Transport is the SAME as the judge module (``lab_completion`` + the
reasoning-model-robust :func:`research_assistant_scoring.parse_judge_json`).

Reproduction (pre-reg §Reproduction step 2)::

    uv run python scripts/exp053f_build_gold_facts.py \\
      --suite docs/exp/_data/research-assistant-labself-v0.1.yaml \\
      --judge glm-5.2-cloud \\
      --out analysis/exp-053f/gold-facts.json
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from research_assistant_scoring import load_suite, parse_judge_json

from lab.platform.labjobs import Job
from lab.platform.litellm_client import lab_completion

DEFAULT_SUITE = Path("docs/exp/_data/research-assistant-labself-v0.1.yaml")
DEFAULT_OUT = Path("analysis/exp-053f/gold-facts.json")

_DECOMPOSE_SYSTEM = (
    "You decompose annotated GOLD CLAIMS for a lab-documentation QA suite into "
    "their constituent ATOMIC FACTS. You are given the QUESTION and a numbered "
    "list of gold CLAIMS. For EACH gold claim, break THE CLAIM TEXT ITSELF into "
    "the minimal set of atomic facts it asserts. Decompose ONLY what the claim "
    "text asserts — never add facts from the question or from outside "
    "knowledge. Rules:\n"
    "- Each fact is SHORT, STANDALONE, and SELF-CONTAINED (readable without the "
    "others; carry the entity/value in each fact, no dangling pronouns).\n"
    "- PRESERVE conditionals and scoping: never split 'A holds iff B' or 'X "
    "under condition Y' into independent facts that drop the condition.\n"
    "- Do NOT explode a claim into trivia or paraphrase-restatements; emit only "
    "the load-bearing facts a correct answer must carry.\n"
    "- A claim that is ALREADY atomic yields EXACTLY itself as its single "
    "fact (one-element list).\n"
    "- Every claim yields at least one fact; preserve the given claim order.\n"
    "Return ONLY a JSON object: "
    '{"facts_by_claim": [["fact", ...], ...]} '
    "with one inner list per gold claim, in the SAME order as the numbered "
    "CLAIMS. No prose."
)


def decompose_claims(
    *,
    question: str,
    claims: list[dict[str, str]],
    model: str,
    actor: str = "exp053f_gold_facts_builder",
    purpose: str = "EXP-053f one-shot gold-fact decomposition (frozen denominator)",
) -> list[list[str]]:
    """Decompose one question's annotated gold claims into atomic facts.

    Returns ``facts_by_claim`` (one inner list per claim, claim order
    preserved). Raises :class:`ValueError` on a parse failure, a
    claim-count mismatch, or an empty per-claim fact list — a broken
    decomposition MUST fail loudly (the artifact is frozen once written).
    Empty ``claims`` short-circuits to ``[]`` WITHOUT an LLM call.
    """
    if not claims:
        return []
    # CLAIM text only — feeding the annotation's ground_truth alongside makes
    # the model mine it for extra facts, inflating the frozen H5b denominator
    # with content the gold claim never asserts (caught in the first
    # spot-audit: q009 grew run ids + exact metrics from ground_truth).
    numbered = "\n".join(f"{i + 1}. CLAIM: {c.get('claim', '')}" for i, c in enumerate(claims))
    payload = (
        f"QUESTION:\n{question}\n\nGOLD_CLAIMS (numbered, {len(claims)} total):\n{numbered}"
    )[:40000]
    resp = lab_completion(
        model=model,
        messages=[
            {"role": "system", "content": _DECOMPOSE_SYSTEM},
            {"role": "user", "content": payload},
        ],
        actor=actor,
        purpose=purpose,
        temperature=0.0,
        max_tokens=4000,
    )
    msg = resp.get("choices", [{}])[0].get("message", {}) or {}
    parsed = parse_judge_json(msg.get("content") or "", msg.get("reasoning_content") or "")
    fbc = parsed.get("facts_by_claim") if isinstance(parsed, dict) else None
    if not isinstance(fbc, list) or len(fbc) != len(claims):
        raise ValueError(
            f"gold-fact decomposition parse failure: expected {len(claims)} claim entries, "
            f"got {type(fbc).__name__}"
            + (f" len {len(fbc)}" if isinstance(fbc, list) else "")
            + f"; raw={(msg.get('content') or '')[:200]!r}"
        )
    out: list[list[str]] = []
    for j, sub in enumerate(fbc):
        if not isinstance(sub, list):
            raise ValueError(f"claim {j + 1}: facts entry is not a list ({type(sub).__name__})")
        facts = [str(f).strip() for f in sub if str(f).strip()]
        if not facts:
            raise ValueError(f"claim {j + 1}: decomposition produced zero atomic facts")
        out.append(facts)
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--suite", type=Path, default=DEFAULT_SUITE)
    ap.add_argument("--judge", type=str, default="glm-5.2-cloud")
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    ap.add_argument(
        "--force",
        action="store_true",
        help="overwrite an existing --out (the artifact is frozen once written)",
    )
    args = ap.parse_args(argv)

    if args.out.exists() and not args.force:
        raise SystemExit(
            f"refusing to overwrite frozen gold-facts artifact {args.out} (pass --force to rebuild)"
        )
    args.out.parent.mkdir(parents=True, exist_ok=True)

    questions = load_suite(args.suite)
    out_questions: dict[str, Any] = {}
    n_claims = 0
    n_facts = 0

    with Job(f"EXP-053f gold-facts decomposition ({len(questions)} questions)") as job:
        bar = job.bar("questions", total=len(questions))
        for i, q in enumerate(questions):
            claims = [{"claim": c.claim, "ground_truth": c.ground_truth} for c in q.claims]
            facts_by_claim = decompose_claims(question=q.question, claims=claims, model=args.judge)
            flat = [f for sub in facts_by_claim for f in sub]
            out_questions[q.id] = {"facts_by_claim": facts_by_claim, "facts": flat}
            n_claims += len(claims)
            n_facts += len(flat)
            bar.update(
                i + 1,
                message=f"{q.id} claims={len(claims)} facts={len(flat)}",
            )

    artifact: dict[str, Any] = {
        "meta": {
            "model": args.judge,
            "suite": str(args.suite),
            "n_questions": len(questions),
            "n_claims": n_claims,
            "n_facts": n_facts,
        },
        "questions": out_questions,
    }
    args.out.write_text(json.dumps(artifact, indent=2, ensure_ascii=False), encoding="utf-8")
    print(
        f"EXP-053f gold-facts: wrote {args.out} "
        f"(n_questions={len(questions)} n_claims={n_claims} n_facts={n_facts})",
        flush=True,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
