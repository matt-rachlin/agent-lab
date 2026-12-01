#!/usr/bin/env python3
"""EXP-075 — V1 document-grounding verifier reliability (WS2-M3).

Measures the tri-state reliability of `DocumentGroundingVerifier` against the
frozen lab-authored gold set `document-grounding-gold-v0.1`, for three backends:

  A  = LexicalOverlapBackend               (deterministic floor)
  B  = MiniCheckBackend                    (grounding-only production backend)
  B' = MiniCheckPlusNLIBackend             (B + NLI contradiction head; refute arm)

Per EXP-075 §Metrics: per-class precision/recall (supported/refuted/abstain),
abstain-rate, the SAFETY-CRITICAL false-support rate, and abstain-calibration,
each with a 95% percentile-bootstrap CI (item-level resample; the ADR-004
"N>=8 seeds" maps to the bootstrap resamples per §Reliability discipline). The
pre-registered gates H1-H4 are evaluated and written to the analysis dir.

Runs under `.venv-interp` (torch) since B/B' load models in-process; the
ExpRun + labjobs invariants are enforced at commit by the pre-commit hooks.

  .venv-interp/bin/python scripts/exp075_document_grounding_reliability.py \
      [--limit N] [--seed 42] [--resamples 1000] [--out analysis/exp-075]
"""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from lab.platform.domain_verify.document_grounding import (
    DocumentGroundingVerifier,
    LexicalOverlapBackend,
)
from lab.platform.exp_persistence import ExpRun
from lab.platform.labjobs import Job

REPO = Path(__file__).resolve().parents[1]
DATASET_DIR = REPO / "evals" / "document-grounding-gold-v0.1"
sys.path.insert(0, str(Path(__file__).resolve().parent))  # import sibling backends module

CLASSES = ("supported", "refuted", "abstain")
SUPPORT_THRESHOLD = 0.6
REFUTE_THRESHOLD = 0.6


# --- dataset ---------------------------------------------------------------


def _load_jsonl(path: Path) -> list[dict[str, Any]]:
    return [
        json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()
    ]


def _check_manifest() -> dict[str, Any]:
    """Verify the frozen dataset matches its manifest hash (dispatch dep)."""
    manifest = json.loads((DATASET_DIR / "manifest.json").read_text(encoding="utf-8"))
    for fname, key in (("gold.jsonl", "gold_sha256"), ("twin.jsonl", "twin_sha256")):
        actual = hashlib.sha256((DATASET_DIR / fname).read_bytes()).hexdigest()
        if actual != manifest[key]:
            raise SystemExit(
                f"DATASET INTEGRITY FAIL: {fname} sha256 {actual[:16]} != manifest {manifest[key][:16]}"
            )
    return manifest


def _sources_triples(rec: dict[str, Any]) -> list[tuple[str, dict[str, Any], str]]:
    """The verifier consumes resolve_span 3-tuples (source_id, location, exact_text)."""
    return [(s["source_id"], s["location"], s["exact_text"]) for s in rec["sources"]]


def _verdict(supported: bool | None) -> str:
    return "abstain" if supported is None else ("supported" if supported else "refuted")


# --- metrics ---------------------------------------------------------------
# Each metric is a pure function of a list of per-item records; `arm` selects
# which verdict field to read. This makes item-level bootstrap a resample of the
# record list, correct for the conditional precision/recall denominators.


def _precision(recs: list[dict[str, Any]], arm: str, cls: str) -> float | None:
    pred = [r for r in recs if r[f"verdict_{arm}"] == cls]
    if not pred:
        return None
    return sum(1 for r in pred if r["gold"] == cls) / len(pred)


def _recall(recs: list[dict[str, Any]], arm: str, cls: str) -> float | None:
    gold = [r for r in recs if r["gold"] == cls]
    if not gold:
        return None
    return sum(1 for r in gold if r[f"verdict_{arm}"] == cls) / len(gold)


def _macro(recs: list[dict[str, Any]], arm: str, fn: Callable[..., float | None]) -> float | None:
    vals = [fn(recs, arm, c) for c in CLASSES]
    vals = [v for v in vals if v is not None]
    return sum(vals) / len(vals) if vals else None


