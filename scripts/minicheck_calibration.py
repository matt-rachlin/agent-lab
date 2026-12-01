# LABJOBS_EXEMPT — one-shot analyzer over a frozen exemplar file (no sweep)
"""Score the EXP-053d annotated exemplars with bespoke-minicheck (ollama).

Protocol per MiniCheck (arXiv 2404.10774): score the claim against each
retrieved passage independently; the claim is SUPPORTED iff any passage
yields "Yes". Binary verdicts (the ollama surface exposes no logprobs),
which matches the deployable configuration exactly.

Outputs calibration/validation-split FP and keep rates for the
"supported" verdict against the human annotations, stratified by the
mechanical matcher's prior verdict.
"""

from __future__ import annotations

import argparse
import json
import random
import time
from pathlib import Path

import httpx

PROMPT = "Document: {doc}\n\nClaim: {claim}"


def check(client: httpx.Client, url: str, doc: str, claim: str) -> bool:
    r = client.post(
        f"{url}/api/generate",
        json={
            "model": "bespoke-minicheck",
            "prompt": PROMPT.format(doc=doc[:6000], claim=claim),
            "stream": False,
            "options": {"temperature": 0.0, "num_predict": 4},
        },
        timeout=60,
    )
    r.raise_for_status()
    return r.json().get("response", "").strip().lower().startswith("yes")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument(
        "--exemplars", type=Path, default=Path("analysis/exp-053d/minicheck-calibration-set.json")
    )
    ap.add_argument("--url", type=str, default="http://localhost:11434")
    ap.add_argument(
        "--out", type=Path, default=Path("analysis/exp-053d/minicheck-calibration.json")
    )
    args = ap.parse_args()

    recs = json.loads(args.exemplars.read_text())
    rng = random.Random(42)
    idx = list(range(len(recs)))
    rng.shuffle(idx)
    half = len(idx) // 2
    split = {i: ("cal" if k < half else "val") for k, i in enumerate(idx)}

    results = []
    t0 = time.time()
    with httpx.Client() as client:
        for i, r in enumerate(recs):
            supported = False
            n_yes = 0
            for doc in r["passages"]:
                if not doc.strip():
                    continue
                if check(client, args.url, doc, r["claim"]):
                    n_yes += 1
                    supported = True
            results.append(
                {
                    "qid": r["qid"],
                    "seed": r["seed"],
                    "split": split[i],
                    "annotation_correct": r["annotation_correct"],
                    "minicheck_supported": supported,
                    "n_yes_passages": n_yes,
                }
            )
            if (i + 1) % 25 == 0:
                print(f"{i + 1}/{len(recs)} ({time.time() - t0:.0f}s)", flush=True)

    summary: dict = {"n": len(results), "wall_s": round(time.time() - t0, 1)}
    for sp in ("cal", "val", None):
        sub = [x for x in results if sp is None or x["split"] == sp]
        kept = [x for x in sub if x["minicheck_supported"]]
        fp = sum(1 for x in kept if not x["annotation_correct"])
        # recall of truly-correct claims (how many good claims survive)
        good = [x for x in sub if x["annotation_correct"]]
        summary[sp or "all"] = {
            "n": len(sub),
            "kept": len(kept),
            "keep_rate": round(len(kept) / len(sub), 4) if sub else None,
            "fp": fp,
            "fp_rate": round(fp / len(kept), 4) if kept else None,
            "good_recall": round(sum(1 for x in good if x["minicheck_supported"]) / len(good), 4)
            if good
            else None,
        }
    out = {"summary": summary, "results": results}
    args.out.write_text(json.dumps(out, indent=1))
    print(json.dumps(summary, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
