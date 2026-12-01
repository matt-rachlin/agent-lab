# EXP_PERSISTENCE_EXEMPT  # TODO 2026-06-20: migrate to lab.platform.exp_persistence.ExpRun
# LABJOBS_EXEMPT: legacy script — finding shipped, not re-running.
"""EXP-038 full n=400 contamination probe orchestrator.

Composes the GAIA-lite and SWE-bench-Verified perturbed-twin probes
(scripts/gaia_perturbed_twin.py + scripts/swe_bench_perturbed_twin.py)
into the n=400 dispatch-gating run mandated by ADR-004's 2026-06-17
contamination amendment for EXP-038.

Sizing strategy (per EXP-038 pre-reg):

  * 200 GAIA pairs + 200 SWE-bench pairs = 400 total.
  * Each suite has 50 vendored tasks, so we need 4 distinct perturbed
    twins per task. The scripts/* twin builders are deterministic on
    ``salt + slug``, so we vary the salt across 4 rounds. Salts are
    drawn from ``numpy.random.default_rng(20260619)`` for reproducibility.
  * Stratification: GAIA round-robin by ``rubric.level`` (L1/L2/L3),
    SWE round-robin by ``rubric.repo``. Both already implemented by the
    suite-specific twin scripts; we just walk all 50 tasks per round so
    every stratum is fully represented 4 times.

Concurrency: 4 parallel pair-level workers (Ollama Cloud Pro single-model
ceiling, per ~/lab/CLAUDE.md memory). Each worker calls model(orig) and
model(twin) sequentially within its own slot to keep paired-bootstrap
semantics intact.

Verdict: joint ``|orig - perturbed|`` pass-rate gap across all 400 pairs
must be ``<= 0.05`` absolute. PASS clears EXP-038 for sweep dispatch.
"""

from __future__ import annotations

import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from pathlib import Path

import numpy as np

# Reuse the wired primitives from the suite-specific twin scripts.
sys.path.insert(0, str(Path(__file__).resolve().parent))
from gaia_perturbed_twin import (  # type: ignore[import-not-found]
    _exact_match,
    _extract_final_answer,
)
from gaia_perturbed_twin import (
    _load_suite_db as _load_gaia,
)
from gaia_perturbed_twin import (
    _stratified_sample as _strat_gaia,
)
from gaia_perturbed_twin import (
    call_model as call_gaia,
)
from gaia_perturbed_twin import (
    make_twin as make_gaia_twin,
)
from swe_bench_perturbed_twin import (  # type: ignore[import-not-found]
    _load_suite_db as _load_swe,
)
from swe_bench_perturbed_twin import (
    _score_prose_match,
)
from swe_bench_perturbed_twin import (
    _stratified_sample as _strat_swe,
)
from swe_bench_perturbed_twin import (
    call_model as call_swe,
)
from swe_bench_perturbed_twin import (
    make_twin as make_swe_twin,
)

MODEL = "kimi-k2.6-cloud"
GAIA_SUITE = "gaia-lite-v0.1"
SWE_SUITE = "swe-bench-verified-v1.0"
GLOBAL_SEED = 20260619
N_PER_SUITE = 200
ROUNDS_PER_SUITE = 4  # 4 * 50 vendored = 200
MAX_WORKERS = 4
OUT_DIR = Path("analysis/exp-038")
OUT_JSON = OUT_DIR / "contam-n400-kimi-k2.6.json"
OUT_MD = OUT_DIR / "contam-n400-kimi-k2.6.md"


@dataclass
class PairResult:
    suite: str
    slug: str
    stratum: str
    round_idx: int
    salt: str
    orig_pass: bool
    twin_pass: bool
    error: str | None = None


def _derive_salts(rng: np.random.Generator, n: int) -> list[str]:
    """Derive ``n`` deterministic salts from a numpy Generator."""
    salts: list[str] = []
    for _ in range(n):
        raw = int(rng.integers(0, 2**31 - 1))
        salts.append(f"exp038-n400-{raw:010d}")
    return salts


