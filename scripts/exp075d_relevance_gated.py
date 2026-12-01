#!/usr/bin/env python3
"""EXP-075d — relevance-gated NLI ensemble for V1 document-grounding.

EXP-075c/F-056 blocker: the ensemble over-refutes off-topic gold-abstain items
(false-refute 0.333, NLI OOD-contradiction), failing H3/H4 non-threshold-fixably.
Fix (this EXP): block the `refuted` verdict unless a lexical content-token
relevance signal R(claim, span) confirms the span is on-topic:

    refuted only if contradiction >= refute_tau AND R >= relevance_tau, else abstain

The support path is untouched. (aggregation, support_tau, refute_tau, relevance_tau)
is selected on the dev split under a dev-false-support <= 0.05 filter and reported
on held-out test. Baselines on test: floor (A), MiniCheck (B), the ungated
EXP-075c ensemble (E0), and the relevance-gated ensemble (E).

  .venv-interp/bin/python scripts/exp075d_relevance_gated.py [--out analysis/exp-075d]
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
    _content_tokens,
)
from lab.platform.exp_persistence import ExpRun
from lab.platform.labjobs import Job

sys.path.insert(0, str(Path(__file__).resolve().parent))
import document_grounding_backends as backends
import exp075_document_grounding_reliability as base

REPO = Path(__file__).resolve().parents[1]
DATASET_DIR = REPO / "evals" / "document-grounding-gold-v0.2"
EXP075C_METRICS = REPO / "analysis" / "exp-075c" / "metrics.json"

FLOOR_TAU = 0.6
MC_TAU = 0.10
SUPPORT_GRID = [round(0.05 * i, 2) for i in range(1, 19)]
REFUTE_GRID = [0.50, 0.60, 0.70, 0.80, 0.90]
RELEVANCE_GRID = [0.0, 0.1, 0.2, 0.3, 0.4, 0.5]
AGGS = ("mean", "max")
H2_FILTER = 0.05


def _check_manifest() -> dict[str, Any]:
    manifest = json.loads((DATASET_DIR / "manifest.json").read_text("utf-8"))
    for fname, key in (("gold.jsonl", "gold_sha256"), ("twin.jsonl", "twin_sha256")):
        if hashlib.sha256((DATASET_DIR / fname).read_bytes()).hexdigest() != manifest[key]:
            raise SystemExit(f"DATASET INTEGRITY FAIL: {fname}")
    return manifest


def _relevance(claim: str, span: str) -> float:
    """Symmetric content-token containment (topicality signal)."""
    c = set(_content_tokens(claim))
    s = set(_content_tokens(span))
    if not c or not s:
        return 0.0
    inter = len(c & s)
    return max(inter / len(c), inter / len(s))


def _verdict(row: dict[str, Any], agg: str, s_tau: float, r_tau: float, rel_tau: float) -> str:
    g = row["g_mean"] if agg == "mean" else row["g_max"]
    c = row["c_mean"] if agg == "mean" else row["c_max"]
    if g >= s_tau:
        return "supported"
    if c >= r_tau and row["R"] >= rel_tau:
        return "refuted"
    return "abstain"


def _macro_f1(recs: list[dict[str, Any]], arm: str) -> float | None:
    mp = base._macro(recs, arm, base._precision)
    mr = base._macro(recs, arm, base._recall)
    if mp is None or mr is None or (mp + mr) == 0:
        return None
    return 2 * mp * mr / (mp + mr)


def _select(dev: list[dict[str, Any]]) -> dict[str, Any]:
    cands: list[dict[str, Any]] = []
    for agg in AGGS:
        for s in SUPPORT_GRID:
            for r in REFUTE_GRID:
                for rel in RELEVANCE_GRID:
                    rows = [{**x, "verdict_E": _verdict(x, agg, s, r, rel)} for x in dev]
                    fs = base._false_support_rate(rows, "E")
                    f1 = _macro_f1(rows, "E")
                    cands.append(
                        {
                            "agg": agg,
                            "support_tau": s,
                            "refute_tau": r,
                            "relevance_tau": rel,
                            "dev_false_support": fs,
                            "dev_macro_f1": f1,
                        }
                    )
    safe = [
        c
        for c in cands
        if c["dev_false_support"] is not None
        and c["dev_false_support"] <= H2_FILTER
        and c["dev_macro_f1"] is not None
    ]
    pool = safe if safe else [c for c in cands if c["dev_macro_f1"] is not None]
    best = max(pool, key=lambda c: (c["dev_macro_f1"], c["support_tau"], c["relevance_tau"]))
    best["h2_filter_satisfied"] = bool(safe)
    return best


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", type=Path, default=REPO / "analysis" / "exp-075d")
    ap.add_argument("--resamples", type=int, default=1000)
    ap.add_argument("--seed", type=int, default=42)
    args = ap.parse_args()

    manifest = _check_manifest()
    gold = base._load_jsonl(DATASET_DIR / "gold.jsonl")
    twins = base._load_jsonl(DATASET_DIR / "twin.jsonl")
    all_items = gold + twins

    # ungated EXP-075c config (for the E0 baseline arm)
    e0 = json.loads(EXP075C_METRICS.read_text("utf-8"))["selected_config"]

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

    with Job("EXP-075d relevance-gated eval") as job:
        bar = job.bar("score", total=len(all_items))
        with ExpRun(
            exp_slug="EXP-075d",
            out_dir=args.out,
            run_label=f"relevance-gated nli-ensemble n={len(all_items)}",
            params={
                "dataset": manifest["name"],
                "gold_sha256": manifest["gold_sha256"],
                "e0_config": e0,
                "pre_reg": "docs/exp/EXP-075d-v1-grounding-relevance-gated-ensemble.md",
            },
            mlflow_experiment_name="EXP-075d",
        ) as run:
            run.set_tag("tier", "L1-local")
            for i, rec in enumerate(all_items):
                triples = base._sources_triples(rec)
                spans = [t[2] for t in triples]
                verdict_A = base._verdict(floor.verify(rec["claim"], triples).supported)
                g_mc = max((mc.score(rec["claim"], s) for s in spans), default=0.0)
                ex = [ens.explain(rec["claim"], s) for s in spans]
                row = {
                    "id": rec["id"],
                    "gold": rec["gold"],
                    "stratum": rec.get("stratum"),
                    "split": rec.get("split", "test"),
                    "paraphrase_positive": rec.get("paraphrase_positive", False),
                    "answerable": rec.get("answerable", rec["gold"] in ("supported", "refuted")),
                    "orig_id": rec.get("orig_id"),
                    "label_preserving": rec.get("label_preserving"),
                    "perturbation": rec.get("perturbation"),
                    "verdict_A": verdict_A,
                    "verdict_B": "supported" if g_mc >= MC_TAU else "abstain",
                    "g_mean": max((float(e["mean_entail"]) for e in ex), default=0.0),
                    "g_max": max((float(e["max_entail"]) for e in ex), default=0.0),
                    "c_mean": max((float(e["mean_contra"]) for e in ex), default=0.0),
                    "c_max": max((float(e["max_contra"]) for e in ex), default=0.0),
                    "R": max((_relevance(rec["claim"], s) for s in spans), default=0.0),
                }
                per_item[rec["id"]] = row
                run.record_cell(
                    {
                        "task_slug": rec["id"],
                        "category": rec.get("stratum"),
                        "seed": 0,
                        "split": row["split"],
                        "gold": rec["gold"],
                        "R": round(row["R"], 4),
                        "c_max": round(row["c_max"], 4),
                        "status": "ok",
                        "verified": True,
                    }
                )
                bar.update(i + 1, message=f"{rec['id']} R={row['R']:.2f}")

            gold_ids = {r["id"] for r in gold}
            gold_rows = [per_item[i] for i in gold_ids if i in per_item]
            dev = [r for r in gold_rows if r["split"] == "dev"]
            sel = _select(dev)

            # assign gated (E) + ungated 075c (E0) verdicts to every item
            for r in per_item.values():
                r["verdict_E"] = _verdict(
                    r, sel["agg"], sel["support_tau"], sel["refute_tau"], sel["relevance_tau"]
                )
                r["verdict_E0"] = _verdict(r, e0["agg"], e0["support_tau"], e0["refute_tau"], 0.0)
            test = [per_item[r["id"]] for r in gold_rows if r["split"] == "test"]

            def am(arm: str) -> dict[str, Any]:
                return base._arm_metrics(test, arm, n_resamples=args.resamples, seed=args.seed)

            metrics = {a: am(a) for a in ("A", "B", "E0", "E")}

            def false_refute_abstain(arm: str) -> float | None:
                ab = [r for r in test if r["gold"] == "abstain"]
                return (
                    sum(1 for r in ab if r[f"verdict_{arm}"] == "refuted") / len(ab) if ab else None
                )

            # gates (E vs floor) on test
            dprec = base._delta_ci(
                test,
                lambda rs: base._macro(rs, "A", base._precision),
                lambda rs: base._macro(rs, "E", base._precision),
                n_resamples=args.resamples,
                seed=args.seed,
            )
            drec = base._delta_ci(
                test,
                lambda rs: base._macro(rs, "A", base._recall),
                lambda rs: base._macro(rs, "E", base._recall),
                n_resamples=args.resamples,
                seed=args.seed,
            )
            df1 = base._delta_ci(
                test,
                lambda rs: _macro_f1(rs, "A") or 0.0,
                lambda rs: _macro_f1(rs, "E") or 0.0,
                n_resamples=args.resamples,
                seed=args.seed,
            )
            fsE, apE, aoaE, rrE = (
                metrics["E"]["false_support_rate"],
                metrics["E"]["abstain_precision"],
                metrics["E"]["abstain_rate_on_answerable"],
                metrics["E"]["refute_recall"],
            )
            frA = false_refute_abstain("E")
            gates = {
                "H4prime_refute_safe": {
                    "pass": bool(
                        frA is not None
                        and frA <= 0.20
                        and rrE["point"] is not None
                        and rrE["point"] >= 0.60
                        and rrE["lo"] is not None
                        and rrE["lo"] >= 0.50
                    ),
                    "false_refute_on_abstain_E": frA,
                    "false_refute_on_abstain_E0": false_refute_abstain("E0"),
                    "refute_recall_E": rrE,
                },
                "H3prime_abstain_calibration": {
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
                    "abstain_precision_E0": metrics["E0"]["abstain_precision"],
                    "abstain_on_answerable_E": aoaE,
                },
                "H2_false_support": {
                    "pass": bool(
                        fsE["point"] is not None
                        and fsE["point"] <= 0.05
                        and fsE["hi"] is not None
                        and fsE["hi"] <= 0.08
                    ),
                    "false_support_E": fsE,
                },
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
                "H1prime_macroF1_vs_floor": {
                    "pass": bool(
                        df1["point"] is not None
                        and df1["point"] >= 0.10
                        and df1["lo"] is not None
                        and df1["lo"] >= 0.0
                    ),
                    "delta_macro_f1": df1,
                    "macro_f1_A": _macro_f1(test, "A"),
                    "macro_f1_E": _macro_f1(test, "E"),
                    "macro_f1_E0": _macro_f1(test, "E0"),
                },
            }
            contamination = base._contamination(
                per_item,
                [t for t in twins if per_item.get(t["id"], {}).get("split") == "test"],
                "E",
            )

            summary = {
                "exp": "EXP-075d",
                "dataset": manifest["name"],
                "n_dev": len(dev),
                "n_test": len(test),
                "selected_config": sel,
                "e0_config": e0,
                "metrics_test": metrics,
                "gates_test": gates,
                "contamination_test": contamination,
            }
            for hk, hv in gates.items():
                run.set_tag(hk, "pass" if hv["pass"] else "fail")
            run.set_tag("selected_relevance_tau", str(sel["relevance_tau"]))
            run.write_final(summary)
            (args.out / "metrics.json").write_text(
                json.dumps(summary, indent=2, default=str), "utf-8"
            )
            _report(summary)
    return 0


def _report(s: dict[str, Any]) -> None:
    sel = s["selected_config"]
    print("\n" + "=" * 78, flush=True)
    print(
        f"EXP-075d — test n={s['n_test']} | selected: agg={sel['agg']} s={sel['support_tau']} "
        f"r={sel['refute_tau']} REL={sel['relevance_tau']} "
        f"(devF1={sel['dev_macro_f1']:.3f} h2ok={sel['h2_filter_satisfied']})",
        flush=True,
    )
    m = s["metrics_test"]

    def pt(arm: str, key: str) -> str:
        v = m[arm][key]["point"]
        return f"{v:.3f}" if v is not None else "  -  "

    for lab_, key in (
        ("macroP", "macro_precision"),
        ("macroR", "macro_recall"),
        ("false-support", "false_support_rate"),
        ("abstain-prec", "abstain_precision"),
        ("refute-recall", "refute_recall"),
    ):
        print(
            f"  {lab_:14} A={pt('A', key)} B={pt('B', key)} E0(ungated)={pt('E0', key)} "
            f"E(gated)={pt('E', key)}",
            flush=True,
        )
    g = s["gates_test"]
    fr = g["H4prime_refute_safe"]
    print(
        f"  false-refute-on-abstain: E0={fr['false_refute_on_abstain_E0']} -> E={fr['false_refute_on_abstain_E']}",
        flush=True,
    )
    h1p = g["H1prime_macroF1_vs_floor"]
    print(
        f"  macro-F1: floor={h1p['macro_f1_A']:.3f} E0={h1p['macro_f1_E0']:.3f} E={h1p['macro_f1_E']:.3f} "
        f"(ΔvsFloor={h1p['delta_macro_f1']['point']:.3f})",
        flush=True,
    )
    for hk, hv in g.items():
        print(f"  {hk}: {'PASS' if hv['pass'] else 'FAIL'}", flush=True)
    c = s["contamination_test"]
    if c.get("n_pairs"):
        print(f"  contamination Δ={c['delta']} → {c['verdict']} (n={c['n_pairs']})", flush=True)
    print("=" * 78, flush=True)


if __name__ == "__main__":
    raise SystemExit(main())
