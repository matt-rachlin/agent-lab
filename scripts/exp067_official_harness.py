# CONTAINER_SPEC: conf/agents/text-only-litellm-with-lab.yaml
"""EXP-067 (official-harness path) — SWE-bench Verified resolve-rate for our
coder + agentless bodies, graded by the OFFICIAL swebench harness.

Decision (2026-07-05, user): grade with SWE-bench's official per-instance Docker
images instead of the lab-native grade_patch. Rationale: the official images
already solve environment pinning + egress that the lab-native sandbox does not
(see EXP-067 §Smoke gate). Gold-standard grading, fastest to a real number.

ADR-039-compliant THREE-PHASE split (the container has no github egress and no
docker; each phase runs where it can):

  --phase checkout  (HOST)      git-clone each slice repo@base_commit into
                                analysis/exp-067/checkouts/<slug>. Needs github
                                egress → host only.
  --phase generate  (CONTAINER) bodies read the pre-made checkouts (relative
                                path under workdir /lab/code), call the model via
                                lab-litellm:4000, write predictions.jsonl per
                                (arm,seed). ADR-039: the bodies use fs tools →
                                this phase is dispatched containerized via
                                lab-dispatch. No git, no docker here.
  --phase grade     (HOST)      run the official swebench harness (host docker)
                                on each predictions.jsonl, parse resolved_ids,
                                aggregate → the authoritative results.json.
  --phase all       (HOST)      checkout+generate+grade in one host process —
                                dev/smoke convenience only (NOT ADR-039-compliant;
                                bodies run uncontainerized). Use the launcher for
                                real runs.

Two-venv split: THIS driver runs in the lab venv (imports lab.bodies); grading
shells out to /data/lab/swebench-harness/.venv (swebench 4.1.0) against the host
docker daemon — keeps the lab uv.lock clean.

Metrics (ADR-004): resolve-rate = pooled pass@1; bootstrap CI resampled over
INSTANCES; pass^k(1,4,8) per instance. body_versions recorded (ADR-056).
Launcher: scripts/exp067_launch.sh. Pre-reg: docs/exp/EXP-067-*.md.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

# Absolute repo root is only used to locate the package sources for sys.path on
# the HOST. In-container imports resolve via the spec's PYTHONPATH instead, so a
# missing /data/lab/code there is harmless. All DATA paths below are CWD-relative
# (workdir is /lab/code in-container, /data/lab/code on host) so they resolve in
# both worlds.
_HOST_REPO = Path("/data/lab/code")
if (_HOST_REPO / "packages").is_dir():
    for _pkg in sorted((_HOST_REPO / "packages").iterdir()):
        _src = _pkg / "src"
        if _src.is_dir():
            sys.path.insert(0, str(_src))

from lab.analyze.stats import bootstrap_ci, pass_at_1, pass_caret_k  # noqa: E402
from lab.bodies.agentless.body import AgentlessConfig, agentless  # noqa: E402
from lab.bodies.coder.body import code as coder_code  # noqa: E402
from lab.eval.external.swe_bench import (  # noqa: E402
    SWEBenchTask,
    load_swe_bench_task_from_yaml,
    make_swe_bench_test_runner,
)
from lab.platform.body_versioning import resolve_version_tag  # noqa: E402
from lab.platform.exp_persistence import ExpRun  # noqa: E402
from lab.platform.labjobs import Job  # noqa: E402

# --- frozen pre-registered config (binds at commit — ADR-004) ---------------
# CWD-relative so host and container agree.
SUITE_YAML = Path("docs/exp/_data/swe-bench-verified-v1.0.yaml")
DATASET = "princeton-nlp/SWE-bench_Verified"
SWEBENCH_PY = Path("/data/lab/swebench-harness/.venv/bin/python")  # host-only phase
CHECKOUT_ROOT = Path("analysis/exp-067/checkouts")
OUT_ROOT = Path("analysis/exp-067/official")

#: Frozen 12-instance slice — one per vendored library. slug -> swebench id.
SLICE: dict[str, str] = {
    "psf-requests-1142": "psf__requests-1142",
    "pallets-flask-5014": "pallets__flask-5014",
    "sympy-sympy-12096": "sympy__sympy-12096",
    "pytest-dev-pytest-5262": "pytest-dev__pytest-5262",
    "sphinx-doc-sphinx-10435": "sphinx-doc__sphinx-10435",
    "pylint-dev-pylint-4970": "pylint-dev__pylint-4970",
    "scikit-learn-scikit-learn-11310": "scikit-learn__scikit-learn-11310",
    "pydata-xarray-3095": "pydata__xarray-3095",
    "matplotlib-matplotlib-13989": "matplotlib__matplotlib-13989",
    "astropy-astropy-13453": "astropy__astropy-13453",
    "mwaskom-seaborn-3069": "mwaskom__seaborn-3069",
    "django-django-10914": "django__django-10914",
}

ARM_MODEL = {"coder": "qwen3-coder-30b", "agentless": "devstral-24b"}
BODY_TIMEOUT = 180
GRADE_MAX_WORKERS = 2


def _run_id(arm: str, seed: int) -> str:
    return f"exp067-{arm}-s{seed}"


# --- phase: checkout (HOST — needs github egress) ---------------------------


def _checkout(task: SWEBenchTask) -> Path:
    """git-clone task.repo@base_commit into CHECKOUT_ROOT/<slug>, clean. Host
    only (the generate container has no github egress)."""
    dest = CHECKOUT_ROOT / task.slug
    dest.mkdir(parents=True, exist_ok=True)

    def _git(*a: str, timeout: int = 600) -> subprocess.CompletedProcess[bytes]:
        return subprocess.run(
            ["git", "-C", str(dest), *a], capture_output=True, timeout=timeout, check=False
        )

    if not (dest / ".git").is_dir():
        _git("init", "-q")
        _git("remote", "add", "origin", f"https://github.com/{task.repo}.git")
    if _git("cat-file", "-e", f"{task.base_commit}^{{commit}}").returncode != 0:
        _git("fetch", "--depth", "1", "origin", task.base_commit)
    _git("reset", "--hard", task.base_commit)
    _git("clean", "-fdq")
    return dest


# --- phase: generate (CONTAINER — bodies produce patches) -------------------

#: One arm produces (patch, verifier_verdict_valid). ``verifier_verdict_valid``
#: is None when no verifier_stage ran (no test_runner injected — the egress-less
#: generate container path); a bool when the injected grade_patch-backed runner
#: verified the emitted patch (HOST/grader-capable phase only). See ADR-039.
_TestRunner = Callable[..., tuple[bool, str]]


def _coder_patch(
    task: SWEBenchTask, repo_root: Path, test_runner: _TestRunner | None = None
) -> tuple[str, bool | None]:
    out = coder_code(
        task=task.problem_statement,
        repo_root=str(repo_root),
        model=ARM_MODEL["coder"],
        max_tool_calls=16,
        timeout=BODY_TIMEOUT,
        test_runner=test_runner,
    )
    patch = str(out.get("patch") or "")
    if not patch:  # diagnose empty-patch: did the body engage tools / the model?
        tc = out.get("tool_calls")
        print(
            f"[diag] {task.slug} EMPTY patch: stop={out.get('stop')!r} "
            f"n_tool_calls={len(tc) if hasattr(tc, '__len__') else tc} "
            f"files_touched={out.get('files_touched')} "
            f"explain={str(out.get('explanation'))[:300]!r} "
            f"repo_ok={(repo_root / 'setup.py').exists() or (repo_root / 'setup.cfg').exists()}",
            flush=True,
        )
    verdict = out.get("verifier_verdict")
    return patch, (verdict.valid if verdict is not None else None)


def _agentless_patch(
    task: SWEBenchTask, repo_root: Path, test_runner: _TestRunner | None = None
) -> tuple[str, bool | None]:
    # A supplied test_runner is the grade_patch-backed verifier: turn on the
    # _validate phase (run_tests=True) so the verifier_stage actually grades the
    # patch. No runner (egress-less generate container) => run_tests=False.
    cfg = AgentlessConfig(
        max_repair_attempts=3,
        run_tests=test_runner is not None,
        use_pagerank=True,
        model=ARM_MODEL["agentless"],
    )
    res = agentless(
        repo_root=str(repo_root),
        issue=task.problem_statement,
        config=cfg,
        test_runner=test_runner,
    )
    verdict = res.verifier_verdict
    return str(res.chosen_patch or ""), (verdict.valid if verdict is not None else None)


_ARMS: dict[str, Callable[[SWEBenchTask, Path, _TestRunner | None], tuple[str, bool | None]]] = {
    "coder": _coder_patch,
    "agentless": _agentless_patch,
}


def _grade_signal(
    *, test_runner: _TestRunner | None, verdict_valid: bool | None
) -> tuple[bool, bool | None]:
    """Truthful ``(graded, verifier_verdict_valid)`` for a recorded cell.

    A test-execution grader ACTUALLY RAN iff a ``test_runner`` was injected
    (the HOST/grade-capable phase). On the egress-less container ``generate``
    path (``test_runner is None``) NO test-execution happened — the bodies still
    return a Verdict, but its ``valid=False`` reflects "not validated", not a
    graded failure. Recording that as ``False`` would conflate an un-run grader
    with a real red board (the confusion the lab guards against), so we force
    ``verifier_verdict_valid=None`` there. ``graded`` is the explicit companion
    flag so un-run and graded-fail are never both ``False``.
    """
    graded = test_runner is not None
    return graded, (verdict_valid if graded else None)


def _write_predictions(arm: str, patches: dict[str, str], run_id: str) -> Path:
    work = OUT_ROOT / run_id
    work.mkdir(parents=True, exist_ok=True)
    # Written by the (uid-10001) generate container; make it world-writable so
    # the host-side grade phase (uid 1000) can drop its harness report here.
    with contextlib.suppress(OSError):
        work.chmod(0o777)
    pred = work / "predictions.jsonl"
    with pred.open("w", encoding="utf-8") as fh:
        for inst, patch in patches.items():
            fh.write(
                json.dumps({"instance_id": inst, "model_name_or_path": arm, "model_patch": patch})
                + "\n"
            )
    return pred


# --- phase: grade (HOST — official harness over host docker) ----------------


def _grade_official(*, arm: str, run_id: str) -> dict[str, bool]:
    """Run the official harness on an already-written predictions.jsonl. Returns
    {instance_id: resolved}."""
    work = OUT_ROOT / run_id
    pred = work / "predictions.jsonl"
    ids = [
        json.loads(line)["instance_id"] for line in pred.read_text().splitlines() if line.strip()
    ]
    proc = subprocess.run(
        [
            str(SWEBENCH_PY),
            "-m",
            "swebench.harness.run_evaluation",
            "--dataset_name",
            DATASET,
            "--predictions_path",
            str(pred.resolve()),
            "--run_id",
            run_id,
            "--instance_ids",
            *ids,
            "--max_workers",
            str(GRADE_MAX_WORKERS),
            "--cache_level",
            "env",
            "--timeout",
            "1800",
        ],
        cwd=str(work),
        capture_output=True,
        text=True,
        timeout=7200,
        check=False,
    )
    report = work / f"{arm}.{run_id}.json"
    resolved: dict[str, bool] = dict.fromkeys(ids, False)
    if report.is_file():
        for inst in json.loads(report.read_text()).get("resolved_ids", []):
            resolved[inst] = True
    else:
        print(f"[grade] no report for {run_id}; stderr tail:\n{proc.stderr[-800:]}", flush=True)
    return resolved


# --- aggregation ------------------------------------------------------------


def _aggregate(per_instance: dict[str, list[bool]]) -> dict[str, Any]:
    cells = [p for lst in per_instance.values() for p in lst]
    rates = [sum(lst) / len(lst) for lst in per_instance.values() if lst]
    _m, lo, hi, _s = bootstrap_ci(rates, seed=42) if rates else (0.0, 0.0, 0.0, 42)

    def _pk(k: int) -> float:
        vals = [pass_caret_k(lst, k) for lst in per_instance.values() if lst]
        return sum(vals) / len(vals) if vals else 0.0

    return {
        "resolve_rate": round(pass_at_1(cells), 4),
        "resolve_rate_ci95_over_instances": [round(lo, 4), round(hi, 4)],
        "pass_caret_1": round(_pk(1), 4),
        "pass_caret_4": round(_pk(4), 4),
        "pass_caret_8": round(_pk(8), 4),
        "n_instances": len(per_instance),
        "n_cells": len(cells),
        "per_instance": {k: [sum(v), len(v)] for k, v in per_instance.items()},
    }


def _body_versions(arms: list[str]) -> dict[str, str]:
    fn = {"coder": coder_code, "agentless": agentless}
    return {a: resolve_version_tag(fn[a].__code__.co_filename) for a in arms}


# --- phase runners ----------------------------------------------------------


def _prep_out_dir() -> None:
    """Ensure OUT_ROOT exists and is world-writable so the generate phase's
    container (uid 10001) can mkdir its per-run subdirs + write predictions and
    the ExpRun trace/checkpoint. Host-created dirs are 0755-owned by uid 1000,
    which the container cannot write (known gotcha)."""
    OUT_ROOT.mkdir(parents=True, exist_ok=True)
    for d in [OUT_ROOT, *OUT_ROOT.rglob("*")]:
        if d.is_dir():
            d.chmod(0o777)


def _phase_checkout(slugs: list[str], tasks: dict[str, SWEBenchTask]) -> int:
    _prep_out_dir()  # so the (containerized) generate phase can write here
    with Job("EXP-067 checkout") as job:
        bar = job.bar("repos", total=len(slugs))
        for i, slug in enumerate(slugs, 1):
            _checkout(tasks[slug])
            bar.update(i, message=slug)
    # git writes files under the host umask (may strip world-read); the generate
    # container (uid 10001) must READ them → force world-read/traverse.
    subprocess.run(["chmod", "-R", "a+rX", str(CHECKOUT_ROOT)], check=False)
    return 0


def _phase_generate(
    arms: list[str],
    slugs: list[str],
    tasks: dict[str, SWEBenchTask],
    seeds: int,
    *,
    grade_capable: bool = False,
) -> int:
    """Bodies emit a patch per (arm, slug, seed).

    ``grade_capable`` gates the test-execution verifier_stage. The grader
    (:func:`make_swe_bench_test_runner` -> ``grade_patch``) spins its OWN podman
    sandbox needing host podman + github/PyPI egress, so it MUST NOT run inside
    the egress-less ``generate`` container (ADR-039). The containerized
    ``--phase generate`` path leaves ``grade_capable=False`` (patches only, no
    verdict); the HOST ``--phase all`` dev/smoke path sets it True so the
    injected grade_patch-backed runner verifies each patch inline.
    """
    inst_of = {s: SLICE[s] for s in slugs}
    total = len(arms) * len(slugs) * seeds
    with Job("EXP-067 generate (containerized bodies)") as job:
        bar = job.bar("patches", total=total)
        done = 0
        with ExpRun(
            exp_slug="EXP-067",
            out_dir=OUT_ROOT,
            run_label=f"generate arms={len(arms)} slice={len(slugs)} N={seeds}",
            params={
                "phase": "generate",
                "arm_models": {a: ARM_MODEL[a] for a in arms},
                "body_versions": _body_versions(arms),
                "n_seeds": seeds,
                "grade_capable": grade_capable,
            },
        ) as run:
            for arm in arms:
                gen = _ARMS[arm]
                for seed in range(seeds):
                    patches: dict[str, str] = {}
                    for slug in slugs:
                        # Absolute path: the body's fs tools must not depend on
                        # cwd (differs host vs container). resolve() under the
                        # container workdir /lab/code, or /data/lab/code on host.
                        repo_root = (CHECKOUT_ROOT / slug).resolve()
                        # Inject the grade_patch-backed verifier ONLY on the
                        # grader-capable HOST phase (ADR-039). grade_patch
                        # re-clones task.repo@base_commit itself, so repo_root is
                        # not passed to it.
                        test_runner = (
                            make_swe_bench_test_runner(tasks[slug]) if grade_capable else None
                        )
                        graded = False
                        verdict_valid: bool | None = None
                        try:
                            patch, arm_valid = gen(tasks[slug], repo_root, test_runner)
                            patches[inst_of[slug]] = patch
                            # A grader ran only if we injected one AND generation
                            # completed; otherwise the field stays None (un-run),
                            # never a graded-False.
                            graded, verdict_valid = _grade_signal(
                                test_runner=test_runner, verdict_valid=arm_valid
                            )
                        except Exception as exc:
                            patches[inst_of[slug]] = ""
                            print(
                                f"[gen] {arm}/{slug} s{seed} ERR {type(exc).__name__}: {exc}"[:200],
                                flush=True,
                            )
                        run.record_cell(
                            {
                                "phase": "generate",
                                "arm": arm,
                                "seed": seed,
                                "instance_id": inst_of[slug],
                                "patch_len": len(patches[inst_of[slug]]),
                                "graded": graded,
                                "verifier_verdict_valid": verdict_valid,
                            }
                        )
                        done += 1
                        bar.update(done, message=f"{arm}/{inst_of[slug]} s{seed}")
                    _write_predictions(arm, patches, _run_id(arm, seed))
    return 0


def _phase_grade(arms: list[str], slugs: list[str], seeds: int, out: Path) -> int:
    inst_of = {s: SLICE[s] for s in slugs}
    per_arm: dict[str, dict[str, list[bool]]] = {a: {} for a in arms}
    total = len(arms) * seeds
    with Job("EXP-067 grade (official harness)") as job:
        bar = job.bar("grade-batches", total=total)
        done = 0
        with ExpRun(
            exp_slug="EXP-067",
            out_dir=out.parent,
            run_label=f"grade arms={len(arms)} slice={len(slugs)} N={seeds}",
            params={
                "phase": "grade",
                "grader": "official-swebench-4.1.0",
                "arm_models": {a: ARM_MODEL[a] for a in arms},
                "slice_instance_ids": list(inst_of.values()),
                "body_versions": _body_versions(arms),
                "n_seeds": seeds,
                "pre_reg": "docs/exp/EXP-067-swe-bench-verified-harness-tax.md",
            },
        ) as run:
            for arm in arms:
                for seed in range(seeds):
                    resolved = _grade_official(arm=arm, run_id=_run_id(arm, seed))
                    for slug in slugs:
                        inst = inst_of[slug]
                        ok = bool(resolved.get(inst, False))
                        per_arm[arm].setdefault(inst, []).append(ok)
                        run.record_cell(
                            {
                                "phase": "grade",
                                "arm": arm,
                                "model": ARM_MODEL[arm],
                                "instance_id": inst,
                                "seed": seed,
                                "passed": ok,
                            }
                        )
                    done += 1
                    bar.update(done, message=f"{arm} s{seed}")
            summary = {
                "exp": "EXP-067",
                "grader": "official-swebench-4.1.0",
                "n_seeds": seeds,
                "arm_models": {a: ARM_MODEL[a] for a in arms},
                "body_versions": _body_versions(arms),
                "per_arm": {a: _aggregate(per_arm[a]) for a in arms},
            }
            run.write_final(summary)
            print(f"EXP-067 official summary: {json.dumps(summary, indent=2)}", flush=True)
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--phase", choices=["checkout", "generate", "grade", "all"], default="all")
    ap.add_argument("--arms", default="coder,agentless")
    ap.add_argument("--slice", type=int, default=len(SLICE))
    ap.add_argument("--seeds", type=int, default=8)
    ap.add_argument("--smoke", action="store_true", help="coder x 1 instance x 1 seed, phase=all")
    ap.add_argument("--out", type=Path, default=OUT_ROOT / "results.json")
    args = ap.parse_args()
    if args.smoke:
        args.arms, args.slice, args.seeds, args.phase = "coder", 1, 1, "all"

    arms = [a for a in args.arms.split(",") if a in _ARMS]
    slugs = list(SLICE)[: args.slice]
    tasks = {s: load_swe_bench_task_from_yaml(s, SUITE_YAML) for s in slugs}
    args.out.parent.mkdir(parents=True, exist_ok=True)

    if args.phase == "checkout":
        return _phase_checkout(slugs, tasks)
    if args.phase == "generate":
        return _phase_generate(arms, slugs, tasks, args.seeds)
    if args.phase == "grade":
        return _phase_grade(arms, slugs, args.seeds, args.out)
    # all (host dev / smoke): checkout -> generate -> grade in one process. This
    # path runs on the HOST (not the egress-less generate container), so it is
    # grader-capable: inject the grade_patch-backed test-execution verifier_stage
    # into the bodies (ADR-039 — see _phase_generate).
    _phase_checkout(slugs, tasks)
    _phase_generate(arms, slugs, tasks, args.seeds, grade_capable=True)
    return _phase_grade(arms, slugs, args.seeds, args.out)


if __name__ == "__main__":
    raise SystemExit(main())
