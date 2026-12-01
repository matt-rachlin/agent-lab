# CONTAINER_SPEC: conf/agents/research-assistant.yaml
"""EXP-053 smoke run — 6 cells, the pre-reg §Kill-criteria smoke gate.

One question per verifier stratum (math/sympy, logic/z3, lean, code/
hypothesis) + the citation (lookup) stratum + one extra lookup = 6 cells,
``arm-research-assistant`` only, 1 seed. The smoke PASSES iff:

* every question produces a NON-EMPTY ``claims`` list, and
* across the 6 cells there is at least one ``verdict="verified"`` and at
  least one ``verdict="unverified"``.

Only after this passes (and the contamination probe passes) does the full
sweep dispatch. Judge is OFF here — the smoke checks body plumbing +
verdict variety, not rubric accuracy.

Dispatched via ``~/scripts/lab-dispatch`` (ADR-039 container + labjobs +
ExpRun compliance).
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from research_assistant_cell import citation_trust_args, run_cell
from research_assistant_scoring import SuiteQuestion, load_suite

from lab.platform.exp_persistence import ExpRun
from lab.platform.labjobs import Job

DEFAULT_SUITE = Path("docs/exp/_data/research-assistant-labself-v0.1.yaml")


def load_gold_facts(path: Path) -> dict[str, list[str]]:
    """Load the FROZEN gold-facts artifact into ``{qid: [flattened facts]}``
    (EXP-053f, built by ``scripts/exp053f_build_gold_facts.py``)."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return {
        str(qid): [str(f) for f in (rec.get("facts") or [])]
        for qid, rec in (data.get("questions") or {}).items()
    }


def _select_six(questions: list[SuiteQuestion]) -> list[SuiteQuestion]:
    """One question per category (lookup/math/logic/lean/code) + one extra
    lookup, preserving suite order."""
    by_cat: dict[str, SuiteQuestion] = {}
    for q in questions:
        by_cat.setdefault(q.category, q)
    picked = list(by_cat.values())
    extra = [q for q in questions if q.category == "lookup" and q not in picked]
    if extra:
        picked.append(extra[0])
    return picked[:6]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--model", type=str, default="deepseek-r1-7b")
    ap.add_argument("--judge-model", type=str, default="glm-5.2-cloud")
    ap.add_argument("--suite", type=Path, default=DEFAULT_SUITE)
    ap.add_argument("--out", type=Path, default=Path("analysis/exp-053/smoke.json"))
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
    args = ap.parse_args()
    args.out.parent.mkdir(parents=True, exist_ok=True)
    _cte, _ctb = citation_trust_args(args.citation_trust)

    gold_facts_map: dict[str, list[str]] = (
        load_gold_facts(args.gold_facts) if args.gold_facts else {}
    )
    warned_missing: set[str] = set()

    questions = _select_six(load_suite(args.suite))
    arm = "arm-research-assistant"
    verdicts_seen: set[str] = set()
    empty_claim_qs: list[str] = []

    with Job("EXP-053 smoke (6 cells)") as job:
        bar = job.bar("cells", total=len(questions))
        with ExpRun(
            exp_slug=args.exp_slug + "-smoke",
            out_dir=args.out.parent,
            run_label=f"smoke arm={arm} model={args.model}",
            params={
                "model": args.model,
                "arm": arm,
                "n_cells": len(questions),
                "pre_reg": "docs/exp/EXP-053-research-assistant-mvp.md",
            },
        ) as run:
            for i, q in enumerate(questions):
                gf = gold_facts_map.get(q.id) if args.gold_facts else None
                if args.gold_facts and gf is None and q.id not in warned_missing:
                    warned_missing.add(q.id)
                    print(
                        f"WARNING: {q.id} has no entry in gold-facts artifact "
                        f"{args.gold_facts}; H5b fact-coverage skipped for it",
                        flush=True,
                    )
                cell = run_cell(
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
                    gold_facts=gf,
                    run_judge=False,
                )
                if cell.get("n_claims", 0) == 0:
                    empty_claim_qs.append(q.id)
                for c in cell.get("claims", []):
                    verdicts_seen.add(str(c.get("verdict", "")).lower())
                run.record_cell(cell)
                bar.update(
                    i + 1,
                    message=f"{q.id} claims={cell.get('n_claims')} "
                    f"err={'y' if cell.get('error') else 'n'}",
                )

            smoke_pass = (
                not empty_claim_qs and "verified" in verdicts_seen and "unverified" in verdicts_seen
            )
            summary: dict[str, Any] = {
                "exp": "EXP-053-smoke",
                "arm": arm,
                "model": args.model,
                "n_cells": len(questions),
                "empty_claim_questions": empty_claim_qs,
                "verdicts_seen": sorted(verdicts_seen),
                "smoke_pass": smoke_pass,
                "reason": (
                    "PASS — non-empty claims for every question and both "
                    "verified + unverified verdicts observed"
                    if smoke_pass
                    else "FAIL — see empty_claim_questions / verdicts_seen"
                ),
            }
            run.write_final_to(args.out, summary)
            print(
                f"EXP-053 smoke: smoke_pass={smoke_pass} verdicts={sorted(verdicts_seen)} "
                f"empty={empty_claim_qs}",
                flush=True,
            )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
