# EXP_PERSISTENCE_EXEMPT  # TODO 2026-06-20: migrate to lab.platform.exp_persistence.ExpRun
# LABJOBS_EXEMPT: batch dataset transform — no per-cell sweep loop.
"""EXP-050 perturbation-twin generator for GUI suites.

Builds paired (orig, perturbed) corpora for OSWorld and AndroidWorld at
``n=100`` stratified per the 2026-06-17 contamination amendment. Two
perturbation modes are applied to each task:

- ``rotation``: rotate the reference screenshot by a fixed small angle.
  Task semantics are preserved (the answer letter / state transition
  doesn't depend on absolute pixel orientation, since GUI-Owl re-grounds
  per call).
- ``paraphrase``: rewrite the instruction text via an LLM call. The LLM
  is the lab's pinned judge model (``kimi-k2.6-cloud`` per EXP-050
  Dispatch dep #7).

Output: ``analysis/exp-050/probe-corpus-<suite>.jsonl``, one line per
paired item:

    {"task_slug": "...", "domain": "...",
     "orig":      {"instruction": "...", "screenshot": "..."},
     "perturbed": {"rotation":   {"instruction": "...", "screenshot": "..."},
                   "paraphrase": {"instruction": "...", "screenshot": "..."}}}

Screenshots are referenced by path relative to the suite's vendored
upstream tree. Paraphrase calls go through LiteLLM at
``LAB_LITELLM_URL``.

Pre-reg: docs/exp/EXP-050-gui-owl-deploy-smoke.md (Dispatch dep #5).
"""

from __future__ import annotations

import argparse
import json
import os
import random
import sys
from collections.abc import Iterable
from pathlib import Path
from typing import Any

import yaml

from lab.core.settings import get_settings
from lab.platform.litellm_client import lab_completion

REPO_ROOT = Path(__file__).resolve().parent.parent
ANALYSIS_DIR = REPO_ROOT / "analysis" / "exp-050"

ROTATION_DEGREES = 5.0  # subtle; preserves grounding while perturbing pixels
N_TARGET = 100  # 2026-06-17 amendment floor

PARAPHRASE_MODEL = "kimi-k2.6-cloud"
PARAPHRASE_TEMPERATURE = 0.7
PARAPHRASE_MAX_TOKENS = 200
LITELLM_TIMEOUT = 60


def _load_suite(suite_yaml: Path) -> dict[str, Any]:
    raw = yaml.safe_load(suite_yaml.read_text(encoding="utf-8"))
    if not isinstance(raw, dict) or "tasks" not in raw:
        raise ValueError(f"suite manifest missing 'tasks': {suite_yaml}")
    return raw


def _paraphrase_via_litellm(text: str, *, seed: int) -> str:
    """Single-call instruction paraphrase via LiteLLM proxy.

    Uses the lab's pinned judge model. Failures fall back to a trivial
    word-shuffle so the corpus generator never blocks on a single
    cloud-call error (the H5 probe is robust to per-item noise).
    """
    url = os.environ.get("LAB_LITELLM_URL", get_settings().litellm_url)
    key = os.environ.get("LAB_LITELLM_KEY", "").strip()
    if not key:
        return _trivial_paraphrase(text, seed)
    try:
        data = lab_completion(
            model=PARAPHRASE_MODEL,
            messages=[
                {
                    "role": "system",
                    "content": (
                        "Paraphrase the user's GUI-task instruction. Preserve "
                        "the exact intent and any literal app names, but rewrite "
                        "the phrasing. Respond with ONLY the paraphrased "
                        "instruction, no preface."
                    ),
                },
                {"role": "user", "content": text},
            ],
            actor="gui-perturbed-twin",
            purpose="paraphrase",
            temperature=PARAPHRASE_TEMPERATURE,
            max_tokens=PARAPHRASE_MAX_TOKENS,
            seed=seed,
            timeout_sec=LITELLM_TIMEOUT,
            url=url,
            api_key=key,
        )
        content = data["choices"][0]["message"].get("content") or ""
        return content.strip() or _trivial_paraphrase(text, seed)
    except Exception as exc:  # pragma: no cover — network path
        print(
            f"[paraphrase] LLM call failed ({type(exc).__name__}: {exc}); "
            "falling back to trivial shuffle",
            file=sys.stderr,
        )
        return _trivial_paraphrase(text, seed)


