# CONTAINER_SPEC: conf/agents/text-only-litellm-with-lab.yaml
"""EXP-067 driver — SWE-bench Verified slice, harness-tax for coder + agentless.

Measures, on REAL SWE-bench Verified instances (not the EXP-065 toy task),
each body's resolve-rate through its production model, so it can be compared to
that model's public leaderboard figure. The delta is the "harness tax":
model-limited (tax ~0) vs harness-limited (tax large) — the actionable
distinction the toy task could not give.

Pre-reg: docs/exp/EXP-067-swe-bench-verified-harness-tax.md.

REUSE, don't rebuild:
  - grader: lab.eval.external.swe_bench.grade_patch — the lab-native
    clone->apply->install->FAIL_TO_PASS->PASS_TO_PASS harness (runs entirely
    inside the podman sandbox; host repo cache at repo_cache_dir).
  - task loader: load_swe_bench_task_from_yaml over the 50 vendored instances.
  - bodies: coder.code(...) -> {"patch"}, agentless(...) -> result.chosen_patch.
  - stats: lab.analyze.stats.{pass_at_1, pass_caret_k, bootstrap_ci}.
  - persistence/versioning: ExpRun + resolve_version_tag (ADR-056).

SMOKE GATE (run this FIRST): grade_patch has never been exercised on a real
external Verified repo (EXP-041 used the mini local grader). `--grader-smoke`
proves clone+install+baseline-test on ONE instance with NO body — an empty
patch that should NOT apply, so we observe the harness clone+install+run the
FAIL_TO_PASS selectors and see them FAIL at base_commit (bug present). If
install of a real repo fails in the minimal image, that is EXP-067's first
finding and the N=8 run stays gated until the harness is fixed.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

_REPO = Path("/data/lab/code")
for _pkg in sorted((_REPO / "packages").iterdir()):
    _src = _pkg / "src"
    if _src.is_dir():
        sys.path.insert(0, str(_src))

from lab.analyze.stats import bootstrap_ci, pass_at_1, pass_caret_k  # noqa: E402
from lab.bodies.agentless.body import AgentlessConfig, agentless  # noqa: E402
from lab.bodies.coder.body import code as coder_code  # noqa: E402
from lab.eval.external.swe_bench import (  # noqa: E402
    SWEBenchTask,
    grade_patch,
    load_swe_bench_task_from_yaml,
)
from lab.platform.body_versioning import resolve_version_tag  # noqa: E402
from lab.platform.exp_persistence import ExpRun  # noqa: E402
from lab.platform.labjobs import Job  # noqa: E402

# ---------------------------------------------------------------------------
# Frozen pre-registered configuration (binds at commit — ADR-004)
# ---------------------------------------------------------------------------

SUITE_YAML = _REPO / "docs" / "exp" / "_data" / "swe-bench-verified-v1.0.yaml"
REPO_CACHE = Path("/tmp/swe-bench-cache")
CHECKOUT_ROOT = _REPO / "analysis" / "exp-067" / "checkouts"

#: The frozen 12-instance slice — one per vendored library, F2P <= 2, favouring
#: fast pure-python installs so the harness tax (not install flakiness) is what
#: we measure. Stratified across all 12 repos present in the suite.
SLICE_SLUGS: list[str] = [
    "psf-requests-1142",  # requests   <15m  (smoke lead — tiny install)
    "pallets-flask-5014",  # flask      <15m
    "sympy-sympy-12096",  # sympy      <15m
    "pytest-dev-pytest-5262",  # pytest     <15m
    "sphinx-doc-sphinx-10435",  # sphinx     <15m
    "pylint-dev-pylint-4970",  # pylint     <15m
    "scikit-learn-scikit-learn-11310",  # sklearn    <15m
    "pydata-xarray-3095",  # xarray     15m-1h
    "matplotlib-matplotlib-13989",  # matplotlib <15m
    "astropy-astropy-13453",  # astropy    15m-1h
    "mwaskom-seaborn-3069",  # seaborn    15m-1h
    "django-django-10914",  # django     <15m
]

SMOKE_SLUG = SLICE_SLUGS[0]

#: Body -> (production model, top-level callable path for version tagging).
ARM_MODEL = {"coder": "qwen3-coder-30b", "agentless": "devstral-24b"}
GRADE_TIMEOUT_SEC = 900  # 15 min wall cap per grade (clone+install+test)


# ---------------------------------------------------------------------------
# Host-side read checkout (the body needs real files to localize/repair;
# grade_patch does its OWN independent clone+install for scoring)
# ---------------------------------------------------------------------------


def _host_checkout(task: SWEBenchTask) -> Path:
    """Shallow-fetch ``task.repo@base_commit`` into a per-repo cache dir and
    hard-reset it clean. Cached across seeds/arms; cleaned each call. Returns
    the checkout path the body reads. Network egress required (github)."""
    dest = CHECKOUT_ROOT / task.slug
    dest.mkdir(parents=True, exist_ok=True)
    url = f"https://github.com/{task.repo}.git"

    def _git(*args: str, timeout: int = 300) -> subprocess.CompletedProcess[bytes]:
        return subprocess.run(
            ["git", "-C", str(dest), *args], capture_output=True, timeout=timeout, check=False
        )

    if not (dest / ".git").is_dir():
        _git("init", "-q")
        _git("remote", "add", "origin", url)
    # Fetch the exact commit shallowly (idempotent; skip if already present).
    have = _git("cat-file", "-e", f"{task.base_commit}^{{commit}}").returncode == 0
    if not have:
        _git("fetch", "--depth", "1", "origin", task.base_commit, timeout=600)
    _git("reset", "--hard", task.base_commit)
    _git("clean", "-fdq")
    return dest


# ---------------------------------------------------------------------------
# Arms: body -> candidate patch (grading is external, via grade_patch)
# ---------------------------------------------------------------------------


def _run_coder(task: SWEBenchTask, seed: int) -> str:
    del seed  # sampling varies LLM-side; coder has no seed knob
    out = coder_code(
        task=task.problem_statement,
        repo_root=str(_host_checkout(task)),
        model=ARM_MODEL["coder"],
        max_tool_calls=16,
        timeout=180,
    )
    return str(out.get("patch") or "")


def _run_agentless(task: SWEBenchTask, seed: int) -> str:
    del seed
    # run_tests=False: agentless localizes+repairs and returns its best patch;
    # grade_patch is the single scoring authority (avoids a double install and
    # keeps the harness comparison clean). Its own validate loop is out of scope.
    cfg = AgentlessConfig(
        max_repair_attempts=3, run_tests=False, use_pagerank=True, model=ARM_MODEL["agentless"]
    )
    result = agentless(
        repo_root=str(_host_checkout(task)), issue=task.problem_statement, config=cfg
    )
    return str(result.chosen_patch or "")


_ARMS = {"coder": _run_coder, "agentless": _run_agentless}


# ---------------------------------------------------------------------------
# Grader smoke — prove clone+install+test on ONE real repo, no body
# ---------------------------------------------------------------------------


def _noop_patch(task: SWEBenchTask) -> str:
    """A valid unified diff that APPLIES cleanly but changes no behaviour —
    a trailing comment on a file guaranteed to exist. Generated via git off a
    host checkout so the hunk headers/context are always correct. Lets the
    smoke exercise clone+install+FAIL_TO_PASS+PASS_TO_PASS end-to-end without a
    gold patch (none are vendored): F2P should still FAIL (bug present), P2P
    should PASS (no-op breaks nothing)."""
    dest = _host_checkout(task)
    target = next(
        (c for c in ("setup.py", "setup.cfg", "README.rst", "README.md") if (dest / c).is_file()),
        None,
    )
    if target is None:
        return ""
    (dest / target).open("a", encoding="utf-8").write("\n# swe-bench-grader smoke no-op\n")
    diff = subprocess.run(
        ["git", "-C", str(dest), "diff"], capture_output=True, timeout=30, check=False
    ).stdout.decode("utf-8", "replace")
    subprocess.run(
        ["git", "-C", str(dest), "checkout", "--", target], capture_output=True, check=False
    )
    return diff


def _grader_smoke(slug: str) -> int:
    task = load_swe_bench_task_from_yaml(slug, SUITE_YAML)
    print(
        f"[smoke] {slug}: repo={task.repo}@{task.base_commit[:10]} "
        f"F2P={len(task.fail_to_pass)} P2P={len(task.pass_to_pass)}",
        flush=True,
    )
    patch = _noop_patch(task)
    print(
        f"[smoke] no-op patch len={len(patch)} — expect clone+install to RUN, "
        "F2P fail@base, P2P pass.",
        flush=True,
    )
    t0 = time.monotonic()
    res = grade_patch(
        task=task, patch=patch, repo_cache_dir=REPO_CACHE, timeout_sec=GRADE_TIMEOUT_SEC
    )
    dt = time.monotonic() - t0
    print(
        f"[smoke] {dt:.0f}s applied={res.applied} success={res.success} "
        f"F2P {res.fail_to_pass_passed}/{res.fail_to_pass_total} "
        f"P2P {res.pass_to_pass_passed}/{res.pass_to_pass_total} error={res.error}",
        flush=True,
    )
    print(f"[smoke] stdout_tail:\n{res.stdout_tail[-1800:]}", flush=True)
    if res.error and "sandbox_unavailable" in res.error:
        print("[smoke] VERDICT: sandbox unreachable — infra, not harness.", flush=True)
        return 2
    if res.error and "clone_failed" in res.error:
        print("[smoke] VERDICT: CLONE failed — harness image still lacks git/egress.", flush=True)
        return 1
    if not res.applied:
        print("[smoke] VERDICT: no-op patch did not apply — smoke bug, not harness.", flush=True)
        return 1
    # Full pipeline held iff pytest actually ran (P2P produced a pass count, or
    # F2P/P2P totals were collected — i.e. install + collection worked).
    ran = res.pass_to_pass_passed > 0 or "passed" in res.stdout_tail or "failed" in res.stdout_tail
    print(
        f"[smoke] VERDICT: harness {'HELD (clone+install+test all ran)' if ran else 'DID NOT HOLD (install/collect broke — see tail)'}.",
        flush=True,
    )
    return 0 if ran else 1


# ---------------------------------------------------------------------------
# Aggregation
# ---------------------------------------------------------------------------


def _aggregate(per_instance: dict[str, list[bool]]) -> dict[str, Any]:
    all_cells = [p for lst in per_instance.values() for p in lst]
    # Bootstrap CI resampled over INSTANCES (honest unit), not pooled cells.
    inst_rates = [sum(lst) / len(lst) for lst in per_instance.values() if lst]
    _m, lo, hi, _s = bootstrap_ci(inst_rates, seed=42) if inst_rates else (0.0, 0.0, 0.0, 42)

    def _pk(k: int) -> float:
        vals = [pass_caret_k(lst, k) for lst in per_instance.values() if lst]
        return sum(vals) / len(vals) if vals else 0.0

    return {
        "resolve_rate": round(pass_at_1(all_cells), 4),
        "resolve_rate_ci95_over_instances": [round(lo, 4), round(hi, 4)],
        "pass_caret_1": round(_pk(1), 4),
        "pass_caret_4": round(_pk(4), 4),
        "pass_caret_8": round(_pk(8), 4),
        "n_instances": len(per_instance),
        "n_cells": len(all_cells),
        "per_instance": {k: [sum(v), len(v)] for k, v in per_instance.items()},
    }


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument(
        "--grader-smoke", action="store_true", help="prove harness on 1 instance, no body"
    )
    ap.add_argument("--smoke-slug", default=SMOKE_SLUG)
    ap.add_argument("--arms", default="coder,agentless")
    ap.add_argument("--slice", type=int, default=len(SLICE_SLUGS), help="first N frozen instances")
    ap.add_argument("--seeds", type=int, default=8)
    ap.add_argument("--out", type=Path, default=_REPO / "analysis" / "exp-067" / "results.json")
    args = ap.parse_args()

    if args.grader_smoke:
        return _grader_smoke(args.smoke_slug)

    arms = [a for a in args.arms.split(",") if a in _ARMS]
    slugs = SLICE_SLUGS[: args.slice]
    tasks = {s: load_swe_bench_task_from_yaml(s, SUITE_YAML) for s in slugs}
    args.out.parent.mkdir(parents=True, exist_ok=True)

    body_versions = {
        a: resolve_version_tag(
            {"coder": coder_code, "agentless": agentless}[a].__code__.co_filename
        )
        for a in arms
    }
    total = len(arms) * len(slugs) * args.seeds
    per_arm: dict[str, dict[str, list[bool]]] = {a: {} for a in arms}
    errors = 0

    with Job("EXP-067 SWE-bench Verified harness-tax") as job:
        bar = job.bar("cells", total=total)
        with ExpRun(
            exp_slug="EXP-067",
            out_dir=args.out.parent,
            run_label=f"swe_verified_tax arms={len(arms)} slice={len(slugs)} N={args.seeds}",
            params={
                "n_seeds": args.seeds,
                "arms": arms,
                "arm_models": {a: ARM_MODEL[a] for a in arms},
                "slice_slugs": slugs,
                "body_versions": body_versions,
                "suite": "swe-bench-verified-v1.0",
                "pre_reg": "docs/exp/EXP-067-swe-bench-verified-harness-tax.md",
            },
        ) as run:
            i = 0
            for arm in arms:
                fn = _ARMS[arm]
                for slug in slugs:
                    task = tasks[slug]
                    for seed in range(args.seeds):
                        cell: dict[str, Any] = {
                            "arm": arm,
                            "model": ARM_MODEL[arm],
                            "body_version": body_versions[arm],
                            "slug": slug,
                            "seed": seed,
                        }
                        try:
                            patch = fn(task, seed)
                            cell["patch_len"] = len(patch)
                            verdict = grade_patch(
                                task=task,
                                patch=patch,
                                repo_cache_dir=REPO_CACHE,
                                timeout_sec=GRADE_TIMEOUT_SEC,
                            )
                            passed = bool(verdict.success)
                            cell.update(
                                passed=passed,
                                applied=verdict.applied,
                                harness_held=verdict.error != "sandbox_unavailable",
                                grade_error=verdict.error,
                            )
                        except Exception as exc:  # infra/model — record per cell
                            errors += 1
                            passed = False
                            cell.update(passed=False, error=f"{type(exc).__name__}: {exc}"[:300])
                        per_arm[arm].setdefault(slug, []).append(passed)
                        run.record_cell(cell)
                        i += 1
                        bar.update(
                            i, message=f"{arm}/{slug} s{seed} " + ("PASS" if passed else "fail")
                        )

            summary = {
                "exp": "EXP-067",
                "n_seeds": args.seeds,
                "errors": errors,
                "arm_models": {a: ARM_MODEL[a] for a in arms},
                "body_versions": body_versions,
                "per_arm": {a: _aggregate(per_arm[a]) for a in arms},
            }
            run.write_final(summary)
            print(f"EXP-067 summary: {summary}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
