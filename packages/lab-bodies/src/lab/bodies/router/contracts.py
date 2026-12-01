"""FROZEN router decision contract — single-vs-multi-agent routing.

This module is the *interface seam* between a task's cheap, pre-dispatch
features (:class:`RoutingSignals`) and the binary orchestration decision
(:class:`RouteDecision`) that selects the single-agent null arm or the
multi-agent (orchestrated) arm. It is the calibratable layer ADR-070
freezes; the numeric thresholds live in :class:`RouterConfig` and are the
only thing calibration is allowed to move.

Doctrine (F-030 gates #4/#5, ADR-070): **DEFAULT-SINGLE**. Every measured
equal-compute MAS comparison in the lab has lost to a single strong agent
(F-027, F-040). The router therefore returns ``single`` unless evidence in
the signals crosses an explicitly-configured threshold *and* escalation is
enabled. v0 ships the trivial default policy (``escalate_categories`` empty
→ never escalates); EXP-072's GO/KILL readout is what earns any non-empty
escalation threshold.

Contract invariants (all enforced by the frozen types + the reference
:func:`should_orchestrate`):

* **Deterministic** — ``should_orchestrate(signals, config=cfg)`` is a pure
  function of ``signals`` and ``config``. Same inputs → identical
  :class:`RouterVerdict` (including ``reasons`` ordering). No clock, no RNG,
  no I/O, no model call.
* **Never raises on unknown fields** — signals are ingested from arbitrary
  task metadata via :meth:`RoutingSignals.from_features`, which drops keys it
  does not recognise instead of raising. ``should_orchestrate`` reads only
  typed fields, so it cannot fault on an unexpected feature.
* **Logs every decision** — ``should_orchestrate`` emits one structured
  ``logging`` record per call; the *caller* is responsible for durable
  persistence by recording :meth:`RouterVerdict.to_log` to MLflow (the module
  deliberately does not import mlflow — lab-bodies stays dependency-light).

Nothing here calls an LLM. The router is pure logic; the arm it selects does
its own model work.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from dataclasses import dataclass, fields
from enum import StrEnum
from typing import Any

logger = logging.getLogger("lab.bodies.router.contracts")

__all__ = [
    "RouteDecision",
    "RouterConfig",
    "RouterVerdict",
    "RoutingSignals",
    "should_orchestrate",
]

#: Sentinel for a missing ``prior_pass_rate`` in the flat, scalar-only
#: :meth:`RouterVerdict.to_log` payload (MLflow params must be scalars; ``None``
#: is not round-trip-safe as a param, so an out-of-range float stands in).
_NO_PRIOR: float = -1.0


class RouteDecision(StrEnum):
    """The binary routing outcome. ``str``-valued so the enum member *is* its
    MLflow-loggable string (``RouteDecision.SINGLE == "single"``)."""

    SINGLE = "single"  # single strong agent — the null / default doctrine
    MULTI = "multi"  # multi-agent orchestration — escalate only on evidence


@dataclass(frozen=True)
class RoutingSignals:
    """Cheap, pre-dispatch task features the decision reads.

    Every field is sourced from what the EXP-072 suite
    (``tasks/pbs-agent-integration-v0.1/``) already exposes per task — no new
    measurement is required to populate a signal. All fields carry defaults so
    a partial signal set never fails construction (see the never-raises
    invariant); :meth:`from_features` is the tolerant ingestion path.

    Field provenance (see ADR-070 for the frozen list):
      * ``file_count`` — ``len(TaskSpec.workspace_files)`` ==
        ``len(predicate.workspace_paths)``; the N=3-5 interdependent files.
      * ``coupling_category`` — ``TaskSpec.category`` (rename / signature /
        field / bugfix / enum / schema / interface / invariant). The coupling
        hint; a decomposable coupling is the only thing that could justify a
        fan-out on this single-agent-favored suite.
      * ``difficulty`` — ``TaskSpec.difficulty`` ("hard" / "medium").
      * ``token_estimate`` — the equal-compute budget B the cell runs under
        (driver ``DEFAULT_TOKEN_BUDGET``), or a per-task override.
      * ``max_turns`` — ``TaskSpec.max_turns``.
      * ``tool_budget`` — ``TaskSpec.tool_budget``.
      * ``prior_pass_rate`` — single-arm baseline pass rate for this task /
        category from prior EXP-072 single cells; ``None`` when unmeasured.
        This is the *evidence* the DEFAULT-SINGLE doctrine escalates on.
      * ``prompt_chars`` — ``len(TaskSpec.input)``; a cheap task-size proxy.
    """

    file_count: int = 0
    coupling_category: str | None = None
    difficulty: str | None = None
    token_estimate: int = 0
    max_turns: int = 0
    tool_budget: int = 0
    prior_pass_rate: float | None = None
    prompt_chars: int = 0

    @classmethod
    def from_features(cls, features: Mapping[str, Any]) -> RoutingSignals:
        """Build signals from arbitrary task metadata, dropping unknown keys.

        Contract: **never raises on unknown fields.** Keys not matching a
        declared field are ignored (logged at DEBUG). This is the seam that
        lets a task registry grow new metadata without breaking the router.
        """
        known = {f.name for f in fields(cls)}
        kept = {k: v for k, v in features.items() if k in known}
        dropped = set(features) - known
        if dropped:
            logger.debug("RoutingSignals.from_features dropped unknown keys: %s", sorted(dropped))
        return cls(**kept)


@dataclass(frozen=True)
class RouterConfig:
    """The calibratable knobs — the *only* surface calibration may move.

    ``default_branch`` is frozen to ``single`` by doctrine; a calibration that
    wants to flip the default must say so explicitly (and justify it against
    the F-030 evidence). Escalation is gated on ``escalation_enabled`` AND a
    non-empty ``escalate_categories`` — v0 ships the latter empty, which makes
    the router provably DEFAULT-SINGLE regardless of the other thresholds.
    """

    default_branch: RouteDecision = RouteDecision.SINGLE
    escalation_enabled: bool = True
    #: Escalate only when the measured single-agent baseline is at or below
    #: this pass rate (weak-baseline evidence). ``prior_pass_rate is None``
    #: never satisfies this — no evidence, no escalation.
    escalate_below_pass_rate: float = 0.25
    #: Escalate only for tasks with at least this many interdependent files.
    min_file_count_for_multi: int = 3
    #: Coupling categories eligible for a multi-agent fan-out. **Empty in v0**
    #: (EXP-072's suite is single-agent-favored by construction), so the router
    #: never escalates until calibration names a category here.
    escalate_categories: frozenset[str] = frozenset()


@dataclass(frozen=True)
class RouterVerdict:
    """The decision plus its rationale and an MLflow-loggable projection."""

    decision: RouteDecision
    confidence: float
    reasons: list[str]
    signals: RoutingSignals
    config: RouterConfig

    def to_log(self) -> dict[str, Any]:
        """Flat, scalar-only dict for MLflow params/metrics + trace rows.

        Every value is a ``str``/``int``/``float``/``bool`` (no ``None``,
        no nesting) so it drops straight into ``mlflow.log_params`` or an
        ExpRun trace cell. ``prior_pass_rate=None`` maps to ``_NO_PRIOR``.
        """
        prior = self.signals.prior_pass_rate
        return {
            "router_decision": self.decision.value,
            "router_confidence": round(float(self.confidence), 4),
            "router_default_branch": self.config.default_branch.value,
            "router_escalation_enabled": bool(self.config.escalation_enabled),
            "router_n_reasons": len(self.reasons),
            "router_reasons": "; ".join(self.reasons)[:480],
            "sig_file_count": int(self.signals.file_count),
            "sig_coupling_category": self.signals.coupling_category or "",
            "sig_difficulty": self.signals.difficulty or "",
            "sig_token_estimate": int(self.signals.token_estimate),
            "sig_max_turns": int(self.signals.max_turns),
            "sig_tool_budget": int(self.signals.tool_budget),
            "sig_prior_pass_rate": _NO_PRIOR if prior is None else float(prior),
            "sig_prompt_chars": int(self.signals.prompt_chars),
        }


def should_orchestrate(signals: RoutingSignals, *, config: RouterConfig) -> RouterVerdict:
    """Return the routing verdict for ``signals`` under ``config``.

    Reference v0 policy — **thin, deterministic, uncalibrated**. It encodes
    only the DEFAULT-SINGLE doctrine and the escalation gate's *shape*; the
    numeric thresholds in ``config`` are placeholders until EXP-072's readout
    calibrates them (ADR-070 §Decision). Escalation to ``multi`` requires, all
    at once:

      1. ``config.escalation_enabled`` is true, and
      2. ``config.escalate_categories`` is non-empty and contains the task's
         ``coupling_category`` (v0 default: empty → never), and
      3. a *measured* ``prior_pass_rate`` at or below
         ``config.escalate_below_pass_rate`` (weak-baseline evidence), and
      4. ``file_count >= config.min_file_count_for_multi``.

    Otherwise the verdict is ``config.default_branch`` (``single``). The
    function emits one structured log record and returns; durable persistence
    is the caller's job via :meth:`RouterVerdict.to_log`.

    Invariants: deterministic in (``signals``, ``config``); never raises on
    unknown fields (it reads only typed fields); logs every decision.
    """
    reasons: list[str] = []

    if not config.escalation_enabled:
        verdict = RouterVerdict(
            decision=config.default_branch,
            confidence=1.0,
            reasons=["escalation disabled → default-single doctrine (F-030 gate #5)"],
            signals=signals,
            config=config,
        )
        logger.info("router: %s (escalation disabled)", verdict.decision.value)
        return verdict

    cat = signals.coupling_category
    cat_ok = bool(config.escalate_categories) and cat in config.escalate_categories
    prior = signals.prior_pass_rate
    prior_ok = prior is not None and prior <= config.escalate_below_pass_rate
    files_ok = signals.file_count >= config.min_file_count_for_multi

    if not config.escalate_categories:
        reasons.append("no escalate_categories configured (v0 default-single)")
    if config.escalate_categories and not cat_ok:
        reasons.append(f"coupling {cat!r} not in escalate set")
    if not prior_ok:
        reasons.append("no weak-baseline evidence (prior_pass_rate absent or above threshold)")
    if not files_ok:
        reasons.append(
            f"file_count {signals.file_count} below min {config.min_file_count_for_multi}"
        )

    if cat_ok and prior_ok and files_ok:
        assert prior is not None  # guaranteed by prior_ok
        confidence = round(1.0 - prior, 4)
        verdict = RouterVerdict(
            decision=RouteDecision.MULTI,
            confidence=confidence,
            reasons=[
                f"weak single-agent baseline {prior:.2f} on decomposable "
                f"coupling {cat!r} across {signals.file_count} files"
            ],
            signals=signals,
            config=config,
        )
        logger.info("router: MULTI (conf=%.2f) reasons=%s", confidence, verdict.reasons)
        return verdict

    verdict = RouterVerdict(
        decision=config.default_branch,
        confidence=1.0,
        reasons=reasons or ["default-single doctrine"],
        signals=signals,
        config=config,
    )
    logger.info("router: %s reasons=%s", verdict.decision.value, verdict.reasons)
    return verdict
