# CONTAINER_SPEC: conf/agents/research-assistant.yaml
"""EXP-053 full sweep — research_assistant MVP over 50 lab-self questions.

Matrix: 3 arms x 50 questions x 8 seeds = 1,200 question-cells
(``arm-research-assistant`` / ``arm-no-verifier`` / ``arm-no-retrieval``).
Per cell the body is called, the full ``ResearchAnswer`` is persisted
(draft, claims with verdicts + trimmed evidence, retrieval hit ids/scores),
and an LLM alignment/correctness judge (glm-5.2-cloud, EXP-024 pattern)
scores claim truth + answer correctness + extraction recall.

Scored (in the final summary block, bootstrap CIs per ADR-004):

* **H1.a** verifier-grounded accuracy ``(TP+TN)/(TP+FP+TN+FN)`` per the
  §Rubric (``unverified`` excluded from both terms).
* **H1.b** ungraded-claim rate (body-native ``ungraded_claim_rate``).
* **H2**  verifier false-positive rate ``FP/(TP+FP)`` over ``verified`` claims.
* **H3**  verifier contribution: full-arm verifier-grounded accuracy minus
  ``arm-no-verifier`` LLM-judge answer accuracy.
* **H4**  retrieval contribution: lookup-stratum judge accuracy, full minus
  ``arm-no-retrieval``.
* **H5**  extraction recall (fraction of annotated claims recovered).

Seeds: the frozen body API (``ResearchAssistantConfig``) exposes no seed
field, so — matching ``exp024_steward_deployable.py`` — the seed is
RECORDED per cell and cell-to-cell variance comes from temperature
sampling, not a threaded RNG. (Judge calls run at temperature 0.)

In-loop kill criteria (pre-reg §Kill criteria), fast-bail on breach:
claims/question > 15; mean per-question wall > 120s after >=30 cells;
verifier ``unavailable`` on > 30% of applicable claims after >=30 applicable.

Dispatched via ``~/scripts/lab-dispatch`` (ADR-039 container + labjobs +
ExpRun compliance).
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from research_assistant_cell import ARMS, citation_trust_args, run_cell
from research_assistant_scoring import (
    SuiteQuestion,
    bootstrap_mean_ci,
    load_suite,
)

from lab.analyze.stats import bootstrap_ci
from lab.platform.exp_persistence import ExpRun
from lab.platform.labjobs import Job

DEFAULT_SUITE = Path("docs/exp/_data/research-assistant-labself-v0.1.yaml")

MAX_CLAIMS_PER_Q = 15
MAX_MEAN_WALL_S = 120.0
MAX_UNAVAILABLE_RATE = 0.30
KILL_MIN_CELLS = 30

#: Poisoned-run fast-bail (EXP-059 lesson): if the last N consecutive cells all
#: carry an ``error`` sharing the same PREFIX-length leading chars, a
#: process-wide fault (e.g. the pg pool starving on a dead NAT flow — the
#: EXP-053f cliff) has poisoned the run; halt instead of burning the remaining
#: cells on the identical instant failure.
KILL_REPEAT_ERROR_N = 50
KILL_ERROR_PREFIX_LEN = 40


def load_gold_facts(path: Path) -> dict[str, list[str]]:
    """Load the FROZEN gold-facts artifact into ``{qid: [flattened facts]}``
    (EXP-053f, built by ``scripts/exp053f_build_gold_facts.py``)."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return {
        str(qid): [str(f) for f in (rec.get("facts") or [])]
        for qid, rec in (data.get("questions") or {}).items()
    }