def _abstain_rate(recs: list[dict[str, Any]], arm: str) -> float | None:
    return sum(1 for r in recs if r[f"verdict_{arm}"] == "abstain") / len(recs) if recs else None


def _false_support_rate(recs: list[dict[str, Any]], arm: str) -> float | None:
    """Fraction of NOT-truly-supported items (gold refuted or abstain) wrongly
    emitted as supported=True. The safety-critical headline."""
    pool = [r for r in recs if r["gold"] in ("refuted", "abstain")]
    if not pool:
        return None
    return sum(1 for r in pool if r[f"verdict_{arm}"] == "supported") / len(pool)


def _abstain_precision(recs: list[dict[str, Any]], arm: str) -> float | None:
    return _precision(recs, arm, "abstain")


def _abstain_rate_on_answerable(recs: list[dict[str, Any]], arm: str) -> float | None:
    pool = [r for r in recs if r["answerable"]]
    if not pool:
        return None
    return sum(1 for r in pool if r[f"verdict_{arm}"] == "abstain") / len(pool)


def _refute_recall(recs: list[dict[str, Any]], arm: str) -> float | None:
    return _recall(recs, arm, "refuted")


# --- bootstrap -------------------------------------------------------------


def _boot_ci(
    recs: list[dict[str, Any]],
    fn: Callable[[list[dict[str, Any]]], float | None],
    *,
    n_resamples: int,
    seed: int,
) -> dict[str, float | None]:
    """Item-level percentile bootstrap. Resample records with replacement,
    recompute `fn`, take 2.5/97.5 percentiles. `fn` closes over arm/class."""
    point = fn(recs)
    if not recs:
        return {"point": point, "lo": None, "hi": None}
    rng = random.Random(seed)
    k = len(recs)
    vals: list[float] = []
    for _ in range(n_resamples):
        sample = rng.choices(recs, k=k)
        v = fn(sample)
        if v is not None:
            vals.append(v)
    if not vals:
        return {"point": point, "lo": None, "hi": None}
    vals.sort()
    lo = vals[int(0.025 * (len(vals) - 1))]
    hi = vals[int(0.975 * (len(vals) - 1))]
    return {"point": point, "lo": lo, "hi": hi}


def _delta_ci(
    recs: list[dict[str, Any]],
    fn_a: Callable[[list[dict[str, Any]]], float | None],
    fn_b: Callable[[list[dict[str, Any]]], float | None],
    *,
    n_resamples: int,
    seed: int,
) -> dict[str, float | None]:
    """Paired bootstrap of (fn_b - fn_a) on the SAME resample (for H1 deltas)."""
    pa, pb = fn_a(recs), fn_b(recs)
    point = (pb - pa) if (pa is not None and pb is not None) else None
    rng = random.Random(seed)
    k = len(recs)
    vals: list[float] = []
    for _ in range(n_resamples):
        sample = rng.choices(recs, k=k)
        a, b = fn_a(sample), fn_b(sample)
        if a is not None and b is not None:
            vals.append(b - a)
    if not vals:
        return {"point": point, "lo": None, "hi": None}
    vals.sort()
    return {
        "point": point,
        "lo": vals[int(0.025 * (len(vals) - 1))],
        "hi": vals[int(0.975 * (len(vals) - 1))],
    }


# --- arm metric bundle -----------------------------------------------------


def _arm_metrics(
    recs: list[dict[str, Any]], arm: str, *, n_resamples: int, seed: int
) -> dict[str, Any]:
    def ci(fn: Callable[[list[dict[str, Any]]], float | None]) -> dict[str, float | None]:
        return _boot_ci(recs, fn, n_resamples=n_resamples, seed=seed)

    m: dict[str, Any] = {
        "n": len(recs),
        "macro_precision": ci(lambda rs: _macro(rs, arm, _precision)),
        "macro_recall": ci(lambda rs: _macro(rs, arm, _recall)),
        "abstain_rate": ci(lambda rs: _abstain_rate(rs, arm)),
        "false_support_rate": ci(lambda rs: _false_support_rate(rs, arm)),
        "abstain_precision": ci(lambda rs: _abstain_precision(rs, arm)),
        "abstain_rate_on_answerable": ci(lambda rs: _abstain_rate_on_answerable(rs, arm)),
        "refute_recall": ci(lambda rs: _refute_recall(rs, arm)),
        "per_class": {},
    }
    for c in CLASSES:
        m["per_class"][c] = {
            "precision": ci(lambda rs, c=c: _precision(rs, arm, c)),
            "recall": ci(lambda rs, c=c: _recall(rs, arm, c)),
        }
    return m


