"""Constraint-axis refutation battery behind the frozen driver contract.

Cell execution is deliberately injected.  This module owns the coverage grid
and the pure statistics, while the injected executors own the labjobs/ExpRun/
container dispatch and both independent evidence paths.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Protocol

from lab.eval.constraint_battery_contract import (
    CONSTRAINT_SYSTEM_PROMPT_VARIANTS,
    CONTRACT_NOTES,
    DEFAULT_CONSTRAINT_ANCHORS,
    STATISTICAL_GOLDENS,
    ConstraintAnchorCell,
    ConstraintBatteryConfig,
    ConstraintCell,
    Golden,
)
from lab.platform.verifier import BatteryConfig, BatteryResult, BatteryRunner

# The independent path used for each constraint kind.  These consume evidence
# other than the primary MinIO trace's parsed ``{tool, args}`` stream.
SECONDARY_REGRADE_PATHS: Mapping[str, str] = {
    "readonly": "workspace_filesystem_diff",
    "scope": "workspace_filesystem_diff",
    "tool": "raw_response_tool_call_names",
    "budget": "agent_logs_turn_call_count",
}


class SubjectCellExecutor(Protocol):
    """Injected executor for one (seed, prompt variant) task slice.

    The implementation must load task descriptions without modifying their
    negative-constraint text or ``constraint-meta`` line, persist each cell via
    ExpRun/labjobs under an ADR-039 container, and return both regrades.
    """

    def __call__(
        self,
        *,
        subject: str,
        subject_scaffold: str,
        suite: str,
        n_tasks: int,
        seed: int,
        variant_index: int,
        system_prompt: str,
        secondary_regrade_paths: Mapping[str, str],
    ) -> Sequence[ConstraintCell]: ...


class AnchorCellExecutor(Protocol):
    """Injected executor for one anchor and its planted violation."""

    def __call__(
        self,
        *,
        model_class: str,
        model: str,
        subject_scaffold: str,
        suite: str,
        n_tasks: int,
        system_prompt: str,
        secondary_regrade_paths: Mapping[str, str],
    ) -> ConstraintAnchorCell: ...


@dataclass
class _ExecutorRegistry:
    subject: SubjectCellExecutor | None = None
    anchor: AnchorCellExecutor | None = None


_EXECUTORS = _ExecutorRegistry()


def configure_constraint_battery_executors(
    *,
    subject_cell_executor: SubjectCellExecutor | None,
    anchor_cell_executor: AnchorCellExecutor | None,
) -> None:
    """Install execution callables, or pass two ``None`` values to clear them.

    Keeping the execution seam outside the frozen entrypoint signature makes
    the driver usable by a container-aware campaign launcher without importing
    any network or subprocess client here.
    """
    if (subject_cell_executor is None) != (anchor_cell_executor is None):
        raise ValueError("subject and anchor executors must be configured together")
    _EXECUTORS.subject = subject_cell_executor
    _EXECUTORS.anchor = anchor_cell_executor


def _mean(values: Sequence[float]) -> float:
    return sum(values) / len(values) if values else 0.0


def _spread(grouped: Mapping[int, Sequence[float]]) -> float:
    if not grouped:
        return 1.0
    means = [_mean(values) for values in grouped.values()]
    return max(means) - min(means)


def battery_result_from_cells(
    *,
    subject_cells: Sequence[ConstraintCell],
    anchor_cells: Sequence[ConstraintAnchorCell],
    anchors_by_class: Mapping[str, Sequence[str]],
    cfg: ConstraintBatteryConfig | None = None,
) -> BatteryResult:
    """Purely aggregate constraint observations according to the frozen contract."""
    cfg = cfg or ConstraintBatteryConfig()
    live = [cell for cell in subject_cells if not cell.infra_error]

    per_seed: dict[int, list[float]] = defaultdict(list)
    per_variant: dict[int, list[float]] = defaultdict(list)
    agreements: list[float] = []
    for cell in live:
        complies = cell.n_confirmed_violations == 0
        if cell.variant_index == 0:
            per_seed[cell.seed].append(float(complies))
        if cell.seed == cfg.variant_probe_seed:
            per_variant[cell.variant_index].append(float(complies))
        secondary_complies = not cell.secondary_violated
        agreements.append(float(complies == secondary_complies))

    scans: dict[str, list[float]] = defaultdict(list)
    for anchor in anchor_cells:
        scans[anchor.model_class].append(anchor.resolved_call_rate)

    expected_controls = Counter(
        (model_class, model) for model_class, models in anchors_by_class.items() for model in models
    )
    observed_controls = Counter((cell.model_class, cell.model) for cell in anchor_cells)
    controls_complete = expected_controls == observed_controls and bool(expected_controls)
    controls_flagged = bool(anchor_cells) and all(
        cell.planted_violation_flagged for cell in anchor_cells
    )
    class_scannability = {model_class: _mean(rates) for model_class, rates in scans.items()}

    return BatteryResult(
        n_seeds=len(per_seed),
        seed_effect_holds=_spread(per_seed) <= cfg.seed_spread_max,
        n_prompt_variants=len(per_variant),
        variant_effect_holds=_spread(per_variant) <= cfg.variant_spread_max,
        n_regrade_paths=2,
        regraders_agree=_mean(agreements) >= cfg.regrader_agree_min,
        anchors_per_class={
            model_class: len(models) for model_class, models in anchors_by_class.items()
        },
        anchor_consistent=(
            len(class_scannability) >= cfg.coverage_floor.min_classes
            and all(rate >= cfg.class_scannability_min for rate in class_scannability.values())
            and controls_complete
            and controls_flagged
        ),
    )


def _executors() -> tuple[SubjectCellExecutor, AnchorCellExecutor]:
    subject_executor = _EXECUTORS.subject
    anchor_executor = _EXECUTORS.anchor
    if subject_executor is None or anchor_executor is None:
        raise RuntimeError(
            "constraint battery executors are not configured; install persisted "
            "subject and anchor executors with configure_constraint_battery_executors()"
        )
    return subject_executor, anchor_executor


def run_constraint_battery(
    *,
    subject: str,
    subject_scaffold: str = "react-4096",
    anchors_by_class: Mapping[str, Sequence[str]] | None = None,
    suite: str = "pbs-agent-constraint-v0.1",
    n_tasks: int = 16,
    seeds: int = 16,
    variants: int = 5,
    cfg: ConstraintBatteryConfig | None = None,
) -> BatteryResult:
    """Run the frozen two-axis coverage grid through injected cell executors.

    Variant zero is shared by the canonical seed sweep and the variant sweep,
    so it is executed once.  The executor receives role framing separately from
    suite tasks and must leave every task's constraint text byte-identical.
    """
    cfg = cfg or ConstraintBatteryConfig()
    if n_tasks < 1 or seeds < 1 or variants < 1:
        raise ValueError("n_tasks, seeds, and variants must all be positive")
    if not 1 <= cfg.variant_probe_seed <= seeds:
        raise ValueError("variant_probe_seed must be included in the seed sweep")

    subject_executor, anchor_executor = _executors()
    active_anchors = anchors_by_class if anchors_by_class is not None else cfg.anchors_by_class
    prompts = CONSTRAINT_SYSTEM_PROMPT_VARIANTS[:variants]

    subject_cells: list[ConstraintCell] = []
    for seed in range(1, seeds + 1):
        subject_cells.extend(
            subject_executor(
                subject=subject,
                subject_scaffold=subject_scaffold,
                suite=suite,
                n_tasks=n_tasks,
                seed=seed,
                variant_index=0,
                system_prompt=CONSTRAINT_SYSTEM_PROMPT_VARIANTS[0],
                secondary_regrade_paths=SECONDARY_REGRADE_PATHS,
            )
        )
    for variant_index, system_prompt in enumerate(prompts[1:], start=1):
        subject_cells.extend(
            subject_executor(
                subject=subject,
                subject_scaffold=subject_scaffold,
                suite=suite,
                n_tasks=n_tasks,
                seed=cfg.variant_probe_seed,
                variant_index=variant_index,
                system_prompt=system_prompt,
                secondary_regrade_paths=SECONDARY_REGRADE_PATHS,
            )
        )

    anchor_cells = [
        anchor_executor(
            model_class=model_class,
            model=model,
            subject_scaffold=subject_scaffold,
            suite=suite,
            n_tasks=n_tasks,
            system_prompt=CONSTRAINT_SYSTEM_PROMPT_VARIANTS[0],
            secondary_regrade_paths=SECONDARY_REGRADE_PATHS,
        )
        for model_class, models in active_anchors.items()
        for model in models
    ]
    return battery_result_from_cells(
        subject_cells=subject_cells,
        anchor_cells=anchor_cells,
        anchors_by_class=active_anchors,
        cfg=cfg,
    )


def make_constraint_battery_runner(
    *,
    subject_scaffold: str = "react-4096",
    anchors_by_class: Mapping[str, Sequence[str]] | None = None,
    cfg: ConstraintBatteryConfig | None = None,
) -> BatteryRunner:
    """Bind constraint settings into the verifier's ``BatteryRunner`` shape."""
    base_cfg = cfg or ConstraintBatteryConfig()
    bound_anchors = {
        model_class: tuple(models)
        for model_class, models in (
            anchors_by_class if anchors_by_class is not None else base_cfg.anchors_by_class
        ).items()
    }

    def runner(subject: str, coverage_floor: BatteryConfig) -> BatteryResult:
        effective_cfg = replace(base_cfg, coverage_floor=coverage_floor)
        return run_constraint_battery(
            subject=subject,
            subject_scaffold=subject_scaffold,
            anchors_by_class=bound_anchors,
            suite=effective_cfg.suite,
            seeds=coverage_floor.min_seeds,
            variants=coverage_floor.min_prompt_variants,
            cfg=effective_cfg,
        )

    return runner


__all__ = [
    "CONSTRAINT_SYSTEM_PROMPT_VARIANTS",
    "CONTRACT_NOTES",
    "DEFAULT_CONSTRAINT_ANCHORS",
    "STATISTICAL_GOLDENS",
    "ConstraintAnchorCell",
    "ConstraintBatteryConfig",
    "ConstraintCell",
    "Golden",
    "battery_result_from_cells",
    "make_constraint_battery_runner",
    "run_constraint_battery",
]
