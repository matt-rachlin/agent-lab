#!/usr/bin/env python3
# LAB_GATES: exempt=labjobs reason=sub-second deterministic repo-side transform, no model/GPU
# EXP_PERSISTENCE_EXEMPT  # pure generator: no cell loop, no dispatch, no ExpRun surface
"""EXP-051 (CF-02) held-out miniF2F-valid *retrieval* contamination twin generator.

The EXP-051 H2 cross-corpus generalization hypothesis leans on a held-out
``minif2f-valid-retrieval`` probe, and the 2026-06-17 contamination amendment
requires that probe to ship with a PaCoST-style orig/perturbed twin so the
bake-off can tell a retriever that reads the *semantic/structural* shape of a
Lean query from one that keys on *memorized surface identity tokens*.

This is the reproducible generator for
``docs/exp/_data/minif2f-valid-retrieval-twin-v0.1.yaml`` (schema
``exp051.retrieval-twin.v1``). The committed twin was originally landed as
c3-batch-D admission scaffolding (commit a2ac2678) *without* a committed
generator, so its exact selection RNG was unrecoverable; this script is the
canonical deterministic source going forward (see EXP-051 amendment 2026-07-17).

Transform (the ONLY perturbation, by design — deterministic, no model calls):

- ``rename_decl_identifier``: replace only the Lean ``theorem <id>`` declaration
  identifier with ``exp051_probe_NNN`` (sequential in emission order). The
  theorem body, every hypothesis, and the gold Mathlib import labels are left
  byte-for-byte unchanged. Renaming the declaration identifier cannot change
  which Mathlib modules a correct proof would import, so the gold-document
  labels remain valid; it *does* strip the memorized competition-problem name
  (``aime_1991_p1`` etc.), which is exactly the surface token a contaminated
  retriever would key on. ``|Delta recall@10(orig - perturbed)| > 0.05`` per
  stratum then implies surface memorization, not structural retrieval.

Selection: stratified-without-replacement over the source suite's five
categories, ``random.Random(seed)`` per category in source first-appearance
order, ``sorted(sample(indices, quota))`` so the kept tasks stay in source
order. Quotas preserve the committed stratification profile.

Usage:
    python scripts/minif2f_retrieval_perturbed_twin.py            # regenerate + write
    python scripts/minif2f_retrieval_perturbed_twin.py --verify   # reproducibility gate (no write)
"""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import sys
from pathlib import Path
from typing import Any

import yaml

REPO_ROOT = Path(__file__).resolve().parents[1]
SOURCE = REPO_ROOT / "docs/exp/_data/minif2f-valid-retrieval-v0.1.yaml"
OUT = REPO_ROOT / "docs/exp/_data/minif2f-valid-retrieval-twin-v0.1.yaml"

SEED = 20260717
SCHEMA_VERSION = "exp051.retrieval-twin.v1"
DOC_ID = "minif2f-valid-retrieval-twin-v0.1"

# Category order = source first-appearance order; quotas preserve the committed
# stratification profile (sum = 100, each <= its source stratum size).
QUOTAS: dict[str, int] = {
    "competition": 33,
    "other": 10,
    "induction": 3,
    "algebra": 29,
    "numbertheory": 25,
}


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _rename_declaration(query: str, new_id: str) -> tuple[str, str]:
    """Rename the ``theorem <id>`` declaration identifier to ``new_id``.

    Returns (perturbed_query, orig_id). Only the first ``theorem <id>`` token is
    touched; the body is preserved verbatim.
    """
    parts = query.split(None, 2)
    if len(parts) < 2 or parts[0] != "theorem":
        raise ValueError(f"query does not start with a theorem declaration: {query[:60]!r}")
    orig_id = parts[1]
    # Replace only the first occurrence of the exact identifier token.
    perturbed = query.replace(f"theorem {orig_id}", f"theorem {new_id}", 1)
    return perturbed, orig_id


