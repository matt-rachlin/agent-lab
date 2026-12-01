# EXP_PERSISTENCE_EXEMPT  # TODO 2026-06-20: migrate to lab.platform.exp_persistence.ExpRun
# LABJOBS_EXEMPT: batch dataset transform — no per-cell sweep loop.
"""SWE-bench-Verified perturbed-twin contamination check (EXP-038 dep #4).

Implements section-5 perturbed-twin probe (Xu et al. 2024 MMLU-CF;
Dong et al. 2024 PaCoST EMNLP'24) for the EXP-038 driver model against
the ``swe-bench-verified-v1.0`` suite vendored at
``docs/exp/_data/swe-bench-verified-v1.0.yaml``.

Intuition: if the driver model has memorized the SWE-bench statement
distribution rather than learned to read bug reports, a perturbed twin
of the problem statement — same bug semantics, different surface form
— should pass measurably LESS often than the original. The ground
truth is the FAIL_TO_PASS test set, NOT a string match — we only ever
rewrite the *problem statement* the model reads, never the repo or the
test selectors.

Perturbation strategy (deterministic, no LLM in the perturbation loop):

  * Prose outside ```fenced``` code blocks: SYNONYM swap (PaCoST lexicon)
    then REORDER clauses on sentence boundaries.
  * Identifier names quoted in backticks inside prose are left alone —
    they refer to real symbols in the repo and renaming them would
    break the model's ability to grep. Code blocks are also left alone
    for the same reason: a code snippet IS the bug evidence, renaming it
    would change semantics.
  * Determinism via ``sha256(task_slug + global_seed)``.

The PaCoST harness in :mod:`lab.eval.contamination` provides the
suite-agnostic primitives; this script wires SWE-bench specific
loading + per-task scoring via the existing instance grader, and emits
the signal on stdout for the smoke probe.

Scoring lane (smoke vs full):

  * ``--scorer prose-match`` (default for smoke) — model is asked for a
    summary sentence of the bug; we exact-match against a deterministic
    summary derived from the issue title. This is NOT a real SWE-bench
    grader; it validates the *wiring* (load -> perturb -> dispatch ->
    score -> bootstrap) without paying for the patch+test lane.
  * ``--scorer patch-runner`` — wires the real SWE-bench harness (TBD
    in lab-eval; see ADR-026 dispatch dep #5). Use ONLY for the full
    n=200 dispatch-gating probe.

Usage:

  uv run python scripts/swe_bench_perturbed_twin.py --model kimi-k2.6-cloud --n 10        # smoke (prose-match)
  uv run python scripts/swe_bench_perturbed_twin.py --model kimi-k2.6-cloud --n 200 --scorer patch-runner  # full (gate)
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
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

DEFAULT_SALT = "swe-bench-twin-2026-06-18"
LITELLM_URL = os.environ.get("LAB_LITELLM_URL", get_settings().litellm_url)

# Triple-backtick fenced code block matcher; non-greedy across newlines.
_FENCE_RE = re.compile(r"```[\s\S]*?```", re.MULTILINE)
# Inline ``code`` backtick matcher — single backticks, no newline inside.
_INLINE_CODE_RE = re.compile(r"`[^`\n]+`")


@dataclass
class SweTwin:
    """Pair of (orig_statement, perturbed_statement) for one SWE-bench task."""

    slug: str
    repo: str
    instance_id: str
    orig_input: str
    perturbed_input: str
    fail_to_pass: list[str]
    perturb_recipe: tuple[str, ...]


def _task_seed(slug: str, salt: str) -> int:
    h = hashlib.sha256(f"{salt}::{slug}".encode()).digest()
    return int.from_bytes(h[:8], "big") & 0x7FFF_FFFF


def _mask_code(text: str) -> tuple[str, dict[str, str]]:
    """Replace fenced + inline code with opaque placeholders.

    Returns (masked_text, restore_map). The restore_map keys are the
    placeholder tokens; values are the original code spans. We mask
    inline backticks too because they typically wrap symbol names that
    the model needs to be able to grep for verbatim in the repo.
    """
    restore: dict[str, str] = {}
    counter = 0

    def _capture(match: re.Match[str]) -> str:
        nonlocal counter
        token = f"__SWECODE_{counter:04d}__"
        restore[token] = match.group(0)
        counter += 1
        return token

    masked = _FENCE_RE.sub(_capture, text)
    masked = _INLINE_CODE_RE.sub(_capture, masked)
    return masked, restore


def _unmask_code(text: str, restore: dict[str, str]) -> str:
    """Reverse :func:`_mask_code`. Order-insensitive — each token unique."""
    for token, original in restore.items():
        text = text.replace(token, original)
    return text


def make_twin(item: dict[str, Any], *, salt: str = DEFAULT_SALT) -> SweTwin:
    """Build a deterministic perturbed twin of one SWE-bench task.

    Pipeline:
      1. Mask all code blocks (fenced + inline) with opaque tokens.
      2. SYNONYM swap on remaining prose via PaCoST lexicon.
      3. REORDER clauses on sentence boundaries.
      4. Unmask code blocks — they are byte-identical to the original.

    Result: the model still sees the same code, same symbol names, same
    test names; only the surrounding prose is perturbed.
    """
    slug = str(item.get("slug", ""))
    seed = _task_seed(slug, salt)
    orig_text = str(item.get("input", ""))

    masked, restore = _mask_code(orig_text)
    masked_item = {"input": masked}
    after_syn = perturb_item(masked_item, PerturbStrategy.SYNONYM, seed=seed)
    after_reorder = perturb_item(after_syn, PerturbStrategy.REORDER, seed=seed)
    perturbed = _unmask_code(str(after_reorder["input"]), restore)

    rubric = item.get("rubric") or {}
    tests = rubric.get("tests") or {}
    return SweTwin(
        slug=slug,
        repo=str(rubric.get("repo") or ""),
        instance_id=str(rubric.get("instance_id") or slug),
        orig_input=orig_text,
        perturbed_input=perturbed,
        fail_to_pass=list(tests.get("FAIL_TO_PASS") or []),
        perturb_recipe=("mask-code", "synonym", "reorder", "unmask-code"),
    )


def _read_litellm_key() -> str:
    from lab.core.settings import get_settings

    p = get_settings().services_root / "litellm-master-key"
    if p.exists():
        return p.read_text().strip()
    return os.environ.get("LITELLM_MASTER_KEY", "dummy")


_SWE_SUMMARY_SYSTEM = (
    "You are a code-review assistant. Given a GitHub issue body, output "
    "ONE short sentence summarizing the bug. Output the sentence only — "
    "no preamble, no quotes, no commentary."
)


def call_model(
    *,
    model: str,
    prompt: str,
    system: str = _SWE_SUMMARY_SYSTEM,
    timeout_sec: float = 90.0,
) -> str:
    """Single-turn answer; returns the assistant's content string."""
    data = lab_completion(
        model=model,
        messages=[
            {"role": "system", "content": system},
            {"role": "user", "content": prompt},
        ],
        actor="swe-bench-perturbed-twin",
        purpose="contamination-check",
        temperature=0.0,
        max_tokens=256,
        timeout_sec=int(timeout_sec),
        url=LITELLM_URL,
        api_key=_read_litellm_key(),
    )
    msg = data["choices"][0]["message"]
    return str(msg.get("content") or "")


