#!/usr/bin/env python3
"""EXP-075b — support-threshold operating-point drilldown for V1 document-grounding.

EXP-075's H1/H3 failed at the pre-registered tau=0.6: MiniCheck barely beat the
lexical floor on the macro metrics and its abstain routing was miscalibrated.
EXP-075 §"H1 fails" escalation names the operating-point drilldown as the next
step. This script does it.

Method: score each gold item ONCE for its raw grounding signal
(max-over-spans MiniCheck support prob) and raw contradiction signal
(max-over-spans NLI contradiction prob), then re-apply the verifier decision rule
across a FIXED, pre-declared support-threshold grid — no per-tau model calls, no
post-hoc grid selection. The FULL curve is reported (every tau), so there is no
cherry-picking; a candidate tau is descriptive only and needs a held-out
confirmation before it can ground a deployability claim (the tune-and-claim
separation — the tuning set here is the whole gold set).

The lexical floor (arm A) is held at its pre-registered tau=0.6 as the H1
baseline; only MiniCheck's support threshold is swept.

  .venv-interp/bin/python scripts/exp075b_threshold_drilldown.py [--out analysis/exp-075]
"""

from __future__ import annotations

import argparse
import json

# Reuse the frozen dataset loader + metric helpers from the EXP-075 driver.
import sys
from pathlib import Path
from typing import Any

from lab.platform.domain_verify.document_grounding import (
    DocumentGroundingVerifier,
    LexicalOverlapBackend,
)
from lab.platform.exp_persistence import ExpRun
from lab.platform.labjobs import Job

sys.path.insert(0, str(Path(__file__).resolve().parent))
import document_grounding_backends as backends
import exp075_document_grounding_reliability as base

REPO = Path(__file__).resolve().parents[1]

# PRE-DECLARED support-threshold grid (fixed before results; full curve reported).
TAU_GRID = [round(0.05 * i, 2) for i in range(1, 19)]  # 0.05 .. 0.90
FLOOR_TAU = 0.6  # arm A held fixed (EXP-075 pre-reg)
REFUTE_TAU = 0.6  # arm B' contradiction threshold (fixed; H4 baseline)