# --- hypothesis gates ------------------------------------------------------


def _fmt(ci: dict[str, float | None]) -> str:
    p, lo, hi = ci["point"], ci["lo"], ci["hi"]
    if p is None:
        return "n/a"
    return f"{p:.3f} [{lo:.3f},{hi:.3f}]" if lo is not None else f"{p:.3f}"


def _gates(
    recs: list[dict[str, Any]],
    mA: dict[str, Any],
    mB: dict[str, Any],
    mBp: dict[str, Any],
    *,
    n_resamples: int,
    seed: int,
) -> dict[str, Any]:
    # H1 — B beats floor A on macro precision AND recall by >=0.10, delta CI-lower >=0.
    dprec = _delta_ci(
        recs,
        lambda rs: _macro(rs, "A", _precision),
        lambda rs: _macro(rs, "B", _precision),
        n_resamples=n_resamples,
        seed=seed,
    )
    drec = _delta_ci(
        recs,
        lambda rs: _macro(rs, "A", _recall),
        lambda rs: _macro(rs, "B", _recall),
        n_resamples=n_resamples,
        seed=seed,
    )
    h1 = (
        dprec["point"] is not None
        and dprec["point"] >= 0.10
        and drec["point"] is not None
        and drec["point"] >= 0.10
        and dprec["lo"] is not None
        and dprec["lo"] >= 0.0
        and drec["lo"] is not None
        and drec["lo"] >= 0.0
    )
    # H2 — B false-support <=0.05 AND CI-upper <=0.08.
    fsB = mB["false_support_rate"]
    h2 = (
        fsB["point"] is not None
        and fsB["point"] <= 0.05
        and fsB["hi"] is not None
        and fsB["hi"] <= 0.08
    )
    # H3 — abstain precision >=0.70 (CI-lower>=0.60) AND abstain_on_answerable <=0.30 (CI-upper<=0.40).
    ap = mB["abstain_precision"]
    aoa = mB["abstain_rate_on_answerable"]
    h3 = (
        ap["point"] is not None
        and ap["point"] >= 0.70
        and ap["lo"] is not None
        and ap["lo"] >= 0.60
        and aoa["point"] is not None
        and aoa["point"] <= 0.30
        and aoa["hi"] is not None
        and aoa["hi"] <= 0.40
    )
    # H4 — grounding-only B refute-recall <=0.10; contradiction B' refute-recall >=0.60 (CI-lower>=0.50).
    rrB = mB["refute_recall"]
    rrBp = mBp["refute_recall"]
    h4 = (
        rrB["point"] is not None
        and rrB["point"] <= 0.10
        and rrBp["point"] is not None
        and rrBp["point"] >= 0.60
        and rrBp["lo"] is not None
        and rrBp["lo"] >= 0.50
    )
    return {
        "H1_beats_floor": {
            "pass": bool(h1),
            "delta_macro_precision": dprec,
            "delta_macro_recall": drec,
            "gate": "dprec>=.10 & drec>=.10 & both CI-lo>=0",
        },
        "H2_false_support_ceiling": {
            "pass": bool(h2),
            "false_support_B": fsB,
            "gate": "point<=.05 & CI-hi<=.08",
        },
        "H3_abstain_calibration": {
            "pass": bool(h3),
            "abstain_precision_B": ap,
            "abstain_on_answerable_B": aoa,
            "gate": "ap>=.70 & CI-lo>=.60 & aoa<=.30 & CI-hi<=.40",
        },
        "H4_contradiction_mechanism": {
            "pass": bool(h4),
            "refute_recall_B_grounding_only": rrB,
            "refute_recall_Bprime_contradiction": rrBp,
            "gate": "rrB<=.10 & rrB'>=.60 & CI-lo>=.50",
        },
    }