# ---------------------------------------------------------------------
# Scorer lanes


def _prose_match_summary(item: dict[str, Any]) -> str:
    """Derive a deterministic summary keyword from the issue's first line.

    Used by the prose-match scorer: we don't have a published gold
    summary, so we proxy "does the model still see the bug" by checking
    that the model's summary mentions the title's key technical noun.
    """
    text = str(item.get("input", ""))
    first_line = text.strip().splitlines()[0] if text.strip() else ""
    # Heuristic: backtick'd identifier from the title is usually the
    # function/class at fault.
    m = re.search(r"`([A-Za-z_][A-Za-z0-9_.]+)`", first_line)
    if m:
        return m.group(1).lower()
    # Fallback: longest word ≥6 chars in the title.
    words = sorted(
        (w for w in re.findall(r"[A-Za-z_]{6,}", first_line)),
        key=len,
        reverse=True,
    )
    return words[0].lower() if words else first_line.lower()


def _score_prose_match(item: dict[str, Any], model_output: str) -> bool:
    """True iff the model's summary mentions the title's key identifier.

    Lenient by design — the prose-match lane validates wiring, not
    SWE-bench resolution. The patch-runner lane is the dispatch gate.
    """
    needle = _prose_match_summary(item)
    if not needle:
        return False
    return needle in model_output.lower()


def _score_patch_runner(item: dict[str, Any], model_output: str) -> bool:
    """Real SWE-bench patch+test scorer. NOT WIRED for smoke prep.

    Raises NotImplementedError so a misconfigured smoke can't silently
    fall through to a synthetic pass-rate. The dispatch-gating n=200
    probe will land this lane behind a separate ticket alongside
    ADR-026 #5 (full contamination probe results).
    """
    raise NotImplementedError(
        "patch-runner scorer not wired in this script; use --scorer "
        "prose-match for smoke. The patch-runner lane is the EXP-038 "
        "dispatch-gating probe and lives in lab-eval (TBD)."
    )


