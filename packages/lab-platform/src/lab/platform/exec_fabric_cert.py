# LAB_COMPLETION_EXEMPT: pure cert-support logic, no LLM dispatch.
"""Execution Fabric certification support — pure matrix + equivalence logic.

The GPU/paid tier-serving certification (``scripts/certify_execution_fabric.py``)
needs two pure, offline-testable pieces of logic that must NOT drag in the HTTP
dispatch chokepoint or a live proxy:

* The **no-skip engine/tier matrix** — one cell per ``(engine, tier)`` group that
  is actually present in the live serving catalog, so no engine/tier combination
  can be silently skipped (the honest-cert property the sibling layer
  certificates enforce). Every cell carries an explicit gate class.
* The **gate disposition** — which cells run unconditionally (tier-0
  direct-ollama), which are held behind ``LAB_EXEC_FABRIC_GPU=1`` (the VRAM-heavy
  local engines llama-swap / SGLang), which are held behind explicit paid
  authorization (tier-1 cloud), and which are structurally inert (tier-2
  frontier, refused by the ADR-035 admission guard).
* The **cross-tier equivalence** reducer (EXEC-08) — the same deterministic
  prompt across tiers must produce equivalent structured results within a
  tolerance. The extraction + agreement math lives here so it is reproducible and
  unit-testable with fabricated per-tier outputs (no model needed).

No I/O, no network, no DB. Sits in ``lab.platform`` next to the modules it
certifies (:mod:`serving_catalog`, :mod:`route_policy`, :mod:`frontier_audit`).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Literal

from lab.observability.model_catalog import Tier
from lab.platform.serving_catalog import ServingCatalog, get_serving_catalog

#: Local engines that are VRAM-heavy — a real completion loads a big local
#: server onto the single 12 GB GPU, so these cells are gated behind an explicit
#: ``LAB_EXEC_FABRIC_GPU=1`` opt-in (do not run them while the GPU is busy).
GPU_LOCAL_ENGINES: frozenset[str] = frozenset({"llama-swap", "sglang"})

#: Preference order for the tier-0 ``ollama`` representative: pick the SMALLEST /
#: cheapest-to-load model available in the cell so the unconditional tier-0 leg
#: (which may run even under GPU contention via ollama's hot-swap) does not evict
#: a large resident model. Any alias not present in the cell is skipped.
OLLAMA_SMALL_PREFERENCE: tuple[str, ...] = (
    "granite4-tiny-h",
    "nemotron-3-nano-4b",
    "qwen3-4b",
    "qwen3-4b-ft-toolcall-q4-latest",
    "llama3.1-8b-q4",
    "qwen2.5-7b-instruct",
    "qwen3-8b",
)

GateClass = Literal["local_ollama", "gpu_local", "paid_cloud", "frontier"]
Disposition = Literal["run", "gated_gpu", "gated_paid", "frontier_inert"]

#: The deterministic cross-tier equivalence prompt + reference answer (EXEC-08).
#: 17 + 25 = 42; the extraction takes the LAST integer in the reply so a model
#: that echoes the operands ("17 + 25 = 42") still resolves to 42.
EQUIV_PROMPT: str = (
    "You are a calculator. Compute 17 + 25. Reply with ONLY the resulting integer and nothing else."
)
EQUIV_REFERENCE: int = 42


@dataclass(frozen=True, slots=True)
class MatrixCell:
    """One ``(engine, tier)`` cell of the no-skip serving matrix."""

    engine: str
    tier: Tier
    layer: str
    gate_class: GateClass
    certified: bool
    #: The alias the driver actually calls for this cell (a representative).
    representative: str
    #: Every enabled alias that falls in this cell (for the certificate record).
    members: tuple[str, ...]


def gate_class(*, engine: str, tier: Tier) -> GateClass:
    """Classify a route's certification gate from its engine + spend tier."""
    if tier >= 2:
        return "frontier"
    if tier == 1:
        return "paid_cloud"
    if engine in GPU_LOCAL_ENGINES:
        return "gpu_local"
    return "local_ollama"


def cell_disposition(cell: MatrixCell, *, stub: bool, gpu_ok: bool, paid_ok: bool) -> Disposition:
    """Resolve whether a cell runs a real completion, given the gate flags.

    * ``local_ollama`` (tier-0 direct ollama) runs unconditionally — including in
      ``--stub`` mode, where it is the plumbing-proving leg.
    * ``gpu_local`` (llama-swap / SGLang) runs only when ``gpu_ok`` AND not stub.
    * ``paid_cloud`` (tier-1) runs only when ``paid_ok`` AND not stub.
    * ``frontier`` (tier-2) is always ``frontier_inert`` — never dispatched; the
      driver instead asserts the ADR-035 admission guard refuses it.

    ``--stub`` forces every GPU / paid cell to its gated disposition regardless of
    the env flags, so the structural mode can never touch VRAM-heavy or paid
    routes.
    """
    gc = cell.gate_class
    if gc == "frontier":
        return "frontier_inert"
    if gc == "paid_cloud":
        return "run" if (paid_ok and not stub) else "gated_paid"
    if gc == "gpu_local":
        return "run" if (gpu_ok and not stub) else "gated_gpu"
    return "run"