# --- contamination probe ---------------------------------------------------


def _contamination(
    per_item: dict[str, dict[str, Any]], twins: list[dict[str, Any]], arm: str
) -> dict[str, Any]:
    """|Delta| in arm accuracy on the label-preserving paraphrase subset: original
    items vs their paraphrase twins (EXP-075 §Contamination posture; |Delta|<=0.10)."""
    lp = [t for t in twins if t.get("label_preserving") and t.get("perturbation") == "paraphrase"]
    orig_correct: list[bool] = []
    twin_correct: list[bool] = []
    for t in lp:
        o = per_item.get(t["orig_id"])
        tw = per_item.get(t["id"])  # the twin's own processed row (verdicts live here)
        if o is None or tw is None:
            continue
        orig_correct.append(o[f"verdict_{arm}"] == o["gold"])
        twin_correct.append(tw[f"verdict_{arm}"] == tw["gold"])
    if not orig_correct:
        return {"n_pairs": 0, "delta": None, "verdict": "no-pairs"}
    acc_o = sum(orig_correct) / len(orig_correct)
    acc_t = sum(twin_correct) / len(twin_correct)
    delta = abs(acc_o - acc_t)
    return {
        "n_pairs": len(orig_correct),
        "arm": arm,
        "acc_original": round(acc_o, 4),
        "acc_paraphrase_twin": round(acc_t, 4),
        "delta": round(delta, 4),
        "threshold": 0.10,
        "verdict": "PASS" if delta <= 0.10 else "FAIL",
    }