def _score_gaia_pair(item: dict, salt: str) -> tuple[bool, bool, str | None]:
    """Score one GAIA pair (orig, twin) — caller injects salt."""
    twin = make_gaia_twin(item, salt=salt)
    err: str | None = None
    try:
        orig_out = call_gaia(model=MODEL, prompt=twin.orig_input)
        orig_ok = _exact_match(_extract_final_answer(orig_out), twin.expected_answer)
    except Exception as e:
        orig_ok = False
        err = f"orig:{type(e).__name__}:{e}"
    try:
        twin_out = call_gaia(model=MODEL, prompt=twin.perturbed_input)
        twin_ok = _exact_match(_extract_final_answer(twin_out), twin.expected_answer)
    except Exception as e:
        twin_ok = False
        err = (err + " | " if err else "") + f"twin:{type(e).__name__}:{e}"
    return orig_ok, twin_ok, err


def _score_swe_pair(item: dict, salt: str) -> tuple[bool, bool, str | None]:
    """Score one SWE pair (orig, twin) — caller injects salt. Uses prose-match."""
    twin = make_swe_twin(item, salt=salt)
    err: str | None = None
    try:
        orig_out = call_swe(model=MODEL, prompt=twin.orig_input)
        orig_ok = _score_prose_match(item, orig_out)
    except Exception as e:
        orig_ok = False
        err = f"orig:{type(e).__name__}:{e}"
    twin_item = dict(item)
    twin_item["input"] = twin.perturbed_input
    try:
        twin_out = call_swe(model=MODEL, prompt=twin.perturbed_input)
        twin_ok = _score_prose_match(twin_item, twin_out)
    except Exception as e:
        twin_ok = False
        err = (err + " | " if err else "") + f"twin:{type(e).__name__}:{e}"
    return orig_ok, twin_ok, err


def _build_jobs(
    items: list[dict],
    suite: str,
    salts: list[str],
    *,
    stratum_key: str,
) -> list[tuple[str, dict, int, str, str]]:
    """Build (suite, item, round_idx, salt, stratum) jobs for all rounds."""
    jobs: list[tuple[str, dict, int, str, str]] = []
    for round_idx, salt in enumerate(salts):
        for item in items:
            rubric = item.get("rubric") or {}
            stratum = str(rubric.get(stratum_key) or item.get("category") or "?")
            jobs.append((suite, item, round_idx, salt, stratum))
    return jobs


def _run_one(job: tuple[str, dict, int, str, str]) -> PairResult:
    suite, item, round_idx, salt, stratum = job
    slug = str(item.get("slug", ""))
    if suite == GAIA_SUITE:
        orig_ok, twin_ok, err = _score_gaia_pair(item, salt)
    else:
        orig_ok, twin_ok, err = _score_swe_pair(item, salt)
    return PairResult(
        suite=suite,
        slug=slug,
        stratum=stratum,
        round_idx=round_idx,
        salt=salt,
        orig_pass=orig_ok,
        twin_pass=twin_ok,
        error=err,
    )


def _aggregate(results: list[PairResult]) -> dict:
    by_suite: dict[str, list[PairResult]] = {}
    for r in results:
        by_suite.setdefault(r.suite, []).append(r)
    suite_summary: dict[str, dict] = {}
    for suite, rs in by_suite.items():
        n = len(rs)
        op = sum(1 for r in rs if r.orig_pass)
        tp = sum(1 for r in rs if r.twin_pass)
        err = sum(1 for r in rs if r.error)
        orig_rate = op / n if n else 0.0
        twin_rate = tp / n if n else 0.0
        gap = orig_rate - twin_rate
        # Per-stratum
        strata: dict[str, dict] = {}
        for r in rs:
            s = strata.setdefault(r.stratum, {"n": 0, "orig": 0, "twin": 0})
            s["n"] += 1
            s["orig"] += int(r.orig_pass)
            s["twin"] += int(r.twin_pass)
        for s in strata.values():
            s["orig_rate"] = s["orig"] / s["n"] if s["n"] else 0.0
            s["twin_rate"] = s["twin"] / s["n"] if s["n"] else 0.0
            s["gap"] = s["orig_rate"] - s["twin_rate"]
        suite_summary[suite] = {
            "n": n,
            "orig_pass": op,
            "twin_pass": tp,
            "errors": err,
            "orig_pass_rate": orig_rate,
            "twin_pass_rate": twin_rate,
            "delta": gap,
            "abs_delta": abs(gap),
            "strata": strata,
        }
    # Joint
    total = len(results)
    op_total = sum(1 for r in results if r.orig_pass)
    tp_total = sum(1 for r in results if r.twin_pass)
    orig_rate = op_total / total if total else 0.0
    twin_rate = tp_total / total if total else 0.0
    joint_delta = orig_rate - twin_rate
    return {
        "n_total": total,
        "joint_orig_pass_rate": orig_rate,
        "joint_twin_pass_rate": twin_rate,
        "joint_delta": joint_delta,
        "joint_abs_delta": abs(joint_delta),
        "per_suite": suite_summary,
    }