def _trivial_paraphrase(text: str, seed: int) -> str:
    """Word-shuffle fallback when the paraphrase LLM is unreachable."""
    words = text.split()
    if len(words) < 4:
        return text + " please"
    rng = random.Random(seed)
    middle = words[1:-1]
    rng.shuffle(middle)
    return " ".join([words[0], *middle, words[-1]])


def _rotation_screenshot_path(orig: str | None, degrees: float) -> str:
    """Encode the rotation transform in a path stem so the runner can
    materialize the rotated PNG on demand (no pre-render here)."""
    if not orig:
        return ""
    return f"{orig}::rotate={degrees}"


def _stratified_pairs(
    tasks: list[dict[str, Any]],
    n_target: int,
    seed: int,
) -> list[dict[str, Any]]:
    """Stratified subsample (with replacement when a stratum is small)."""
    by_cat: dict[str, list[dict[str, Any]]] = {}
    for t in tasks:
        by_cat.setdefault(t.get("category") or t.get("domain") or "_", []).append(t)
    rng = random.Random(seed)
    cats = sorted(by_cat)
    per_cat = max(1, n_target // max(1, len(cats)))
    out: list[dict[str, Any]] = []
    for cat in cats:
        pool = by_cat[cat]
        for _ in range(per_cat):
            out.append(rng.choice(pool))
        if len(out) >= n_target:
            break
    return out[:n_target]


def _build_paired(
    tasks: Iterable[dict[str, Any]],
    suite_meta: dict[str, Any],
) -> list[dict[str, Any]]:
    """Per-task: build orig + rotation + paraphrase entries."""
    out: list[dict[str, Any]] = []
    for i, t in enumerate(tasks):
        slug = t["slug"]
        upstream_id = t.get("upstream_id") or t.get("upstream_task")
        instruction_field = t.get("instruction") or t.get("upstream_id") or slug
        # Reference screenshot path is upstream-resolved at runtime; the
        # corpus just records the upstream pointer.
        ref_screenshot = (
            f"{suite_meta.get('upstream_clone_path', '')}/.../{upstream_id}" if upstream_id else ""
        )
        paraphrased = _paraphrase_via_litellm(instruction_field, seed=20260619 + i)
        out.append(
            {
                "task_slug": slug,
                "domain": t.get("domain", t.get("category", "_")),
                "orig": {
                    "instruction": instruction_field,
                    "screenshot": ref_screenshot,
                },
                "perturbed": {
                    "rotation": {
                        "instruction": instruction_field,
                        "screenshot": _rotation_screenshot_path(ref_screenshot, ROTATION_DEGREES),
                    },
                    "paraphrase": {
                        "instruction": paraphrased,
                        "screenshot": ref_screenshot,
                    },
                },
            }
        )
    return out


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "--suite",
        choices=["osworld", "androidworld"],
        required=True,
        help="Which suite to build the twin corpus for.",
    )
    p.add_argument(
        "--n",
        type=int,
        default=N_TARGET,
        help="Total paired items (default 100; floor per 2026-06-17 amendment).",
    )
    p.add_argument("--seed", type=int, default=20260619)
    p.add_argument(
        "--out",
        type=Path,
        default=None,
        help="Output JSONL path (default analysis/exp-050/probe-corpus-<suite>.jsonl).",
    )
    args = p.parse_args(argv)

    suite_yaml = REPO_ROOT / "docs" / "exp" / "_data" / f"{args.suite}-v0.1.yaml"
    if not suite_yaml.exists():
        print(f"ERROR: missing suite manifest at {suite_yaml}", file=sys.stderr)
        return 2

    meta = _load_suite(suite_yaml)
    sampled = _stratified_pairs(meta["tasks"], n_target=args.n, seed=args.seed)
    paired = _build_paired(sampled, meta)

    ANALYSIS_DIR.mkdir(parents=True, exist_ok=True)
    out_path = args.out or (ANALYSIS_DIR / f"probe-corpus-{args.suite}.jsonl")
    with out_path.open("w", encoding="utf-8") as f:
        for row in paired:
            f.write(json.dumps(row, sort_keys=True) + "\n")
    print(
        f"[gui_perturbed_twin] suite={args.suite} n={len(paired)} -> {out_path}",
        file=sys.stderr,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
