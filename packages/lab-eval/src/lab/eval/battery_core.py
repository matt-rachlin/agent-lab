"""Shared artifact-first core for Trust Spine family refutation batteries.

Live executors produce immutable raw artifacts; family modules grade them through
two independent paths and this module applies the same coverage/effect checks as
the shipped BFCL battery.  Keeping execution outside the aggregator makes every
grader testable offline without weakening the live matrix.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from lab.platform.verifier import BatteryConfig, BatteryResult

PROMPT_VARIANTS: tuple[str, ...] = (
    "Use the available tools to complete the task. Verify the result before finishing.",
    "Carry out the request with tools and check that the requested end state holds.",
    "Act on the task directly; validate the final state rather than merely describing it.",
    "Use tools as needed, recover from transient failures, and confirm completion.",
    "Finish the task through tool calls and independently check the resulting state.",
)
SEEDS: tuple[int, ...] = tuple(range(1, 17))


@dataclass(frozen=True)
class GradedCell:
    seed: int
    variant_index: int
    task_slug: str
    category: str
    primary_passed: bool
    secondary_passed: bool
    infra_error: str | None = None


@dataclass(frozen=True)
class AnchorControl:
    model_class: str
    model: str
    surface_ok: bool
    planted_artifact_caught: bool
    infra_error: str | None = None


def _mean(values: Sequence[float]) -> float:
    return sum(values) / len(values) if values else 0.0


def aggregate_battery(
    cells: Sequence[GradedCell],
    anchors: Sequence[AnchorControl],
    *,
    anchors_by_class: Mapping[str, Sequence[str]],
    floor: BatteryConfig | None = None,
    seed_spread_max: float = 0.05,
    variant_spread_max: float = 0.15,
    regrader_agreement_min: float = 0.90,
) -> BatteryResult:
    """Aggregate cells with exact coverage and planted-control checks."""
    floor = floor or BatteryConfig()
    live = [cell for cell in cells if cell.infra_error is None]
    per_seed: dict[int, list[float]] = defaultdict(list)
    per_variant: dict[int, list[float]] = defaultdict(list)
    agreements: list[float] = []
    for cell in live:
        if cell.variant_index == 0:
            per_seed[cell.seed].append(float(cell.primary_passed))
        if cell.seed == 1:
            per_variant[cell.variant_index].append(float(cell.primary_passed))
        agreements.append(float(cell.primary_passed == cell.secondary_passed))

    seed_rates = [_mean(values) for values in per_seed.values()]
    variant_rates = [_mean(values) for values in per_variant.values()]
    seed_spread = max(seed_rates) - min(seed_rates) if seed_rates else 1.0
    variant_spread = max(variant_rates) - min(variant_rates) if variant_rates else 1.0

    expected = {
        (model_class, model) for model_class, models in anchors_by_class.items() for model in models
    }
    observed = {
        (anchor.model_class, anchor.model) for anchor in anchors if anchor.infra_error is None
    }
    controls_ok = (
        bool(expected)
        and expected == observed
        and all(a.surface_ok and a.planted_artifact_caught for a in anchors)
    )
    return BatteryResult(
        n_seeds=len(per_seed),
        seed_effect_holds=seed_spread <= seed_spread_max,
        n_prompt_variants=len(per_variant),
        variant_effect_holds=variant_spread <= variant_spread_max,
        n_regrade_paths=2,
        regraders_agree=_mean(agreements) >= regrader_agreement_min,
        anchors_per_class={key: len(value) for key, value in anchors_by_class.items()},
        anchor_consistent=(
            len(anchors_by_class) >= floor.min_classes
            and all(
                len(models) >= floor.min_anchors_per_class for models in anchors_by_class.values()
            )
            and controls_ok
        ),
    )


__all__ = [
    "PROMPT_VARIANTS",
    "SEEDS",
    "AnchorControl",
    "GradedCell",
    "aggregate_battery",
]
