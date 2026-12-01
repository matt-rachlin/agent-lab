#!/usr/bin/env python3
"""EXP-075c — stronger-backend escalation for V1 document-grounding.

Does a DeBERTa-v3-large NLI ensemble clear H1 (beats the lexical floor) and H3
(abstain calibration) while holding H2 (safety), where MiniCheck-Flan-T5 failed
(F-055)? Measured on the harder gold-v0.2 with a tune-and-claim-clean protocol:
the ensemble's operating point (aggregation x support_tau x refute_tau) is
SELECTED on the dev split under an H2 safety filter, then all metrics are
REPORTED on the held-out test split.

Arms (all reported on test):
  A  floor  = LexicalOverlapBackend at tau=0.6 (fixed; H1 baseline)
  B  mc     = MiniCheck-Flan-T5-Large grounding-only at tau=0.10 (EXP-075b best-safe)
  E  ens    = EnsembleNLIBackend at the dev-selected config (subject under test)

  .venv-interp/bin/python scripts/exp075c_stronger_backend.py [--out analysis/exp-075c]
"""

from __future__ import annotations

import argparse
import hashlib
import json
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
DATASET_DIR = REPO / "evals" / "document-grounding-gold-v0.2"

FLOOR_TAU = 0.6
MC_TAU = 0.10  # MiniCheck best-safe operating point from EXP-075b
SUPPORT_GRID = [round(0.05 * i, 2) for i in range(1, 19)]  # 0.05..0.90
REFUTE_GRID = [0.50, 0.60, 0.70, 0.80, 0.90]
AGGS = ("mean", "max")
H2_FILTER = 0.05  # dev false-support hard filter for config selection


def _check_manifest_v02() -> dict[str, Any]:
    manifest = json.loads((DATASET_DIR / "manifest.json").read_text("utf-8"))
    for fname, key in (("gold.jsonl", "gold_sha256"), ("twin.jsonl", "twin_sha256")):
        actual = hashlib.sha256((DATASET_DIR / fname).read_bytes()).hexdigest()
        if actual != manifest[key]:
            raise SystemExit(f"DATASET INTEGRITY FAIL: {fname}")
    return manifest


def _e_verdict(row: dict[str, Any], agg: str, s_tau: float, r_tau: float) -> str:
    g = row["g_mean"] if agg == "mean" else row["g_max"]
    c = row["c_mean"] if agg == "mean" else row["c_max"]
    if g >= s_tau:
        return "supported"
    if c >= r_tau:
        return "refuted"
    return "abstain"


def _macro_f1(recs: list[dict[str, Any]], arm: str) -> float | None:
    mp = base._macro(recs, arm, base._precision)
    mr = base._macro(recs, arm, base._recall)
    if mp is None or mr is None or (mp + mr) == 0:
        return None
    return 2 * mp * mr / (mp + mr)


