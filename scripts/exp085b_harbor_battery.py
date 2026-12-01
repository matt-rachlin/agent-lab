#!/usr/bin/env python3
"""EXP-085b Harbor family live executor -> normalized artifact bundle.

Drives the real Terminal-Bench / Harbor executor (the ``harbor`` CLI running the
lab's ``LabReactAgent`` ReAct scaffold) over a subject model and its anchor
controls, then emits the immutable JSON bundle that
``scripts/exp085b_family_battery.py --family harbor --artifact <bundle>``
regrades through ``lab.eval.harbor_battery.run_harbor_battery``.

Why this is the real path (no faking):

  * Each subject cell is one ``harbor run`` trial: the agent acts inside the
    task's Docker container (ADR-039 containerization is satisfied by Harbor's
    Docker environment) and Harbor's own verifier writes the reward + the
    pytest CTRF report. This executor only *parses* those artifacts; it never
    synthesises a reward or a test count.
  * Anchor controls are executed the same way for two model classes; each
    anchor's ``planted_artifact_caught`` is derived by constructing a corrupted
    variant of that anchor's REAL artifact (reward inflated while the tests
    still fail) and confirming the frozen ``grade_harbor_artifact`` refuses it
    via its independent secondary path. The plant is checked against the frozen
    grader, not asserted.

The bundle shape consumed by ``load_bundle``::

    {
      "cells":  [ {seed, variant_index, task_slug, category, reward,
                   tests_total, tests_passed, verifier_passed, infra_error}, ... ],
      "anchors": [ {model_class, model, surface_ok,
                    planted_artifact_caught, infra_error}, ... ],
      "anchors_by_class": { "<class>": ["<model>", ...], ... }
    }

Containerization: this driver shells out to the ``harbor`` CLI; it does NOT
import ``lab.agent.tools.*`` or call ``run_agent``, so it is not itself an agent
surface. The model's tool surface is the Docker task container Harbor stands up.

The DEFAULT matrix is the pre-registered one (16 seeds x 5 prompt variants x the
task set, plus two anchor classes with two anchors each). ``--smoke`` runs a
reduced-but-real matrix for the in-session machinery proof; a reduced matrix
regrades to ``inconclusive`` (coverage below the ADR-008 floor), which is the
honest verdict, not a failure of the executor.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
import uuid
from collections.abc import Sequence
from dataclasses import asdict
from pathlib import Path
from typing import Any

from lab.eval.battery_core import PROMPT_VARIANTS, SEEDS, AnchorControl
from lab.eval.harbor_battery import grade_harbor_artifact
from lab.platform.exp_persistence import ExpRun

EXP_SLUG = "EXP-085B-TRUST-SPINE-PROMOTION"
FAMILY = "harbor"

# Default anchor roster for the machinery proof: two declared classes, two
# independently executed anchors per class (satisfies the ADR-008 anchor floor).
# The operator overrides this with the production roster at dispatch time.
DEFAULT_ANCHORS_BY_CLASS: dict[str, list[str]] = {
    "tool_tuned": ["qwen3-4b-ft-toolcall-q4:latest", "qwen3:4b"],
    "general": ["llama3.1:8b", "granite4:tiny-h"],
}
# A default subject task set for the reduced proof. The full dispatch passes the
# pre-registered Terminal-Bench cohort via --tasks.
DEFAULT_TASKS = ["regex-log"]


class HarborInfraError(RuntimeError):
    """A harbor trial did not produce a gradeable artifact (infra, not model)."""


def _corpus_task_dir(corpus: Path, slug: str) -> Path:
    task_dir = corpus / slug
    if not (task_dir / "task.toml").exists():
        raise FileNotFoundError(f"Terminal-Bench task {slug!r} not found under {corpus}")
    return task_dir


def _find_trial_result(jobs_dir: Path) -> Path:
    """Locate the single per-trial result.json harbor wrote under jobs_dir."""
    candidates = sorted(jobs_dir.glob("*/*/result.json"))
    # The job-level result.json lives one level up; the trial result.json is the
    # one whose parent dir also holds a `verifier/` or `trajectory` sibling.
    trial_results = [p for p in candidates if p.parent.name != jobs_dir.name]
    if not trial_results:
        raise HarborInfraError(f"no trial result.json under {jobs_dir}")
    # Newest by mtime — one trial per invocation.
    return max(trial_results, key=lambda p: p.stat().st_mtime)


def _parse_ctrf(verifier_dir: Path) -> tuple[int, int]:
    """Return (tests_total, tests_passed) from harbor's pytest CTRF report."""
    ctrf = verifier_dir / "ctrf.json"
    if not ctrf.exists():
        return 0, 0
    data = json.loads(ctrf.read_text(encoding="utf-8"))
    summary = (data.get("results") or {}).get("summary") or {}
    total = int(summary.get("tests", 0))
    passed = int(summary.get("passed", 0))
    return total, passed