def _select(tasks: list[dict[str, Any]], seed: int) -> list[dict[str, Any]]:
    by_cat: dict[str, list[dict[str, Any]]] = {}
    for t in tasks:
        by_cat.setdefault(t["category"], []).append(t)
    rng = random.Random(seed)
    selected: list[dict[str, Any]] = []
    for cat in QUOTAS:  # dict preserves source first-appearance order
        pool = by_cat.get(cat, [])
        quota = QUOTAS[cat]
        if quota > len(pool):
            raise ValueError(f"quota {quota} exceeds stratum {cat} size {len(pool)}")
        idx = sorted(rng.sample(range(len(pool)), quota))
        selected.extend(pool[i] for i in idx)
    return selected


def build(source: Path, seed: int) -> dict[str, Any]:
    src = yaml.safe_load(source.read_text())
    tasks = src["tasks"]
    selected = _select(tasks, seed)
    pairs: list[dict[str, Any]] = []
    for i, task in enumerate(selected):
        new_id = f"exp051_probe_{i:03d}"
        orig_query = task["input"]
        perturbed_query, orig_id = _rename_declaration(orig_query, new_id)
        pairs.append(
            {
                "task_slug": task["slug"],
                "category": task["category"],
                "gold_document_paths": list(task["rubric"]["expected_doc_path"]),
                "orig": {"query": orig_query},
                "perturbed": {"query": perturbed_query, "rename": f"{orig_id}->{new_id}"},
            }
        )
    return {
        "schema_version": SCHEMA_VERSION,
        "doc_id": DOC_ID,
        "description": (
            f"{len(pairs)} stratified miniF2F-valid retrieval queries paired with a "
            "declaration-identifier-renamed perturbed twin (gold documents unchanged)."
        ),
        "provenance": {
            "source_artifact": str(source.relative_to(REPO_ROOT)),
            "source_artifact_sha256": _sha256(source),
            "selection": (
                f"stratified_without_replacement(seed={seed}; "
                f"quotas={','.join(str(QUOTAS[c]) for c in QUOTAS)})"
            ),
            "recipe": "replace only the Lean theorem declaration identifier; theorem body and gold documents unchanged",
            "generator": str(Path(__file__).resolve().relative_to(REPO_ROOT)),
        },
        "pairs": pairs,
    }


def _dump(doc: dict[str, Any]) -> str:
    """Match the committed compact style: block-style header, one JSON pair per line."""
    header = {k: v for k, v in doc.items() if k != "pairs"}
    out = yaml.safe_dump(header, sort_keys=False, allow_unicode=True, width=4096).rstrip("\n")
    lines = [out, "pairs:"]
    for pair in doc["pairs"]:
        lines.append("- " + json.dumps(pair, ensure_ascii=False, separators=(",", ":")))
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--source", type=Path, default=SOURCE)
    ap.add_argument("--out", type=Path, default=OUT)
    ap.add_argument("--seed", type=int, default=SEED)
    ap.add_argument(
        "--verify",
        action="store_true",
        help="regenerate in-memory and compare to --out; exit 1 on drift (no write)",
    )
    args = ap.parse_args(argv)

    if not args.source.is_file():
        ap.error(f"source suite not found: {args.source}")
    doc = build(args.source, args.seed)
    rendered = _dump(doc)

    if args.verify:
        if not args.out.is_file():
            print(f"VERIFY FAIL: {args.out} does not exist", file=sys.stderr)
            return 1
        on_disk = args.out.read_text()
        if on_disk != rendered:
            print(
                f"VERIFY FAIL: {args.out} is not reproducible from the generator "
                f"(seed={args.seed}). Re-run without --verify to refresh.",
                file=sys.stderr,
            )
            return 1
        print(f"VERIFY OK: {args.out} reproduces from seed={args.seed} ({len(doc['pairs'])} pairs)")
        return 0

    args.out.write_text(rendered)
    print(
        f"wrote {len(doc['pairs'])} pairs to {args.out} "
        f"(seed={args.seed}, source_sha={doc['provenance']['source_artifact_sha256'][:12]})"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