def _pick_representative(engine: str, members: list[str]) -> str:
    """Pick the representative alias for a cell (smallest tier-0 ollama first)."""
    if engine == "ollama":
        for pref in OLLAMA_SMALL_PREFERENCE:
            if pref in members:
                return pref
    return sorted(members)[0]


def build_matrix(catalog: ServingCatalog | None = None) -> list[MatrixCell]:
    """Build the no-skip ``(engine, tier)`` matrix from the live serving catalog.

    Only ENABLED routes are cellified (a hard-disabled alias carries no traffic).
    Every distinct ``(engine, tier)`` combination present becomes exactly one
    cell; nothing is skipped. Cells are returned deterministically ordered by
    ``(tier, engine)`` so the certificate is reproducible.
    """
    cat = catalog or get_serving_catalog()
    groups: dict[tuple[str, Tier], list[str]] = {}
    for name in cat.enabled_names():
        route = cat.require(name)
        groups.setdefault((route.engine, route.tier), []).append(name)
    cells: list[MatrixCell] = []
    for (engine, tier), members in sorted(groups.items(), key=lambda kv: (kv[0][1], kv[0][0])):
        rep = _pick_representative(engine, members)
        # layer + certified are read from the representative route (all members
        # of a cell share engine + tier; layer/certified follow from those).
        rep_route = cat.require(rep)
        cells.append(
            MatrixCell(
                engine=engine,
                tier=tier,
                layer=rep_route.layer,
                gate_class=gate_class(engine=engine, tier=tier),
                certified=rep_route.certified,
                representative=rep,
                members=tuple(sorted(members)),
            )
        )
    return cells


def extract_integer(text: str | None) -> int | None:
    """Extract the model's integer answer — the LAST integer in the reply.

    Robust to a model that echoes the operands or wraps the answer in prose;
    returns ``None`` when the reply contains no digits.
    """
    if not text:
        return None
    matches = re.findall(r"-?\d+", text)
    return int(matches[-1]) if matches else None


@dataclass(slots=True)
class EquivalenceReport:
    """Cross-tier structured-equivalence verdict (EXEC-08)."""

    reference: int
    tolerance: int
    per_cell: dict[str, int | None] = field(default_factory=dict)
    n_tiers: int = 0
    all_present: bool = False
    equivalent: bool = False
    max_abs_dev: int | None = None
    note: str = ""

    def as_dict(self) -> dict[str, object]:
        return {
            "reference": self.reference,
            "tolerance": self.tolerance,
            "per_cell": dict(self.per_cell),
            "n_tiers": self.n_tiers,
            "all_present": self.all_present,
            "equivalent": self.equivalent,
            "max_abs_dev": self.max_abs_dev,
            "note": self.note,
        }


def equivalence_report(
    extracted: dict[str, int | None],
    *,
    reference: int = EQUIV_REFERENCE,
    tolerance: int = 0,
) -> EquivalenceReport:
    """Reduce per-cell extracted answers into a cross-tier equivalence verdict.

    Equivalence (EXEC-08) requires: at least two distinct cells produced an
    answer, EVERY cell that ran produced a parseable answer, and every answer is
    within ``tolerance`` of the ``reference``. Fewer than two cells is recorded
    honestly as not-cross-tier (``equivalent=False`` with a note) rather than a
    vacuous pass — the single-tier stub run must not read as a cross-tier PASS.
    """
    present = {k: v for k, v in extracted.items() if v is not None}
    devs = [abs(v - reference) for v in present.values()]
    max_dev = max(devs) if devs else None
    all_present = len(extracted) > 0 and len(present) == len(extracted)
    if len(extracted) < 2:
        note = (
            f"only {len(extracted)} tier(s) ran — cross-tier equivalence needs >=2 "
            "distinct tiers; run the full GPU/paid matrix to certify EXEC-08"
        )
        equivalent = False
    elif not all_present:
        missing = sorted(k for k, v in extracted.items() if v is None)
        note = f"unparseable answer from: {missing}"
        equivalent = False
    elif max_dev is not None and max_dev > tolerance:
        note = f"max abs deviation {max_dev} > tolerance {tolerance}"
        equivalent = False
    else:
        note = "all tiers agree within tolerance"
        equivalent = True
    return EquivalenceReport(
        reference=reference,
        tolerance=tolerance,
        per_cell=dict(extracted),
        n_tiers=len(extracted),
        all_present=all_present,
        equivalent=equivalent,
        max_abs_dev=max_dev,
        note=note,
    )


__all__ = [
    "EQUIV_PROMPT",
    "EQUIV_REFERENCE",
    "GPU_LOCAL_ENGINES",
    "OLLAMA_SMALL_PREFERENCE",
    "Disposition",
    "EquivalenceReport",
    "GateClass",
    "MatrixCell",
    "build_matrix",
    "cell_disposition",
    "equivalence_report",
    "extract_integer",
    "gate_class",
]
