# CONTAINER_SPEC: conf/agents/research-assistant.yaml
# EXP_PERSISTENCE_EXEMPT  # TODO 2026-06-20: migrate to lab.platform.exp_persistence.ExpRun
# LABJOBS_EXEMPT: scaffold only — no compute, no model calls, no MIPRO compile.
# Real --run mode replaces this exemption when EXP-053 + EXP-052 readouts
# land and the suite expands to v0.2 (see pre-reg "Un-met dispatch
# dependencies").
"""EXP-056 MIPROv2 compile of research_assistant claim_extract + draft — SCAFFOLD.

Pre-reg: docs/exp/EXP-056-mipro-compile-research-assistant.md.
ADR: docs/adr/ADR-046-mipro-compile-research-assistant.md.

This is the scaffold-only driver. It loads the pre-reg, plans the 3-arm
matrix (arm-control-handwritten / arm-mipro-compiled / arm-mipro-
compiled-surface-pinned), enumerates the 5-surface cross-re-eval cells
for arm-2's H2 check, checks dispatch dependencies, and prints the plan.
It does NOT run compute, NOT call any model, NOT execute MIPROv2.

The real run lands when EXP-056's un-met dispatch dependencies (see
pre-reg) are filled:
  1. EXP-053 readout (H1 + H5 confirmed or partial-pass documented)
  2. EXP-052 readout (deepseek-r1-7b native surface identified)
  3. Suite v0.2 (100 questions) vendored
  4. L2 LiteLLM auth verified
  5. Body Modules wrapped in dspy.ChainOfThought
  6. GPU calendar free
  7. Smoke pass
  8. Contamination re-probe script present

Invoke via lab-dispatch per ADR-039 + the CONTAINER_SPEC marker above;
the dispatcher refuses without it.

Usage (scaffold mode):

    python scripts/exp056_mipro_research_assistant.py --plan-only

Outputs (when --plan-only):
    analysis/exp-056/plan.json   the planned matrix
    stdout: scaffold-only banner + dependency check summary

Compile-time vs eval-time model choice (pinned per ADR-046):
    compile_model = kimi-k2.6-cloud (L2 via LiteLLM :4000) — proposer + task
    eval_model    = deepseek-r1-7b  (L1 local on the 3080 Ti) — deploy target

Cross-surface re-eval rule (per ADR-046 §"Cross-surface re-eval rule"):
    after compile, eval the compiled prompt on the held-out 20% once per
    surface in lab.eval.surface_protocol.SURFACES (5 surfaces). H2 passes
    iff max - min <= 0.03 absolute on the bootstrap mean.
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from dataclasses import asdict, dataclass
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
PRE_REG_PATH = REPO_ROOT / "docs" / "exp" / "EXP-056-mipro-compile-research-assistant.md"
ADR_PATH = REPO_ROOT / "docs" / "adr" / "ADR-046-mipro-compile-research-assistant.md"
OUT_DIR = REPO_ROOT / "analysis" / "exp-056"
SUITE_V1 = REPO_ROOT / "docs" / "exp" / "_data" / "research-assistant-labself-v0.1.yaml"
SUITE_V2 = REPO_ROOT / "docs" / "exp" / "_data" / "research-assistant-labself-v0.2.yaml"
PERTURBED_TWIN_SCRIPT = REPO_ROOT / "scripts" / "research_assistant_perturbed_twin.py"
EXP053_READOUT = REPO_ROOT / "analysis" / "exp-053" / "readout.json"
EXP052_READOUT = REPO_ROOT / "analysis" / "exp-052" / "readout.json"
SURFACE_PROTOCOL = (
    REPO_ROOT / "packages" / "lab-eval" / "src" / "lab" / "eval" / "surface_protocol.py"
)
RESEARCH_ASSISTANT_BODY = (
    REPO_ROOT
    / "packages"
    / "lab-bodies"
    / "src"
    / "lab"
    / "bodies"
    / "research_assistant"
    / "body.py"
)
CONTAINER_SPEC = REPO_ROOT / "conf" / "agents" / "research-assistant.yaml"
EXP043_REFERENCE = REPO_ROOT / "scripts" / "exp043_mipro.py"

ARMS = (
    "arm-control-handwritten",
    "arm-mipro-compiled",
    "arm-mipro-compiled-surface-pinned",
)

# Locked at the ADR-041 commit. Mirrored here so the scaffold can plan
# the cross-surface re-eval grid without importing the package (keeps the
# scaffold dependency-light). The import in the real --run mode will
# validate this tuple against lab.eval.surface_protocol.SURFACE_NAMES.
SURFACES_EXPECTED = (
    "bare",
    "cot_explicit",
    "react",
    "plan_then_execute",
    "constitutional_verify_emit",
)

COMPILE_MODEL = "kimi-k2.6-cloud"  # L2 via LiteLLM :4000 (ADR-035 + ADR-046)
EVAL_MODEL = "deepseek-r1-7b"  # L1 local on the 3080 Ti (ADR-035 + EXP-053)
DEFAULT_SEEDS = 8

# MIPROv2 hyperparameters pinned at EXP-043 / F-033 tested values per
# ADR-046 §Decision. These propagate into the real --run mode's
# dspy.MIPROv2(...) call; they're surfaced here so the planned cost is
# reproducible.
MIPRO_HP = {
    "num_candidates": 10,
    "num_trials": 10,
    "init_temperature": 0.7,
    "max_bootstrapped_demos": 3,
    "max_labeled_demos": 3,
    "minibatch_size": 25,
    "num_threads": 4,
    "seed": 20260620,
}

# Split contract per ADR-046 §Decision §"Split contract".
SPLIT = {"train_frac": 0.60, "dev_frac": 0.20, "held_out_frac": 0.20, "rng_seed": 20260620}

# Budget cap per ADR-046 §Consequences "Harder: EXP-056 adds a 3-arm..."
COMPILE_BUDGET_USD = 50.0

logger = logging.getLogger(__name__)
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")


@dataclass(frozen=True)
class ArmCell:
    """A single (arm, surface, seed, suite) cell in the planned matrix.

    For the control + main compiled arms the surface is the body's
    deploy default (``cot_explicit`` per ADR-041's reasoning-trained
    recommendation). For the surface-pinned arm the surface is the
    placeholder ``<exp052-native>`` until EXP-052's readout pins it at
    dispatch time. The H2 cross-surface re-eval grid is a separate cell
    set keyed by (arm-mipro-compiled, surface, seed).
    """

    arm: str
    surface: str
    seed: int
    suite: str


@dataclass(frozen=True)
class SurfaceReevalCell:
    """A single (surface, seed) cell in the H2 cross-surface re-eval grid.

    Run against ``arm-mipro-compiled`` only, on the held-out 20% of the
    declared suite. Pass criterion (H2): max - min <= 0.03 absolute on
    the bootstrap mean across the 5 surfaces.
    """

    surface: str
    seed: int
    suite: str


def plan_arms(seeds: int, suite: str) -> list[ArmCell]:
    """Build the planned (arm x surface x seed) matrix.

    Three arms; each gets ``seeds`` seeds. The control + main compiled
    arms evaluate on the body's deploy-default surface (``cot_explicit``).
    The surface-pinned arm carries the placeholder ``<exp052-native>``
    until EXP-052's readout pins it.
    """

    cells: list[ArmCell] = []
    deploy_default = "cot_explicit"  # ADR-041 reasoning-trained recommendation
    pinned_placeholder = "<exp052-native>"
    for arm in ARMS:
        surface = deploy_default
        if arm == "arm-mipro-compiled-surface-pinned":
            surface = pinned_placeholder
        for seed in range(seeds):
            cells.append(ArmCell(arm=arm, surface=surface, seed=seed, suite=suite))
    return cells


def plan_surface_reeval(seeds: int, suite: str) -> list[SurfaceReevalCell]:
    """Build the H2 cross-surface re-eval grid.

    Five surfaces (per ADR-041 SURFACES) x ``seeds`` seeds, run against
    arm-mipro-compiled's held-out 20% only. Total: 5 x seeds cells, each
    spanning the held-out question subset (10 questions at suite v0.1;
    20 at suite v0.2).
    """

    cells: list[SurfaceReevalCell] = []
    for surface in SURFACES_EXPECTED:
        for seed in range(seeds):
            cells.append(SurfaceReevalCell(surface=surface, seed=seed, suite=suite))
    return cells


def check_dependencies() -> dict[str, bool]:
    """Check the un-met dispatch dependencies named in the pre-reg.

    Returns a dict mapping dependency-name → present (True/False). The
    scaffold prints this summary so the user can see at a glance what
    still needs to land before the real dispatch.

    Notes:
      - ``suite_v0.1`` is the minimum for smoke-mode plumbing; the real
        sweep needs ``suite_v0.2`` (100 questions) per the kill criterion.
      - ``exp053_readout`` and ``exp052_readout`` look for a
        ``readout.json`` in the experiment's analysis dir; the real
        readouts may use a different filename — adjust here when the
        EXP-053 driver lands its readout artifact.
      - ``surface_protocol`` and ``research_assistant_body`` are checked
        as filesystem presence only; the real --run mode will import
        them and validate.
    """

    return {
        "pre_reg_landed": PRE_REG_PATH.exists(),
        "adr_landed": ADR_PATH.exists(),
        "container_spec": CONTAINER_SPEC.exists(),
        "surface_protocol_module": SURFACE_PROTOCOL.exists(),
        "research_assistant_body": RESEARCH_ASSISTANT_BODY.exists(),
        "exp043_mipro_reference": EXP043_REFERENCE.exists(),
        "suite_v0.1": SUITE_V1.exists(),
        "suite_v0.2": SUITE_V2.exists(),
        "exp053_readout": EXP053_READOUT.exists(),
        "exp052_readout": EXP052_READOUT.exists(),
        "perturbed_twin_script": PERTURBED_TWIN_SCRIPT.exists(),
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description=(
            "EXP-056 MIPROv2 compile of research_assistant claim_extract "
            "+ draft prompts (SCAFFOLD ONLY — no compute, no model calls)."
        )
    )
    parser.add_argument(
        "--plan-only",
        action="store_true",
        help=(
            "Print the planned matrix + dependency check and exit. This "
            "is the only mode the scaffold supports; the real --run mode "
            "lands when EXP-056's un-met deps are filled."
        ),
    )
    parser.add_argument(
        "--seeds",
        type=int,
        default=DEFAULT_SEEDS,
        help=f"Seeds per cell (default {DEFAULT_SEEDS}, per ADR-004 N>=8).",
    )
    parser.add_argument(
        "--suite",
        type=str,
        default="research-assistant-labself-v0.1",
        choices=("research-assistant-labself-v0.1", "research-assistant-labself-v0.2"),
        help=(
            "Eval suite. v0.1 is smoke-mode (50q); v0.2 (100q) is the "
            "real-sweep gate per the EXP-056 kill criterion."
        ),
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=OUT_DIR,
        help=f"Output dir for plan.json (default {OUT_DIR}).",
    )
    args = parser.parse_args()

    logger.info("EXP-056 scaffold — pre-reg: %s", PRE_REG_PATH)
    logger.info("ADR: %s", ADR_PATH)
    logger.info("compile-time model: %s (L2 via LiteLLM)", COMPILE_MODEL)
    logger.info("eval-time model:    %s (L1 local)", EVAL_MODEL)

    arm_cells = plan_arms(seeds=args.seeds, suite=args.suite)
    reeval_cells = plan_surface_reeval(seeds=args.seeds, suite=args.suite)
    deps = check_dependencies()

    plan = {
        "exp_slug": "EXP-056",
        "pre_reg": str(PRE_REG_PATH.relative_to(REPO_ROOT)),
        "adr": str(ADR_PATH.relative_to(REPO_ROOT)),
        "compile_model": COMPILE_MODEL,
        "eval_model": EVAL_MODEL,
        "arms": list(ARMS),
        "surfaces_for_h2_reeval": list(SURFACES_EXPECTED),
        "deploy_default_surface": "cot_explicit",
        "split": SPLIT,
        "mipro_hyperparameters": MIPRO_HP,
        "compile_budget_usd": COMPILE_BUDGET_USD,
        "seeds": args.seeds,
        "suite": args.suite,
        "arm_cell_count": len(arm_cells),
        "reeval_cell_count": len(reeval_cells),
        "arm_cells_sample": [asdict(c) for c in arm_cells[:6]],
        "reeval_cells_sample": [asdict(c) for c in reeval_cells[:6]],
        "dependencies_present": deps,
        "ready_to_dispatch": all(deps.values()),
        "h1_floor_pp": 10,
        "h2_max_spread_pp": 3,
        "h3_extraction_recall_floor": 0.90,
        "h4_synergy_floor_pp": 3,
    }

    args.out.mkdir(parents=True, exist_ok=True)
    plan_path = args.out / "plan.json"
    plan_path.write_text(json.dumps(plan, indent=2) + "\n", encoding="utf-8")

    print("=" * 72)
    print("EXP-056 MIPROv2 compile of research_assistant — SCAFFOLD ONLY")
    print("=" * 72)
    print(f"Pre-reg: {PRE_REG_PATH}")
    print(f"ADR:     {ADR_PATH}")
    print(f"Compile-time model: {COMPILE_MODEL}  (L2 / LiteLLM)")
    print(f"Eval-time model:    {EVAL_MODEL}  (L1 / 3080 Ti, bf16)")
    print(f"Arms: {', '.join(ARMS)}")
    print(f"Suite: {args.suite}")
    print(f"Seeds per cell: {args.seeds}")
    print(f"Planned arm cells: {len(arm_cells)}")
    print(f"Planned H2 cross-surface re-eval cells: {len(reeval_cells)}")
    print(f"Surfaces (5, locked at ADR-041): {', '.join(SURFACES_EXPECTED)}")
    print(f"Compile budget cap: ${COMPILE_BUDGET_USD:.2f} (L2 kimi-k2.6-cloud)")
    print(f"Plan written: {plan_path}")
    print()
    print("Dependency check (per EXP-056 'Un-met dispatch dependencies'):")
    for name, present in deps.items():
        marker = "[OK]" if present else "[MISSING]"
        print(f"  {marker} {name}")
    print()
    print("scaffold only — no compute, no model calls, no MIPRO compile.")
    if not all(deps.values()):
        print(
            "run via lab-dispatch when ready (fill missing deps, "
            "expand suite to v0.2, finish EXP-053 + EXP-052 first)."
        )
    else:
        print(
            "all deps present — but this driver is still scaffold-only. "
            "Replace with the real --run implementation before dispatching."
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
