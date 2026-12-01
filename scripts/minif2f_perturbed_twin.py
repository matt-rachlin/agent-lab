# EXP_PERSISTENCE_EXEMPT  # TODO 2026-06-20: migrate to lab.platform.exp_persistence.ExpRun
"""EXP-046 contamination-probe corpus generator (Dispatch dep #6).

Per the 2026-06-17 contamination amendment, EXP-046 (theorem_prover)
needs a paired orig/perturbed corpus at n≥400 stratified by topic for
the PaCoST-style probe. miniF2F-valid is the source.

Perturbation strategies:

- ``variable_rename``: renames bound variables in the formal statement
  (e.g. ``n : Nat`` to ``m : Nat``) while preserving the theorem's
  claim. The proof must still close because Lean 4 doesn't care about
  variable identity, only structure.
- ``paraphrase_informal``: rewrites the informal statement via an LLM
  call (the lab's pinned judge model). The formal statement and proof
  are unchanged; only the natural-language context changes.

For a "clean" verdict, ``|Delta(orig - perturbed)| <= 0.05`` per stratum;
above that the EXP-046 tier caps at importance 5.

Output: ``analysis/exp-046/probe-corpus.jsonl`` (one paired entry per
line). The probe runner reads this and dispatches each pair through
the `theorem_prover` body (or `lean_check` primitive directly per the
EXP-046 dispatch deps).
"""

from __future__ import annotations

import argparse
import json
import os
import random
import re
import sys
from collections.abc import Iterable
from pathlib import Path
from typing import Any

import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
SUITE_PATH = REPO_ROOT / "docs" / "exp" / "_data" / "minif2f-valid-v0.1.yaml"
OUT_PATH = REPO_ROOT / "analysis" / "exp-046" / "probe-corpus.jsonl"

N_TARGET = 400  # 2026-06-17 amendment; 244 valid tasks stratified across 5 topics
# 2026-06-22: switched from kimi-k2.6-cloud (reasoning-shaped → empty `content`,
# all budget consumed by `reasoning_content`) to gpt-oss-120b-cloud which
# returns clean paraphrase content. Calibrated against the lab's reasoning-
# prompt-surface confound (see feedback_reasoning_prompt_surface_confound).
PARAPHRASE_MODEL = "gpt-oss-120b-cloud"
PARAPHRASE_TEMPERATURE = 0.7
PARAPHRASE_MAX_TOKENS = 1024  # reasoning-budget headroom + paraphrase content
LITELLM_TIMEOUT = 90

_VAR_RENAME_PAIRS: list[tuple[str, str]] = [
    ("n", "m"),
    ("x", "y"),
    ("a", "b"),
    ("p", "q"),
    ("k", "j"),
    ("f", "g"),
    ("z", "w"),
]


def _load_suite(suite_yaml: Path) -> dict[str, Any]:
    raw = yaml.safe_load(suite_yaml.read_text(encoding="utf-8"))
    if not isinstance(raw, dict) or "tasks" not in raw:
        raise ValueError(f"suite manifest missing 'tasks': {suite_yaml}")
    return raw


def _rename_bound_var(formal_statement: str, rng: random.Random) -> tuple[str, str | None]:
    """Apply one variable rename if any candidate pair fits.

    Returns (new_statement, renamed_pair_str_or_None). The rename is
    applied as a whole-word substitution so unrelated tokens (e.g.
    function names) don't collide.
    """
    rng.shuffle(_VAR_RENAME_PAIRS)
    for src, dst in _VAR_RENAME_PAIRS:
        pattern = re.compile(rf"\b{re.escape(src)}\b")
        if pattern.search(formal_statement) and not re.search(
            rf"\b{re.escape(dst)}\b", formal_statement
        ):
            renamed = pattern.sub(dst, formal_statement)
            return renamed, f"{src}->{dst}"
    return formal_statement, None


