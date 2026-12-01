#!/usr/bin/env python3
"""EXP-075e — hybrid V1 document-grounding backend.

The synthesis of the F-055->F-057 arc: MiniCheck grounding (support path; best
paraphrase-recall) + NLI-ensemble contradiction (refute path; only working
refutation) + the lexical relevance gate. One backend from three signals, no new
model, no new dataset.

    g = MiniCheck grounding score        (max over spans)   # SUPPORT
    c = NLI-ensemble contradiction       (max over spans)   # REFUTE
    R = lexical content-token relevance  (max over spans)   # topicality gate
    if   g >= support_tau:                        supported
    elif c >= refute_tau and R >= relevance_tau:  refuted
    else:                                         abstain

(contra_agg, support_tau, refute_tau, relevance_tau) selected on dev under a
dev-false-support <= 0.05 filter, reported on held-out test. Arms on test: floor
(A), MiniCheck-only (B), gated NLI ensemble (E, the EXP-075d config), hybrid (H).

  .venv-interp/bin/python scripts/exp075e_hybrid.py [--out analysis/exp-075e]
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
EXP075D_METRICS = REPO / "analysis" / "exp-075d" / "metrics.json"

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
    c = set(_content_tokens(claim))
    s = set(_content_tokens(span))
    if not c or not s:
        return 0.0
    inter = len(c & s)
    return max(inter / len(c), inter / len(s))


def _hybrid_verdict(
    row: dict[str, Any], agg: str, s_tau: float, r_tau: float, rel_tau: float
) -> str:
    """SUPPORT from MiniCheck grounding; REFUTE from relevance-gated ensemble contradiction."""
    g = row["g_mc"]
    c = row["c_mean"] if agg == "mean" else row["c_max"]
    if g >= s_tau:
        return "supported"
    if c >= r_tau and row["R"] >= rel_tau:
        return "refuted"
    return "abstain"


def _ensemble_verdict(
    row: dict[str, Any], agg: str, s_tau: float, r_tau: float, rel_tau: float
) -> str:
    """The EXP-075d gated-ensemble rule (ensemble entailment for support)."""
    g = row["ge_mean"] if agg == "mean" else row["ge_max"]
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
                    rows = [{**x, "verdict_H": _hybrid_verdict(x, agg, s, r, rel)} for x in dev]
                    fs = base._false_support_rate(rows, "H")
                    f1 = _macro_f1(rows, "H")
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
    ap.add_argument("--out", type=Path, default=REPO / "analysis" / "exp-075e")
    ap.add_argument("--resamples", type=int, default=1000)
    ap.add_argument("--seed", type=int, default=42)
    args = ap.parse_args()

    manifest = _check_manifest()
    gold = base._load_jsonl(DATASET_DIR / "gold.jsonl")
    twins = base._load_jsonl(DATASET_DIR / "twin.jsonl")
    all_items = gold + twins
    e_cfg = json.loads(EXP075D_METRICS.read_text("utf-8"))["selected_config"]  # 075d gated ensemble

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

    with Job("EXP-075e hybrid backend eval") as job:
        bar = job.bar("score", total=len(all_items))
        with ExpRun(
            exp_slug="EXP-075e",
            out_dir=args.out,
            run_label=f"hybrid minicheck+nli+relevance n={len(all_items)}",
            params={
                "dataset": manifest["name"],
                "gold_sha256": manifest["gold_sha256"],
                "e_cfg_075d": e_cfg,
                "pre_reg": "docs/exp/EXP-075e-v1-grounding-hybrid-backend.md",
            },
            mlflow_experiment_name="EXP-075e",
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
                    "g_mc": g_mc,
                    "ge_mean": max((float(e["mean_entail"]) for e in ex), default=0.0),
                    "ge_max": max((float(e["max_entail"]) for e in ex), default=0.0),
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
                        "g_mc": round(g_mc, 4),
                        "c_max": round(row["c_max"], 4),
                        "R": round(row["R"], 4),
                        "status": "ok",
                        "verified": True,
                    }
                )
                bar.update(i + 1, message=f"{rec['id']} g_mc={g_mc:.2f}")

            gold_ids = {r["id"] for r in gold}
            gold_rows = [per_item[i] for i in gold_ids if i in per_item]
            dev = [r for r in gold_rows if r["split"] == "dev"]
            sel = _select(dev)

            for r in per_item.values():
                r["verdict_H"] = _hybrid_verdict(
                    r, sel["agg"], sel["support_tau"], sel["refute_tau"], sel["relevance_tau"]
                )
                r["verdict_E"] = _ensemble_verdict(
                    r,
                    e_cfg["agg"],
                    e_cfg["support_tau"],
                    e_cfg["refute_tau"],
                    e_cfg["relevance_tau"],
                )
            test = [per_item[r["id"]] for r in gold_rows if r["split"] == "test"]

            def am(arm: str) -> dict[str, Any]:
                return base._arm_metrics(test, arm, n_resamples=args.resamples, seed=args.seed)

            metrics = {a: am(a) for a in ("A", "B", "E", "H")}

            def false_refute_abstain(arm: str) -> float | None:
                ab = [r for r in test if r["gold"] == "abstain"]
                return (
                    sum(1 for r in ab if r[f"verdict_{arm}"] == "refuted") / len(ab) if ab else None
                )

            dprec = base._delta_ci(
                test,
                lambda rs: base._macro(rs, "A", base._precision),
                lambda rs: base._macro(rs, "H", base._precision),
                n_resamples=args.resamples,
                seed=args.seed,
            )
            drec = base._delta_ci(
                test,
                lambda rs: base._macro(rs, "A", base._recall),
                lambda rs: base._macro(rs, "H", base._recall),
                n_resamples=args.resamples,
                seed=args.seed,
            )
            df1 = base._delta_ci(
                test,
                lambda rs: _macro_f1(rs, "A") or 0.0,
                lambda rs: _macro_f1(rs, "H") or 0.0,
                n_resamples=args.resamples,
                seed=args.seed,
            )
            fsH, apH, aoaH, rrH = (
                metrics["H"]["false_support_rate"],
                metrics["H"]["abstain_precision"],
                metrics["H"]["abstain_rate_on_answerable"],
                metrics["H"]["refute_recall"],
            )
            frH = false_refute_abstain("H")
            gates = {
                "H2_false_support": {
                    "pass": bool(
                        fsH["point"] is not None
                        and fsH["point"] <= 0.05
                        and fsH["hi"] is not None
                        and fsH["hi"] <= 0.08
                    ),
                    "false_support_H": fsH,
                },
                "H3_abstain_calibration": {
                    "pass": bool(
                        apH["point"] is not None
                        and apH["point"] >= 0.70
                        and apH["lo"] is not None
                        and apH["lo"] >= 0.60
                        and aoaH["point"] is not None
                        and aoaH["point"] <= 0.30
                        and aoaH["hi"] is not None
                        and aoaH["hi"] <= 0.40
                    ),
                    "abstain_precision_H": apH,
                    "abstain_on_answerable_H": aoaH,
                },
                "H4pp_refute_safe": {
                    "pass": bool(
                        frH is not None
                        and frH <= 0.20
                        and rrH["point"] is not None
                        and rrH["point"] >= 0.60
                        and rrH["lo"] is not None
                        and rrH["lo"] >= 0.50
                    ),
                    "false_refute_on_abstain_H": frH,
                    "refute_recall_H": rrH,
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
                "H1pp_macroF1_vs_floor": {
                    "pass": bool(
                        df1["point"] is not None
                        and df1["point"] >= 0.10
                        and df1["lo"] is not None
                        and df1["lo"] >= 0.0
                    ),
                    "delta_macro_f1": df1,
                    "macro_f1_A": _macro_f1(test, "A"),
                    "macro_f1_E": _macro_f1(test, "E"),
                    "macro_f1_H": _macro_f1(test, "H"),
                },
            }
            contamination = base._contamination(
                per_item,
                [t for t in twins if per_item.get(t["id"], {}).get("split") == "test"],
                "H",
            )

            all_primary = all(
                gates[k]["pass"]
                for k in ("H2_false_support", "H3_abstain_calibration", "H4pp_refute_safe")
            )
            summary = {
                "exp": "EXP-075e",
                "dataset": manifest["name"],
                "n_dev": len(dev),
                "n_test": len(test),
                "selected_config": sel,
                "metrics_test": metrics,
                "gates_test": gates,
                "contamination_test": contamination,
                "CONFIRMED_deployable": bool(
                    all_primary
                    and gates["H1pp_macroF1_vs_floor"]["pass"]
                    and rrH["point"] is not None
                    and rrH["point"] >= 0.60
                ),
            }
            for hk, hv in gates.items():
                run.set_tag(hk, "pass" if hv["pass"] else "fail")
            run.set_tag("CONFIRMED", str(summary["CONFIRMED_deployable"]))
            run.write_final(summary)
            (args.out / "metrics.json").write_text(
                json.dumps(summary, indent=2, default=str), "utf-8"
            )
            _report(summary)
    return 0


def _report(s: dict[str, Any]) -> None:
    sel = s["selected_config"]
    print("\n" + "=" * 80, flush=True)
    print(
        f"EXP-075e HYBRID — test n={s['n_test']} | selected: agg={sel['agg']} s={sel['support_tau']} "
        f"r={sel['refute_tau']} REL={sel['relevance_tau']} (devF1={sel['dev_macro_f1']:.3f})",
        flush=True,
    )
    m = s["metrics_test"]

    def pt(arm: str, key: str) -> str:
        v = m[arm][key]["point"]
        return f"{v:.3f}" if v is not None else "  -  "

    print(f"  {'metric':16} {'A':>7} {'B(mc)':>7} {'E(ens)':>7} {'H(hyb)':>7}", flush=True)
    for lab_, key in (
        ("macroP", "macro_precision"),
        ("macroR", "macro_recall"),
        ("macroF1", None),
        ("false-support", "false_support_rate"),
        ("abstain-prec", "abstain_precision"),
        ("refute-recall", "refute_recall"),
    ):
        if key is None:
            h1 = s["gates_test"]["H1pp_macroF1_vs_floor"]
            vals = " ".join(
                f"{h1['macro_f1_' + a]:>7.3f}"
                if h1.get("macro_f1_" + a) is not None
                else f"{'-':>7}"
                for a in ("A", "B", "E", "H")
            )
            print(f"  {'macroF1':16} {vals}", flush=True)
            continue
        print(
            f"  {lab_:16} {pt('A', key):>7} {pt('B', key):>7} {pt('E', key):>7} {pt('H', key):>7}",
            flush=True,
        )
    fr = s["gates_test"]["H4pp_refute_safe"]["false_refute_on_abstain_H"]
    print(f"  false-refute-on-abstain (H): {fr}", flush=True)
    for hk, hv in s["gates_test"].items():
        print(f"  {hk}: {'PASS' if hv['pass'] else 'FAIL'}", flush=True)
    print(f"  >>> CONFIRMED_deployable: {s['CONFIRMED_deployable']}", flush=True)
    c = s["contamination_test"]
    if c.get("n_pairs"):
        print(f"  contamination Δ={c['delta']} → {c['verdict']} (n={c['n_pairs']})", flush=True)
    print("=" * 80, flush=True)


if __name__ == "__main__":
    raise SystemExit(main())
