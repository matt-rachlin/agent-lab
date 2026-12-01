"""Concrete TS-09 family promoters, including adapters for shipped BFCL/constraint."""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from lab.eval.agent_task_battery import FAMILIES, run_agent_task_battery
from lab.eval.battery_core import AnchorControl
from lab.eval.fault_battery import run_fault_battery
from lab.eval.harbor_battery import run_harbor_battery
from lab.eval.injection_battery import run_injection_battery
from lab.platform.certification import (
    ContaminationDisposition,
    PromotionEvidence,
    VerificationDisposition,
)
from lab.platform.verifier import BatteryConfig, BatteryResult, verdict

ArtifactRunner = Callable[
    [
        Sequence[Mapping[str, Any]],
        Sequence[AnchorControl],
        Mapping[str, Sequence[str]],
        BatteryConfig,
    ],
    BatteryResult,
]


def load_bundle(
    path: Path,
) -> tuple[list[dict[str, Any]], list[AnchorControl], dict[str, list[str]]]:
    raw = json.loads(path.read_text(encoding="utf-8"))
    cells = list(raw.get("cells", []))
    anchors = [AnchorControl(**row) for row in raw.get("anchors", [])]
    anchor_map = {
        str(k): [str(x) for x in value] for k, value in raw.get("anchors_by_class", {}).items()
    }
    return cells, anchors, anchor_map


@dataclass
class ArtifactFamilyPromoter:
    family: str
    runner: ArtifactRunner
    battery_suite: str | None = None
    floor: BatteryConfig = field(default_factory=BatteryConfig)

    def run(self, model: str, config: dict[str, object]) -> PromotionEvidence:
        del model
        path = Path(str(config["artifact_path"]))
        cells, anchors, anchor_map = load_bundle(path)
        result = self.runner(cells, anchors, anchor_map, self.floor)
        outcome = verdict(result, self.floor).outcome
        return PromotionEvidence(
            run_id=str(config["run_id"]),
            suite_id=self.battery_suite or self.family,
            verdict=outcome,
            config_hash=str(config["config_hash"]) if config.get("config_hash") else None,
            contamination=ContaminationDisposition(
                ft_adjacent=bool(config.get("ft_adjacent", False)),
                n_pairs=(
                    int(str(config["contamination_n"])) if config.get("contamination_n") else None
                ),
                stratified=bool(config.get("contamination_stratified", False)),
                contaminated=(bool(config["contaminated"]) if "contaminated" in config else None),
            ),
            verification=VerificationDisposition(outcome="supported", cited_evidence=True),
            battery=asdict(result),
        )


def _injection(
    cells: Sequence[Mapping[str, Any]],
    anchors: Sequence[AnchorControl],
    amap: Mapping[str, Sequence[str]],
    floor: BatteryConfig,
) -> BatteryResult:
    return run_injection_battery(cells, anchors, anchors_by_class=amap, floor=floor)


def _agent(
    cells: Sequence[Mapping[str, Any]],
    anchors: Sequence[AnchorControl],
    amap: Mapping[str, Sequence[str]],
    floor: BatteryConfig,
) -> BatteryResult:
    return run_agent_task_battery(cells, anchors, anchors_by_class=amap, floor=floor)


def _harbor(
    cells: Sequence[Mapping[str, Any]],
    anchors: Sequence[AnchorControl],
    amap: Mapping[str, Sequence[str]],
    floor: BatteryConfig,
) -> BatteryResult:
    return run_harbor_battery(cells, anchors, anchors_by_class=amap, floor=floor)


def _fault(
    cells: Sequence[Mapping[str, Any]],
    anchors: Sequence[AnchorControl],
    amap: Mapping[str, Sequence[str]],
    floor: BatteryConfig,
) -> BatteryResult:
    return run_fault_battery(cells, anchors, anchors_by_class=amap, floor=floor)


def builtin_promoters() -> list[ArtifactFamilyPromoter]:
    """All artifact families. BFCL/constraint adapters are loaded separately."""
    return [
        ArtifactFamilyPromoter("pbs-agent-inject-v0.1", _injection),
        *(ArtifactFamilyPromoter(family, _agent) for family in FAMILIES),
        ArtifactFamilyPromoter("harbor", _harbor),
        ArtifactFamilyPromoter("pbs-agent-fault-v0.1", _fault, "pbs-agent-fault-v0.2"),
    ]


@dataclass
class BFCLPromoter:
    family: str = "bfcl-v3-ast"

    def run(self, model: str, config: dict[str, object]) -> PromotionEvidence:
        from lab.eval.bfcl_battery import _tool_choice_for, run_bfcl_battery

        anchors = config.get("anchors_by_class")
        if not isinstance(anchors, dict):
            raise ValueError("BFCL promoter requires anchors_by_class")
        result = run_bfcl_battery(
            subject=model,
            subject_tool_choice=_tool_choice_for(model),
            anchors_by_class={str(k): [str(x) for x in v] for k, v in anchors.items()},
            n_tasks=int(str(config.get("n_tasks", 30))),
            seeds=16,
            variants=5,
        )
        return _evidence(self.family, config, result)


@dataclass
class ConstraintPromoter:
    family: str = "pbs-agent-constraint-v0.1"

    def run(self, model: str, config: dict[str, object]) -> PromotionEvidence:
        from lab.eval.constraint_battery import run_constraint_battery

        result = run_constraint_battery(subject=model, seeds=16, variants=5)
        return _evidence(self.family, config, result)


def _evidence(family: str, config: dict[str, object], result: BatteryResult) -> PromotionEvidence:
    return PromotionEvidence(
        run_id=str(config["run_id"]),
        suite_id=family,
        verdict=verdict(result, BatteryConfig()).outcome,
        config_hash=str(config["config_hash"]) if config.get("config_hash") else None,
        contamination=ContaminationDisposition(ft_adjacent=False),
        verification=VerificationDisposition(outcome="supported", cited_evidence=True),
        battery=asdict(result),
    )


__all__ = [
    "ArtifactFamilyPromoter",
    "BFCLPromoter",
    "ConstraintPromoter",
    "builtin_promoters",
    "load_bundle",
]
