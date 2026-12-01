# CONTAINER_SPEC: conf/agents/research-assistant.yaml
"""EXP-053 contamination probe — orig/perturbed twin (pre-reg §Contamination).

The lab-self KB content overlaps ``deepseek-r1-7b``'s pre-training mix for
any doc that has ever been public (the agent-lab GitHub mirror), so a
verifier-grounded accuracy that rests on surface memorization rather than
retrieval+grading would be contaminated. This probe pairs each suite
question with a perturbed twin and checks that accuracy does NOT drop.

* **n = 100 pairs** = 50 questions x 2 deterministic paraphrase templates.
* **Perturbation** (no LLM in the loop, fully reproducible):
  - ``A_reorder`` rotates comma-separated clauses; ``B_interrogative``
    swaps the leading interrogative for a synonym; then
  - every ``F-\\d{3}`` / ``ADR-\\d{3}`` / ``EXP-\\d{3}[a-z]?`` id is renamed
    to a placeholder (``F-036`` -> ``F-XX01``), mapping recorded per pair so
    the model can't pattern-match a memorized fact to the id.
* **Stratified** by claim-shape (``--stratified``): the sample preserves the
  suite's category proportions.
* **Pass**: ``|Δ(orig - perturbed)| < 0.10`` absolute on verifier-grounded
  accuracy. A larger drop means the body is matching surface form.

Dispatch gate: the full sweep does NOT dispatch unless this probe passes.
Dispatched via ``~/scripts/lab-dispatch`` (ADR-039 + labjobs + ExpRun).
"""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any

from research_assistant_cell import citation_trust_args, run_cell
from research_assistant_scoring import (
    PARAPHRASE_TEMPLATES,
    SuiteQuestion,
    load_suite,
    perturb_question,
    stratified_sample,
)

from lab.analyze.stats import bootstrap_ci
from lab.platform.exp_persistence import ExpRun
from lab.platform.labjobs import Job

DEFAULT_SUITE = Path("docs/exp/_data/research-assistant-labself-v0.1.yaml")


def _build_pairs(questions: list[SuiteQuestion], n: int) -> list[tuple[SuiteQuestion, str]]:
    """(question, template) pairs, capped at ``n``, 2 templates/question."""
    pairs: list[tuple[SuiteQuestion, str]] = []
    for q in questions:
        for tmpl in PARAPHRASE_TEMPLATES:
            pairs.append((q, tmpl))
    return pairs[:n]


def _accuracy(records: list[dict[str, Any]]) -> tuple[float | None, list[float], int]:
    stream: list[bool] = []
    for r in records:
        stream.extend(bool(x) for x in r.get("graded_correct", []))
    if not stream:
        return None, [0.0, 0.0], 0
    mean, lo, hi, _ = bootstrap_ci(stream, n_resamples=1000, seed=42)
    return round(mean, 4), [round(lo, 4), round(hi, 4)], len(stream)


