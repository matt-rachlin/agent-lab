# LABJOBS_EXEMPT — one-shot analyzer over a frozen exemplar file (no sweep)
"""Score the EXP-053d annotated exemplars with MiniCheck-Flan-T5-Large
via the OFFICIAL minicheck package (arXiv 2404.10774 reference impl —
its own chunking + prompt + raw_prob). tau selected on a calibration
split for FP<5%, reported on the validation split, per
docs/research/claim-verifier-selection-2026-07-10.md.
"""

from __future__ import annotations

import argparse
import json
import random
import time
from pathlib import Path


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument(
        "--exemplars", type=Path, default=Path("analysis/exp-053d/minicheck-calibration-set.json")
    )
    ap.add_argument(
        "--out", type=Path, default=Path("analysis/exp-053d/minicheck-ft5-calibration.json")
    )
    args = ap.parse_args()

    from minicheck.minicheck import MiniCheck

    scorer = MiniCheck(model_name="flan-t5-large", cache_dir="/data/lab/models/minicheck")

    recs = json.loads(args.exemplars.read_text())
    rng = random.Random(42)
    idx = list(range(len(recs)))
    rng.shuffle(idx)
    half = len(idx) // 2
    split = {i: ("cal" if k < half else "val") for k, i in enumerate(idx)}

    # flatten (doc, claim) pairs; MiniCheck handles long docs by chunking
    docs, claims, owners = [], [], []
    for i, r in enumerate(recs):
        joined = "\n\n".join(p for p in r["passages"] if p.strip())
        docs.append(joined)
        claims.append(r["claim"])
        owners.append(i)

    t0 = time.time()
    _, raw_prob, _, _ = scorer.score(docs=docs, claims=claims)
    wall = time.time() - t0

    results = []
    for i, r in enumerate(recs):
        results.append(
            {
                "qid": r["qid"],
                "seed": r["seed"],
                "split": split[i],
                "annotation_correct": r["annotation_correct"],
                "max_prob": round(float(raw_prob[i]), 4),
            }
        )

    def stats(sub: list[dict], tau: float) -> dict:
        kept = [x for x in sub if x["max_prob"] >= tau]
        good = [x for x in sub if x["annotation_correct"]]
        fp = sum(1 for x in kept if not x["annotation_correct"])
        return {
            "tau": tau,
            "n": len(sub),
            "kept": len(kept),
            "keep_rate": round(len(kept) / len(sub), 4) if sub else None,
            "fp_rate": round(fp / len(kept), 4) if kept else None,
            "good_recall": round(sum(1 for x in good if x["max_prob"] >= tau) / len(good), 4)
            if good
            else None,
        }

    cal = [x for x in results if x["split"] == "cal"]
    val = [x for x in results if x["split"] == "val"]
    grid = [round(0.05 * k, 2) for k in range(1, 20)] + [0.97, 0.99]
    cal_curve = [stats(cal, t) for t in grid]
    chosen = next((c for c in cal_curve if c["fp_rate"] is not None and c["fp_rate"] < 0.05), None)
    out = {
        "model": "lytang/MiniCheck-Flan-T5-Large (official package)",
        "wall_s": round(wall, 1),
        "cal_curve": cal_curve,
        "chosen_tau": chosen["tau"] if chosen else None,
        "cal_at_tau": chosen,
        "val_at_tau": stats(val, chosen["tau"]) if chosen else None,
        "val_curve": [stats(val, t) for t in grid],
        "results": results,
    }
    args.out.write_text(json.dumps(out, indent=1))
    print(
        json.dumps(
            {k: v for k, v in out.items() if k not in ("results", "cal_curve", "val_curve")},
            indent=1,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