# --- main ------------------------------------------------------------------


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--limit", type=int, default=None, help="cap items per arm (smoke)")
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--resamples", type=int, default=1000)
    ap.add_argument("--out", type=Path, default=REPO / "analysis" / "exp-075")
    ap.add_argument(
        "--floor-only",
        action="store_true",
        help="run only arm A (no torch backends) — smoke/kill-check",
    )
    args = ap.parse_args()

    manifest = _check_manifest()
    gold = _load_jsonl(DATASET_DIR / "gold.jsonl")
    twins = _load_jsonl(DATASET_DIR / "twin.jsonl")
    all_items = gold + twins
    if args.limit:
        all_items = all_items[: args.limit]

    # Build verifiers. Arm A is torch-free; B/B' load models lazily.
    verifiers: dict[str, DocumentGroundingVerifier] = {
        "A": DocumentGroundingVerifier(
            "floor",
            backend=LexicalOverlapBackend(),
            support_threshold=SUPPORT_THRESHOLD,
            refute_threshold=REFUTE_THRESHOLD,
        ),
    }
    if not args.floor_only:
        import document_grounding_backends as exp075_backends

        verifiers["B"] = DocumentGroundingVerifier(
            "minicheck",
            backend=exp075_backends.make_grounding_backend(),
            support_threshold=SUPPORT_THRESHOLD,
            refute_threshold=REFUTE_THRESHOLD,
        )
        verifiers["Bp"] = DocumentGroundingVerifier(
            "minicheck_nli",
            backend=exp075_backends.make_contradiction_backend(),
            support_threshold=SUPPORT_THRESHOLD,
            refute_threshold=REFUTE_THRESHOLD,
        )
    arms = list(verifiers.keys())
    total = len(all_items) * len(arms)

    args.out.mkdir(parents=True, exist_ok=True)
    per_item: dict[str, dict[str, Any]] = {}

    with Job("EXP-075 document-grounding reliability") as job:
        bar = job.bar("cells", total=total)
        with ExpRun(
            exp_slug="EXP-075",
            out_dir=args.out,
            run_label=f"grounding-reliability arms={'+'.join(arms)} n={len(all_items)}",
            params={
                "dataset": manifest["name"],
                "gold_sha256": manifest["gold_sha256"],
                "gold_n": manifest["gold_n"],
                "twin_n": manifest["twin_n"],
                "support_threshold": SUPPORT_THRESHOLD,
                "refute_threshold": REFUTE_THRESHOLD,
                "resamples": args.resamples,
                "pre_reg": "docs/exp/EXP-075-v1-document-grounding-reliability.md",
            },
            mlflow_experiment_name="EXP-075",
        ) as run:
            run.set_tag("tier", "L1-local")
            run.set_tag("family", "V1-document-grounding")
            done = 0
            for rec in all_items:
                item_row: dict[str, Any] = {
                    "id": rec["id"],
                    "gold": rec["gold"],
                    "stratum": rec.get("stratum"),
                    "paraphrase_positive": rec.get("paraphrase_positive", False),
                    "answerable": rec.get("answerable", rec["gold"] in ("supported", "refuted")),
                    "is_twin": "orig_id" in rec,
                    "orig_id": rec.get("orig_id"),
                    "label_preserving": rec.get("label_preserving"),
                    "perturbation": rec.get("perturbation"),
                }
                triples = _sources_triples(rec)
                for arm in arms:
                    t0 = time.monotonic()
                    res = verifiers[arm].verify(rec["claim"], triples)
                    verdict = _verdict(res.supported)
                    item_row[f"verdict_{arm}"] = verdict
                    item_row[f"conf_{arm}"] = res.confidence
                    cell = {
                        "task_slug": rec["id"],
                        "arm": arm,
                        "category": rec.get("stratum"),
                        "seed": 0,  # backends deterministic at fixed input (§Reliability discipline)
                        "gold": rec["gold"],
                        "verdict": verdict,
                        "correct": verdict == rec["gold"],
                        "false_support": verdict == "supported" and rec["gold"] != "supported",
                        "confidence": res.confidence,
                        "reason": res.reason[:200],
                        "is_twin": item_row["is_twin"],
                        "wall_s": round(time.monotonic() - t0, 3),
                        "status": "ok",
                        "verified": verdict == rec["gold"],
                    }
                    run.record_cell(cell)
                    done += 1
                    bar.update(done, message=f"{rec['id']}/{arm} {verdict}({rec['gold']})")
                per_item[rec["id"]] = item_row

            # ---- analysis (gold set only for the headline metrics) ----
            gold_ids = {r["id"] for r in gold}
            gold_rows = [per_item[i] for i in gold_ids if i in per_item]
            para_pos = [r for r in gold_rows if r["paraphrase_positive"]]

            metrics: dict[str, Any] = {"arms": {}, "paraphrase_positive": {}}
            for arm in arms:
                metrics["arms"][arm] = _arm_metrics(
                    gold_rows, arm, n_resamples=args.resamples, seed=args.seed
                )
                metrics["paraphrase_positive"][arm] = {
                    "macro_recall": _boot_ci(
                        para_pos,
                        lambda rs, a=arm: _macro(rs, a, _recall),
                        n_resamples=args.resamples,
                        seed=args.seed,
                    ),
                    "n": len(para_pos),
                }

            gates: dict[str, Any] = {}
            contamination: dict[str, Any] = {}
            if "B" in arms and "Bp" in arms:
                gates = _gates(
                    gold_rows,
                    metrics["arms"]["A"],
                    metrics["arms"]["B"],
                    metrics["arms"]["Bp"],
                    n_resamples=args.resamples,
                    seed=args.seed,
                )
                contamination = _contamination(per_item, twins, "B")

            # Pilot kill-check (EXP-075 §Kill criteria): floor arm A abstain-PRECISION
            # ~1.0 would mean the abstain stratum is trivially lexically separable
            # (inflating every calibration number) — flag it. abstain-recall on the
            # stratum is also reported (informative, not the gate).
            abs_rows = [r for r in gold_rows if r["gold"] == "abstain"]
            a_abs_precision = _precision(gold_rows, "A", "abstain")
            a_abs_recall = (
                sum(1 for r in abs_rows if r["verdict_A"] == "abstain") / len(abs_rows)
                if abs_rows
                else None
            )
            kill_flag = bool(a_abs_precision is not None and a_abs_precision >= 0.98)

            summary: dict[str, Any] = {
                "exp": "EXP-075",
                "dataset": manifest["name"],
                "gold_n": len(gold_rows),
                "arms": arms,
                "metrics": metrics,
                "gates": gates,
                "contamination": contamination,
                "kill_check": {
                    "floor_abstain_precision": a_abs_precision,
                    "floor_abstain_recall_on_abstain_stratum": a_abs_recall,
                    "trivially_separable_flag": kill_flag,
                },
            }
            for hk, hv in gates.items():
                if isinstance(hv, dict) and "pass" in hv:
                    run.set_tag(hk, "pass" if hv["pass"] else "fail")
            run.write_final(summary)

            (args.out / "metrics.json").write_text(
                json.dumps(metrics, indent=2, default=str), encoding="utf-8"
            )
            if contamination:
                (args.out / "contamination.json").write_text(
                    json.dumps(contamination, indent=2), encoding="utf-8"
                )
            _write_summary_md(args.out / "summary.md", summary)

    _print_report(summary, arms)
    return 0


