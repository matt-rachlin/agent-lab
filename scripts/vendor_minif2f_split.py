# EXP_PERSISTENCE_EXEMPT  one-shot offline corpus-builder, no cell loop
# LABJOBS_EXEMPT           sub-second I/O; HF cache pull + YAML dump
"""Vendor a `cat-searcher/minif2f-lean4` split to a manifest YAML.

Emits `docs/exp/_data/minif2f-<split>-v0.1.yaml` schema-matched to
`minif2f-valid-v0.1.yaml` (the F-038 manifest). Used by EXP-046d
(test split) and any future re-vendoring.

Stratification heuristic (mirrors the valid manifest by exemplar):

* `aime*`, `amc*`, `imo*`              -> ``competition``
* `induction*`                         -> ``induction``
* `mathd_algebra_*`                    -> ``algebra``
* `mathd_numbertheory_*`               -> ``numbertheory``
* bare `algebra_*` / `numbertheory_*`  -> ``other``
* anything else                        -> ``other``

The heuristic is faithful to `minif2f-valid-v0.1.yaml` (verified by
spot-check of >30 slugs across all 5 strata).
"""

from __future__ import annotations

import argparse
import sys
from collections import Counter
from pathlib import Path
from typing import Any

import yaml
from datasets import load_dataset

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUT_DIR = REPO_ROOT / "docs" / "exp" / "_data"
HF_DATASET = "cat-searcher/minif2f-lean4"

_COMPETITION_PREFIXES = ("aime", "amc", "imo")


def _categorize(slug: str) -> str:
    """Stratum label per the docstring heuristic."""
    for p in _COMPETITION_PREFIXES:
        if slug.startswith(p):
            return "competition"
    if slug.startswith("induction"):
        return "induction"
    if slug.startswith("mathd_algebra"):
        return "algebra"
    if slug.startswith("mathd_numbertheory"):
        return "numbertheory"
    return "other"


def _build_task(row: dict[str, Any], split_label: str) -> dict[str, Any]:
    """Build one task entry matching `minif2f-valid-v0.1.yaml` shape."""
    raw_id = str(row["id"]).strip()
    category = _categorize(raw_id)
    informal_stmt = str(row.get("informal_stmt") or "").strip()
    informal_proof = str(row.get("informal_proof") or "").strip()
    return {
        "slug": f"minif2f-{split_label}-{raw_id}",
        "category": category,
        "input": informal_stmt,
        "rubric": {
            "type": "lean_check",
            "source_dataset": HF_DATASET,
            "id": raw_id,
            "split": str(row.get("split") or split_label),
            "formal_statement": str(row["formal_statement"]),
            "header": str(row.get("header") or ""),
            "informal_proof": informal_proof,
            "src": f"HF {HF_DATASET} {split_label} split",
        },
        "gold_answer": "(formal Lean 4 proof — verified via lean_check)",
    }


def _main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument(
        "--split",
        required=True,
        choices=("test", "validation"),
        help="HF split to vendor.",
    )
    ap.add_argument(
        "--split-label",
        default=None,
        help="Slug-prefix label (default: 'valid' for validation, 'test' for test).",
    )
    ap.add_argument(
        "--out",
        type=Path,
        default=None,
        help="Output YAML path. Default: docs/exp/_data/minif2f-<label>-v0.1.yaml",
    )
    ap.add_argument(
        "--doc-id-suffix",
        default="v0.1",
        help="Version suffix for the manifest doc_id (default: v0.1).",
    )
    args = ap.parse_args()

    split_label = args.split_label or ("valid" if args.split == "validation" else args.split)
    out_path = args.out or (DEFAULT_OUT_DIR / f"minif2f-{split_label}-{args.doc_id_suffix}.yaml")
    out_path.parent.mkdir(parents=True, exist_ok=True)

    from lab.rag._hf_pins import dataset_revision

    print(f"Loading {HF_DATASET} split={args.split} ...", file=sys.stderr)
    ds = load_dataset(HF_DATASET, split=args.split, revision=dataset_revision(HF_DATASET))
    n = len(ds)
    print(f"  loaded {n} rows", file=sys.stderr)

    tasks: list[dict[str, Any]] = []
    for row in ds:
        tasks.append(_build_task(row, split_label))

    strata = Counter(t["category"] for t in tasks)
    print(f"  stratum counts: {dict(strata)}", file=sys.stderr)

    suite_name = f"minif2f-{split_label}-{args.doc_id_suffix}"
    manifest = {
        "doc_id": suite_name,
        "description": (
            f"miniF2F {split_label} split vendored from {HF_DATASET} (HF). "
            f"{n} formal-statement theorem-proving tasks stratified by topic. "
            "Used by EXP-046d (cross-eval) — Dispatch dep #1."
            if split_label == "test"
            else f"miniF2F {split_label} split vendored from {HF_DATASET} (HF). "
            f"{n} formal-statement theorem-proving tasks stratified by topic."
        ),
        "suite": suite_name,
        "category": "theorem-proving",
        "tasks": tasks,
    }

    out_path.write_text(yaml.safe_dump(manifest, sort_keys=False, allow_unicode=True))
    print(f"wrote {out_path} ({n} tasks, {len(strata)} strata)")
    return 0


if __name__ == "__main__":
    raise SystemExit(_main())