def _verdict_from_grounding(ground: float, tau: float) -> str:
    """Grounding-only decision (arm B): supported if grounding>=tau else abstain
    (a grounding-only backend never refutes — EXP-075 verifier contract)."""
    return "supported" if ground >= tau else "abstain"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", type=Path, default=REPO / "analysis" / "exp-075")
    ap.add_argument("--resamples", type=int, default=1000)
    ap.add_argument("--seed", type=int, default=42)
    args = ap.parse_args()

    manifest = base._check_manifest()
    gold = base._load_jsonl(base.DATASET_DIR / "gold.jsonl")

    floor = DocumentGroundingVerifier(
        "floor",
        backend=LexicalOverlapBackend(),
        support_threshold=FLOOR_TAU,
        refute_threshold=FLOOR_TAU,
    )
    contra_backend = backends.make_contradiction_backend()  # grounding + contradiction

    args.out.mkdir(parents=True, exist_ok=True)
    scored: list[dict[str, Any]] = []

    with Job("EXP-075b threshold drilldown") as job:
        bar = job.bar("score", total=len(gold))
        with ExpRun(
            exp_slug="EXP-075b",
            out_dir=args.out,
            run_label=f"threshold-drilldown grid={TAU_GRID[0]}..{TAU_GRID[-1]} n={len(gold)}",
            params={
                "dataset": manifest["name"],
                "gold_sha256": manifest["gold_sha256"],
                "tau_grid": TAU_GRID,
                "floor_tau": FLOOR_TAU,
                "pre_reg": "docs/exp/EXP-075-v1-document-grounding-reliability.md (H1-fail escalation)",
            },
            mlflow_experiment_name="EXP-075b",
        ) as run:
            run.set_tag("tier", "L1-local")
            for i, rec in enumerate(gold):
                triples = base._sources_triples(rec)
                # raw signals (max over spans) — scored once, thresholded many times.
                ground = max(
                    (contra_backend.score(rec["claim"], s[2]) for s in triples), default=0.0
                )
                contra = max(
                    (contra_backend.contradiction(rec["claim"], s[2]) for s in triples), default=0.0
                )
                floor_v = base._verdict(floor.verify(rec["claim"], triples).supported)
                row = {
                    "id": rec["id"],
                    "gold": rec["gold"],
                    "stratum": rec.get("stratum"),
                    "paraphrase_positive": rec.get("paraphrase_positive", False),
                    "answerable": rec.get("answerable", rec["gold"] in ("supported", "refuted")),
                    "grounding": ground,
                    "contradiction": contra,
                    "verdict_A": floor_v,
                }
                scored.append(row)
                run.record_cell(
                    {
                        "task_slug": rec["id"],
                        "category": rec.get("stratum"),
                        "seed": 0,
                        "gold": rec["gold"],
                        "grounding": round(ground, 4),
                        "contradiction": round(contra, 4),
                        "verdict_A_floor": floor_v,
                        "status": "ok",
                        "verified": True,
                    }
                )
                bar.update(i + 1, message=f"{rec['id']} g={ground:.2f} c={contra:.2f}")

            # ---- tau sweep (analysis over cached scores) ----
            curve: list[dict[str, Any]] = []
            for tau in TAU_GRID:
                recs = [
                    {**r, "verdict_B": _verdict_from_grounding(r["grounding"], tau)} for r in scored
                ]

                def ci(fn, rs=recs):
                    return base._boot_ci(rs, fn, n_resamples=args.resamples, seed=args.seed)

                dprec = base._delta_ci(
                    recs,
                    lambda rs: base._macro(rs, "A", base._precision),
                    lambda rs: base._macro(rs, "B", base._precision),
                    n_resamples=args.resamples,
                    seed=args.seed,
                )
                drec = base._delta_ci(
                    recs,
                    lambda rs: base._macro(rs, "A", base._recall),
                    lambda rs: base._macro(rs, "B", base._recall),
                    n_resamples=args.resamples,
                    seed=args.seed,
                )
                pp = [r for r in recs if r["paraphrase_positive"]]
                point = {
                    "tau": tau,
                    "macro_precision_B": ci(lambda rs: base._macro(rs, "B", base._precision)),
                    "macro_recall_B": ci(lambda rs: base._macro(rs, "B", base._recall)),
                    "false_support_B": ci(lambda rs: base._false_support_rate(rs, "B")),
                    "abstain_precision_B": ci(lambda rs: base._abstain_precision(rs, "B")),
                    "abstain_on_answerable_B": ci(
                        lambda rs: base._abstain_rate_on_answerable(rs, "B")
                    ),
                    "paraphrase_pos_recall_B": base._boot_ci(
                        pp,
                        lambda rs: base._macro(rs, "B", base._recall),
                        n_resamples=args.resamples,
                        seed=args.seed,
                    ),
                    "delta_macro_precision": dprec,
                    "delta_macro_recall": drec,
                    # H1/H2/H3 legs at this tau (grounding-only arm B)
                    "H1_pass": bool(
                        dprec["point"] is not None
                        and dprec["point"] >= 0.10
                        and drec["point"] is not None
                        and drec["point"] >= 0.10
                        and dprec["lo"] is not None
                        and dprec["lo"] >= 0.0
                        and drec["lo"] is not None
                        and drec["lo"] >= 0.0
                    ),
                }
                fs = point["false_support_B"]
                ap_ = point["abstain_precision_B"]
                aoa = point["abstain_on_answerable_B"]
                point["H2_pass"] = bool(
                    fs["point"] is not None
                    and fs["point"] <= 0.05
                    and fs["hi"] is not None
                    and fs["hi"] <= 0.08
                )
                point["H3_pass"] = bool(
                    ap_["point"] is not None
                    and ap_["point"] >= 0.70
                    and ap_["lo"] is not None
                    and ap_["lo"] >= 0.60
                    and aoa["point"] is not None
                    and aoa["point"] <= 0.30
                    and aoa["hi"] is not None
                    and aoa["hi"] <= 0.40
                )
                point["all_three_pass"] = point["H1_pass"] and point["H2_pass"] and point["H3_pass"]
                curve.append(point)

            candidates = [c["tau"] for c in curve if c["all_three_pass"]]
            summary = {
                "exp": "EXP-075b",
                "dataset": manifest["name"],
                "n": len(scored),
                "tau_grid": TAU_GRID,
                "floor_tau": FLOOR_TAU,
                "curve": curve,
                "candidate_taus_all_gates": candidates,
                "note": (
                    "Descriptive curve on the tuning set (whole gold set). Any candidate "
                    "tau requires a HELD-OUT confirmation before a deployability claim "
                    "(tune-and-claim separation). No candidate => MiniCheck-Flan-T5 does "
                    "not clear H1&H2&H3 at any tau on this set."
                ),
            }
            run.write_final(summary)
            (args.out / "threshold_drilldown.json").write_text(
                json.dumps(summary, indent=2, default=str), encoding="utf-8"
            )
            _print(curve, candidates)
    return 0


def _print(curve: list[dict[str, Any]], candidates: list[float]) -> None:
    print("\n" + "=" * 78, flush=True)
    print("EXP-075b threshold drilldown — arm B (MiniCheck grounding-only)", flush=True)
    print(
        f"{'tau':>5} {'mP':>6} {'mR':>6} {'fs':>6} {'absP':>6} {'ppRec':>6}  H1 H2 H3", flush=True
    )
    for c in curve:

        def pt(k: str, c: dict[str, Any] = c) -> str:
            v = c[k]["point"]
            return f"{v:.3f}" if v is not None else "  -  "

        flags = "  ".join("Y" if c[f"H{i}_pass"] else "." for i in (1, 2, 3))
        print(
            f"{c['tau']:>5.2f} {pt('macro_precision_B'):>6} {pt('macro_recall_B'):>6} "
            f"{pt('false_support_B'):>6} {pt('abstain_precision_B'):>6} "
            f"{pt('paraphrase_pos_recall_B'):>6} {flags}",
            flush=True,
        )
    print(f"\ncandidate tau (H1&H2&H3 all pass): {candidates or 'NONE'}", flush=True)
    print("=" * 78, flush=True)


if __name__ == "__main__":
    raise SystemExit(main())
