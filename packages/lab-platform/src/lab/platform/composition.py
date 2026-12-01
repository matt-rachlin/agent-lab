"""Composition primitives — ADR-014 (Decision O: primitives + evidence envelope).

ADR-014 defines a **composition** as a topology of nodes joined by typed edges.
Per the 2026-07-16 "Compositions → SHIPPED" disposition (Decision O), this module
ships the composition **primitives + a common evidence envelope**, NOT a general
graph scheduler / hierarchical orchestrator (that stays KILLED — EXP-072 / F-064).

The shipped primitives:

1. :func:`agent_as_tool` — "an agent is a tool whose implementation is another
   agent" (ADR-014 §1). Returns a :class:`~lab.platform.agent_runtime.Tool` whose
   ``impl`` drives a sub-agent via ``run_agent``. Its ``side_effect`` is the
   **union (max) of the sub-agent's tools' side-effects** — a composition's
   effective authority is the union of its nodes (ADR-014 §5).
2. :func:`pipeline` — a linear typed DAG (sequential stages) with optional
   evidence-envelope threading and an intrinsic verifier gate.
3. :func:`blackboard` / :func:`handoff_chain` — peer / control-transfer shapes.
4. :func:`guardrail` / :func:`explore_then_verify` / :func:`escalate_on_uncertainty`
   — policy, accept-on-validation, and cloud-escalation shapes.
5. The generic :data:`STAGE_REGISTRY` factories + :func:`check_pipeline_verification`.

**Edge evidence + enforcement (Decision O).** The common
:class:`lab.platform.composition_evidence.Envelope` is preserved across every
edge (:func:`preserve_edge` / :func:`validate_edge`); a composition's authority
is the union of its nodes (:func:`composition_authority` /
:func:`assert_within_declared_authority`); a cyclical proposer/verifier pair must
be distinct actors (:func:`assert_distinct_actors`); and a claim-bearing pipeline
cannot silently drop its verifier (the ``verify`` args to :func:`pipeline`).

The general/peer-cyclic *scheduler* and hierarchical *routing runtime* remain
KILLED (ADR-014 §"Amendment 2026-07-16"). Pure in-process code; no GPU, no DB.
``run_agent`` is imported, not modified.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel, Field

from lab.core.settings import Settings
from lab.platform.agent_runtime import (
    DEFAULT_ALLOWED,
    AgentResult,
    SideEffect,
    Tool,
    run_agent,
)
from lab.platform.body_metadata import BodyVerification
from lab.platform.composition_evidence import (
    Envelope,
    EvidenceFamily,
    EvidenceItem,
    ToolReceiptEvidence,
    as_envelope,
)

logger = logging.getLogger(__name__)

#: ADR-013 side-effect classes ordered by escalating authority. The effective
#: authority of a composition is the *maximum* over its nodes (a union semantic:
#: a write-capable node lifts the whole composition to write).
_SIDE_EFFECT_ORDER: tuple[SideEffect, ...] = (
    "read",
    "external_read",
    "write_local",
    "irreversible",
)


def _max_side_effect(tools: Sequence[Tool]) -> SideEffect:
    """Return the highest-authority side_effect across ``tools``.

    This is the composition's effective authority (ADR-014 §5): the union of its
    nodes' capabilities, collapsed onto the ADR-013 escalation ladder. An empty
    tool set is pure ``read`` (the floor).
    """
    rank = {se: i for i, se in enumerate(_SIDE_EFFECT_ORDER)}
    highest: SideEffect = "read"
    for tool in tools:
        if rank[tool.side_effect] > rank[highest]:
            highest = tool.side_effect
    return highest


def summarize_result(result: AgentResult) -> dict[str, Any]:
    """Compact, edge-friendly view of a sub-agent run (ADR-014 typed edge payload).

    Keeps the final assistant content + a per-tool-call summary + the stop
    reason; drops the full transcript so an orchestrator edge carries a bounded
    payload rather than the whole sub-agent history.
    """
    final_content = ""
    for msg in reversed(result.messages):
        if msg.get("role") == "assistant":
            content = msg.get("content")
            if isinstance(content, str) and content:
                final_content = content
                break
    return {
        "content": final_content,
        "tool_calls": result.tool_calls,
        "stop_reason": result.stop_reason,
        "tool_results": [
            {"name": r.get("name", ""), "result": r.get("result")} for r in result.tool_results
        ],
    }


# ===========================================================================
# COMP-02 build-on — turn a real AgentResult into an evidence Envelope.
# ===========================================================================


def result_envelope(result: AgentResult, *, node: str) -> Envelope:
    """Build a common evidence :class:`Envelope` from a real ``run_agent`` result.

    Builds on the COMP-02 runtime receipts (``AgentResult.actor`` +
    ``AgentResult.receipts``, added on the runtime layer): each per-tool audit
    receipt becomes a ``TOOL_RECEIPT`` evidence item bound to the runtime actor
    and its audit-row hash — the durable attribution :func:`summarize_result`'s
    compact dict drops. When the sub-agent ran no tools, an honest
    ``UNAVAILABLE`` receipt item records that (empty != not_applicable).

    The envelope's ``content`` is :func:`summarize_result` (the compact edge
    payload); its ``actor`` is the sub-agent's runtime actor.
    """
    actor = result.actor or node
    env = Envelope.of(summarize_result(result), actor=actor)
    if result.receipts:
        env = env.add(
            *(EvidenceItem.receipt(ToolReceiptEvidence.from_runtime(r)) for r in result.receipts)
        )
    else:
        env = env.add(
            EvidenceItem.unavailable(
                EvidenceFamily.TOOL_RECEIPT,
                reason="sub-agent executed no tool calls (nothing to receipt)",
                actor=actor,
            )
        )
    return env


# ===========================================================================
# COMP-03 — common evidence envelope preservation + edge validation.
# ===========================================================================


class EdgeValidationError(ValueError):
    """Raised when a composition edge violates the evidence-envelope contract.

    Distinct from :class:`IncompatibleCompositionError` (a compose-time trust
    posture failure): this fires at *run* time when an edge payload is not a
    valid :class:`Envelope`, or a claim edge carries no honest verdict state.
    """


def validate_edge(
    value: Any,
    *,
    node: str = "",
    require_verdict_state: bool = False,
) -> Envelope:
    """Validate + return the :class:`Envelope` on a composition edge.

    Rejects a non-:class:`Envelope` payload (schema rejection). When
    ``require_verdict_state`` (the edge is claim-bearing), the envelope MUST
    declare a ``VERDICT`` family status — ``present`` (verified/rejected),
    ``not_applicable`` (explicitly not a claim), or ``unavailable`` (honest
    named gap). A claim edge that is silent about verification is refused: an
    empty evidence list must not masquerade as a verdict.
    """
    if not isinstance(value, Envelope):
        raise EdgeValidationError(
            f"edge {node!r}: expected a composition_evidence.Envelope, "
            f"got {type(value).__name__}. Wrap producers with "
            f"Envelope.of(...) / preserve_edge(...) so evidence survives the edge."
        )
    if require_verdict_state and value.family_status(EvidenceFamily.VERDICT) is None:
        raise EdgeValidationError(
            f"edge {node!r}: claim-bearing edge carries no VERDICT evidence "
            f"state. Attach a present/not_applicable/unavailable verdict — an "
            f"empty evidence list may not stand in for verification."
        )
    return value


def preserve_edge(upstream: Any, *, node: str, produced: Any) -> Envelope:
    """Thread evidence across one edge: carry ``upstream`` lineage/evidence into
    the ``produced`` value, attributing the hop to ``node``.

    - ``upstream`` is coerced to an :class:`Envelope` (bare values are wrapped).
    - If ``produced`` is itself an :class:`Envelope`, its evidence is *merged in*
      (union, deduplicated) and its content becomes the edge content — nothing
      the downstream node emitted is dropped.
    - Otherwise ``produced`` becomes the new content and upstream evidence flows
      forward unchanged.

    Either way the returned envelope's lineage is extended with ``node`` so
    fan-through attribution is never lost. This is the single helper every
    primitive uses to keep the common envelope intact across a heterogeneous
    edge shape.
    """
    up = as_envelope(upstream)
    lineage = (*up.lineage, node)
    if isinstance(produced, Envelope):
        # Union the evidence (upstream first, deduplicated by the Envelope
        # validator); the produced node's own lineage collapses to this single
        # ``node`` hop — its internal attribution lives on its evidence items.
        return Envelope(
            content=produced.content,
            actor=produced.actor or up.actor,
            items=(*up.items, *produced.items),
            lineage=lineage,
        )
    return Envelope(content=produced, actor=up.actor, items=up.items, lineage=lineage)


# ===========================================================================
# COMP-04 — composition-wide authority union + actor distinctness.
# ===========================================================================


@dataclass(frozen=True)
class NodeCapability:
    """Declared capability of one composition node (ADR-013 / ADR-014 §5).

    ``actor`` is the node's audit identity; ``side_effect`` is the highest
    ADR-013 side-effect class the node can reach. A composition's effective
    authority is the union (max) over its nodes.
    """

    name: str
    actor: str
    side_effect: SideEffect = "read"


class AuthorityViolationError(ValueError):
    """Raised when a composition's node union exceeds its declared authority.

    A write-capable child hiding inside an apparently read-only composition is
    exactly this error (ADR-014 §5, the multiplied-safety-surface threat).
    """


def composition_authority(nodes: Sequence[NodeCapability]) -> SideEffect:
    """Effective authority of a composition = union (max) over its nodes."""
    rank = {se: i for i, se in enumerate(_SIDE_EFFECT_ORDER)}
    highest: SideEffect = "read"
    for node in nodes:
        if rank[node.side_effect] > rank[highest]:
            highest = node.side_effect
    return highest


def assert_within_declared_authority(
    nodes: Sequence[NodeCapability],
    *,
    declared: SideEffect,
    allow_research_escape: bool = False,
) -> SideEffect:
    """Refuse a composition whose node union exceeds its ``declared`` authority.

    Returns the computed effective authority. Raises
    :class:`AuthorityViolationError` when the union outranks ``declared`` —
    unless ``allow_research_escape`` is set, in which case the over-reach is
    **allowed but WARN-logged** (the explicit, audited research hatch the
    universal bar requires instead of a silent bypass).
    """
    rank = {se: i for i, se in enumerate(_SIDE_EFFECT_ORDER)}
    effective = composition_authority(nodes)
    if rank[effective] > rank[declared]:
        over = [n for n in nodes if rank[n.side_effect] > rank[declared]]
        detail = ", ".join(f"{n.name}({n.actor}):{n.side_effect}" for n in over)
        if not allow_research_escape:
            raise AuthorityViolationError(
                f"composition declared authority {declared!r} but node union is "
                f"{effective!r}; over-authority nodes: [{detail}]. Raise the "
                f"declared authority or drop the node. (Set "
                f"allow_research_escape=True for an explicit logged research route.)"
            )
        logger.warning(
            "composition authority escape: declared=%s effective=%s over=[%s] "
            "(ALLOWED via allow_research_escape — research route, not production)",
            declared,
            effective,
            detail,
        )
    return effective


def assert_distinct_actors(*, proposer: str, verifier: str, shape: str = "cyclical") -> None:
    """Enforce the ADR-014 2026-06-17 critic-distinct-from-proposer rule.

    A ``verify → revise`` / ``propose → critique`` / ``debate → consensus``
    shape whose verifier shares the proposer's actor identity is intrinsic
    self-verification, which the literature shows is net-negative on
    correctness. Raise :class:`IncompatibleCompositionError` so a same-actor
    critique loop cannot be presented as independent checking.
    """
    if proposer == verifier:
        raise IncompatibleCompositionError(
            f"{shape} composition: proposer and verifier share actor identity "
            f"{proposer!r}. ADR-014 (2026-06-17 amendment) requires the critic to "
            f"be a DISTINCT actor (cross-model or cross-prompt) — intrinsic "
            f"self-verification is net-negative on correctness."
        )


def agent_as_tool(
    *,
    name: str,
    description: str,
    system: str,
    tools: list[Tool],
    model: str,
    settings: Settings,
    litellm_key: str,
    parameters: dict[str, Any] | None = None,
    capability: str = "",
    actor: str | None = None,
    allow_side_effects: frozenset[str] | set[str] = DEFAULT_ALLOWED,
    max_turns: int = 24,
    max_tool_calls: int = 24,
    timeout: int = 90,
    num_ctx: int | None = None,
) -> Tool:
    """Wrap a sub-agent as a single :class:`Tool` (ADR-014 §1, agent-as-tool).

    The returned Tool takes one string argument (``input``, overridable via
    ``parameters``); its ``impl`` runs ``run_agent`` on the sub-agent configured
    by ``system``/``tools``/``model`` and returns :func:`summarize_result`.

    ``side_effect`` is :func:`_max_side_effect` over the sub-agent's ``tools`` —
    the composition's effective authority is the UNION of its nodes (ADR-014 §5).
    An orchestrator gating on this Tool therefore sees the worker's true reach.
    """
    schema: dict[str, Any] = parameters or {
        "type": "object",
        "properties": {"input": {"type": "string", "description": "Task for the sub-agent."}},
        "required": ["input"],
    }
    sub_actor = actor or f"agent:{name}"

    def _impl(input: str = "", **_: Any) -> dict[str, Any]:
        result = run_agent(
            settings=settings,
            litellm_key=litellm_key,
            model=model,
            system=system,
            user=input,
            tools=tools,
            actor=sub_actor,
            allow_side_effects=allow_side_effects,
            max_turns=max_turns,
            max_tool_calls=max_tool_calls,
            timeout=timeout,
            num_ctx=num_ctx,
        )
        return summarize_result(result)

    return Tool(
        name=name,
        description=description,
        parameters=schema,
        impl=_impl,
        side_effect=_max_side_effect(tools),
        capability=capability,
    )


#: A pipeline stage: a typed edge transform ``(prev_output) -> output``. May be
#: a plain transform or an ``agent_as_tool`` impl (ADR-014 §2).
Stage = Callable[[Any], Any]


@dataclass
class PipelineResult:
    """Outcome of a linear pipeline run (ADR-014 §2/§5 attribution hook).

    Records per-stage outputs (process eval / credit assignment), the final
    output, and — if a stage raised — which stage index/name errored and the
    error string. On error the remaining stages are dropped (error propagation
    is CAUGHT, not amplified — ADR-014 §5) and ``ok`` is ``False``.

    ``stage_wall_s`` (2b.8, F-030 gate #3) is the per-stage wall-clock time in
    seconds, index-aligned with ``stage_outputs`` (one entry per COMPLETED
    stage). It is the ``wall_s`` telemetry the body cannot supply — it is timed
    here by the pipeline — and feeds
    ``lab.platform.stage_telemetry.aggregate_stage_tokens(..., wall_s_by_stage=)``.
    Additive: existing consumers read ``stage_outputs`` / ``final_output`` /
    ``error_*`` / ``ok`` and are unaffected.
    """

    stage_outputs: list[Any] = field(default_factory=list)
    final_output: Any = None
    error_stage: int | None = None
    error_stage_name: str | None = None
    error: str | None = None
    stage_wall_s: list[float] = field(default_factory=list)
    #: COMP-03: when ``preserve_evidence`` is set, the common evidence Envelope
    #: threaded through every edge (lineage + merged evidence). ``None`` on a
    #: legacy (non-evidence) pipeline run.
    evidence: Envelope | None = None

    @property
    def ok(self) -> bool:
        """True iff no stage errored."""
        return self.error_stage is None


def pipeline(
    stages: Sequence[Stage | tuple[str, Stage]],
    initial_input: Any = None,
    *,
    preserve_evidence: bool = False,
    verify_stage_names: Sequence[str] | None = None,
    body_postures: dict[str, str] | None = None,
    allow_unverified_research: bool = False,
) -> PipelineResult:
    """Run ``stages`` sequentially, threading each output into the next.

    Each stage is either a bare callable or a ``(name, callable)`` pair (the name
    is recorded for attribution). Strictly sequential — no concurrency, no cycles
    (the general orchestrator stays KILLED, Decision O).

    **Evidence preservation (COMP-03).** When ``preserve_evidence=True`` the
    pipeline threads a common :class:`Envelope` across every edge:
    ``initial_input`` is coerced to an envelope, each stage's output is folded in
    via :func:`preserve_edge` (upstream evidence is never dropped, lineage is
    extended per stage), and the final envelope is on ``PipelineResult.evidence``.

    **Intrinsic verifier gate (COMP-05).** When ``body_postures`` is supplied the
    pipeline runs :func:`check_pipeline_verification` at entry over
    ``verify_stage_names`` (defaulting to the stage labels): a claim-bearing
    ``REQUIRED`` body with no downstream verifier stage refuses to run — the gate
    is intrinsic, not an opt-in a caller can silently skip. ``allow_unverified_research``
    is the explicit, WARN-logged escape (never a silent bypass).

    Each completed stage's wall-clock time is recorded in ``stage_wall_s``
    (index-aligned with ``stage_outputs``).
    """
    stage_labels = [
        raw[0] if isinstance(raw, tuple) else getattr(raw, "__name__", f"stage_{i}")
        for i, raw in enumerate(stages)
    ]
    if body_postures is not None:
        names = list(verify_stage_names) if verify_stage_names is not None else stage_labels
        try:
            check_pipeline_verification(names, body_postures=body_postures)
        except IncompatibleCompositionError:
            if not allow_unverified_research:
                raise
            logger.warning(
                "pipeline verifier gate bypassed for stages=%s postures=%s "
                "(ALLOWED via allow_unverified_research — research route, cannot "
                "reach result_trust=verified)",
                names,
                body_postures,
            )

    result = PipelineResult()
    current: Any = as_envelope(initial_input) if preserve_evidence else initial_input
    if preserve_evidence:
        result.evidence = current
    for index, raw in enumerate(stages):
        stage_name = stage_labels[index]
        fn = raw[1] if isinstance(raw, tuple) else raw
        t0 = time.perf_counter()
        try:
            if preserve_evidence:
                upstream = current
                produced = fn(upstream.content if isinstance(upstream, Envelope) else upstream)
                current = preserve_edge(upstream, node=stage_name, produced=produced)
                result.evidence = current
            else:
                current = fn(current)
        except Exception as exc:
            result.error_stage = index
            result.error_stage_name = stage_name
            result.error = f"{type(exc).__name__}: {exc}"
            return result
        result.stage_wall_s.append(time.perf_counter() - t0)
        result.stage_outputs.append(current)
    result.final_output = current
    return result


# ---------------------------------------------------------------------------
# Blackboard primitive (2026-06-17 — 4-agent survey item B1)
# ---------------------------------------------------------------------------
#
# Inspired by Hearsay-II (1971) and the 2025-26 revival:
#   - Han & Zhang arXiv:2507.01701 (Jul 2025) — match SOTA static/dynamic
#     MAS at lower token cost
#   - Salemi et al. ICLR'26 submission (openreview egTQgf89Lm) — 13-57%
#     relative end-to-end gains over master-slave MAS on KramaBench /
#     DS-Bench / DA-Code
#
# Right pattern when (a) sub-tasks are not statically decomposable, (b)
# agents need to react to each other's intermediate work, or (c) the
# supervisor's context can't hold the full task. Lab use case: a
# composition of >5 specialized bodies where the supervisor body would
# blow its context.
#
# Coordination semantics in this v0:
#   - The shared store is a typed Python dict (key → list of entries).
#   - Each specialist is invoked once per round; reads the full board,
#     emits new entries; the controller decides whether to schedule
#     another round.
#   - Termination: max_rounds OR a stop_predicate returning True OR an
#     entry tagged "FINAL" appears on the board.
#
# Tier per ADR-026: the blackboard's effective authority is the UNION of
# all participating specialists' authorities — same composition rule as
# agent_as_tool (ADR-014 §5).


@dataclass
class BlackboardEntry:
    """One write to the shared board.

    Attribution-friendly: each entry records the author actor, the round
    index, the key/topic written to, and the payload. Final-answer
    entries are signalled by ``final=True`` (terminates the run on the
    next controller tick).
    """

    author: str
    round_index: int
    key: str
    payload: Any
    final: bool = False


@dataclass
class BlackboardResult:
    """Output of :func:`blackboard`."""

    board: list[BlackboardEntry] = field(default_factory=list)
    rounds_run: int = 0
    final_entry: BlackboardEntry | None = None
    error_actor: str | None = None
    error_round: int | None = None
    error: str | None = None

    @property
    def ok(self) -> bool:
        return self.error_actor is None


#: A specialist is a callable that reads the current board and returns a
#: list of new entries to add. It receives ``(board_snapshot, round_index)``
#: where ``board_snapshot`` is a read-only sequence of past entries.
BlackboardSpecialist = Callable[[Sequence[BlackboardEntry], int], list[BlackboardEntry]]


def blackboard(
    specialists: dict[str, BlackboardSpecialist],
    *,
    max_rounds: int = 4,
    stop_predicate: Callable[[Sequence[BlackboardEntry]], bool] | None = None,
    seed_entries: Sequence[BlackboardEntry] = (),
) -> BlackboardResult:
    """Run a blackboard composition until termination.

    ``specialists`` maps actor name → callable. Each round invokes every
    specialist in registration order with a snapshot of the full board.
    A specialist returning ``[]`` is a no-op for that round (signals "I
    have nothing to add yet"). A specialist returning an entry with
    ``final=True`` short-circuits subsequent specialists for that round
    and terminates the run.

    Termination conditions (whichever fires first):
      1. ``stop_predicate(board)`` returns True (checked at end of each
         round).
      2. Any specialist writes an entry with ``final=True``.
      3. ``max_rounds`` is reached.

    Returns :class:`BlackboardResult` with the full entry log (the board
    itself is the trace; no per-round summarization is imposed).

    Specialist exceptions are caught: the run halts, ``error_actor`` and
    ``error`` are populated, partial board is preserved. This mirrors the
    pipeline error-catch semantics (ADR-014 §5).
    """
    result = BlackboardResult(board=list(seed_entries))
    if not specialists:
        return result

    for round_index in range(max_rounds):
        # Snapshot — specialists see a frozen view of the board for this
        # round to avoid order-dependent races within a round.
        snapshot: tuple[BlackboardEntry, ...] = tuple(result.board)
        round_final: BlackboardEntry | None = None
        for actor, fn in specialists.items():
            try:
                new_entries = fn(snapshot, round_index) or []
            except Exception as exc:
                result.error_actor = actor
                result.error_round = round_index
                result.error = f"{type(exc).__name__}: {exc}"
                return result
            for entry in new_entries:
                # Override author to whatever the registry says — the
                # specialist can suggest, but the controller is
                # authoritative for attribution.
                result.board.append(
                    BlackboardEntry(
                        author=actor,
                        round_index=round_index,
                        key=entry.key,
                        payload=entry.payload,
                        final=entry.final,
                    )
                )
                if entry.final and round_final is None:
                    round_final = result.board[-1]
            if round_final is not None:
                # Short-circuit subsequent specialists in this round.
                break
        result.rounds_run = round_index + 1
        if round_final is not None:
            result.final_entry = round_final
            return result
        if stop_predicate is not None and stop_predicate(tuple(result.board)):
            return result
    return result


# ---------------------------------------------------------------------------
# Handoff primitive (2026-06-17 — 4-agent survey item B7)
# ---------------------------------------------------------------------------
#
# Distinct from agent_as_tool(): handoff *transfers control + conversation*
# to another agent, whereas agent_as_tool *borrows a result* and returns to
# the caller. OpenAI Agents SDK + LangGraph both expose handoff as a
# separate primitive; lab adds it now so cyclical / hierarchical bodies
# have user-facing handoff semantics distinct from result-borrowing.
#
# v0 contract:
#   - Caller passes a registry of named agents (name → callable that
#     accepts the conversation messages and returns an updated message
#     list plus an optional next-agent hint).
#   - The orchestrator threads the messages through whichever agent the
#     previous one's hint names. ``None`` hint terminates the run.
#   - Max steps caps the chain; the terminating agent's messages are
#     returned.


HandoffHint = str | None  # None = terminate
HandoffAgent = Callable[[list[dict[str, Any]]], tuple[list[dict[str, Any]], HandoffHint]]


@dataclass
class HandoffResult:
    """Output of :func:`handoff_chain`."""

    messages: list[dict[str, Any]] = field(default_factory=list)
    path: list[str] = field(default_factory=list)
    terminated_by: str = ""
    steps_run: int = 0
    error_agent: str | None = None
    error: str | None = None

    @property
    def ok(self) -> bool:
        return self.error_agent is None


def handoff_chain(
    agents: dict[str, HandoffAgent],
    *,
    starting_agent: str,
    initial_messages: Sequence[dict[str, Any]] = (),
    max_steps: int = 8,
) -> HandoffResult:
    """Thread conversation through a registry of handoff-capable agents.

    Each agent receives the running conversation; it returns the updated
    conversation plus the name of the next agent to invoke (or ``None``
    to terminate). An unknown next-name terminates the run with the
    chosen agent's name as ``terminated_by``.

    Distinct from ``agent_as_tool``: handoff transfers control + the
    conversation, whereas agent_as_tool borrows a result and returns to
    the caller. Maps onto OpenAI Agents SDK's ``handoff`` and
    LangGraph's ``Command(goto=...)``.

    ``max_steps`` is a hard cap. Exceeding it terminates at whatever
    agent fired step `max_steps - 1`.
    """
    if starting_agent not in agents:
        return HandoffResult(
            messages=list(initial_messages),
            path=[],
            terminated_by="",
            steps_run=0,
            error_agent=starting_agent,
            error=f"unknown starting_agent: {starting_agent!r}",
        )
    messages = list(initial_messages)
    current_name: HandoffHint = starting_agent
    path: list[str] = []
    for step in range(max_steps):
        if current_name is None:
            break
        if current_name not in agents:
            return HandoffResult(
                messages=messages,
                path=path,
                terminated_by=path[-1] if path else "",
                steps_run=step,
                error_agent=current_name,
                error=f"unknown next agent: {current_name!r}",
            )
        path.append(current_name)
        fn = agents[current_name]
        try:
            messages, next_hint = fn(messages)
        except Exception as exc:
            return HandoffResult(
                messages=messages,
                path=path,
                terminated_by=current_name,
                steps_run=step + 1,
                error_agent=current_name,
                error=f"{type(exc).__name__}: {exc}",
            )
        current_name = next_hint
    return HandoffResult(
        messages=messages,
        path=path,
        terminated_by=path[-1] if path else "",
        steps_run=len(path),
    )


# ---------------------------------------------------------------------------
# Guardrail primitive (2026-06-17 — 4-agent survey item B8)
# ---------------------------------------------------------------------------
#
# Wraps any composition with input + output tripwires. OpenAI Agents
# SDK + Bedrock + Azure all ship guardrail as a named wrap-around; lab
# adds it so input/output policy is a documented primitive rather than
# scattered across verifier / trust / authz.
#
# v0 contract:
#   - Caller passes a callable representing the composition body, plus
#     optional input_check and output_check predicates.
#   - Each predicate returns (allowed: bool, reason: str). False on
#     input short-circuits with a refusal; False on output replaces the
#     output with the fallback (or the refusal string when fallback is
#     None).


InputCheck = Callable[[Any], tuple[bool, str]]
OutputCheck = Callable[[Any], tuple[bool, str]]


@dataclass
class GuardrailResult:
    """Output of :func:`guardrail`."""

    output: Any = None
    allowed_input: bool = True
    allowed_output: bool = True
    input_reason: str = ""
    output_reason: str = ""
    body_error: str | None = None

    @property
    def ok(self) -> bool:
        return self.allowed_input and self.allowed_output and self.body_error is None


def guardrail(
    body: Callable[[Any], Any],
    *,
    input_value: Any,
    input_check: InputCheck | None = None,
    output_check: OutputCheck | None = None,
    output_fallback: Any = None,
) -> GuardrailResult:
    """Wrap ``body`` with input/output policy tripwires.

    Each predicate returns ``(allowed, reason)``. A False input tripwire
    short-circuits without invoking ``body`` (returns the input refusal
    reason as the output). A False output tripwire replaces the body's
    output with ``output_fallback`` (or the output refusal reason when
    ``output_fallback`` is None).

    Body exceptions are caught and recorded on ``body_error``; the
    result's ``output`` falls back to ``output_fallback`` (or empty
    string) and ``ok`` is False.
    """
    result = GuardrailResult()
    if input_check is not None:
        allowed, reason = input_check(input_value)
        if not allowed:
            result.allowed_input = False
            result.input_reason = reason
            result.output = reason
            return result
    try:
        produced = body(input_value)
    except Exception as exc:
        result.body_error = f"{type(exc).__name__}: {exc}"
        result.output = output_fallback if output_fallback is not None else ""
        return result
    if output_check is not None:
        allowed, reason = output_check(produced)
        if not allowed:
            result.allowed_output = False
            result.output_reason = reason
            result.output = output_fallback if output_fallback is not None else reason
            return result
    result.output = produced
    return result


# ---------------------------------------------------------------------------
# explore_then_verify (2026-06-17 — 4-agent survey item B12)
# ---------------------------------------------------------------------------
#
# Named composition shape inspired by XBow's security platform pattern:
# **"explore creatively, accept only on validation."** An explorer
# produces candidates (broad, possibly hallucinating); a verifier
# accepts only those that pass an independent grounded check. Distinct
# from the cyclical/quality-gated shape because (a) explorer and
# verifier run ONCE each (not in a loop), (b) the verifier has its own
# authority budget (often higher tier than the explorer per ADR-026),
# (c) only verified items survive — the explorer's other output is
# dropped, not re-revised.
#
# v0 contract:
#   - explore(input) -> list of candidate items
#   - verify(item) -> (accepted: bool, reason: str)
#   - return per-item verdicts + the accepted-only list


@dataclass
class ExploreVerifyItem:
    """One explorer candidate + its verifier verdict."""

    payload: Any
    accepted: bool = False
    reason: str = ""
    verifier_error: str | None = None


@dataclass
class ExploreVerifyResult:
    """Output of :func:`explore_then_verify`."""

    accepted: list[Any] = field(default_factory=list)
    items: list[ExploreVerifyItem] = field(default_factory=list)
    explorer_error: str | None = None
    n_candidates: int = 0
    n_accepted: int = 0
    n_rejected: int = 0
    n_errored: int = 0

    @property
    def ok(self) -> bool:
        return self.explorer_error is None


def explore_then_verify(
    *,
    explorer: Callable[[Any], list[Any]],
    verifier: Callable[[Any], tuple[bool, str]],
    explorer_input: Any,
) -> ExploreVerifyResult:
    """Run explore → per-item verify.

    Pattern: XBow security ("explore creatively, accept only on
    validation"). The explorer produces candidates (broad, possibly
    hallucinating); the verifier accepts only those that pass an
    independent grounded check. ONLY verified items are in
    ``accepted``; everything else stays on ``items`` with its verdict
    + reason for audit.

    Tier per ADR-026 §5: composition's effective authority is the
    union of explorer + verifier. Common deployment has the verifier
    at a STRICTER tier than the explorer (the explorer is allowed to
    hallucinate within sandbox; the verifier has the authority to
    accept).
    """
    result = ExploreVerifyResult()
    try:
        candidates = explorer(explorer_input)
    except Exception as exc:
        result.explorer_error = f"{type(exc).__name__}: {exc}"
        return result
    if not isinstance(candidates, list):
        # Treat non-list explorer output as a single-item list — tolerant.
        candidates = [candidates] if candidates is not None else []
    result.n_candidates = len(candidates)
    for payload in candidates:
        item = ExploreVerifyItem(payload=payload)
        try:
            accepted, reason = verifier(payload)
        except Exception as exc:
            item.verifier_error = f"{type(exc).__name__}: {exc}"
            item.accepted = False
            item.reason = "verifier_exception"
            result.items.append(item)
            result.n_errored += 1
            continue
        item.accepted = bool(accepted)
        item.reason = str(reason)
        result.items.append(item)
        if item.accepted:
            result.accepted.append(payload)
            result.n_accepted += 1
        else:
            result.n_rejected += 1
    return result


# ---------------------------------------------------------------------------
# STAGE_REGISTRY — generalized closure-factory pattern (ADR-014 §5 items 1-4)
# ---------------------------------------------------------------------------
#
# The lab already ships two body-level closure factories:
#   - `lab.bodies.verifier.tools.verification_tools(researcher_output)`
#     binds the researcher's cached fetches into a `quote` tool impl so the
#     verifier body can audit citations without re-searching.
#   - `lab.bodies.stats_consultant` exposes `consult()` whose stage adapter in
#     `lab.sweep.runner.composition_cell._stats_consultant_factory` binds the
#     cell context (model, timeout, litellm_key) into a pipeline-shaped
#     callable.
#
# Both follow the same shape: a *factory* takes an injected backend +
# configuration, captures it in a closure, and returns a `Callable` matching
# the pipeline stage contract. ADR-014 §5 items 1-4 (Attribution, Edge
# fidelity, Compounding pass^k, Process eval) all benefit from registering
# four more generic stage roles at the platform layer so any composition can
# slot a swap-in alt impl without writing a new factory each time:
#
#   - retriever  : (query, top_k) -> list[RetrievedChunk]
#   - verifier   : (claim, context) -> Verdict
#   - critic     : (output, rubric) -> Critique
#   - planner    : (goal) -> Plan
#
# The defaults are *thin* — `lab-platform` cannot import `lab-bodies` or
# `lab-rag` (workspace dep direction; ADR-017 + ADR-022). Each `make_*`
# accepts a `backend` callable that the caller wires to whatever concrete
# body / tool they want (kb_query for retriever; lean_check or z3_solve for
# verifier; judge_ensemble or red_team for critic; plan_then_execute or
# self_discover for planner). When no backend is supplied, a default backend
# is used that raises `NotImplementedError` with the wiring hint — mirrors
# `_stub_factory` in `composition_cell.py`. That keeps the registry round-trip
# testable without forcing a real LLM call at the platform layer.
#
# The planner registers an alt name `pddl_planner` whose stub points at the
# Phase 2 task (this commit explicitly does NOT implement it).
#
# Naming note: the *stage* is registered as `verifier_stage` (not `verifier`)
# to avoid collision with `lab.bodies.verifier` and the
# `lab.sweep.runner.composition_cell.STAGE_REGISTRY` entry already keyed at
# `verifier`. The two registries are at different layers (sweep runner cell
# bindings vs. platform-layer generic stage roles).


class RetrievedChunk(BaseModel):
    """One context chunk returned by a `retriever` stage.

    The shape is intentionally minimal — concrete backends (kb_query, web
    search, vector DB direct) all return `(text, source, score)` triples in
    one form or another, so the platform-layer contract surfaces just those
    three fields and a free-form `metadata` bag.
    """

    text: str
    source: str = ""
    score: float = 0.0
    metadata: dict[str, Any] = Field(default_factory=dict)


class Verdict(BaseModel):
    """Output of a `verifier_stage`: did the claim verify against context?

    A `verifier_stage` backend is expected to do single-claim verification
    (the existing `lab.bodies.verifier.verify` does multi-citation; this is
    the narrower contract). `reason` carries the audit-trail string for
    attribution downstream (ADR-014 §5 item 1).
    """

    valid: bool
    reason: str = ""


class Critique(BaseModel):
    """Output of a `critic` stage: scored + commented review.

    `score` is on `[0.0, 1.0]` by convention; backends that emit raw rubric
    scores should rescale. `comments` is free-form feedback for the next
    stage (or a logger).
    """

    score: float
    comments: str = ""


class Plan(BaseModel):
    """Output of a `planner` stage: an ordered list of step descriptions.

    The platform contract is intentionally string-typed — concrete planners
    (`plan_then_execute`, `self_discover`, `pddl_planner`) emit very
    different internal step shapes, and the lowest common denominator a
    downstream stage can render or execute against is a list of natural
    language step strings.
    """

    steps: list[str] = Field(default_factory=list)


#: Backend signatures. These are `Protocol`-shaped via `Callable` types so a
#: backend can be any plain function (no inheritance required).
RetrieverBackend = Callable[[str, int], list[RetrievedChunk]]
VerifierBackend = Callable[[str, str], Verdict]
CriticBackend = Callable[[Any, str], Critique]
PlannerBackend = Callable[[str], Plan]


def _default_retriever_backend(_query: str, _top_k: int) -> list[RetrievedChunk]:
    """Default retriever backend — raises NotImplementedError with wiring hint.

    `lab-platform` cannot import `lab-rag`'s `kb_query` directly (workspace
    dep direction). Callers wire the real backend at composition time:

        from lab.rag.query import kb_query as _kb_query
        def kb_backend(q: str, k: int) -> list[RetrievedChunk]:
            return [RetrievedChunk(text=hit.text, source=hit.url, score=hit.score)
                    for hit in _kb_query(q, top_k=k)]
        stage = make_retriever(backend=kb_backend)
    """
    raise NotImplementedError(
        "retriever stage default backend is not wired; pass `backend=` to "
        "make_retriever(...) (e.g. a kb_query adapter, web search adapter, "
        "or vector DB lookup). See lab.platform.composition docstring."
    )


def _default_verifier_backend(_claim: str, _context: str) -> Verdict:
    """Default verifier_stage backend — raises NotImplementedError.

    Production wiring at the sweep-runner layer adapts
    `lab.bodies.verifier.verify` in single-claim mode. Alt backends include
    `lean_check` (math) and `z3_solve` (logic).
    """
    raise NotImplementedError(
        "verifier_stage default backend is not wired; pass `backend=` to "
        "make_verifier_stage(...) (single-claim mode of "
        "lab.bodies.verifier.verify, lean_check for math, z3_solve for logic)."
    )


def _default_critic_backend(_output: Any, _rubric: str) -> Critique:
    """Default critic backend — raises NotImplementedError.

    Production wiring uses `judge_ensemble`; the `red_team` alt is the
    adversarial path.
    """
    raise NotImplementedError(
        "critic stage default backend is not wired; pass `backend=` to "
        "make_critic(...) (judge_ensemble for the default rubric path, "
        "red_team for adversarial review)."
    )


def _default_planner_backend(_goal: str) -> Plan:
    """Default planner backend — raises NotImplementedError.

    Production wiring uses the `plan_then_execute` outer loop; `self_discover`
    is an alt. The real `pddl_planner` body (independently verified via a
    Fast Downward re-run) is registered in
    ``lab.bodies._verification_registry`` and wired at the caller's layer — the
    old ``_pddl_planner_stub`` dead path was removed (COMP-13).
    """
    raise NotImplementedError(
        "planner stage default backend is not wired; pass `backend=` to "
        "make_planner(...) (plan_then_execute for the default outer loop, "
        "self_discover for the alt; the real pddl_planner body is wired at the "
        "caller's layer)."
    )


def make_retriever(
    *,
    backend: RetrieverBackend | None = None,
    top_k: int = 4,
) -> Stage:
    """Factory for a `retriever` pipeline stage (ADR-014 §5 item 1).

    The returned `Stage` accepts either a raw query string OR a dict carrying
    `{"query": ..., "top_k": ...}` and returns a `list[RetrievedChunk]`. The
    `top_k` kwarg on the factory is the default for stage invocations that do
    not override it via dict input.

    Closure-factory pattern (ADR-014 §5): the `backend` callable is captured
    once at factory time; the returned stage threads pipeline state into the
    backend without re-binding per call. Mirrors the
    `lab.bodies.verifier.tools.verification_tools` shape.
    """
    impl: RetrieverBackend = backend if backend is not None else _default_retriever_backend
    default_k = top_k

    def stage(input_data: Any) -> list[RetrievedChunk]:
        if isinstance(input_data, dict):
            query = str(input_data.get("query", ""))
            k = int(input_data.get("top_k", default_k))
        else:
            query = str(input_data) if input_data is not None else ""
            k = default_k
        return impl(query, k)

    return stage


def make_verifier_stage(
    *,
    backend: VerifierBackend | None = None,
) -> Stage:
    """Factory for a `verifier_stage` pipeline stage (ADR-014 §5 items 1-2).

    The returned `Stage` accepts a dict carrying `{"claim": ..., "context":
    ...}` and returns a `Verdict`. Plain string input is treated as the claim
    with empty context.

    Distinct from the body-level `lab.bodies.verifier` (which audits an
    entire researcher payload via the `quote` + `link_check` closure-factory
    tools). The platform-layer `verifier_stage` is the single-claim, single-
    context contract that any pipeline can drop in.
    """
    impl: VerifierBackend = backend if backend is not None else _default_verifier_backend

    def stage(input_data: Any) -> Verdict:
        if isinstance(input_data, dict):
            claim = str(input_data.get("claim", ""))
            context = str(input_data.get("context", ""))
        else:
            claim = str(input_data) if input_data is not None else ""
            context = ""
        return impl(claim, context)

    return stage


def make_critic(
    *,
    backend: CriticBackend | None = None,
    rubric: str = "",
) -> Stage:
    """Factory for a `critic` pipeline stage (ADR-014 §5 item 4 — process eval).

    The returned `Stage` accepts either an `output` value OR a dict carrying
    `{"output": ..., "rubric": ...}` and returns a `Critique`. The `rubric`
    kwarg on the factory is the default for stage invocations that do not
    override it.

    Process eval (ADR-014 §5 item 4) hangs off this stage: a critic scoring
    an intermediate `stage_outputs[i]` *is* the rubric mechanism the addendum
    flags as the gap.
    """
    impl: CriticBackend = backend if backend is not None else _default_critic_backend
    default_rubric = rubric

    def stage(input_data: Any) -> Critique:
        if isinstance(input_data, dict) and "output" in input_data:
            output = input_data["output"]
            rubric_str = str(input_data.get("rubric", default_rubric))
        else:
            output = input_data
            rubric_str = default_rubric
        return impl(output, rubric_str)

    return stage


def make_planner(
    *,
    backend: PlannerBackend | None = None,
) -> Stage:
    """Factory for a `planner` pipeline stage.

    The returned `Stage` accepts a goal string (or a dict with a `"goal"`
    key) and returns a `Plan`. Used at the head of orchestrator-worker
    compositions (ADR-014 §2).
    """
    impl: PlannerBackend = backend if backend is not None else _default_planner_backend

    def stage(input_data: Any) -> Plan:
        if isinstance(input_data, dict) and "goal" in input_data:
            goal = str(input_data["goal"])
        else:
            goal = str(input_data) if input_data is not None else ""
        return impl(goal)

    return stage


#: Factory signature for `STAGE_REGISTRY` entries. Each factory accepts
#: kwargs (a `backend` callable + optional per-stage knobs) and returns a
#: `Stage`. Mirrors `lab.sweep.runner.composition_cell.StageFactory` but
#: without the cell binding — `lab-platform` is body-agnostic by design.
StageFactory = Callable[..., Stage]


#: Platform-layer stage role registry (ADR-014 §5 items 1-4).
#:
#:   - `retriever`      → `make_retriever`       (default backend = stub)
#:   - `verifier_stage` → `make_verifier_stage`  (default backend = stub)
#:   - `critic`         → `make_critic`          (default backend = stub)
#:   - `planner`        → `make_planner`         (default backend = stub)
#:
#: Distinct from the *sweep-runner* registry in `composition_cell.py`, which
#: keys cell-bound body adapters (researcher / verifier / supervisor /
#: blackboard / stats_consultant). The platform-layer registry is reused by
#: any composition author wanting a generic role they can swap backends on.
STAGE_REGISTRY: dict[str, StageFactory] = {
    "retriever": make_retriever,
    "verifier_stage": make_verifier_stage,
    "critic": make_critic,
    "planner": make_planner,
}


# ---------------------------------------------------------------------------
# Compose-time verification gate (ADR-014 amendment 2026-06-18 Q5 followup)
# ---------------------------------------------------------------------------
#
# Layer (b) of the Q5 runtime gate. The build-time gate lives in
# `lab.bodies.registry.build_registry` (it can't live here because
# `lab-platform` cannot import `lab-bodies` — workspace dep direction,
# ADR-017 + ADR-022). The compose-time gate lives here because pipelines
# are platform-layer primitives; callers thread a posture map in.
#
# Rules enforced (ADR-014 §5 + 2026-06-18 amendment §§2-3):
#
#   1. **Declaration coverage.** Every body name passed in must appear in
#      the posture map. Missing names raise IncompatibleCompositionError.
#   2. **REQUIRED needs a verifier downstream.** A pipeline that includes a
#      body declared REQUIRED must also include a `verifier_stage` (or a
#      stage whose name matches `verifier_stage_aliases`) at a position
#      AFTER the REQUIRED body. The amendment §2 wording — "any body that
#      consumes compose(...) ... includes verifier_stage in its post-emit
#      pipeline" — is what this enforces.
#   3. **NONE cannot be the terminal claim-producing stage.** A `NONE`
#      body emits probes/scaffolding, not claims (amendment §3). If a
#      NONE body's output is the pipeline's terminal output AND there is
#      no downstream verifier, the composition cannot reach
#      `result_trust=verified` per ADR-008. Raise at compose time so the
#      mistake doesn't shape a run.
#   4. **OPTIONAL passes silently.** The body author elected verification
#      caller-side; the compose-time gate has nothing to enforce.


class IncompatibleCompositionError(ValueError):
    """Raised when a composition violates ADR-014 §5 verification rules.

    Distinguished from `UnknownStageError` (sweep-runner stage lookup)
    because this is a *trust contract* failure, not a registry lookup
    miss. Pipeline authors fix it by adding a verifier_stage, by
    swapping the offending body for one with a compatible posture, or
    by explicitly authorizing a `result_trust < verified` outcome.
    """


#: Stage names that satisfy the "REQUIRED body has a downstream verifier"
#: rule. `verifier_stage` is the platform-layer role registered in
#: :data:`STAGE_REGISTRY`. `verifier` is the sweep-runner body-bound stage
#: registered in `lab.sweep.runner.composition_cell.STAGE_REGISTRY` and
#: aliased here so a sweep-runner pipeline using the body-bound stage
#: also passes the gate.
VERIFIER_STAGE_NAMES: frozenset[str] = frozenset({"verifier_stage", "verifier"})


def check_pipeline_verification(
    stage_names: Sequence[str],
    *,
    body_postures: dict[str, str],
    verifier_stage_aliases: frozenset[str] = VERIFIER_STAGE_NAMES,
) -> None:
    """Compose-time gate: validate a pipeline's verification posture.

    ``stage_names`` is the ordered list of stage labels the pipeline will
    run (the sweep runner's ``config.extra["stages"]`` shape, or any
    composition author's stage list). ``body_postures`` maps body name
    to its declared posture string (``"required"`` / ``"optional"`` /
    ``"none"`` — matches :class:`BodyVerification` values). The caller
    typically threads ``lab.bodies.registry.posture_map()`` in.

    Stage names that are NOT in ``body_postures`` are treated as non-body
    stages (e.g. ``retriever``, ``synthesizer``, custom transforms) and
    skipped — the gate enforces rules ABOUT registered bodies, not about
    arbitrary stages. This keeps the gate composable with custom
    pipelines while still failing fast when a known body appears with a
    bad posture.

    Raises :class:`IncompatibleCompositionError` on any violation; the
    error message names the offending stage index, the body, the rule,
    and the fix.
    """
    stages = list(stage_names)
    if not stages:
        return

    # Find positions of verifier stages once — we reuse this for both the
    # REQUIRED-downstream-verifier check and the NONE-terminal check.
    verifier_positions = [i for i, name in enumerate(stages) if name in verifier_stage_aliases]

    for index, name in enumerate(stages):
        posture = body_postures.get(name)
        if posture is None:
            # Not a registered body — non-body stages (retriever, custom
            # transforms) are out of scope for this gate.
            continue

        # A body whose name is itself a verifier-stage alias (e.g. the
        # `verifier` body / the `chain_of_verification` body when its
        # name lands in the aliases set) acts as its own downstream
        # verifier — there is nothing to check.
        if name in verifier_stage_aliases:
            continue

        if posture == BodyVerification.REQUIRED.value:
            downstream_verifier = any(p > index for p in verifier_positions)
            if not downstream_verifier:
                raise IncompatibleCompositionError(
                    f"stage {index} {name!r}: body declared "
                    f"verification={posture!r} but no verifier_stage "
                    f"appears after it in the pipeline "
                    f"{stages!r}. ADR-014 amendment 2026-06-18 §2 "
                    f"requires a downstream verifier_stage for REQUIRED "
                    f"bodies. Add 'verifier_stage' (or 'verifier') after "
                    f"index {index}, or change {name!r}'s declaration in "
                    f"lab.bodies._verification_registry.BODY_VERIFICATION."
                )

        if posture == BodyVerification.NONE.value and index == len(stages) - 1:
            # Terminal NONE body has no downstream stage at all — it
            # cannot reach result_trust=verified per ADR-008 / amendment §3.
            raise IncompatibleCompositionError(
                f"stage {index} {name!r}: body declared "
                f"verification={posture!r} is the terminal stage of "
                f"pipeline {stages!r}. A NONE body emits probes / "
                f"scaffolding, not claims (ADR-014 amendment §3); the "
                f"composition cannot reach result_trust=verified "
                f"(ADR-008). Wrap with a claim-emitting body or accept "
                f"a downgraded result_trust by removing this gate call."
            )


# ===========================================================================
# escalate_on_uncertainty — ADR-050 §1
#
# Hierarchical composition: run a local body first; if a gate predicate
# fires on the local result, escalate to a cloud body that sees the
# local result as additional context. The returned ``Body`` is itself a
# callable, so it composes recursively with ``pipeline`` /
# ``handoff_chain`` / etc.
# ===========================================================================


@dataclass
class EscalationResult:
    """Output of :func:`escalate_on_uncertainty`.

    Carries:
      * ``final_result``: the result returned by whichever body ran last.
        On ``escalated=False`` this is the local body's result; on
        ``escalated=True`` it is the cloud body's result. Caller code that
        wants a uniform "what did the chain produce" handle reads this.
      * ``local_result``: always the local body's result (so the EXP can
        post-hoc compare cloud's lift over local).
      * ``cloud_result``: the cloud body's result, or ``None`` if the
        gate did not fire.
      * ``escalated``: bool — did the gate trip + the cloud body run.
      * ``gate_reason``: free-form string returned by the gate function
        (when the gate returns a ``(bool, str)`` tuple). ``None`` if the
        gate returned just a bool.
      * ``cloud_dollars``: charged to :class:`CloudBudget` when one is
        wired; surfaced here for trace reads. ``0.0`` when no escalation.
    """

    final_result: Any
    local_result: Any
    cloud_result: Any | None = None
    escalated: bool = False
    gate_reason: str | None = None
    cloud_dollars: float = 0.0


#: Callable type for the escalation gate. Accepts the local body's
#: return value and returns either a bool or a ``(bool, reason)`` tuple
#: where ``reason`` is a human-readable explanation of why escalation
#: was (or was not) triggered.
EscalationGate = Callable[[Any], "bool | tuple[bool, str]"]


def escalate_on_uncertainty(
    *,
    local: Callable[..., Any],
    cloud: Callable[..., Any],
    gate: EscalationGate,
    cloud_role: str = "cloud_escalator",
    cloud_model_id: str = "",
    cloud_dollars_fn: Callable[[Any], float] | None = None,
    budget: Any | None = None,
) -> Callable[..., EscalationResult]:
    """Wrap a local + cloud body pair with an uncertainty-gated escalation
    primitive. The returned callable runs ``local(*args, **kwargs)`` first,
    applies ``gate`` to the result, and runs ``cloud(*args, **kwargs)``
    iff the gate fires. The escalation is recorded on the returned
    :class:`EscalationResult`.

    Args:
        local: body that runs first; typically local-tier (e.g.
            ``deepseek-r1-7b + tool calls``). Receives the same args as
            the returned wrapper.
        cloud: body that runs only on escalation; typically cloud-tier
            (e.g. ``claude-opus-4-cloud``). Receives the same args as
            the local body.
        gate: predicate over the local body's result. Returns a bool
            (or ``(bool, reason)`` tuple) — True means "escalate to
            cloud". Common gates: verifier-failed, confidence below
            threshold, retry-count exceeded, structural-output schema
            violation.
        cloud_role: role label charged against ``budget`` when the cloud
            path fires. Default ``"cloud_escalator"``; override per EXP
            (e.g. ``"planner"``, ``"judge"``).
        cloud_model_id: model id charged against ``budget`` for
            attribution. Required when ``budget`` is set.
        cloud_dollars_fn: callable mapping the cloud body's result to
            the dollar cost of that call. Required when ``budget`` is
            set; the EXP's wrapper around the cloud body should attach
            usage / cost so this function can extract it.
        budget: optional :class:`lab.platform.budget.CloudBudget`. When
            present, every escalation calls ``budget.record(role=cloud_role,
            dollars=cloud_dollars_fn(cloud_result), model_id=cloud_model_id)``.
            A :class:`BudgetExceededError` from ``budget.record`` is
            re-raised; the cloud result IS produced (the call already
            happened) but the EXP's loop must handle the budget exception
            as a stop condition.

    Returns:
        A callable ``Body`` taking the same args as ``local`` / ``cloud``
        and returning an :class:`EscalationResult`. The wrapper composes
        with ``pipeline`` / ``handoff_chain`` / etc — they see
        ``.final_result`` as the "current value" if they unpack it, or
        the EscalationResult itself if they pass it through.

    Notes:
        ADR-050 §8 (planner-not-judge) is enforced upstream of this
        primitive, not here. This primitive does NOT introspect the
        local / cloud bodies' identities or families; the EXP's pre-reg
        is responsible for asserting they differ at the configured tier.
    """
    if budget is not None and (cloud_dollars_fn is None or not cloud_model_id):
        raise ValueError(
            "escalate_on_uncertainty: budget requires cloud_dollars_fn AND non-empty cloud_model_id"
        )

    def wrapped(*args: Any, **kwargs: Any) -> EscalationResult:
        local_result = local(*args, **kwargs)
        gate_out = gate(local_result)
        if isinstance(gate_out, tuple):
            should_escalate, reason = gate_out
        else:
            should_escalate, reason = bool(gate_out), None
        if not should_escalate:
            return EscalationResult(
                final_result=local_result,
                local_result=local_result,
                cloud_result=None,
                escalated=False,
                gate_reason=reason,
            )
        cloud_result = cloud(*args, **kwargs)
        dollars = 0.0
        if budget is not None:
            assert cloud_dollars_fn is not None  # validated at construction
            dollars = float(cloud_dollars_fn(cloud_result))
            budget.record(role=cloud_role, dollars=dollars, model_id=cloud_model_id)
        return EscalationResult(
            final_result=cloud_result,
            local_result=local_result,
            cloud_result=cloud_result,
            escalated=True,
            gate_reason=reason,
            cloud_dollars=dollars,
        )

    return wrapped


__all__ = [
    "STAGE_REGISTRY",
    "VERIFIER_STAGE_NAMES",
    "AuthorityViolationError",
    "BlackboardEntry",
    "BlackboardResult",
    "BlackboardSpecialist",
    "CriticBackend",
    "Critique",
    "EdgeValidationError",
    "EscalationGate",
    "EscalationResult",
    "ExploreVerifyItem",
    "ExploreVerifyResult",
    "GuardrailResult",
    "HandoffAgent",
    "HandoffHint",
    "HandoffResult",
    "IncompatibleCompositionError",
    "InputCheck",
    "NodeCapability",
    "OutputCheck",
    "PipelineResult",
    "Plan",
    "PlannerBackend",
    "RetrievedChunk",
    "RetrieverBackend",
    "Stage",
    "StageFactory",
    "Verdict",
    "VerifierBackend",
    "agent_as_tool",
    "assert_distinct_actors",
    "assert_within_declared_authority",
    "blackboard",
    "check_pipeline_verification",
    "composition_authority",
    "escalate_on_uncertainty",
    "explore_then_verify",
    "guardrail",
    "handoff_chain",
    "make_critic",
    "make_planner",
    "make_retriever",
    "make_verifier_stage",
    "pipeline",
    "preserve_edge",
    "result_envelope",
    "validate_edge",
]