def _judge_accuracy(records: list[dict[str, Any]]) -> tuple[float | None, list[float], int]:
    """Full-denominator judge-answer-accuracy — the EXP-053c amended H6
    metric (pre-registered there after both parents' verifier-grounded
    probe metric denominator-collapsed)."""
    stream = [bool(r["answer_correct"]) for r in records if r.get("answer_correct") is not None]
    if not stream:
        return None, [0.0, 0.0], 0
    mean, lo, hi, _ = bootstrap_ci(stream, n_resamples=1000, seed=42)
    return round(mean, 4), [round(lo, 4), round(hi, 4)], len(stream)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--n", type=int, default=100, help="number of orig/perturbed pairs")
    ap.add_argument("--stratified", action="store_true", help="stratify sample by claim-shape")
    ap.add_argument("--arms", type=str, default="arm-research-assistant")
    ap.add_argument("--model", type=str, default="deepseek-r1-7b")
    ap.add_argument("--draft-timeout", type=int, default=None)
    ap.add_argument("--extract-max-tokens", type=int, default=None)
    ap.add_argument("--extract-no-think", action="store_true")
    ap.add_argument(
        "--citation-trust",
        choices=["off", "matcher", "minicheck", "bespoke"],
        default=None,
    )
    ap.add_argument("--extractor-version", choices=["v1", "v2", "v3"], default=None)
    ap.add_argument("--judge-model", type=str, default="glm-5.2-cloud")
    ap.add_argument("--suite", type=Path, default=DEFAULT_SUITE)
    ap.add_argument("--out", type=Path, default=Path("analysis/exp-053/contamination.json"))
    args = ap.parse_args()
    args.out.parent.mkdir(parents=True, exist_ok=True)
    _cte, _ctb = citation_trust_args(args.citation_trust)

    arm = args.arms.split(",")[0].strip()
    all_q = load_suite(args.suite)
    # Pairs per question = 2 templates, so the question budget is n/2.
    n_questions = max(1, (args.n + 1) // len(PARAPHRASE_TEMPLATES))
    questions = (
        stratified_sample(all_q, n_questions, seed=42) if args.stratified else all_q[:n_questions]
    )
    pairs = _build_pairs(questions, args.n)

    orig_records: list[dict[str, Any]] = []
    pert_records: list[dict[str, Any]] = []
    seen_orig: set[str] = set()
    # One orig run per unique question + one perturbed run per pair.
    total = len({q.id for q, _ in pairs}) + len(pairs)

    with Job(f"EXP-053 contamination probe ({total} cells)") as job:
        bar = job.bar("cells", total=total)
        with ExpRun(
            exp_slug="EXP-053-contamination",
            out_dir=args.out.parent,
            run_label=f"perturbed-twin n={args.n} arm={arm} model={args.model}",
            params={
                "n_pairs": args.n,
                "arm": arm,
                "model": args.model,
                "judge_model": args.judge_model,
                "stratified": args.stratified,
                "templates": list(PARAPHRASE_TEMPLATES),
                "pre_reg": "docs/exp/EXP-053-research-assistant-mvp.md",
            },
        ) as run:
            done = 0
            for q, tmpl in pairs:
                # Orig cell (once per question).
                if q.id not in seen_orig:
                    seen_orig.add(q.id)
                    ocell = run_cell(
                        question_text=q.question,
                        suite_q=q,
                        arm=arm,
                        seed=1,
                        model=args.model,
                        judge_model=args.judge_model,
                        draft_timeout_sec=args.draft_timeout,
                        extract_max_tokens=args.extract_max_tokens,
                        extract_think=(False if args.extract_no_think else None),
                        citation_trust_enabled=_cte,
                        citation_trust_backend=_ctb,
                        extractor_prompt_version=args.extractor_version,
                        run_judge=True,
                        extra={"condition": "orig", "template": None},
                    )
                    run.record_cell(ocell)
                    orig_records.append(ocell)
                    done += 1
                    bar.update(done, message=f"orig {q.id} acc={ocell.get('cell_accuracy')}")

                # Perturbed cell.
                ptext, mapping = perturb_question(q.question, tmpl)
                pcell = run_cell(
                    question_text=ptext,
                    suite_q=q,
                    arm=arm,
                    seed=1,
                    model=args.model,
                    judge_model=args.judge_model,
                    draft_timeout_sec=args.draft_timeout,
                    extract_max_tokens=args.extract_max_tokens,
                    extract_think=(False if args.extract_no_think else None),
                    citation_trust_enabled=_cte,
                    citation_trust_backend=_ctb,
                    extractor_prompt_version=args.extractor_version,
                    run_judge=True,
                    extra={"condition": "perturbed", "template": tmpl, "id_mapping": mapping},
                )
                run.record_cell(pcell)
                pert_records.append(pcell)
                done += 1
                bar.update(
                    done,
                    message=f"pert {q.id}/{tmpl} acc={pcell.get('cell_accuracy')}",
                )

            acc_orig, ci_orig, n_orig = _accuracy(orig_records)
            acc_pert, ci_pert, n_pert = _accuracy(pert_records)
            jacc_orig, jci_orig, jn_orig = _judge_accuracy(orig_records)
            jacc_pert, jci_pert, jn_pert = _judge_accuracy(pert_records)
            jdelta = (
                round(abs(jacc_orig - jacc_pert), 4)
                if jacc_orig is not None and jacc_pert is not None
                else None
            )
            jpassed = jdelta is not None and jdelta < 0.10
            delta = (
                round(abs(acc_orig - acc_pert), 4)
                if acc_orig is not None and acc_pert is not None
                else None
            )
            passed = delta is not None and delta < 0.10
            summary: dict[str, Any] = {
                "exp": "EXP-053-contamination",
                "arm": arm,
                "model": args.model,
                "n_pairs": len(pairs),
                "n_orig_cells": len(orig_records),
                "n_perturbed_cells": len(pert_records),
                "accuracy_orig": acc_orig,
                "accuracy_orig_ci95": ci_orig,
                "accuracy_perturbed": acc_pert,
                "accuracy_perturbed_ci95": ci_pert,
                "n_graded_orig": n_orig,
                "n_graded_perturbed": n_pert,
                "abs_delta": delta,
                "pass": passed,
                # Amended H6 metric (EXP-053c): full-denominator
                # judge-answer-accuracy delta — robust to the graded-claim
                # denominator collapse both parents hit.
                "judge_accuracy_orig": jacc_orig,
                "judge_accuracy_orig_ci95": jci_orig,
                "judge_accuracy_perturbed": jacc_pert,
                "judge_accuracy_perturbed_ci95": jci_pert,
                "n_judged_orig": jn_orig,
                "n_judged_perturbed": jn_pert,
                "judge_abs_delta": jdelta,
                "judge_pass": jpassed,
                "gate": "|Δ(orig − perturbed)| < 0.10 on verifier-grounded accuracy",
                "verdict": (
                    "PASS — perturbation does not drop accuracy; not surface-matching"
                    if passed
                    else "FAIL/INCONCLUSIVE — see abs_delta (>= 0.10 => contamination risk)"
                ),
            }
            run.write_final_to(args.out, summary)
            print(
                f"EXP-053 contamination: delta={delta} pass={passed} "
                f"orig={acc_orig} pert={acc_pert}",
                flush=True,
            )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