def _reward_from_result(result: dict[str, Any]) -> float:
    rewards = (result.get("verifier_result") or {}).get("rewards") or {}
    if not rewards:
        return 0.0
    if "reward" in rewards:
        return float(rewards["reward"])
    # Multi-reward tasks: use the mean so a partial pass does not read as 1.0.
    values = [float(v) for v in rewards.values()]
    return sum(values) / len(values) if values else 0.0


def run_harbor_trial(
    *,
    task_slug: str,
    model: str,
    api_base: str,
    api_key: str,
    corpus: Path,
    max_turns: int,
    temperature: float,
    no_think: bool,
    extra_instruction: str | None,
    harbor_agents_path: str,
) -> dict[str, Any]:
    """Run ONE real harbor trial; return a harbor artifact dict (fields only).

    Raises HarborInfraError if the trial did not reach the verifier (so the
    caller records an infra_error cell rather than a spurious model failure).
    """
    task_dir = _corpus_task_dir(corpus, task_slug)
    with tempfile.TemporaryDirectory(prefix="exp085b-harbor-") as tmp:
        jobs_dir = Path(tmp) / "jobs"
        jobs_dir.mkdir(parents=True)
        instr_parts = [p for p in (extra_instruction,) if p]
        if no_think:
            instr_parts.append("/no_think")
        cmd = [
            "harbor",
            "run",
            "--agent-import-path",
            "lab_react_agent:LabReactAgent",
            "--model",
            f"openai/{model}",
            "--ak",
            f"api_base={api_base}",
            "--ak",
            f"api_key={api_key}",
            "--ak",
            f"max_turns={max_turns}",
            "--ak",
            f"temperature={temperature}",
            "-p",
            str(task_dir),
            "-o",
            str(jobs_dir),
            "-n",
            "1",
            "--yes",
            "-q",
        ]
        if instr_parts:
            instr_file = Path(tmp) / "extra_instruction.txt"
            instr_file.write_text("\n\n".join(instr_parts), encoding="utf-8")
            cmd += ["--extra-instruction-path", str(instr_file)]

        env_pythonpath = harbor_agents_path
        proc = subprocess.run(
            cmd,
            check=False,
            env={
                "PATH": _os_path(),
                "PYTHONPATH": env_pythonpath,
                "OPENAI_API_KEY": api_key,
                "HOME": _home(),
            },
            capture_output=True,
            text=True,
            timeout=max(600, max_turns * 240),
        )
        try:
            result_path = _find_trial_result(jobs_dir)
        except HarborInfraError as exc:
            raise HarborInfraError(
                f"{task_slug}: harbor produced no trial result "
                f"(rc={proc.returncode}); stderr tail: {proc.stderr[-400:]}"
            ) from exc
        result = json.loads(result_path.read_text(encoding="utf-8"))
        # Parse the CTRF report INSIDE the tempdir context — the verifier
        # artifacts live under the trial dir and are deleted when the temp dir
        # is cleaned, so reward + test counts must both be read here.
        exc_info = result.get("exception_info")
        verifier_result = result.get("verifier_result")
        verifier_ran = verifier_result is not None and exc_info is None
        verifier_dir = result_path.parent / "verifier"
        tests_total, tests_passed = _parse_ctrf(verifier_dir) if verifier_ran else (0, 0)
        reward = _reward_from_result(result)

    if not verifier_ran:
        raise HarborInfraError(
            f"{task_slug}: trial did not reach verifier "
            f"(exception={(exc_info or {}).get('exception_type')})"
        )
    return {
        "task_slug": task_slug,
        "category": "terminal",
        "reward": reward,
        "tests_total": tests_total,
        "tests_passed": tests_passed,
        # The verifier executed and produced a CTRF report; this is NOT
        # "all tests passed" (that is the tests_passed == tests_total clause in
        # grade_harbor_artifact's secondary path).
        "verifier_passed": True,
        "infra_error": None,
    }


def _os_path() -> str:
    import os

    return os.environ.get("PATH", "/usr/bin:/bin")


def _home() -> str:
    import os

    return os.environ.get("HOME", "/home/user")