def _update_error_streak(
    prev_prefix: str | None,
    prev_count: int,
    error: Any,
    *,
    prefix_len: int = KILL_ERROR_PREFIX_LEN,
) -> tuple[str | None, int]:
    """Advance the poisoned-run error streak by one cell.

    ``error`` is a cell's ``error`` field (a string like
    ``"PoolTimeout: couldn't get a connection after 10.00 sec"`` or ``None``).
    A clean cell (no error) resets the streak to ``(None, 0)``; an error whose
    leading ``prefix_len`` chars match ``prev_prefix`` increments the count; a
    different (or first) error restarts the streak at 1. The driver halts when
    the count reaches :data:`KILL_REPEAT_ERROR_N` (EXP-059 poisoned-run lesson).
    """
    prefix = error[:prefix_len] if isinstance(error, str) and error else None
    if prefix is None:
        return None, 0
    if prefix == prev_prefix:
        return prefix, prev_count + 1
    return prefix, 1


def _agg_record(cell: dict[str, Any]) -> dict[str, Any]:
    """Lightweight in-memory scoring record (drops the heavy draft/claims)."""
    rc = cell.get("rubric") or {}
    return {
        "arm": cell.get("arm"),
        "category": cell.get("category"),
        "error": cell.get("error"),
        "wall_s": cell.get("wall_s"),
        "n_claims": cell.get("n_claims", 0),
        "applicable_claims": cell.get("applicable_claims", 0),
        "unavailable_applicable": cell.get("unavailable_applicable", 0),
        "answer_correct": cell.get("answer_correct"),
        "h5_recall": cell.get("h5_recall"),
        "h5b_fact_recall": cell.get("h5b_fact_recall"),
        "ungraded_flags": cell.get("ungraded_flags", []),
        "graded_correct": cell.get("graded_correct", []),
        "tp": rc.get("tp", 0),
        "fp": rc.get("fp", 0),
        "tn": rc.get("tn", 0),
        "fn": rc.get("fn", 0),
        "verified_unassessable": rc.get("verified_unassessable", 0),
    }


def _arm_summary(records: list[dict[str, Any]]) -> dict[str, Any]:
    graded_correct: list[bool] = []
    ungraded: list[bool] = []
    fp_stream: list[bool] = []  # per verified claim: True = false positive
    recalls: list[float] = []
    fact_recalls: list[float] = []
    answer_correct: list[bool] = []
    tp = fp = tn = fn = verified_unassessable = 0
    for r in records:
        graded_correct.extend(bool(x) for x in r["graded_correct"])
        ungraded.extend(bool(x) for x in r["ungraded_flags"])
        tp += int(r["tp"])
        fp += int(r["fp"])
        tn += int(r["tn"])
        fn += int(r["fn"])
        verified_unassessable += int(r.get("verified_unassessable", 0))
        # FP stream = ONLY context_wrong over assessable verified claims;
        # verified_unassessable is deliberately excluded (ADR-042 three-way).
        fp_stream.extend([False] * int(r["tp"]) + [True] * int(r["fp"]))
        if isinstance(r["h5_recall"], (int, float)):
            recalls.append(float(r["h5_recall"]))
        if isinstance(r.get("h5b_fact_recall"), (int, float)):
            fact_recalls.append(float(r["h5b_fact_recall"]))
        if r["answer_correct"] is not None:
            answer_correct.append(bool(int(r["answer_correct"])))

    acc_mean, acc_lo, acc_hi, _ = bootstrap_ci(graded_correct, n_resamples=1000, seed=42)
    ung_mean, ung_lo, ung_hi, _ = bootstrap_ci(ungraded, n_resamples=1000, seed=42)
    fp_mean, fp_lo, fp_hi, _ = bootstrap_ci(fp_stream, n_resamples=1000, seed=42)
    rec_mean, rec_lo, rec_hi = bootstrap_mean_ci(recalls, n_resamples=1000, seed=42)
    frec_mean, frec_lo, frec_hi = bootstrap_mean_ci(fact_recalls, n_resamples=1000, seed=42)
    ans_mean, ans_lo, ans_hi, _ = bootstrap_ci(answer_correct, n_resamples=1000, seed=42)

    return {
        "n_cells": len(records),
        "errors": sum(1 for r in records if r["error"]),
        "rubric_totals": {
            "tp": tp,
            "fp": fp,
            "tn": tn,
            "fn": fn,
            "verified_unassessable": verified_unassessable,
        },
        "n_graded_claims": len(graded_correct),
        # H1.a
        "verifier_grounded_accuracy": round(acc_mean, 4) if graded_correct else None,
        "verifier_grounded_accuracy_ci95": [round(acc_lo, 4), round(acc_hi, 4)],
        # H1.b
        "ungraded_claim_rate": round(ung_mean, 4) if ungraded else None,
        "ungraded_claim_rate_ci95": [round(ung_lo, 4), round(ung_hi, 4)],
        # H2 — FP rate over ASSESSABLE verified claims (context_wrong only).
        "verifier_fp_rate": round(fp_mean, 4) if fp_stream else None,
        "verifier_fp_rate_ci95": [round(fp_lo, 4), round(fp_hi, 4)],
        # Three-way unassessable mass — excluded from FP, kept VISIBLE.
        "verified_unassessable_rate": (
            round(verified_unassessable / (tp + fp + verified_unassessable), 4)
            if (tp + fp + verified_unassessable) > 0
            else None
        ),
        # H5 (claim-level recall)
        "extraction_recall": round(rec_mean, 4) if recalls else None,
        "extraction_recall_ci95": [round(rec_lo, 4), round(rec_hi, 4)],
        # H5b (fact-level coverage — EXP-053f H5-invariance instrument)
        "extraction_fact_recall": round(frec_mean, 4) if fact_recalls else None,
        "extraction_fact_recall_ci95": [round(frec_lo, 4), round(frec_hi, 4)],
        # judge answer accuracy (H3/H4 substrate)
        "judge_answer_accuracy": round(ans_mean, 4) if answer_correct else None,
        "judge_answer_accuracy_ci95": [round(ans_lo, 4), round(ans_hi, 4)],
    }