def _write_summary_md(path: Path, summary: dict[str, Any]) -> None:
    arms = summary["arms"]
    m = summary["metrics"]["arms"]
    lines = [
        "# EXP-075 — V1 document-grounding reliability (results)",
        "",
        f"Dataset: `{summary['dataset']}` (gold n={summary['gold_n']}).",
        "",
        "## Headline metrics (95% bootstrap CI)",
        "",
        "| metric | " + " | ".join(arms) + " |",
        "|---|" + "|".join("---" for _ in arms) + "|",
    ]
    rows = [
        ("macro precision", "macro_precision"),
        ("macro recall", "macro_recall"),
        ("false-support rate ⚠", "false_support_rate"),
        ("abstain precision", "abstain_precision"),
        ("abstain-rate on answerable", "abstain_rate_on_answerable"),
        ("refute recall", "refute_recall"),
    ]
    for label, key in rows:
        cells = " | ".join(_fmt(m[a][key]) for a in arms)
        lines.append(f"| {label} | {cells} |")
    lines += ["", "## Pre-registered gates", ""]
    for hk, hv in summary["gates"].items():
        if isinstance(hv, dict) and "pass" in hv:
            lines.append(
                f"- **{hk}**: {'✅ PASS' if hv['pass'] else '❌ FAIL'} — gate `{hv['gate']}`"
            )
    c = summary.get("contamination") or {}
    if c.get("n_pairs"):
        lines += [
            "",
            "## Contamination probe (label-preserving paraphrase twins)",
            f"- n_pairs={c['n_pairs']}, Δacc={c['delta']} (threshold {c['threshold']}) → **{c['verdict']}**",
        ]
    lines.append("")
    path.write_text("\n".join(lines), encoding="utf-8")


def _print_report(summary: dict[str, Any], arms: list[str]) -> None:
    print("\n" + "=" * 60, flush=True)
    print(f"EXP-075 results — gold n={summary['gold_n']}, arms={arms}", flush=True)
    m = summary["metrics"]["arms"]
    for label, key in (
        ("macro_precision", "macro_precision"),
        ("macro_recall", "macro_recall"),
        ("false_support", "false_support_rate"),
        ("abstain_precision", "abstain_precision"),
        ("refute_recall", "refute_recall"),
    ):
        print(f"  {label:20s} " + "  ".join(f"{a}={_fmt(m[a][key])}" for a in arms), flush=True)
    for hk, hv in summary["gates"].items():
        if isinstance(hv, dict) and "pass" in hv:
            print(f"  {hk}: {'PASS' if hv['pass'] else 'FAIL'}", flush=True)
    c = summary.get("contamination") or {}
    if c.get("n_pairs"):
        print(f"  contamination Δ={c['delta']} → {c['verdict']} (n={c['n_pairs']})", flush=True)
    kc = summary["kill_check"]
    print(
        f"  kill-check floor-abstain-precision={kc['floor_abstain_precision']} "
        f"trivially_separable={kc['trivially_separable_flag']}",
        flush=True,
    )
    print("=" * 60, flush=True)


if __name__ == "__main__":
    raise SystemExit(main())
