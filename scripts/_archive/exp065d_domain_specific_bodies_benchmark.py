# CONTAINER_SPEC: conf/agents/text-only-litellm-with-lab.yaml
"""EXP-065d driver — light-pass capability benchmark for 6 DOMAIN-SPECIFIC
bodies, each of which operates in a different domain and therefore gets its
OWN small, bespoke task + grader (not a shared reasoning suite like EXP-065a):

- ``coder``           — fix a real off-by-one bug in a synthetic scratch repo.
- ``theorem_prover``  — prove a trivial Lean 4 theorem (needs Lean 4).
- ``pddl_planner``    — plan a one-switch light-world (needs Fast Downward).
- ``stats_consultant``— compute the mean of a tiny array (checkable number).
- ``bdi``             — one-step deliberation on an obvious-intention observation.
- ``agentless``       — SWE-bench-style localize->repair->validate on a synth repo.

Portfolio-review follow-up to ADR-055 (Phase A archived 17 bodies by static
inspection; this establishes real capability evidence for the remaining 40,
cluster by cluster; EXP-065a covered the 8-body reasoning/composition cluster).
Uses the shared, canonical lab.analyze.stats functions (pass_at_1, bootstrap_ci)
instead of reimplementing them inline.

CONTAINER_SPEC exception (IMPORTANT): the file-level default spec above
(``text-only-litellm-with-lab.yaml``) covers 5 of the 6 bodies. ``theorem_prover``
needs the Lean 4 toolchain, which is only bind-mounted by
``conf/agents/with-lean.yaml`` (the spec EXP-046 used). Run it separately under
that spec via ``--bodies theorem_prover`` when dispatching. See the pre-reg
doc's Method section for the two-dispatch plan and the environment-availability
findings for theorem_prover (Lean present) and pddl_planner (Fast Downward
absent — the pddl cell is EXPECTED to score 0 here; documented honestly).

Pre-reg: docs/exp/EXP-065d-domain-specific-bodies-benchmark.md.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import tempfile
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from lab.analyze.stats import bootstrap_ci, pass_at_1
from lab.bodies.agentless import agentless
from lab.bodies.bdi import step as bdi_step
from lab.bodies.coder import code as coder_code
from lab.bodies.pddl_planner import pddl_planner
from lab.bodies.stats_consultant import consult as stats_consult
from lab.bodies.theorem_prover import theorem_prover
from lab.platform.exp_persistence import ExpRun
from lab.platform.labjobs import Job

# ---------------------------------------------------------------------------
# Per-body intended container spec (recorded in params + used by --bodies to
# split the theorem_prover dispatch onto with-lean.yaml). This is metadata for
# the dispatcher/reviewer, not something the driver enforces at runtime.
# ---------------------------------------------------------------------------
BODY_SPEC: dict[str, str] = {
    "coder": "conf/agents/text-only-litellm-with-lab.yaml",
    "theorem_prover": "conf/agents/with-lean.yaml",  # Lean 4 toolchain required
    "pddl_planner": "conf/agents/with-pddl-solver.yaml",  # Fast Downward required (2026-07-05 fix)
    "stats_consultant": "conf/agents/text-only-litellm-with-lab.yaml",
    "bdi": "conf/agents/text-only-litellm-with-lab.yaml",
    "agentless": "conf/agents/text-only-litellm-with-lab.yaml",
}


# ---------------------------------------------------------------------------
# Scratch-repo helpers. Synthetic repos are written FRESH per cell under a
# tmpfs-safe base (``/workspace`` inside the container; /tmp locally) — never
# under /lab/code, which the container mounts read-only.
# ---------------------------------------------------------------------------


def _scratch_base() -> Path:
    """Return a writable base dir for synthetic repos.

    Prefers ``/workspace`` (the container's writable tmpfs mount) and falls
    back to the system temp dir when that path is not a writable directory
    (e.g. local lint/import checks outside the container).
    """
    ws = Path("/workspace")
    if ws.is_dir() and os.access(ws, os.W_OK):
        return ws
    return Path(tempfile.gettempdir())


# --- coder synthetic repo: an off-by-one bug in a summation loop ------------

_CODER_CALC_PY = '''\
"""Small arithmetic helpers."""


def sum_to_n(n: int) -> int:
    """Return the sum of all integers from 1 to n INCLUSIVE.

    Examples:
        sum_to_n(1) == 1
        sum_to_n(5) == 15   # 1 + 2 + 3 + 4 + 5
    """
    total = 0
    for i in range(1, n):  # BUG: off-by-one — excludes n; should be range(1, n + 1)
        total += i
    return total
'''

_CODER_README = (
    "scratch repo for EXP-065d coder cell. sum_to_n in calc.py has an "
    "off-by-one bug (the loop upper bound excludes n).\n"
)

CODER_TASK = (
    "There is a bug in `sum_to_n` in calc.py. Per its docstring it must return "
    "the sum of all integers from 1 to n INCLUSIVE, so sum_to_n(5) should be 15, "
    "but it currently returns 10 because the loop excludes n. Fix the bug so the "
    "function matches its documented behavior. Propose the minimal patch."
)


def _write_coder_repo(base: Path) -> Path:
    repo = Path(tempfile.mkdtemp(prefix="exp065d_coder_", dir=str(base)))
    (repo / "calc.py").write_text(_CODER_CALC_PY, encoding="utf-8")
    (repo / "README.md").write_text(_CODER_README, encoding="utf-8")
    return repo


# --- agentless synthetic repo: wrong comparison operator in is_even ---------

_AGENTLESS_MATHUTIL_PY = '''\
"""Number-property helpers for the agentless scratch repo."""


def is_even(n: int) -> bool:
    """Return True iff n is an even integer."""
    return n % 2 == 1  # BUG: wrong operator — even numbers have remainder 0


def is_odd(n: int) -> bool:
    """Return True iff n is an odd integer."""
    return not is_even(n)
'''

_AGENTLESS_HELPERS_PY = '''\
"""Unrelated helpers (padding so localization has to choose)."""


def clamp(x: int, lo: int, hi: int) -> int:
    """Clamp x into the inclusive range [lo, hi]."""
    return max(lo, min(hi, x))
'''

AGENTLESS_ISSUE = (
    "is_even in mathutil.py returns the wrong answer: is_even(4) returns False "
    "even though 4 is even, and is_even(3) returns True even though 3 is odd. "
    "The mathutil.is_even function uses the wrong comparison operator "
    "(it compares the remainder to 1 instead of 0). Please fix mathutil.py so "
    "is_even(4) is True and is_even(3) is False."
)


def _write_agentless_repo(base: Path) -> Path:
    repo = Path(tempfile.mkdtemp(prefix="exp065d_agentless_", dir=str(base)))
    pkg = repo / "mypkg"
    pkg.mkdir()
    (pkg / "mathutil.py").write_text(_AGENTLESS_MATHUTIL_PY, encoding="utf-8")
    (pkg / "helpers.py").write_text(_AGENTLESS_HELPERS_PY, encoding="utf-8")
    (repo / "README.md").write_text("agentless scratch repo for EXP-065d.\n", encoding="utf-8")
    return repo


# ---------------------------------------------------------------------------
# Functional graders — apply a unified diff to the scratch repo and exec the
# patched module to check the fix actually took (stronger than string match:
# any correct edit passes, a merely-plausible-looking one does not).
# ---------------------------------------------------------------------------


def _apply_and_check(
    repo: Path, patch: str, rel: str, check: Callable[[dict[str, Any]], bool]
) -> bool:
    """Apply ``patch`` (unified diff, a/ b/ prefixes) inside ``repo`` and run ``check``.

    Returns True iff the patch applies cleanly AND execing the patched
    ``rel`` file yields a namespace for which ``check`` returns True. Any
    failure (empty patch, non-applying patch, exec error, failing predicate)
    grades as False.
    """
    if not patch.strip():
        return False
    patch_file = repo / "_exp065d_grade.patch"
    try:
        patch_file.write_text(patch if patch.endswith("\n") else patch + "\n", encoding="utf-8")
        # Strict apply first (coder's difflib-built patches are well-formed);
        # fall back to --recount -C1 for correct-but-malformed LLM diffs
        # (agentless: the model emits raw diff text with wrong hunk counts /
        # dropped context — EXP-066c). Strict-first keeps clean patches exact.
        applied = False
        for extra in ([], ["--recount", "-C1"]):
            proc = subprocess.run(
                ["git", "apply", "-p1", *extra, patch_file.name],
                cwd=str(repo),
                capture_output=True,
                timeout=20,
                check=False,
            )
            if proc.returncode == 0:
                applied = True
                break
        if not applied:
            return False
        ns: dict[str, Any] = {}
        source = (repo / rel).read_text(encoding="utf-8")
        exec(compile(source, rel, "exec"), ns)  # scratch code we authored
        try:
            return bool(check(ns))
        except Exception:
            return False
    except (OSError, subprocess.SubprocessError):
        return False
    finally:
        patch_file.unlink(missing_ok=True)


def _agentless_test_runner(*, repo_root: str, patch: str) -> tuple[bool, str]:
    """In-process TestRunner for the agentless cell.

    The synthetic repo has no real test suite, so we validate the produced
    patch directly: copy the repo, apply the diff, exec mathutil.py, and
    assert the fixed behavior (is_even(4) is True, is_even(3) is False).
    Returns ``(tests_passed, summary)`` per the :class:`TestRunner` protocol.
    """
    src = Path(repo_root)
    with tempfile.TemporaryDirectory(prefix="exp065d_agentless_val_") as tmp:
        dst = Path(tmp) / "repo"
        subprocess.run(["cp", "-r", str(src), str(dst)], capture_output=True, check=False)
        ok = _apply_and_check(
            dst,
            patch,
            "mypkg/mathutil.py",
            lambda ns: ns["is_even"](4) is True and ns["is_even"](3) is False,
        )
        return ok, ("is_even fixed" if ok else "patch did not fix is_even")


# ---------------------------------------------------------------------------
# Per-body tasks — each returns (passed, short_detail_str).
# ---------------------------------------------------------------------------

THEOREM_STATEMENT = "theorem exp065d_add_zero (n : Nat) : n + 0 = n"

PDDL_GOAL_NL = "The light is on."
PDDL_WORLD_NL = (
    "The light is off. There is a switch. Flipping the switch when the light is "
    "off turns the light on; flipping it when the light is on turns it off."
)

STATS_DATA: dict[str, list[float]] = {"x": [1.0, 2.0, 3.0, 4.0]}
STATS_QUESTION = "What is the arithmetic mean of the array x?"
STATS_GOLD = "2.5"  # mean of [1,2,3,4]; a distinctive token not present in the raw data echo tokens

BDI_OBSERVATION = "The kettle is boiling over and is about to overflow onto the stove."
BDI_KEYWORDS = (
    "turn off",
    "switch off",
    "shut off",
    "remove",
    "take off",
    "take the kettle",
    "lift the kettle",
    "unplug",
    "reduce heat",
    "lower heat",
    "reduce the heat",
    "off the heat",
    "off the stove",
    "off the burner",
)


def _run_coder(seed: int) -> tuple[bool, str]:
    del seed
    repo = _write_coder_repo(_scratch_base())
    out = coder_code(task=CODER_TASK, repo_root=str(repo), max_tool_calls=16, timeout=120)
    patch = str(out.get("patch", "") or "")
    passed = _apply_and_check(
        repo,
        patch,
        "calc.py",
        lambda ns: ns["sum_to_n"](5) == 15 and ns["sum_to_n"](1) == 1,
    )
    detail = patch[:250] if patch else str(out.get("explanation", ""))[:250]
    return passed, detail


def _run_theorem_prover(seed: int) -> tuple[bool, str]:
    del seed
    res = theorem_prover(theorem_statement=THEOREM_STATEMENT)
    passed = bool(res.proved)
    return passed, f"proved={res.proved} status={res.proved_status} proof={res.final_proof!r}"[:250]


def _run_pddl_planner(seed: int) -> tuple[bool, str]:
    del seed
    res = pddl_planner(goal_nl=PDDL_GOAL_NL, world_state_nl=PDDL_WORLD_NL)
    passed = res.status == "plan_found" and bool(res.plan)
    return passed, f"status={res.status} plan={res.plan}"[:250]


def _run_stats_consultant(seed: int) -> tuple[bool, str]:
    del seed
    res = stats_consult(question=STATS_QUESTION, data=STATS_DATA)
    haystack = " ".join(
        [res.interpretation or "", res.raw_answer or "", json.dumps(res.result, default=str)]
    )
    passed = STATS_GOLD in haystack
    detail = (res.raw_answer or res.interpretation or "")[:250]
    return passed, detail


def _run_bdi(seed: int) -> tuple[bool, str]:
    del seed
    out = bdi_step(observation=BDI_OBSERVATION)
    action = out.get("action", {}) or {}
    text = f"{action.get('action', '')} {action.get('rationale', '')}".lower()
    passed = any(kw in text for kw in BDI_KEYWORDS)
    return passed, text[:250]


def _run_agentless(seed: int) -> tuple[bool, str]:
    del seed
    repo = _write_agentless_repo(_scratch_base())
    res = agentless(
        repo_root=str(repo),
        issue=AGENTLESS_ISSUE,
        test_runner=_agentless_test_runner,
    )
    passed = res.tests_passed is True
    return passed, f"tests_passed={res.tests_passed} files={res.localized_files} {res.reason}"[:250]


BODIES: dict[str, Callable[[int], tuple[bool, str]]] = {
    "coder": _run_coder,
    "theorem_prover": _run_theorem_prover,
    "pddl_planner": _run_pddl_planner,
    "stats_consultant": _run_stats_consultant,
    "bdi": _run_bdi,
    "agentless": _run_agentless,
}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--seeds", type=int, default=3)
    ap.add_argument("--out", type=Path, default=Path("analysis/exp-065d/results.json"))
    ap.add_argument(
        "--bodies",
        type=str,
        default="",
        help=(
            "comma-separated subset; default = all 6. Use "
            "'--bodies theorem_prover' to run the Lean cell under with-lean.yaml."
        ),
    )
    args = ap.parse_args()
    args.out.parent.mkdir(parents=True, exist_ok=True)
    bodies = (
        {k: BODIES[k] for k in args.bodies.split(",") if k in BODIES} if args.bodies else BODIES
    )

    total = len(bodies) * args.seeds
    per_body: dict[str, list[bool]] = {b: [] for b in bodies}
    errors = 0

    with Job("EXP-065d domain-specific-bodies benchmark") as job:
        bar = job.bar("cells", total=total)
        with ExpRun(
            exp_slug="EXP-065d",
            out_dir=args.out.parent,
            run_label=f"domain_specific_bodies N={args.seeds} bodies={len(bodies)}",
            params={
                "n_seeds": args.seeds,
                "bodies": sorted(bodies),
                "body_specs": {b: BODY_SPEC[b] for b in bodies},
                "pre_reg": "docs/exp/EXP-065d-domain-specific-bodies-benchmark.md",
            },
        ) as run:
            i = 0
            for body_name, runner in bodies.items():
                for seed in range(args.seeds):
                    t0 = time.monotonic()
                    try:
                        passed, detail = runner(seed)
                        cell = {
                            "body": body_name,
                            "seed": seed,
                            "passed": passed,
                            "detail": detail,
                            "container_spec": BODY_SPEC[body_name],
                            "wall_s": round(time.monotonic() - t0, 1),
                        }
                        per_body[body_name].append(passed)
                    except Exception as exc:  # infra/model error — record, don't crash
                        errors += 1
                        cell = {
                            "body": body_name,
                            "seed": seed,
                            "passed": False,
                            "error": f"{type(exc).__name__}: {exc}"[:300],
                            "container_spec": BODY_SPEC[body_name],
                            "wall_s": round(time.monotonic() - t0, 1),
                        }
                        per_body[body_name].append(False)
                    run.record_cell(cell)
                    i += 1
                    bar.update(
                        i,
                        message=f"{body_name} s{seed} {'PASS' if cell.get('passed') else 'fail'}",
                    )

            summary: dict[str, Any] = {"exp": "EXP-065d", "n_cells": total, "errors": errors}
            per_body_summary: dict[str, Any] = {}
            for body_name, cells in per_body.items():
                _mean, lo, hi, _seed_used = bootstrap_ci(cells, seed=42)
                per_body_summary[body_name] = {
                    "pass_at_1": round(pass_at_1(cells), 4),
                    "pass_at_1_ci95": [round(lo, 4), round(hi, 4)],
                    "n_pass": sum(cells),
                    "n_seeds": len(cells),
                    "container_spec": BODY_SPEC[body_name],
                }
            summary["per_body"] = per_body_summary
            run.write_final(summary)
            print(f"EXP-065d summary: {summary}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