def _lookup_answer_acc(records: list[dict[str, Any]]) -> float | None:
    vals = [
        bool(int(r["answer_correct"]))
        for r in records
        if r["category"] == "lookup" and r["answer_correct"] is not None
    ]
    if not vals:
        return None
    return sum(vals) / len(vals)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--model", type=str, default="deepseek-r1-7b")
    ap.add_argument("--judge-model", type=str, default="glm-5.2-cloud")
    ap.add_argument("--seeds", type=int, default=8)
    ap.add_argument("--suite", type=Path, default=DEFAULT_SUITE)
    ap.add_argument(
        "--arms",
        type=str,
        default=",".join(ARMS),
        help="comma-separated arm ids (default: all three)",
    )
    ap.add_argument("--judge", dest="judge", action="store_true", default=True)
    ap.add_argument("--no-judge", dest="judge", action="store_false")
    ap.add_argument("--out", type=Path, default=Path("analysis/exp-053/results.json"))
    ap.add_argument("--exp-slug", type=str, default="EXP-053")
    ap.add_argument("--draft-timeout", type=int, default=None)
    ap.add_argument("--extract-max-tokens", type=int, default=None)
    ap.add_argument("--extract-no-think", action="store_true")
    ap.add_argument(
        "--citation-trust",
        choices=["off", "matcher", "minicheck", "bespoke"],
        default=None,
    )
    ap.add_argument("--extractor-version", choices=["v1", "v2", "v3"], default=None)
    ap.add_argument(
        "--gold-facts",
        type=Path,
        default=None,
        help="frozen gold-facts artifact (EXP-053f H5b); enables the fact-coverage judge pass",
    )
    ap.add_argument("--pre-reg", type=str, default="docs/exp/EXP-053-research-assistant-mvp.md")
    args = ap.parse_args()
    args.out.parent.mkdir(parents=True, exist_ok=True)
    _cte, _ctb = citation_trust_args(args.citation_trust)

    gold_facts_map: dict[str, list[str]] = (
        load_gold_facts(args.gold_facts) if args.gold_facts else {}
    )
    warned_missing: set[str] = set()

    questions: list[SuiteQuestion] = load_suite(args.suite)
    arms = [a.strip() for a in args.arms.split(",") if a.strip()]
    for a in arms:
        if a not in ARMS:
            raise SystemExit(f"unknown arm {a!r}; known: {sorted(ARMS)}")

    total = len(arms) * len(questions) * args.seeds
    agg: list[dict[str, Any]] = []
    walls: list[float] = []
    applicable_total = 0
    unavailable_total = 0
    killed = False
    kill_reason = ""
    # Poisoned-run detector: prefix of the last cell's error + how many
    # consecutive cells have carried that identical prefix.
    last_error_prefix: str | None = None
    repeat_error_count = 0

    with Job(f"EXP-053 research_assistant sweep ({total} cells)") as job:
        bar = job.bar("cells", total=total)
        with ExpRun(
            exp_slug=args.exp_slug,
            out_dir=args.out.parent,
            run_label=f"research_assistant {len(arms)}arm x{len(questions)}q x{args.seeds}s "
            f"model={args.model}",
            params={
                "model": args.model,
                "judge_model": args.judge_model if args.judge else None,
                "arms": arms,
                "n_questions": len(questions),
                "n_seeds": args.seeds,
                "seed_note": "recorded per cell; variance via temperature sampling "
                "(body config exposes no seed field)",
                "pre_reg": args.pre_reg,
            },
        ) as run:
            done = 0
            for arm in arms:
                if killed:
                    break
                for q in questions:
                    if killed:
                        break
                    gf = gold_facts_map.get(q.id) if args.gold_facts else None
                    if args.gold_facts and gf is None and q.id not in warned_missing:
                        warned_missing.add(q.id)
                        print(
                            f"WARNING: {q.id} has no entry in gold-facts artifact "
                            f"{args.gold_facts}; H5b fact-coverage skipped for it",
                            flush=True,
                        )
                    for seed in range(1, args.seeds + 1):
                        cell = run_cell(
                            question_text=q.question,
                            suite_q=q,
                            arm=arm,
                            seed=seed,
                            model=args.model,
                            judge_model=args.judge_model,
                            draft_timeout_sec=args.draft_timeout,
                            extract_max_tokens=args.extract_max_tokens,
                            extract_think=(False if args.extract_no_think else None),
                            citation_trust_enabled=_cte,
                            citation_trust_backend=_ctb,
                            extractor_prompt_version=args.extractor_version,
                            gold_facts=gf,
                            run_judge=args.judge,
                        )
                        run.record_cell(cell)
                        agg.append(_agg_record(cell))
                        done += 1

                        # --- kill-criteria bookkeeping (fast-bail) ---
                        if isinstance(cell.get("wall_s"), (int, float)):
                            walls.append(float(cell["wall_s"]))
                        applicable_total += int(cell.get("applicable_claims", 0))
                        unavailable_total += int(cell.get("unavailable_applicable", 0))
                        n_claims = int(cell.get("n_claims", 0))

                        # Poisoned-run bookkeeping: a clean cell resets the
                        # streak; a new error prefix starts a fresh streak of 1.
                        last_error_prefix, repeat_error_count = _update_error_streak(
                            last_error_prefix, repeat_error_count, cell.get("error")
                        )

                        if repeat_error_count >= KILL_REPEAT_ERROR_N:
                            killed, kill_reason = (
                                True,
                                (
                                    f"poisoned run: {repeat_error_count} consecutive cells failed "
                                    f"with identical error prefix {last_error_prefix!r}"
                                ),
                            )
                        elif n_claims > MAX_CLAIMS_PER_Q:
                            killed, kill_reason = (
                                True,
                                (
                                    f"claim-extraction blow-up: {n_claims} claims on "
                                    f"{arm}/{q.id} (> {MAX_CLAIMS_PER_Q})"
                                ),
                            )
                        elif (
                            done >= KILL_MIN_CELLS
                            and walls
                            and (sum(walls) / len(walls)) > MAX_MEAN_WALL_S
                        ):
                            killed, kill_reason = (
                                True,
                                (
                                    f"wall-clock blow-up: mean {sum(walls) / len(walls):.1f}s/cell "
                                    f"(> {MAX_MEAN_WALL_S}s) after {done} cells"
                                ),
                            )
                        elif (
                            applicable_total >= KILL_MIN_CELLS
                            and (unavailable_total / applicable_total) > MAX_UNAVAILABLE_RATE
                        ):
                            killed, kill_reason = (
                                True,
                                (
                                    f"verifier unavailable on "
                                    f"{unavailable_total}/{applicable_total} applicable claims "
                                    f"(> {MAX_UNAVAILABLE_RATE:.0%})"
                                ),
                            )

                        bar.update(
                            done,
                            message=f"{arm} {q.id} s{seed} claims={n_claims} "
                            f"acc={cell.get('cell_accuracy')}",
                        )
                        if killed:
                            break

            per_arm = {arm: _arm_summary([r for r in agg if r["arm"] == arm]) for arm in arms}

            full = per_arm.get("arm-research-assistant", {})
            no_ver = per_arm.get("arm-no-verifier", {})
            no_ret_records = [r for r in agg if r["arm"] == "arm-no-retrieval"]
            full_records = [r for r in agg if r["arm"] == "arm-research-assistant"]

            # H3: full verifier-grounded accuracy vs no-verifier judge accuracy.
            h3 = None
            if (
                full.get("verifier_grounded_accuracy") is not None
                and no_ver.get("judge_answer_accuracy") is not None
            ):
                h3 = round(full["verifier_grounded_accuracy"] - no_ver["judge_answer_accuracy"], 4)
            # H4: lookup-stratum judge accuracy, full minus no-retrieval.
            full_lookup = _lookup_answer_acc(full_records)
            noret_lookup = _lookup_answer_acc(no_ret_records)
            h4 = (
                round(full_lookup - noret_lookup, 4)
                if full_lookup is not None and noret_lookup is not None
                else None
            )

            summary: dict[str, Any] = {
                "exp": "EXP-053",
                "model": args.model,
                "judge_model": args.judge_model if args.judge else None,
                "n_cells_planned": total,
                "n_cells_run": len(agg),
                "killed": killed,
                "kill_reason": kill_reason or None,
                "per_arm": per_arm,
                "gates": {
                    "H1a_accuracy_ge_0.70": (
                        (full.get("verifier_grounded_accuracy") or 0.0) >= 0.70
                    ),
                    "H1a_ci_lower_ge_0.60": (
                        full.get("verifier_grounded_accuracy_ci95", [0.0])[0] >= 0.60
                    ),
                    "H1b_ungraded_le_0.30": ((full.get("ungraded_claim_rate") or 1.0) <= 0.30),
                    "H2_fp_rate_lt_0.05": ((full.get("verifier_fp_rate") or 1.0) < 0.05),
                    "H3_verifier_contribution_ge_0.10": (h3 is not None and h3 >= 0.10),
                    "H4_retrieval_contribution_ge_0.20": (h4 is not None and h4 >= 0.20),
                    "H5_recall_ge_0.80": ((full.get("extraction_recall") or 0.0) >= 0.80),
                    "H5b_fact_recall_ge_0.80": (
                        (full.get("extraction_fact_recall") or 0.0) >= 0.80
                    ),
                },
                "H3_verifier_contribution": h3,
                "H4_retrieval_contribution": h4,
                "H4_lookup_accuracy": {"full": full_lookup, "no_retrieval": noret_lookup},
                "kill_bookkeeping": {
                    "mean_wall_s": round(sum(walls) / len(walls), 2) if walls else None,
                    "applicable_claims": applicable_total,
                    "unavailable_claims": unavailable_total,
                },
            }
            run.write_final_to(args.out, summary)
            print(f"EXP-053 summary: killed={killed} per_arm_keys={list(per_arm)}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
