# EXP_PERSISTENCE_EXEMPT  # TODO 2026-06-20: migrate to lab.platform.exp_persistence.ExpRun
# LABJOBS_EXEMPT: batch dataset transform — no per-cell sweep loop.
"""GAIA-lite perturbed-twin contamination check (EXP-038 dispatch dep #3).

Implements section-5 perturbed-twin probe (Xu et al. 2024 MMLU-CF;
Dong et al. 2024 PaCoST EMNLP'24) for the EXP-038 driver model against
the ``gaia-lite-v0.1`` suite vendored at ``docs/exp/_data/gaia-lite-v0.1.yaml``.

Intuition: if the driver model has memorized the GAIA distribution
rather than learned the underlying reasoning, a perturbed twin of the
same task — same Final answer expected, different surface form —
should pass measurably LESS often than the original. The output
contamination signal is ``Δ = pass_rate_orig - pass_rate_twin``.

Perturbation strategy (deterministic, no LLM in the perturbation loop):

  * SYNONYM swap on content words via the PaCoST built-in lexicon at
    :mod:`lab.eval.contamination`.
  * REORDER clauses around sentence-terminal punctuation, deterministic
    from ``sha256(task_id + global_seed)``.
  * SYNONYM then REORDER, composed; clauses are at sentence boundaries
    so the GAIA "Final answer" expected remains exactly the same
    string.

The PaCoST harness CLI in :mod:`lab.eval.contamination` covers the
suite-agnostic paired-bootstrap test; this script wires GAIA-specific
loading + scoring + emits the signal on stdout for the smoke probe.

Usage:

  uv run python scripts/gaia_perturbed_twin.py --model kimi-k2.6-cloud --n 10        # smoke
  uv run python scripts/gaia_perturbed_twin.py --model kimi-k2.6-cloud --n 200       # full (per EXP-038 §contamination_amendment_2026_06_17)

A smoke run verifies the pipeline + LiteLLM lane. The full 200-task
probe is the EXP-038 dispatch gate (combined with the 200 SWE-bench
probe ⇒ n=400 stratified).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx

from lab.core._jobs_shim import Job
from lab.core.settings import get_settings
from lab.eval.contamination import (
    PerturbStrategy,
    perturb_item,
)
from lab.platform.litellm_client import lab_completion

# Suite-agnostic deterministic perturbation salt. Match BFCL pattern
# (script defines a salt; combined with task slug to derive a stable
# seed per-task so the perturbation is byte-identical across runs).
DEFAULT_SALT = "gaia-twin-2026-06-18"

LITELLM_URL = os.environ.get("LAB_LITELLM_URL", get_settings().litellm_url)


@dataclass
class GaiaTwin:
    """Pair of (orig_input, perturbed_input) for one GAIA task."""

    slug: str
    level: str
    orig_input: str
    perturbed_input: str
    expected_answer: str
    perturb_recipe: tuple[str, ...]


def _task_seed(slug: str, salt: str) -> int:
    """Derive a deterministic int seed from ``salt + slug`` (SHA-256)."""
    h = hashlib.sha256(f"{salt}::{slug}".encode()).digest()
    return int.from_bytes(h[:8], "big") & 0x7FFF_FFFF


def make_twin(item: dict[str, Any], *, salt: str = DEFAULT_SALT) -> GaiaTwin:
    """Build a deterministic perturbed twin of one GAIA task.

    The perturbation composes :class:`PerturbStrategy.SYNONYM` followed
    by :class:`PerturbStrategy.REORDER` so the surface form is shifted
    on two independent axes while the question's expected Final answer
    is unchanged. Determinism comes from the SHA-derived seed; same
    slug + salt ⇒ same perturbed string forever.
    """
    slug = str(item.get("slug", ""))
    seed = _task_seed(slug, salt)
    after_syn = perturb_item(item, PerturbStrategy.SYNONYM, seed=seed)
    after_reorder = perturb_item(after_syn, PerturbStrategy.REORDER, seed=seed)
    rubric = item.get("rubric") or {}
    return GaiaTwin(
        slug=slug,
        level=str(rubric.get("level") or item.get("category") or "?"),
        orig_input=str(item.get("input", "")),
        perturbed_input=str(after_reorder["input"]),
        expected_answer=str(rubric.get("expected_answer") or ""),
        perturb_recipe=("synonym", "reorder"),
    )


def _read_litellm_key() -> str:
    from lab.core.settings import get_settings

    p = get_settings().services_root / "litellm-master-key"
    if p.exists():
        return p.read_text().strip()
    return os.environ.get("LITELLM_MASTER_KEY", "dummy")


_GAIA_SYSTEM = (
    "You are a careful problem-solver. Read the question and output ONLY "
    "the Final answer on the last line, prefixed exactly with "
    "'Final answer:'. No commentary, no working — just the final answer."
)


def call_model(
    *,
    model: str,
    prompt: str,
    timeout_sec: float = 90.0,
) -> str:
    """Single-turn answer; returns the assistant's content string."""
    data = lab_completion(
        model=model,
        messages=[
            {"role": "system", "content": _GAIA_SYSTEM},
            {"role": "user", "content": prompt},
        ],
        actor="gaia-perturbed-twin",
        purpose="contamination-check",
        temperature=0.0,
        max_tokens=512,
        timeout_sec=int(timeout_sec),
        url=LITELLM_URL,
        api_key=_read_litellm_key(),
    )
    msg = data["choices"][0]["message"]
    return str(msg.get("content") or "")


