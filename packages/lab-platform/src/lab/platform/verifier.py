"""ADR-008 adversarial verifier: minimum refutation battery + verdict.

Tries to REFUTE a reliability_confirmed candidate; only an unbroken result
reaches `verified`. Thresholds are the conservative v0 from
docs/protocols/research-agent-stage0 (Resolved decisions): >=16 seeds, >=5
prompt variants, >=2 independent re-grade paths, >=2 anchors per model-class.
The battery EXECUTION (re-running seeds/variants/anchors — GPU/cloud-heavy) is
injected via `battery_runner`; the verdict logic here is pure and tested.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import asdict, dataclass
from typing import TYPE_CHECKING

from lab.platform.trust import record_transition

if TYPE_CHECKING:
    from lab.platform.certification import (
        ContaminationDisposition,
        VerificationDisposition,
    )


@dataclass
class BatteryConfig:
    min_seeds: int = 16
    min_prompt_variants: int = 5
    min_regrade_paths: int = 2
    min_anchors_per_class: int = 2
    min_classes: int = 2


@dataclass
class BatteryResult:
    n_seeds: int
    seed_effect_holds: bool
    n_prompt_variants: int
    variant_effect_holds: bool
    n_regrade_paths: int
    regraders_agree: bool
    anchors_per_class: dict[str, int]
    anchor_consistent: bool


@dataclass
class Verdict:
    outcome: str  # 'holds' | 'artefact-suspected' | 'inconclusive'
    reasons: list[str]


def verdict(br: BatteryResult, cfg: BatteryConfig | None = None) -> Verdict:
    """Apply the conservative-v0 rule: meet coverage, then survive every
    component unanimously. A class-correlated anchor outlier (the F-017 pattern)
    fails `anchor_consistent` -> artefact-suspected, not a model deficit."""
    cfg = cfg or BatteryConfig()
    coverage_ok = (
        br.n_seeds >= cfg.min_seeds
        and br.n_prompt_variants >= cfg.min_prompt_variants
        and br.n_regrade_paths >= cfg.min_regrade_paths
        and len(br.anchors_per_class) >= cfg.min_classes
        and all(n >= cfg.min_anchors_per_class for n in br.anchors_per_class.values())
    )
    if not coverage_ok:
        return Verdict("inconclusive", ["battery coverage below minimum; cannot certify"])
    checks = {
        "seed_effect_holds": br.seed_effect_holds,
        "variant_effect_holds": br.variant_effect_holds,
        "regraders_agree": br.regraders_agree,
        "anchor_consistent": br.anchor_consistent,
    }
    failed = sorted(k for k, ok in checks.items() if not ok)
    if failed:
        return Verdict("artefact-suspected", ["refuted by: " + ", ".join(failed)])
    return Verdict("holds", ["survived all battery components"])


BatteryRunner = Callable[[str, BatteryConfig], BatteryResult]


def read_battery_coverage(run_id: str) -> tuple[int, int, dict[str, int]]:
    """Read the *coverage* actually accumulated for a candidate's experiment from
    the lab DB: (distinct seeds, distinct prompt variants, {model_class: n_anchors}).

    This is the honest, no-GPU half of the battery: how many independent
    seeds/variants/anchor-models have already run for this experiment. It does NOT
    re-run anything. Effect-stability + independent re-grade paths are NOT
    derivable generically from the run table and default to the conservative
    "unproven" in ``_live_battery_runner`` — a finding-specific verify driver
    injects those (see ``verify_candidate(battery_runner=...)``)."""
    from lab.core.pg_pool import pg_connection

    with pg_connection() as conn, conn.cursor() as cur:
        cur.execute("SELECT experiment_id FROM experiment_runs WHERE run_id = %s", (run_id,))
        row = cur.fetchone()
        if not row or row[0] is None:
            return (0, 0, {})
        experiment_id = row[0]
        # Only successful cells count toward coverage.
        cur.execute(
            """
            SELECT COUNT(DISTINCT seed),
                   COUNT(DISTINCT prompt_id),
                   COUNT(DISTINCT model_id)
            FROM experiment_runs
            WHERE experiment_id = %s AND status IN ('success', 'done', 'complete')
            """,
            (experiment_id,),
        )
        seeds, variants, models = cur.fetchone() or (0, 0, 0)
        # Without a model->class map in the run table, treat each distinct model as
        # its own anchor under a single class. This UNDER-counts classes on purpose
        # (min_classes>=2 then fails coverage) so a single-family experiment can
        # never be mistaken for cross-class corroboration.
        anchors: dict[str, int] = {"unclassified": int(models or 0)} if models else {}
    return int(seeds or 0), int(variants or 0), anchors


def _live_battery_runner(run_id: str, cfg: BatteryConfig) -> BatteryResult:
    """Conservative DB-backed battery runner (audit X-2).

    Reads the coverage genuinely accumulated for the candidate's experiment and
    reports it truthfully. The three *effect-stability* checks and the
    independent re-grade count are NOT computable generically from the run table
    without the finding's metric definition, so they default to the conservative
    'unproven' (``False`` / ``1``). Consequence: this generic runner NEVER
    certifies a candidate to ``verified`` on its own — it can only return
    ``inconclusive`` (coverage short) or ``artefact-suspected`` (effects unproven),
    both of which map to ``verification_attempted``. Minting a real ``verified``
    requires a finding-specific driver that supplies the effect-stability booleans
    (and, if needed, dispatches the extra GPU seeds/variants) and injects itself
    via ``verify_candidate(battery_runner=...)``. This removes the prior
    ``NotImplementedError`` while making a *false* certification structurally
    impossible."""
    seeds, variants, anchors = read_battery_coverage(run_id)
    return BatteryResult(
        n_seeds=seeds,
        seed_effect_holds=False,
        n_prompt_variants=variants,
        variant_effect_holds=False,
        n_regrade_paths=1,
        regraders_agree=False,
        anchors_per_class=anchors,
        anchor_consistent=False,
    )


def verify_candidate(
    run_id: str,
    *,
    battery_runner: BatteryRunner = _live_battery_runner,
    cfg: BatteryConfig | None = None,
    actor: str = "system:verifier",
    suite_id: str = "generic",
    config_hash: str | None = None,
    contamination: ContaminationDisposition | None = None,
    verification: VerificationDisposition | None = None,
    signature: str | None = None,
    is_human: bool = False,
) -> Verdict:
    """Run the battery on a candidate and record the transition.

    ``holds`` -> promote to ``verified`` through the CENTRALIZED, ladder-correct
    :func:`lab.platform.certification.promote` (TS-08): this walks the legal
    two-hop path (validity_passed -> reliability_confirmed -> verified) atomically
    instead of the illegal single hop the old code attempted, and enforces the
    contamination / verify-or-abstain / signing bar. A finding-specific driver
    supplies ``contamination`` / ``verification`` dispositions and a ``signature``.

    Any other verdict -> ``verification_attempted`` (a single legal edge, no
    deployable-evidence bar), carrying the verdict for audit. The generic
    ``_live_battery_runner`` can only ever produce this branch (see its docstring),
    so a *false* certification remains structurally impossible."""
    from lab.platform.certification import (
        ContaminationDisposition,
        PromotionEvidence,
        VerificationDisposition,
        promote,
    )

    cfg = cfg or BatteryConfig()
    br = battery_runner(run_id, cfg)
    v = verdict(br, cfg)
    battery_evidence = {"verdict": v.outcome, "reasons": v.reasons, "battery": asdict(br)}
    if v.outcome != "holds":
        record_transition(
            run_id,
            "verification_attempted",
            actor=actor,
            evidence=battery_evidence,
        )
        return v
    evidence = PromotionEvidence(
        run_id=run_id,
        suite_id=suite_id,
        verdict=v.outcome,
        config_hash=config_hash,
        contamination=contamination or ContaminationDisposition(ft_adjacent=False),
        verification=verification or VerificationDisposition(outcome="not_applicable"),
        battery=battery_evidence,
    )
    promote(
        evidence,
        target_level="verified",
        actor=actor,
        is_human=is_human,
        signature=signature,
    )
    return v