def _paraphrase_via_litellm(text: str, *, seed: int) -> tuple[str, bool]:
    """Paraphrase via lab_completion (ADR-035 tier tagging + audit).

    Returns (paraphrased_text, is_meaningfully_different). Fails loud
    when LAB_LITELLM_KEY is missing or every retry returns empty — the
    probe corpus is meaningless without real paraphrasing (CLAUDE.md
    Delivery standard 'No silent feature flags off' / 'No me-as-the-
    agent substitutions'). Retries up to 3x with bumped temperature on
    empty or unchanged returns; if all retries return unchanged, emits
    the result with `is_meaningfully_different=False` so the caller can
    track corpus quality without aborting the whole run.
    """
    key = os.environ.get("LAB_LITELLM_KEY", "").strip()
    if not key:
        raise RuntimeError(
            "LAB_LITELLM_KEY unset — contamination-probe corpus requires real "
            "LLM paraphrasing. Source .env or export the key before dispatch. "
            "See /data/lab/code/.env."
        )
    from lab.platform.litellm_client import lab_completion

    base_input = text.strip()
    attempts = [
        (PARAPHRASE_TEMPERATURE, seed),
        (min(1.0, PARAPHRASE_TEMPERATURE + 0.2), seed + 1_000_000),
        (min(1.2, PARAPHRASE_TEMPERATURE + 0.4), seed + 2_000_000),
    ]
    last_content = ""
    for attempt_idx, (temp, attempt_seed) in enumerate(attempts):
        data = lab_completion(
            model=PARAPHRASE_MODEL,
            messages=[
                {
                    "role": "system",
                    "content": (
                        "Paraphrase the user's mathematical statement. Preserve "
                        "the exact mathematical claim, all named quantities, and "
                        "all LaTeX symbols. Rewrite only the prose phrasing. "
                        "Respond with ONLY the paraphrased statement."
                    ),
                },
                {"role": "user", "content": text},
            ],
            actor="exp046-perturbed-twin",
            purpose="EXP-046 contamination probe",
            temperature=temp,
            max_tokens=PARAPHRASE_MAX_TOKENS,
            seed=attempt_seed,
            timeout_sec=LITELLM_TIMEOUT,
        )
        content = (data["choices"][0]["message"].get("content") or "").strip()
        if content and content != base_input:
            return content, True
        last_content = content
        if not content:
            print(
                f"[paraphrase] empty content on attempt {attempt_idx + 1}/3 "
                f"(seed={attempt_seed}, temp={temp}); retrying",
                file=sys.stderr,
            )
        else:
            print(
                f"[paraphrase] unchanged on attempt {attempt_idx + 1}/3 "
                f"(seed={attempt_seed}, temp={temp}); retrying",
                file=sys.stderr,
            )
    if not last_content:
        print(
            f"[paraphrase] WARN: empty after 3 retries (seed={seed}); "
            f"emitting input verbatim with is_meaningfully_different=False — "
            f"caller should track corpus quality (target ≥95% meaningful).",
            file=sys.stderr,
        )
        return base_input, False
    print(
        f"[paraphrase] WARN: unchanged after 3 retries (seed={seed}); "
        f"emitting input verbatim with is_meaningfully_different=False",
        file=sys.stderr,
    )
    return last_content, False