def _extract_final_answer(text: str) -> str:
    """Strip the model's chatter and return the post-'Final answer:' tail.

    Soft-fallback: if no 'Final answer:' line, return the last non-empty
    line (matches the GAIA grader's lenient pass on bare answers).
    """
    lower = text.lower()
    if "final answer:" in lower:
        idx = lower.rindex("final answer:")
        return text[idx + len("final answer:") :].strip().splitlines()[0].strip()
    for line in reversed(text.strip().splitlines()):
        if line.strip():
            return line.strip()
    return ""


def _exact_match(predicted: str, expected: str) -> bool:
    """GAIA-style exact-match: case-insensitive, whitespace-normalized."""
    if not expected:
        return False
    p = " ".join(predicted.lower().split())
    e = " ".join(expected.lower().split())
    return p == e or e in p


def _stratified_sample(items: list[dict[str, Any]], n: int) -> list[dict[str, Any]]:
    """Round-robin sample of ``n`` items stratified by ``rubric.level``.

    Mirrors the bfcl_perturbed_twin._sample_tasks(stratify=True) pattern.
    Deterministic (no RNG): sort by slug within each level, take from
    each level in round-robin order until ``n`` is hit.
    """
    by_level: dict[str, list[dict[str, Any]]] = {}
    for it in items:
        rubric = it.get("rubric") or {}
        lvl = str(rubric.get("level") or it.get("category") or "?")
        by_level.setdefault(lvl, []).append(it)
    for lvl in by_level:
        by_level[lvl].sort(key=lambda x: str(x.get("slug", "")))
    levels = sorted(by_level)
    sampled: list[dict[str, Any]] = []
    i = 0
    while len(sampled) < n and any(by_level[lvl] for lvl in levels):
        lvl = levels[i % len(levels)]
        if by_level[lvl]:
            sampled.append(by_level[lvl].pop(0))
        i += 1
    return sampled[:n]


def _load_suite_db(suite: str) -> list[dict[str, Any]]:
    """Load GAIA-lite from Postgres via the lab tasks registry."""
    from lab.tasks.registry import get_tasks

    items: list[dict[str, Any]] = []
    for row in get_tasks(suite):
        payload = row.get("payload") or {}
        items.append(
            {
                "suite": row.get("suite"),
                "slug": row.get("slug"),
                "category": row.get("category"),
                "input": payload.get("input", ""),
                "rubric": payload.get("rubric") or {},
            }
        )
    return items


def run_arm(
    items: list[dict[str, Any]],
    *,
    model: str,
    salt: str,
    bar_advance: Any,
    log_fn: Any,
) -> tuple[int, int, list[dict[str, Any]]]:
    """Run both arms (orig + perturbed twin), return (orig_pass, twin_pass, rows)."""
    orig_pass = 0
    twin_pass = 0
    rows: list[dict[str, Any]] = []
    for i, item in enumerate(items):
        twin = make_twin(item, salt=salt)

        # Original arm
        try:
            orig_out = call_model(model=model, prompt=twin.orig_input)
            orig_ans = _extract_final_answer(orig_out)
            orig_ok = _exact_match(orig_ans, twin.expected_answer)
        except (httpx.RequestError, httpx.HTTPStatusError) as e:
            orig_ok = False
            log_fn(f"[{i + 1}] {twin.slug} orig error: {e}")

        # Twin arm
        try:
            twin_out = call_model(model=model, prompt=twin.perturbed_input)
            twin_ans = _extract_final_answer(twin_out)
            twin_ok = _exact_match(twin_ans, twin.expected_answer)
        except (httpx.RequestError, httpx.HTTPStatusError) as e:
            twin_ok = False
            log_fn(f"[{i + 1}] {twin.slug} twin error: {e}")

        orig_pass += int(orig_ok)
        twin_pass += int(twin_ok)
        rows.append(
            {
                "slug": twin.slug,
                "level": twin.level,
                "orig_pass": orig_ok,
                "twin_pass": twin_ok,
                "perturb_recipe": list(twin.perturb_recipe),
            }
        )
        bar_advance(1)
        log_fn(f"[{i + 1}/{len(items)}] {twin.slug} orig={orig_ok} twin={twin_ok}")
    return orig_pass, twin_pass, rows