def _select_config(dev_rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Pre-registered selection: among (agg, s_tau, r_tau) with dev false-support
    <= 0.05, max dev macro-F1; ties -> higher s_tau. If filter empty, max macro-F1
    overall + H2_violated flag."""
    candidates: list[dict[str, Any]] = []
    for agg in AGGS:
        for s_tau in SUPPORT_GRID:
            for r_tau in REFUTE_GRID:
                rows = [{**r, "verdict_E": _e_verdict(r, agg, s_tau, r_tau)} for r in dev_rows]
                fs = base._false_support_rate(rows, "E")
                f1 = _macro_f1(rows, "E")
                candidates.append(
                    {
                        "agg": agg,
                        "support_tau": s_tau,
                        "refute_tau": r_tau,
                        "dev_false_support": fs,
                        "dev_macro_f1": f1,
                    }
                )
    safe = [
        c
        for c in candidates
        if c["dev_false_support"] is not None
        and c["dev_false_support"] <= H2_FILTER
        and c["dev_macro_f1"] is not None
    ]
    pool = safe if safe else [c for c in candidates if c["dev_macro_f1"] is not None]
    best = max(pool, key=lambda c: (c["dev_macro_f1"], c["support_tau"]))
    best["h2_filter_satisfied"] = bool(safe)
    return best


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", type=Path, default=REPO / "analysis" / "exp-075c")
    ap.add_argument("--resamples", type=int, default=1000)
    ap.add_argument("--seed", type=int, default=42)
    args = ap.parse_args()

    manifest = _check_manifest_v02()
    gold = base._load_jsonl(DATASET_DIR / "gold.jsonl")
    twins = base._load_jsonl(DATASET_DIR / "twin.jsonl")
    all_items = gold + twins

    floor = DocumentGroundingVerifier(
        "floor",
        backend=LexicalOverlapBackend(),
        support_threshold=FLOOR_TAU,
        refute_threshold=FLOOR_TAU,
    )
    mc = backends.make_grounding_backend()
    ens = backends.make_ensemble_backend()
    if getattr(ens, "load_failures", None):
        raise SystemExit(f"KILL: ensemble load_failures={ens.load_failures}")

    args.out.mkdir(parents=True, exist_ok=True)
    per_item: dict[str, dict[str, Any]] = {}

    with Job("EXP-075c stronger-backend eval") as job:
        bar = job.bar("score", total=len(all_items))
        with ExpRun(
            exp_slug="EXP-075c",
            out_dir=args.out,
            run_label=f"stronger-backend nli-ensemble n={len(all_items)}",
            params={
                "dataset": manifest["name"],
                "gold_sha256": manifest["gold_sha256"],
                "floor_tau": FLOOR_TAU,
                "mc_tau": MC_TAU,
                "pre_reg": "docs/exp/EXP-075c-v1-grounding-stronger-backend-nli-ensemble.md",
            },
            mlflow_experiment_name="EXP-075c",
        ) as run:
            run.set_tag("tier", "L1-local")
            for i, rec in enumerate(all_items):
                triples = base._sources_triples(rec)
                spans = [t[2] for t in triples]
                # floor + minicheck verdicts (fixed configs)
                verdict_A = base._verdict(floor.verify(rec["claim"], triples).supported)
                g_mc = max((mc.score(rec["claim"], s) for s in spans), default=0.0)
                verdict_B = "supported" if g_mc >= MC_TAU else "abstain"
                # ensemble raw signals (max over spans), both aggregations
                ex = [ens.explain(rec["claim"], s) for s in spans]
                row = {
                    "id": rec["id"],
                    "gold": rec["gold"],
                    "stratum": rec.get("stratum"),
                    "split": rec.get("split", "test"),
                    "paraphrase_positive": rec.get("paraphrase_positive", False),
                    "answerable": rec.get("answerable", rec["gold"] in ("supported", "refuted")),
                    "is_twin": "orig_id" in rec,
                    "orig_id": rec.get("orig_id"),
                    "label_preserving": rec.get("label_preserving"),
                    "perturbation": rec.get("perturbation"),
                    "verdict_A": verdict_A,
                    "verdict_B": verdict_B,
                    "g_mc": g_mc,
                    "g_mean": max((float(e["mean_entail"]) for e in ex), default=0.0),
                    "g_max": max((float(e["max_entail"]) for e in ex), default=0.0),
                    "c_mean": max((float(e["mean_contra"]) for e in ex), default=0.0),
                    "c_max": max((float(e["max_contra"]) for e in ex), default=0.0),
                }
                per_item[rec["id"]] = row
                run.record_cell(
                    {
                        "task_slug": rec["id"],
                        "category": rec.get("stratum"),
                        "seed": 0,
                        "split": row["split"],
                        "gold": rec["gold"],
                        "verdict_A": verdict_A,
                        "verdict_B_minicheck": verdict_B,
                        "g_mean": round(row["g_mean"], 4),
                        "g_max": round(row["g_max"], 4),
                        "c_mean": round(row["c_mean"], 4),
                        "c_max": round(row["c_max"], 4),
                        "status": "ok",
                        "verified": True,
                    }
                )
                bar.update(i + 1, message=f"{rec['id']} gE={row['g_mean']:.2f}")

            gold_ids = {r["id"] for r in gold}
            gold_rows = [per_item[i] for i in gold_ids if i in per_item]
            dev_rows = [r for r in gold_rows if r["split"] == "dev"]
            test_rows = [r for r in gold_rows if r["split"] == "test"]

            # ---- select ensemble config on DEV ----
            sel = _select_config(dev_rows)
            for r in per_item.values():
                r["verdict_E"] = _e_verdict(r, sel["agg"], sel["support_tau"], sel["refute_tau"])
            test_rows = [per_item[r["id"]] for r in test_rows]  # refresh with verdict_E

            # ---- metrics on TEST for A, B, E ----
            def arm_metrics(arm: str) -> dict[str, Any]:
                return base._arm_metrics(test_rows, arm, n_resamples=args.resamples, seed=args.seed)

            metrics = {a: arm_metrics(a) for a in ("A", "B", "E")}
            pp = [r for r in test_rows if r["paraphrase_positive"]]
            para_recall = {
                a: base._boot_ci(
                    pp,
                    lambda rs, a=a: base._macro(rs, a, base._recall),
                    n_resamples=args.resamples,
                    seed=args.seed,
                )
                for a in ("A", "B", "E")
            }

            # ---- gates (E vs floor A) on TEST ----
            dprec = base._delta_ci(
                test_rows,
                lambda rs: base._macro(rs, "A", base._precision),
                lambda rs: base._macro(rs, "E", base._precision),
                n_resamples=args.resamples,
                seed=args.seed,
            )
            drec = base._delta_ci(
                test_rows,
                lambda rs: base._macro(rs, "A", base._recall),
                lambda rs: base._macro(rs, "E", base._recall),
                n_resamples=args.resamples,
                seed=args.seed,
            )
            fsE = metrics["E"]["false_support_rate"]
            apE = metrics["E"]["abstain_precision"]
            aoaE = metrics["E"]["abstain_rate_on_answerable"]
            rrE = metrics["E"]["refute_recall"]
            abstain_gold = [r for r in test_rows if r["gold"] == "abstain"]
            false_refute_on_abstain = (
                sum(1 for r in abstain_gold if r["verdict_E"] == "refuted") / len(abstain_gold)
                if abstain_gold
                else None
            )
            gates = {
                "H1_beats_floor": {
                    "pass": bool(
                        dprec["point"] is not None
                        and dprec["point"] >= 0.10
                        and drec["point"] is not None
                        and drec["point"] >= 0.10
                        and dprec["lo"] is not None
                        and dprec["lo"] >= 0.0
                        and drec["lo"] is not None
                        and drec["lo"] >= 0.0
                    ),
                    "delta_macro_precision": dprec,
                    "delta_macro_recall": drec,
                },
                "H2_false_support_ceiling": {
                    "pass": bool(
                        fsE["point"] is not None
                        and fsE["point"] <= 0.05
                        and fsE["hi"] is not None
                        and fsE["hi"] <= 0.08
                    ),
                    "false_support_E": fsE,
                },
                "H3_abstain_calibration": {
                    "pass": bool(
                        apE["point"] is not None
                        and apE["point"] >= 0.70
                        and apE["lo"] is not None
                        and apE["lo"] >= 0.60
                        and aoaE["point"] is not None
                        and aoaE["point"] <= 0.30
                        and aoaE["hi"] is not None
                        and aoaE["hi"] <= 0.40
                    ),
                    "abstain_precision_E": apE,
                    "abstain_on_answerable_E": aoaE,
                },
                "H4_contradiction": {
                    "pass": bool(
                        rrE["point"] is not None
                        and rrE["point"] >= 0.60
                        and rrE["lo"] is not None
                        and rrE["lo"] >= 0.50
                        and false_refute_on_abstain is not None
                        and false_refute_on_abstain <= 0.20
                    ),
                    "refute_recall_E": rrE,
                    "false_refute_on_abstain": false_refute_on_abstain,
                },
            }
            contamination = base._contamination(
                per_item,
                [t for t in twins if per_item.get(t["id"], {}).get("split") == "test"],
                "E",
            )

            summary = {
                "exp": "EXP-075c",
                "dataset": manifest["name"],
                "n_dev": len(dev_rows),
                "n_test": len(test_rows),
                "selected_config": sel,
                "metrics_test": metrics,
                "paraphrase_pos_recall_test": para_recall,
                "gates_test": gates,
                "contamination_test": contamination,
            }
            for hk, hv in gates.items():
                run.set_tag(hk, "pass" if hv["pass"] else "fail")
            run.set_tag("selected_agg", sel["agg"])
            run.write_final(summary)
            (args.out / "metrics.json").write_text(
                json.dumps(summary, indent=2, default=str), "utf-8"
            )
            _report(summary)
    return 0


def _report(s: dict[str, Any]) -> None:
    sel = s["selected_config"]
    print("\n" + "=" * 74, flush=True)
    print(
        f"EXP-075c — test n={s['n_test']} | selected: agg={sel['agg']} "
        f"s_tau={sel['support_tau']} r_tau={sel['refute_tau']} "
        f"(dev_macroF1={sel['dev_macro_f1']:.3f} h2_filter_ok={sel['h2_filter_satisfied']})",
        flush=True,
    )
    m = s["metrics_test"]

    def pt(arm: str, key: str) -> str:
        v = m[arm][key]["point"]
        return f"{v:.3f}" if v is not None else "  -  "

    for label, key in (
        ("macroP", "macro_precision"),
        ("macroR", "macro_recall"),
        ("false-support", "false_support_rate"),
        ("abstain-prec", "abstain_precision"),
        ("refute-recall", "refute_recall"),
    ):
        print(
            f"  {label:16} A={pt('A', key)}  B(mc)={pt('B', key)}  E(ens)={pt('E', key)}",
            flush=True,
        )
    pr = s["paraphrase_pos_recall_test"]
    print(
        f"  paraphrase-recall A={pr['A']['point']:.3f}  B={pr['B']['point']:.3f}  "
        f"E={pr['E']['point']:.3f}",
        flush=True,
    )
    for hk, hv in s["gates_test"].items():
        print(f"  {hk}: {'PASS' if hv['pass'] else 'FAIL'}", flush=True)
    c = s["contamination_test"]
    if c.get("n_pairs"):
        print(f"  contamination Δ={c['delta']} → {c['verdict']} (n={c['n_pairs']})", flush=True)
    print("=" * 74, flush=True)


if __name__ == "__main__":
    raise SystemExit(main())