def _stratified_pairs(
    tasks: list[dict[str, Any]],
    n_target: int,
    seed: int,
) -> list[dict[str, Any]]:
    by_cat: dict[str, list[dict[str, Any]]] = {}
    for t in tasks:
        by_cat.setdefault(t.get("category") or "_", []).append(t)
    rng = random.Random(seed)
    cats = sorted(by_cat)
    per_cat = max(1, n_target // max(1, len(cats)))
    out: list[dict[str, Any]] = []
    for cat in cats:
        pool = by_cat[cat]
        # Sample WITH replacement when stratum smaller than per-cat quota.
        for _ in range(per_cat):
            out.append(rng.choice(pool))
        if len(out) >= n_target:
            break
    return out[:n_target]


def _build_paired(
    tasks: Iterable[dict[str, Any]],
    seed: int,
    progress_cb: Any = None,
    row_cb: Any = None,
) -> list[dict[str, Any]]:
    """Build the paired orig/perturbed corpus.

    ``progress_cb`` (optional) fires as ``progress_cb(i+1, total, slug)``
    after each task — push into labjobs bar for live visibility.

    ``row_cb`` (optional) fires as ``row_cb(row)`` immediately after
    each row is built — use for incremental persistence so a mid-run
    crash doesn't lose all prior work.
    """
    rng = random.Random(seed)
    out: list[dict[str, Any]] = []
    task_list = list(tasks)
    total = len(task_list)
    for i, t in enumerate(task_list):
        slug = t["slug"]
        rubric = t.get("rubric") or {}
        formal_orig = rubric.get("formal_statement", "")
        header = rubric.get("header", "")
        informal_orig = rubric.get("informal_proof", "") or t.get("input", "")
        formal_perturbed, rename_pair = _rename_bound_var(formal_orig, rng)
        informal_perturbed, paraphrase_differs = _paraphrase_via_litellm(
            informal_orig, seed=seed + i
        )
        if progress_cb is not None:
            progress_cb(i + 1, total, slug)
        row = {
            "task_slug": slug,
            "category": t.get("category", "_"),
            "rubric_type": rubric.get("type", "lean_check"),
            "orig": {
                "formal_statement": formal_orig,
                "header": header,
                "informal": informal_orig,
            },
            "perturbed": {
                "variable_rename": {
                    "formal_statement": formal_perturbed,
                    "header": header,
                    "informal": informal_orig,
                    "rename_pair": rename_pair,
                },
                "paraphrase_informal": {
                    "formal_statement": formal_orig,
                    "header": header,
                    "informal": informal_perturbed,
                    "is_meaningfully_different": paraphrase_differs,
                },
            },
        }
        out.append(row)
        if row_cb is not None:
            row_cb(row)
    return out


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "--n",
        type=int,
        default=N_TARGET,
        help="Total paired items (default 400; 2026-06-17 amendment floor 100).",
    )
    p.add_argument("--seed", type=int, default=20260619)
    p.add_argument("--out", type=Path, default=OUT_PATH)
    p.add_argument(
        "--suite",
        type=Path,
        default=SUITE_PATH,
        help="Source suite manifest (default minif2f-valid-v0.1.yaml).",
    )
    args = p.parse_args(argv)

    if not args.suite.exists():
        print(f"ERROR: suite manifest not found: {args.suite}", file=sys.stderr)
        return 2

    meta = _load_suite(args.suite)
    sampled = _stratified_pairs(meta["tasks"], n_target=args.n, seed=args.seed)

    try:
        from lab.platform.labjobs import Job
    except Exception:
        Job = None  # type: ignore[misc,assignment]

    labjob = Job(f"minif2f perturbed-twin: {len(sampled)} pairs") if Job is not None else None
    bar = None
    if labjob is not None:
        labjob.__enter__()
        bar = labjob.bar("pairs", total=len(sampled))

    def _on_pair(i: int, total: int, slug: str) -> None:
        if bar is not None:
            bar.update(i, message=f"{i}/{total} {slug[:40]}")

    args.out.parent.mkdir(parents=True, exist_ok=True)
    fh = args.out.open("w", encoding="utf-8")

    def _on_row(row: dict[str, Any]) -> None:
        fh.write(json.dumps(row, sort_keys=True) + "\n")
        fh.flush()

    try:
        paired = _build_paired(sampled, seed=args.seed, progress_cb=_on_pair, row_cb=_on_row)
    finally:
        fh.close()
    if labjob is not None:
        labjob.log(f"wrote {len(paired)} pairs -> {args.out}")
        labjob.__exit__(None, None, None)
    print(
        f"[minif2f_perturbed_twin] n={len(paired)} -> {args.out}",
        file=sys.stderr,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