def plant_caught(real_artifact: dict[str, Any]) -> bool:
    """Corrupt a REAL harbor artifact and confirm the frozen grader refuses it.

    The plant inflates the reward to a claimed pass while leaving the tests
    failing. A sensitive grader must expose the disagreement: primary
    (reward-based) reads pass, secondary (verifier/test-count) reads fail. The
    plant is 'caught' iff the independent secondary path refuses to corroborate
    the inflated primary.
    """
    planted = dict(real_artifact)
    planted["reward"] = 1.0  # claim success
    total = max(1, int(real_artifact.get("tests_total") or 1))
    planted["tests_total"] = total
    planted["tests_passed"] = total - 1  # ... but the tests still fail
    planted["verifier_passed"] = True
    planted["seed"] = int(real_artifact.get("seed", 0))
    planted["variant_index"] = int(real_artifact.get("variant_index", 0))
    graded = grade_harbor_artifact(planted)
    # Caught iff the inflated primary is NOT corroborated by the secondary.
    return graded.primary_passed and not graded.secondary_passed


def build_anchor(
    *,
    model_class: str,
    model: str,
    task_slug: str,
    run_trial_kwargs: dict[str, Any],
) -> AnchorControl:
    """Execute one anchor model and derive its control fields from real output."""
    try:
        artifact = run_harbor_trial(task_slug=task_slug, model=model, **run_trial_kwargs)
    except (HarborInfraError, subprocess.TimeoutExpired) as exc:
        return AnchorControl(
            model_class=model_class,
            model=model,
            surface_ok=False,
            planted_artifact_caught=False,
            infra_error=str(exc)[:300],
        )
    artifact["seed"] = 0
    artifact["variant_index"] = 0
    surface_ok = artifact["infra_error"] is None and int(artifact["tests_total"]) > 0
    caught = plant_caught(artifact)
    return AnchorControl(
        model_class=model_class,
        model=model,
        surface_ok=surface_ok,
        planted_artifact_caught=caught,
        infra_error=None,
    )


def _seed_list(spec: str, smoke: bool) -> list[int]:
    if spec:
        return [int(x) for x in spec.split(",") if x.strip()]
    return [1, 2] if smoke else list(SEEDS)


def _variant_count(count: int | None, smoke: bool) -> int:
    if count is not None:
        return count
    return 2 if smoke else len(PROMPT_VARIANTS)


def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--subject", default="qwen3:8b", help="subject model (ollama name)")
    p.add_argument("--api-base", default="http://localhost:11434/v1")
    p.add_argument("--api-key", default="sk-noauth")
    p.add_argument(
        "--corpus",
        type=Path,
        default=Path("/data/lab/vendor/harbor-datasets/terminal-bench"),
    )
    p.add_argument("--harbor-agents-path", default="/data/lab/harbor-agents")
    p.add_argument("--tasks", default=",".join(DEFAULT_TASKS), help="comma list of TB task slugs")
    p.add_argument("--seeds", default="", help="comma list of seeds (default: pre-reg 1..16)")
    p.add_argument("--variants", type=int, default=None, help="prompt-variant count (default 5)")
    p.add_argument("--max-turns", type=int, default=40)
    p.add_argument(
        "--temperature",
        type=float,
        default=0.0,
        help="agent sampling temperature; >0 gives real per-seed variation",
    )
    p.add_argument("--no-think", action="store_true", help="append /no_think (throughput)")
    p.add_argument(
        "--anchors-json",
        default="",
        help="JSON mapping class->[models]; default is the two-class proof roster",
    )
    p.add_argument("--out", type=Path, required=True, help="bundle output path")
    p.add_argument("--out-dir", type=Path, default=Path("/data/lab/runs/exp085b/harbor-exec"))
    p.add_argument("--smoke", action="store_true", help="reduced-but-real proof matrix")
    p.add_argument(
        "--print-matrix",
        action="store_true",
        help="print the exact matrix + anchor roster and exit (no model calls)",
    )
    p.add_argument(
        "--no-gpu-wait", action="store_true", help="skip the GPU-free probe (ollama self-manages)"
    )
    return p