# ---------------------------------------------------------------------
# Suite loading


def _stratified_sample(items: list[dict[str, Any]], n: int) -> list[dict[str, Any]]:
    """Round-robin sample stratified by ``rubric.repo`` (deterministic)."""
    by_repo: dict[str, list[dict[str, Any]]] = {}
    for it in items:
        rubric = it.get("rubric") or {}
        repo = str(rubric.get("repo") or it.get("category") or "?")
        by_repo.setdefault(repo, []).append(it)
    for repo in by_repo:
        by_repo[repo].sort(key=lambda x: str(x.get("slug", "")))
    repos = sorted(by_repo)
    sampled: list[dict[str, Any]] = []
    i = 0
    while len(sampled) < n and any(by_repo[r] for r in repos):
        r = repos[i % len(repos)]
        if by_repo[r]:
            sampled.append(by_repo[r].pop(0))
        i += 1
    return sampled[:n]


def _load_suite_db(suite: str) -> list[dict[str, Any]]:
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
    scorer: str,
    bar_advance: Any,
    log_fn: Any,
) -> tuple[int, int, list[dict[str, Any]]]:
    score_fn = _score_prose_match if scorer == "prose-match" else _score_patch_runner
    orig_pass = 0
    twin_pass = 0
    rows: list[dict[str, Any]] = []
    for i, item in enumerate(items):
        twin = make_twin(item, salt=salt)
        twin_item = dict(item)
        twin_item["input"] = twin.perturbed_input

        try:
            orig_out = call_model(model=model, prompt=twin.orig_input)
            orig_ok = score_fn(item, orig_out)
        except (httpx.RequestError, httpx.HTTPStatusError) as e:
            orig_ok = False
            log_fn(f"[{i + 1}] {twin.slug} orig error: {e}")

        try:
            twin_out = call_model(model=model, prompt=twin.perturbed_input)
            twin_ok = score_fn(twin_item, twin_out)
        except (httpx.RequestError, httpx.HTTPStatusError) as e:
            twin_ok = False
            log_fn(f"[{i + 1}] {twin.slug} twin error: {e}")

        orig_pass += int(orig_ok)
        twin_pass += int(twin_ok)
        rows.append(
            {
                "slug": twin.slug,
                "repo": twin.repo,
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
        description="SWE-bench-Verified perturbed-twin contamination probe (EXP-038)."
    )
    p.add_argument("--model", required=True, help="LiteLLM model name")
    p.add_argument(
        "--suite",
        default="swe-bench-verified-v1.0",
        help="Task suite slug to load (default: swe-bench-verified-v1.0)",
    )
    p.add_argument(
        "--n",
        type=int,
        default=10,
        help="Number of SWE-bench tasks to probe (default 10 = smoke).",
    )
    p.add_argument(
        "--salt",
        default=DEFAULT_SALT,
        help="Perturbation salt (default tagged to EXP-038 dispatch prep).",
    )
    p.add_argument(
        "--scorer",
        choices=["prose-match", "patch-runner"],
        default="prose-match",
        help=(
            "Scorer lane. 'prose-match' validates wiring without the patch "
            "runner. 'patch-runner' is the dispatch-gating lane (NOT WIRED)."
        ),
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
        f"Loaded {len(items)} SWE-bench tasks from suite {args.suite!r}; "
        f"sampling {len(sampled)} (stratified by repo) for probe."
    )
    print(f"Model: {args.model} | Scorer: {args.scorer}")

    with Job(f"swe-twin {args.model} n={len(sampled)}") as job:
        bar_obj = job.bar("tasks", total=len(sampled))
        orig_pass, twin_pass, rows = run_arm(
            sampled,
            model=args.model,
            salt=args.salt,
            scorer=args.scorer,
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
        "scorer": args.scorer,
        "n": n,
        "orig_pass": orig_pass,
        "twin_pass": twin_pass,
        "orig_pass_rate": orig_rate,
        "twin_pass_rate": twin_rate,
        "gap_pp": round(gap * 100, 1),
        "perturb_recipe": ["mask-code", "synonym", "reorder", "unmask-code"],
        "rows": rows,
    }
    print(json.dumps({k: v for k, v in result.items() if k != "rows"}, indent=2))

    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(result, indent=2))
        print(f"Wrote {args.out}")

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
            f"\n[CONTAMINATION-CLEAN] |gap| {abs(gap) * 100:+.1f}pp < 5pp — EXP-038 contamination ceiling met (this run; final probe is n=200 via patch-runner)"
        )

    return 0


if __name__ == "__main__":
    sys.exit(main())
