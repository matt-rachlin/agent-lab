"""Router body — dispatch a task hint to the matching deployable.

Pure-logic. No LLM in the router itself; the dispatched body may do
its own LLM work.

The router is the only deployable in the lab that depends on every
other deployable. It is the "single entry point" body.

Two orthogonal axes live here:

* ``hint`` (research / debug / judge) — WHICH deployable runs (original behaviour).
* ``strategy`` (``orchestration``, opt-in) — the ADR-070 single-vs-multi-agent
  seam. It consults the frozen :func:`lab.bodies.router.contracts.should_orchestrate`,
  logs every :class:`RouterVerdict` via ``to_log()``, and dispatches an injected
  single/multi arm. The default config is :data:`DEPLOYED_ROUTER_CONFIG` — the
  EXP-072 KILL outcome (escalation disabled + empty escalate set), provably
  DEFAULT-SINGLE; the multi branch is reachable only behind an explicit
  escalating :class:`RouterConfig` (the in-EXP path).
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from lab.bodies.router.contracts import (
    RouteDecision,
    RouterConfig,
    RouterVerdict,
    RoutingSignals,
    should_orchestrate,
)

logger = logging.getLogger("lab.bodies.router.router_body")

#: Hints the router recognizes; anything else falls to "research" with a note.
KNOWN_HINTS = frozenset({"research", "debug", "judge"})

#: Strategy axis (ADR-070) — orthogonal to `hint`. Selects the single-vs-multi
#: *orchestration* arm via `should_orchestrate`, independent of which deployable
#: `hint` would pick. Anything else is rejected (no silent fallback here — the
#: caller opted into the strategy seam explicitly).
KNOWN_STRATEGIES = frozenset({"orchestration"})

#: The DEPLOYED single-vs-multi router config (ADR-070 §Decision, EXP-072 KILL).
#: Escalation is OFF **and** ``escalate_categories`` is empty, so
#: :func:`should_orchestrate` is provably DEFAULT-SINGLE regardless of the
#: signals — a double belt (either alone already forces ``single``). This is the
#: only config a deployed caller routes under; the multi branch is reachable
#: only when an explicit escalating ``router_config`` is passed (the in-EXP
#: path). ``route`` / ``_route_orchestration`` use this whenever ``router_config
#: is None``, so a deployed caller that forgets to pass a config still cannot
#: reach ``multi``.
DEPLOYED_ROUTER_CONFIG = RouterConfig(escalation_enabled=False)


@dataclass
class RouterResult:
    """Output of `router.route`."""

    hint: str
    body: str  # which body actually ran
    output: Any  # the body's native return value
    notes: list[str] = field(default_factory=list)
    pipeline_ok: bool = True
    error: str | None = None
    #: Populated only on the orchestration strategy path — the frozen
    #: `RouterVerdict` (decision + confidence + reasons) whose `to_log()` the
    #: caller persists to MLflow. `None` on the hint-dispatch path.
    verdict: RouterVerdict | None = None


def _normalize_hint(hint: str | None) -> tuple[str, list[str]]:
    """Resolve `hint` to one of KNOWN_HINTS; return (resolved, notes)."""
    notes: list[str] = []
    if not hint:
        notes.append("no hint provided — defaulting to 'research'")
        return "research", notes
    h = hint.strip().lower()
    if h not in KNOWN_HINTS:
        notes.append(f"unknown hint {hint!r}; defaulting to 'research'")
        return "research", notes
    return h, notes


def route(
    *,
    hint: str | None,
    question: str | None = None,
    run_id: str | None = None,
    error: str | None = None,
    prompt: str | None = None,
    judges: dict[str, Any] | None = None,
    subject_model: str | None = None,
    strategy: str | None = None,
    signals: RoutingSignals | None = None,
    task: Any = None,
    router_config: RouterConfig | None = None,
    single_arm: Callable[..., Any] | None = None,
    multi_arm: Callable[..., Any] | None = None,
    token_estimate: int = 0,
    prior_pass_rate: float | None = None,
    **body_kwargs: Any,
) -> RouterResult:
    """Dispatch to the matching deployable.

    Two orthogonal axes:

    * **hint** (`research` / `debug` / `judge`) — WHICH deployable runs. This is
      the original router behaviour; unchanged.
    * **strategy** (`orchestration`, opt-in) — the ADR-070 single-vs-multi seam.
      When ``strategy="orchestration"`` the router builds :class:`RoutingSignals`
      (from ``signals=`` or a TaskSpec-shaped ``task=``), consults
      :func:`should_orchestrate` under ``router_config`` (default =
      DEFAULT-SINGLE / EXP-072 KILL config), and dispatches to the injected
      ``single_arm`` or ``multi_arm`` callable. The multi branch is reachable
      only when ``router_config`` names a non-empty ``escalate_categories`` — the
      in-EXP path — so deployed callers (default config) are provably single.

    Args:
        hint: the task hint (`research` / `debug` / `judge`). Unknown values
            fall to `research`. Ignored when ``strategy`` is set.
        question: primary input for research.
        run_id: primary input for debug (or pass `error` for synthetic).
        error: synthetic input for debug.
        prompt: judge prompt for judge.
        judges: judge_id → judge_fn mapping for judge.
        subject_model: model whose output is being judged.
        strategy: opt-in orchestration axis (see above). ``None`` = original
            hint dispatch.
        signals: pre-built :class:`RoutingSignals` for the orchestration path.
        task: a TaskSpec-shaped object (EXP-072) to derive signals from when
            ``signals`` is absent.
        router_config: the :class:`RouterConfig` for ``should_orchestrate``;
            defaults to the DEFAULT-SINGLE config (empty ``escalate_categories``).
        single_arm: callable run when the verdict is ``single``.
        multi_arm: callable run when the verdict is ``multi`` (EXP-072
            ``run_multi_arm``-shaped). Only reachable behind an escalating config.
        token_estimate: equal-compute budget B, folded into the derived signals.
        prior_pass_rate: measured single-arm baseline — the escalation evidence.
        **body_kwargs: passed through to the dispatched body OR the selected arm.

    Returns :class:`RouterResult` with the body's native output in
    `output`. On a dispatch error (e.g. missing required arg), sets
    `pipeline_ok=False` and a clear `error` string.
    """
    if strategy is not None:
        return _route_orchestration(
            strategy=strategy,
            signals=signals,
            task=task,
            config=router_config,
            single_arm=single_arm,
            multi_arm=multi_arm,
            token_estimate=token_estimate,
            prior_pass_rate=prior_pass_rate,
            arm_kwargs=body_kwargs,
        )

    resolved, notes = _normalize_hint(hint)

    try:
        if resolved == "research":
            from lab.bodies.research_pipeline import answer as _answer

            if question is None:
                return RouterResult(
                    hint=resolved,
                    body="research_pipeline",
                    output=None,
                    notes=notes,
                    pipeline_ok=False,
                    error="research hint requires `question=`",
                )
            out: Any = _answer(question=question, **body_kwargs)
            return RouterResult(hint=resolved, body="research_pipeline", output=out, notes=notes)

        if resolved == "debug":
            from lab.bodies.debugger import diagnose_run

            out = diagnose_run(run_id=run_id, error=error, **body_kwargs)
            return RouterResult(hint=resolved, body="debugger", output=out, notes=notes)

        if resolved == "judge":
            from lab.bodies.judge_ensemble import judge_with_ensemble

            if prompt is None or judges is None:
                return RouterResult(
                    hint=resolved,
                    body="judge_ensemble",
                    output=None,
                    notes=notes,
                    pipeline_ok=False,
                    error="judge hint requires `prompt=` and `judges=`",
                )
            out = judge_with_ensemble(
                prompt=prompt,
                judges=judges,
                subject_model=subject_model,
                **body_kwargs,
            )
            return RouterResult(hint=resolved, body="judge_ensemble", output=out, notes=notes)

        # Reached only if KNOWN_HINTS gains an entry without a branch above.
        return RouterResult(
            hint=resolved,
            body="(none)",
            output=None,
            notes=notes,
            pipeline_ok=False,
            error=f"router has no dispatch for hint={resolved!r}",
        )

    except Exception as exc:
        return RouterResult(
            hint=resolved,
            body=f"(dispatch-failed: {resolved})",
            output=None,
            notes=notes,
            pipeline_ok=False,
            error=f"{type(exc).__name__}: {exc}",
        )


def signals_from_task_spec(
    task: Any,
    *,
    token_estimate: int = 0,
    prior_pass_rate: float | None = None,
) -> RoutingSignals:
    """Build :class:`RoutingSignals` from an EXP-072 ``TaskSpec``-shaped object.

    Duck-typed on purpose: ``TaskSpec`` lives in the EXP-072 driver
    (``scripts/exp072_orchestrator_integration.py``), which ``lab-bodies`` must
    not import (a bodies→scripts dependency). Any object exposing the fields the
    frozen ``RoutingSignals`` field list names works. Field mapping (ADR-070):

      * ``file_count``        ← ``len(task.workspace_files)``
      * ``coupling_category`` ← ``task.category``
      * ``difficulty``        ← ``task.difficulty``
      * ``max_turns``         ← ``task.max_turns``
      * ``tool_budget``       ← ``task.tool_budget``
      * ``prompt_chars``      ← ``len(task.input)``

    ``token_estimate`` (the equal-compute budget B) and ``prior_pass_rate`` (the
    measured single-arm baseline — the escalation evidence) are not carried on a
    ``TaskSpec`` and are passed explicitly by the driver. Unknown metadata is
    dropped by :meth:`RoutingSignals.from_features` (never raises).
    """
    workspace_files = getattr(task, "workspace_files", {}) or {}
    task_input = getattr(task, "input", "") or ""
    features: dict[str, Any] = {
        "file_count": len(workspace_files),
        "coupling_category": getattr(task, "category", None),
        "difficulty": getattr(task, "difficulty", None),
        "token_estimate": int(token_estimate),
        "max_turns": int(getattr(task, "max_turns", 0) or 0),
        "tool_budget": int(getattr(task, "tool_budget", 0) or 0),
        "prior_pass_rate": prior_pass_rate,
        "prompt_chars": len(task_input),
    }
    return RoutingSignals.from_features(features)


def _route_orchestration(
    *,
    strategy: str,
    signals: RoutingSignals | None,
    task: Any,
    config: RouterConfig | None,
    single_arm: Callable[..., Any] | None,
    multi_arm: Callable[..., Any] | None,
    token_estimate: int,
    prior_pass_rate: float | None,
    arm_kwargs: dict[str, Any],
) -> RouterResult:
    """Consult :func:`should_orchestrate` and dispatch the chosen arm.

    The seam: the router decides ``single`` vs ``multi`` deterministically from
    the signals + config, then calls the matching injected arm callable with
    ``arm_kwargs``. Arms are injected (not imported) so the EXP driver supplies
    the real ``run_single_arm`` / ``run_multi_arm`` and tests supply mocks. The
    default ``config`` is :data:`DEPLOYED_ROUTER_CONFIG` (EXP-072 KILL,
    escalation disabled + empty escalate set), so with no explicit escalating
    config the router always selects ``single``.

    Every verdict is logged here via :meth:`RouterVerdict.to_log` (the flat,
    scalar-only projection) so the decision is observable even when the caller
    forgets durable persistence; the *caller* is still responsible for recording
    ``to_log()`` to MLflow / the ExpRun trace (lab-bodies imports no mlflow).
    """
    if strategy not in KNOWN_STRATEGIES:
        return RouterResult(
            hint=strategy,
            body="(none)",
            output=None,
            notes=[f"unknown strategy {strategy!r}; known={sorted(KNOWN_STRATEGIES)}"],
            pipeline_ok=False,
            error=f"unknown strategy {strategy!r}",
        )

    # KILL default: escalation disabled + empty escalate_categories → provably
    # single (ADR-070). `is None` (not truthiness) so an explicit escalating
    # config is honoured; a deployed caller that passes nothing stays single.
    cfg = config if config is not None else DEPLOYED_ROUTER_CONFIG

    if signals is None:
        if task is None:
            return RouterResult(
                hint=strategy,
                body="(none)",
                output=None,
                notes=[],
                pipeline_ok=False,
                error="orchestration strategy requires `signals=` or `task=`",
            )
        signals = signals_from_task_spec(
            task, token_estimate=token_estimate, prior_pass_rate=prior_pass_rate
        )

    verdict = should_orchestrate(signals, config=cfg)
    # Log EVERY verdict via to_log() (ADR-070: the decision must be observable).
    logger.info("router.orchestration verdict=%s", verdict.to_log())
    notes = list(verdict.reasons)

    if verdict.decision is RouteDecision.MULTI:
        arm, arm_name = multi_arm, "multi_arm"
    else:
        arm, arm_name = single_arm, "single_arm"

    if arm is None:
        return RouterResult(
            hint=strategy,
            body="(none)",
            output=None,
            notes=notes,
            pipeline_ok=False,
            error=f"router selected {verdict.decision.value} but no {arm_name} provided",
            verdict=verdict,
        )

    try:
        out = arm(**arm_kwargs)
    except Exception as exc:
        return RouterResult(
            hint=strategy,
            body=f"(dispatch-failed: {arm_name})",
            output=None,
            notes=notes,
            pipeline_ok=False,
            error=f"{type(exc).__name__}: {exc}",
            verdict=verdict,
        )

    return RouterResult(
        hint=strategy,
        body=arm_name,
        output=out,
        notes=notes,
        verdict=verdict,
    )


__all__ = [
    "DEPLOYED_ROUTER_CONFIG",
    "KNOWN_HINTS",
    "KNOWN_STRATEGIES",
    "RouterResult",
    "route",
    "signals_from_task_spec",
]