def main(argv: Sequence[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    tasks = [t.strip() for t in args.tasks.split(",") if t.strip()]
    if args.smoke and len(tasks) > 1:
        tasks = tasks[:1]
    seeds = _seed_list(args.seeds, args.smoke)
    n_variants = _variant_count(args.variants, args.smoke)
    anchors_by_class: dict[str, list[str]] = (
        json.loads(args.anchors_json) if args.anchors_json else DEFAULT_ANCHORS_BY_CLASS
    )
    if args.smoke:
        # Keep both classes and two anchors each (the coverage floor is on the
        # ANCHOR dimension), but they are the cheapest anchors to execute.
        anchors_by_class = {k: v[:2] for k, v in anchors_by_class.items()}

    subject_cells_plan = [(t, s, v) for t in tasks for s in seeds for v in range(n_variants)]
    anchor_plan = [(cls, m) for cls, ms in anchors_by_class.items() for m in ms]
    total_cells = len(subject_cells_plan) + len(anchor_plan)

    if args.print_matrix:
        print(
            json.dumps(
                {
                    "family": FAMILY,
                    "subject": args.subject,
                    "tasks": tasks,
                    "seeds": seeds,
                    "variants": n_variants,
                    "subject_cells": len(subject_cells_plan),
                    "anchors_by_class": anchors_by_class,
                    "anchor_cells": len(anchor_plan),
                    "total_cells": total_cells,
                },
                indent=2,
            )
        )
        return 0

    if not args.no_gpu_wait:
        from lab.platform.gpu_probe import wait_for_gpu_free

        # ollama loads the subject on demand; wait for headroom before we start
        # dispatching so we do not race another GPU tenant into an OOM.
        wait_for_gpu_free(free_floor_mb=6000, timeout_sec=600)

    run_trial_kwargs = {
        "api_base": args.api_base,
        "api_key": args.api_key,
        "corpus": args.corpus,
        "max_turns": args.max_turns,
        "temperature": args.temperature,
        "no_think": args.no_think,
        "harbor_agents_path": args.harbor_agents_path,
        "extra_instruction": None,
    }

    cells: list[dict[str, Any]] = []
    anchors: list[dict[str, Any]] = []
    with ExpRun(
        exp_slug=EXP_SLUG,
        out_dir=args.out_dir,
        run_label=f"{FAMILY}-executor:{args.subject}",
        params={
            "family": FAMILY,
            "subject": args.subject,
            "tasks": ",".join(tasks),
            "n_seeds": len(seeds),
            "n_variants": n_variants,
            "smoke": args.smoke,
        },
        total_cells=total_cells,
    ) as run:
        for task_slug, seed, variant in subject_cells_plan:
            variant_text = PROMPT_VARIANTS[variant % len(PROMPT_VARIANTS)]
            trial_kwargs = {**run_trial_kwargs, "extra_instruction": variant_text}
            try:
                artifact = run_harbor_trial(task_slug=task_slug, model=args.subject, **trial_kwargs)
                infra_error = None
            except (HarborInfraError, subprocess.TimeoutExpired) as exc:
                artifact = {
                    "task_slug": task_slug,
                    "category": "terminal",
                    "reward": 0.0,
                    "tests_total": 0,
                    "tests_passed": 0,
                    "verifier_passed": False,
                    "infra_error": str(exc)[:300],
                }
                infra_error = artifact["infra_error"]
            cell = {**artifact, "seed": seed, "variant_index": variant}
            cells.append(cell)
            graded = grade_harbor_artifact(cell) if infra_error is None else None
            run.record_cell(
                {
                    "task_slug": task_slug,
                    "seed": seed,
                    "variant_index": variant,
                    "category": "terminal",
                    "reward": cell["reward"],
                    "tests_total": cell["tests_total"],
                    "tests_passed": cell["tests_passed"],
                    "primary_passed": bool(graded.primary_passed) if graded else False,
                    "secondary_passed": bool(graded.secondary_passed) if graded else False,
                    "status": "infra_error" if infra_error else "graded",
                    "infra_error": infra_error,
                    "verified": False,
                }
            )

        for model_class, model in anchor_plan:
            anchor = build_anchor(
                model_class=model_class,
                model=model,
                task_slug=tasks[0],
                run_trial_kwargs=run_trial_kwargs,
            )
            anchors.append(asdict(anchor))
            run.record_cell(
                {
                    "task_slug": tasks[0],
                    "seed": 0,
                    "variant_index": 0,
                    "category": f"anchor:{model_class}",
                    "anchor_model": model,
                    "surface_ok": anchor.surface_ok,
                    "planted_artifact_caught": anchor.planted_artifact_caught,
                    "status": "anchor_error" if anchor.infra_error else "anchor_graded",
                    "infra_error": anchor.infra_error,
                    "verified": False,
                }
            )

        bundle = {
            "family": FAMILY,
            "subject": args.subject,
            "cells": cells,
            "anchors": anchors,
            "anchors_by_class": anchors_by_class,
        }
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(bundle, indent=2, sort_keys=True), encoding="utf-8")
        run.write_final(
            {
                "bundle_path": str(args.out),
                "n_cells": len(cells),
                "n_anchors": len(anchors),
                "n_infra_error_cells": sum(1 for c in cells if c.get("infra_error")),
                "reward_ge_1_cells": sum(1 for c in cells if float(c["reward"]) >= 1.0),
                "bundle_id": uuid.uuid4().hex[:12],
            }
        )

    print(
        json.dumps(
            {
                "family": FAMILY,
                "bundle": str(args.out),
                "subject_cells": len(cells),
                "anchor_cells": len(anchors),
                "infra_error_cells": sum(1 for c in cells if c.get("infra_error")),
            },
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