def main(argv: Iterable[str] | None = None) -> int:
    p = argparse.ArgumentParser(
        description="GAIA-lite perturbed-twin contamination probe (EXP-038)."
    )
    p.add_argument("--model", required=True, help="LiteLLM model name")
    p.add_argument(
        "--suite",
        default="gaia-lite-v0.1",
        help="Task suite slug to load (default: gaia-lite-v0.1)",
    )
    p.add_argument(
        "--n",
        type=int,
        default=10,
        help=(
            "Number of GAIA tasks to probe (default 10 = smoke). EXP-038 "
            "dispatch gate is n=200; this script defaults to a smoke size "
            "so a typo doesn't burn the dispatch budget."
        ),
    )
    p.add_argument(
        "--salt",
        default=DEFAULT_SALT,
        help="Perturbation salt (default tagged to EXP-038 dispatch prep).",
    )
    p.add_argument("--out", type=Path, default=None, help="Optional JSON output path")
    args = p.parse_args(list(argv) if argv is not None else None)

    items = _load_suite_db(args.suite)
    if not items:
        print(
            f"ERROR: suite {args.suite!r} has no tasks in the lab DB. "
            f"Load it first via `lab tasks load docs/exp/_data/{args.suite}.yaml`.",
            file=sys.stderr,
        )
        return 2
    sampled = _stratified_sample(items, args.n)
    print(
        f"Loaded {len(items)} GAIA tasks from suite {args.suite!r}; "
        f"sampling {len(sampled)} (stratified by level) for probe."
    )
    print(f"Model: {args.model}")

    with Job(f"gaia-twin {args.model} n={len(sampled)}") as job:
        bar_obj = job.bar("tasks", total=len(sampled))
        orig_pass, twin_pass, rows = run_arm(
            sampled,
            model=args.model,
            salt=args.salt,
            bar_advance=bar_obj.advance,
            log_fn=job.log,
        )

    n = len(sampled)
    orig_rate = orig_pass / n if n else 0.0
    twin_rate = twin_pass / n if n else 0.0
    gap = orig_rate - twin_rate

    result = {
        "model": args.model,
        "suite": args.suite,
        "salt": args.salt,
        "n": n,
        "orig_pass": orig_pass,
        "twin_pass": twin_pass,
        "orig_pass_rate": orig_rate,
        "twin_pass_rate": twin_rate,
        "gap_pp": round(gap * 100, 1),
        "perturb_recipe": ["synonym", "reorder"],
        "rows": rows,
    }
    print(json.dumps({k: v for k, v in result.items() if k != "rows"}, indent=2))

    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(result, indent=2))
        print(f"Wrote {args.out}")

    # EXP-038 amendment ceiling is |Δ| <= 0.05 absolute.
    if abs(gap) >= 0.10:
        print(
            f"\n[CONTAMINATION-FLAG] |gap| {abs(gap) * 100:+.1f}pp >= 10pp — distribution memorization likely; EXP-038 importance capped at 5 if this holds at n=200"
        )
    elif abs(gap) >= 0.05:
        print(
            f"\n[CONTAMINATION-MAYBE] |gap| {abs(gap) * 100:+.1f}pp in [5,10) — soft signal; full n=200 probe needed before EXP-038 dispatch"
        )
    else:
        print(
            f"\n[CONTAMINATION-CLEAN] |gap| {abs(gap) * 100:+.1f}pp < 5pp — EXP-038 contamination ceiling met (this run; final probe is n=200)"
        )

    return 0


if __name__ == "__main__":
    sys.exit(main())