def main() -> int:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    print(f"EXP-038 n=400 contamination probe -> model={MODEL}", flush=True)
    rng = np.random.default_rng(GLOBAL_SEED)
    gaia_salts = _derive_salts(rng, ROUNDS_PER_SUITE)
    swe_salts = _derive_salts(rng, ROUNDS_PER_SUITE)
    print(f"  GAIA salts: {gaia_salts}", flush=True)
    print(f"  SWE  salts: {swe_salts}", flush=True)

    # Load suites and pull all 50 tasks each (stratified order from the
    # suite-specific helpers gives deterministic round-robin).
    gaia_items = _strat_gaia(_load_gaia(GAIA_SUITE), 50)
    swe_items = _strat_swe(_load_swe(SWE_SUITE), 50)
    print(f"  GAIA tasks: {len(gaia_items)}  SWE tasks: {len(swe_items)}", flush=True)
    if len(gaia_items) != 50 or len(swe_items) != 50:
        print("ERROR: expected 50 tasks per suite vendored", file=sys.stderr)
        return 2

    jobs = _build_jobs(gaia_items, GAIA_SUITE, gaia_salts, stratum_key="level")
    jobs += _build_jobs(swe_items, SWE_SUITE, swe_salts, stratum_key="repo")
    assert len(jobs) == 400, f"expected 400 jobs, got {len(jobs)}"

    print(f"  Launching {len(jobs)} pair-jobs at concurrency={MAX_WORKERS}", flush=True)
    start = time.time()
    results: list[PairResult] = []
    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as ex:
        futures = {ex.submit(_run_one, job): job for job in jobs}
        done = 0
        for fut in as_completed(futures):
            r = fut.result()
            results.append(r)
            done += 1  # noqa: SIM113
            if done % 20 == 0 or done == len(jobs):
                elapsed = time.time() - start
                rate = done / elapsed if elapsed else 0.0
                eta = (len(jobs) - done) / rate if rate else 0.0
                print(
                    f"  [{done}/{len(jobs)}] elapsed={elapsed:.0f}s eta={eta:.0f}s "
                    f"last={r.suite}/{r.slug}/round={r.round_idx} "
                    f"orig={r.orig_pass} twin={r.twin_pass}"
                    + (f" err={r.error}" if r.error else ""),
                    flush=True,
                )
    wall = time.time() - start
    print(f"  Total wall: {wall:.1f}s", flush=True)

    agg = _aggregate(results)
    joint_abs = agg["joint_abs_delta"]
    verdict = "PASS" if joint_abs <= 0.05 else "FAIL"
    print(f"  Joint |delta| = {joint_abs:.4f}  -> {verdict}", flush=True)

    payload = {
        "exp": "EXP-038",
        "probe": "contamination-n400",
        "model": MODEL,
        "global_seed": GLOBAL_SEED,
        "n_per_suite_target": N_PER_SUITE,
        "rounds_per_suite": ROUNDS_PER_SUITE,
        "concurrency": MAX_WORKERS,
        "ceiling": 0.05,
        "verdict": verdict,
        "wall_seconds": wall,
        "gaia_salts": gaia_salts,
        "swe_salts": swe_salts,
        **agg,
        "rows": [
            {
                "suite": r.suite,
                "slug": r.slug,
                "stratum": r.stratum,
                "round_idx": r.round_idx,
                "salt": r.salt,
                "orig_pass": r.orig_pass,
                "twin_pass": r.twin_pass,
                "error": r.error,
            }
            for r in results
        ],
    }
    OUT_JSON.write_text(json.dumps(payload, indent=2))
    print(f"  Wrote {OUT_JSON}", flush=True)

    # Markdown sibling
    lines = []
    lines.append(f"# EXP-038 — contamination probe (n=400) vs `{MODEL}`")
    lines.append("")
    lines.append(f"- **Verdict:** **{verdict}**")
    lines.append(f"- **Joint |Δ|:** `{joint_abs:.4f}` (ceiling `≤ 0.05`)")
    lines.append(f"- **Joint Δ (orig − perturbed):** `{agg['joint_delta']:+.4f}`")
    lines.append(
        f"- **Joint pass rates:** orig `{agg['joint_orig_pass_rate']:.4f}`  "
        f"perturbed `{agg['joint_twin_pass_rate']:.4f}`"
    )
    lines.append(f"- **n total:** `{agg['n_total']}` ({N_PER_SUITE} GAIA + {N_PER_SUITE} SWE)")
    lines.append(f"- **Wall:** `{wall:.1f}s` at concurrency=`{MAX_WORKERS}`")
    lines.append(f"- **Global seed:** `{GLOBAL_SEED}` (numpy default_rng)")
    lines.append("")
    lines.append("## Per-suite breakdown")
    lines.append("")
    for suite in (GAIA_SUITE, SWE_SUITE):
        s = agg["per_suite"][suite]
        lines.append(f"### `{suite}`")
        lines.append("")
        lines.append(f"- n=`{s['n']}`, errors=`{s['errors']}`")
        lines.append(f"- orig pass rate: `{s['orig_pass_rate']:.4f}` ({s['orig_pass']}/{s['n']})")
        lines.append(
            f"- perturbed pass rate: `{s['twin_pass_rate']:.4f}` ({s['twin_pass']}/{s['n']})"
        )
        lines.append(f"- Δ: `{s['delta']:+.4f}`  |Δ|: `{s['abs_delta']:.4f}`")
        lines.append("")
        lines.append("| Stratum | n | orig rate | perturbed rate | Δ |")
        lines.append("|---|---|---|---|---|")
        for stratum, vals in sorted(s["strata"].items()):
            lines.append(
                f"| `{stratum}` | {vals['n']} | "
                f"{vals['orig_rate']:.4f} | {vals['twin_rate']:.4f} | "
                f"{vals['gap']:+.4f} |"
            )
        lines.append("")
    lines.append("## Sizing strategy")
    lines.append("")
    lines.append(
        f"Only 50 tasks vendored per suite. To reach n={N_PER_SUITE}/suite we run "
        f"each task `{ROUNDS_PER_SUITE}×` with distinct perturbation salts drawn from "
        f"`numpy.random.default_rng({GLOBAL_SEED})`. Twins are deterministic on "
        "`salt + slug`, so each round produces a syntactically distinct twin "
        "while leaving the original arm identical — repeated original calls "
        "expose any stochasticity in the upstream model at `temperature=0.0`."
    )
    lines.append("")
    lines.append("## Scoring lanes")
    lines.append("")
    lines.append(
        "- GAIA — exact-match against `rubric.expected_answer` after stripping "
        "the `Final answer:` tail (matches the smoke probe wiring)."
    )
    lines.append(
        "- SWE — prose-match scorer: model summarizes the issue, we check the "
        "summary mentions the title's key identifier (matches the smoke). The "
        "patch-runner lane is the separate sweep grade, not the contamination "
        "probe."
    )
    lines.append("")
    lines.append(
        f"## Gate\n\nEXP-038 contamination dispatch gate is **{'MET' if verdict == 'PASS' else 'NOT MET'}** "
        f"at the ADR-004 ceiling of `|Δ| ≤ 0.05` absolute on the joint score."
    )
    OUT_MD.write_text("\n".join(lines) + "\n")
    print(f"  Wrote {OUT_MD}", flush=True)
    return 0 if verdict == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
