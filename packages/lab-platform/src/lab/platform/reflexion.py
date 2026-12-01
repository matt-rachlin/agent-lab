"""Reflexion wrapper — ADR-045 body decorator + run_with_reflexion helper.

[Reflexion (Shinn et al., NeurIPS 2023)](https://arxiv.org/abs/2303.11366)
is verbal reinforcement learning: an Actor attempts a task, an Evaluator
scores it with a real signal (unit test, verifier, judge), a Self-
Reflection module writes a post-mortem to episodic memory, and the next
attempt runs with the post-mortem prepended to context. No weight
updates.

This module ships the wrapper in the shape ADR-045 specifies:

* :class:`ReflexionConfig` — frozen knobs.
* :class:`ReflexionAttempt` / :class:`ReflexionResult` — per-loop + final
  outcome records (attribution-friendly, mirrors `PipelineResult` in
  ``lab.platform.composition``).
* :func:`reflexion` — body decorator. ``@reflexion(evaluator=...,
  max_loops=3)`` turns any ``Callable[[Input], Output]`` into a
  reflect-on-fail loop.
* :func:`run_with_reflexion` — async helper for the same loop without
  the decorator binding (for dynamically-constructed body callables).

The decorator is **container-neutral** (ADR-039 — runs inside the
wrapped body's container, no new tool surface, no new container_spec).
**Trust posture (ADR-008)**: ``ReflexionResult.passed=True`` rolls
forward to ``result_trust=verified`` only when the evaluator is a
verifier-stack call; LLM-judge evaluators max out at
``validity_passed``. The decorator records ``evaluator_name`` on the
result so the trust gate downstream can read it.

The default evaluator (per ADR-045) is
``lab.bodies.verifier_battery.as_reflexion_evaluator()``. ``lab-platform``
cannot import ``lab-bodies`` (workspace dep direction, ADR-017 + ADR-022),
so this module ships a stub default that raises ``NotImplementedError``
with the wiring hint — mirrors ``_default_retriever_backend`` in
``composition.py``.

NO model calls in this module. NO LLM judge. NO ``run_agent`` invocation.
The decorator is pure-Python: it calls the body, calls the evaluator,
writes to ``memory_store.remember``, and loops. Any LLM cost comes from
the body or the evaluator the caller passes in.
"""

from __future__ import annotations

import inspect
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol, cast, runtime_checkable

from lab.platform.memory_store import EpisodicEntry, EpisodicRole, remember

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Public protocols + type aliases
# ---------------------------------------------------------------------------


@runtime_checkable
class Evaluator(Protocol):
    """Binary evaluator protocol for Reflexion.

    The evaluator is invoked as ``evaluator(input, output)`` and returns
    ``(passed: bool, critique: str)``. May be synchronous OR async — the
    decorator awaits results from a coroutine and uses sync results from
    a plain function.

    The lab's canonical default is
    ``lab.bodies.verifier_battery.as_reflexion_evaluator()`` which wraps
    the verifier battery (Lean / Z3 / SymPy / Hypothesis) into this
    contract: ``passed = all per-claim verdicts are "verified"``,
    ``critique`` is a per-claim formatted summary listing the refuted /
    unverified claims with their evidence.

    Other valid evaluators: a unit-test runner (HumanEval-style), a single
    verifier tool (``lean_check`` only for theorem bodies), a heuristic
    (regex on output), or an LLM judge (with the F-036/F-037 caveat and
    the trust-posture downgrade).
    """

    def __call__(self, input: Any, output: Any) -> Any:
        """Return ``(passed, critique)`` or an awaitable thereof."""


#: A wrapped body is just a ``Callable``. The decorator accepts sync or
#: async; the wrapper it returns is async if the body is async, sync
#: otherwise (mirrors ``functools.wraps`` semantics — caller-visible
#: signature is preserved).
Body = Callable[..., Any]

#: Where the formatted critique lands in the next-attempt input.
PrependStrategy = Literal["prefix_user", "prefix_dict_field", "append_context", "custom"]

#: Caller-supplied prepend function for ``prepend_strategy="custom"``.
PrependFn = Callable[[Any, str], Any]


# ---------------------------------------------------------------------------
# Critique template (ADR-045 §"Critique template")
# ---------------------------------------------------------------------------


#: Default critique template. Stable header so the wrapped body's prompt
#: can pattern-match, and so episodic-store entries are self-describing.
#: Format placeholders: ``{loop_index}`` (0-indexed attempt number),
#: ``{critique}`` (verbatim evaluator string).
DEFAULT_CRITIQUE_TEMPLATE = (
    "[reflexion: attempt {loop_index} failed]\n"
    "{critique}\n"
    "[reflexion: revise the prior answer and try again]"
)


# ---------------------------------------------------------------------------
# Config + result dataclasses
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ReflexionConfig:
    """Frozen knobs for a Reflexion-wrapped body.

    Defaults match ADR-045 §"Decorator signature":

    * ``max_loops=3`` — one initial attempt + up to two reflect-and-retry
      passes (3 total body calls maximum).
    * ``critique_template=DEFAULT_CRITIQUE_TEMPLATE``.
    * ``prepend_strategy="prefix_user"`` — concatenates the formatted
      critique to a string input. Use ``"prefix_dict_field"`` for
      dict-shaped inputs, ``"append_context"`` for side-channel
      injection, or ``"custom"`` with a ``prepend_fn``.
    * ``dict_field="input"`` — name of the dict field for
      ``"prefix_dict_field"``.
    * ``context_field="context"`` — name of the list field for
      ``"append_context"``.
    * ``episodic_agent=None`` — LAR actor name attributed to memory
      writes. ``None`` resolves to the wrapped body's ``__qualname__``.
    * ``episodic_role="failure"`` — per-attempt write role.
    * ``store_each_attempt=True`` — write one episodic row per failed
      attempt PLUS one summary row at loop end.
    * ``recall_prior=False`` — opt-in. When True, the wrapper calls
      ``memory_store.recall(agent, query=input, k=recall_k)`` before
      the first attempt and prepends prior reflections (ADR-031
      across-trial learning). Default OFF for deterministic first-call
      behaviour.
    * ``recall_k=3`` — top-k prior reflections to inject when
      ``recall_prior=True``.
    * ``early_exit_on_pass=True`` — return as soon as the evaluator
      passes. Set False to run all ``max_loops`` for cost / variance
      profiling.
    """

    max_loops: int = 3
    critique_template: str = DEFAULT_CRITIQUE_TEMPLATE
    prepend_strategy: PrependStrategy = "prefix_user"
    dict_field: str = "input"
    context_field: str = "context"
    episodic_agent: str | None = None
    episodic_role: EpisodicRole = "failure"
    store_each_attempt: bool = True
    recall_prior: bool = False
    recall_k: int = 3
    early_exit_on_pass: bool = True


@dataclass
class ReflexionAttempt:
    """One iteration of the Reflexion loop.

    * ``loop_index`` — 0-indexed (0 = the initial attempt before any
      reflection).
    * ``output`` — whatever the body returned for this attempt.
    * ``passed`` — evaluator verdict.
    * ``critique`` — evaluator critique string (empty on pass).
    * ``evaluator_error`` — populated when the evaluator raised; in that
      case ``passed=False``, ``critique`` carries the formatted error.
    * ``body_error`` — populated when the body raised; ``output=None``
      and the loop halts.
    """

    loop_index: int
    output: Any = None
    passed: bool = False
    critique: str = ""
    evaluator_error: str | None = None
    body_error: str | None = None


@dataclass
class ReflexionResult:
    """Outcome of a Reflexion-wrapped body call.

    * ``final_output`` — the last successful body output (or the last
      attempted output if no attempt passed).
    * ``passed`` — True iff the final attempt passed the evaluator.
    * ``loops_run`` — total body calls (1 + number of retries).
    * ``attempts`` — per-loop record list (attribution / process eval).
    * ``evaluator_name`` — string identifier of the evaluator (read by
      the ADR-008 trust gate; the decorator sets this from the
      evaluator's ``__qualname__`` or a caller-provided override).
    * ``error`` — body or evaluator error from the LAST attempt (the
      per-attempt errors live in ``attempts[i]``).

    ``ok`` is True iff no body or evaluator error fired on the final
    attempt. ``passed`` is the verifier verdict; the two are
    independent — a loop can run cleanly (``ok=True``) and still
    ``passed=False`` if the evaluator rejected every attempt.
    """

    final_output: Any = None
    passed: bool = False
    loops_run: int = 0
    attempts: list[ReflexionAttempt] = field(default_factory=list)
    evaluator_name: str = ""
    error: str | None = None

    @property
    def ok(self) -> bool:
        """True iff the final attempt had no body or evaluator error."""
        if not self.attempts:
            return False
        last = self.attempts[-1]
        return last.body_error is None and last.evaluator_error is None


# ---------------------------------------------------------------------------
# Default evaluator stub (ADR-045 §"Container neutrality" / dep direction)
# ---------------------------------------------------------------------------


def _default_evaluator(_input: Any, _output: Any) -> tuple[bool, str]:
    """Stub default evaluator — raises NotImplementedError with wiring hint.

    ``lab-platform`` cannot import ``lab-bodies`` (workspace dep
    direction, ADR-017 + ADR-022). Production wiring per ADR-045 calls::

        from lab.bodies.verifier_battery import as_reflexion_evaluator
        wrapped = reflexion(evaluator=as_reflexion_evaluator())(body)

    Alt evaluators include a single verifier tool (``lean_check``
    only), a unit-test runner, or an LLM judge (with F-036/F-037
    caveat and the ADR-008 trust-posture downgrade).
    """
    raise NotImplementedError(
        "reflexion evaluator default is not wired; pass `evaluator=` to "
        "reflexion(...) or run_with_reflexion(...). The canonical default "
        "per ADR-045 is "
        "`lab.bodies.verifier_battery.as_reflexion_evaluator()`. Alt "
        "evaluators: a single verifier tool, a unit-test runner, or an "
        "LLM judge (LLM-judge downgrades result_trust to "
        "validity_passed per ADR-008 — see F-036/F-037)."
    )


# ---------------------------------------------------------------------------
# Critique-prepending strategies
# ---------------------------------------------------------------------------


def _prepend_critique(
    input_value: Any,
    formatted_critique: str,
    *,
    config: ReflexionConfig,
    prepend_fn: PrependFn | None,
) -> Any:
    """Combine ``formatted_critique`` with ``input_value`` per the strategy.

    See :class:`ReflexionConfig` for strategy semantics. Raises
    :class:`ValueError` when the strategy and input shape are incompatible
    (e.g. ``"prefix_dict_field"`` on a string input) so the loop fails
    fast rather than silently swallowing the critique.
    """
    strategy = config.prepend_strategy
    if strategy == "prefix_user":
        if not isinstance(input_value, str):
            raise ValueError(
                f"reflexion: prepend_strategy='prefix_user' expects a string "
                f"input, got {type(input_value).__name__}. Use "
                f"'prefix_dict_field' or 'custom' for non-string bodies."
            )
        return formatted_critique + "\n\n" + input_value
    if strategy == "prefix_dict_field":
        if not isinstance(input_value, dict):
            raise ValueError(
                f"reflexion: prepend_strategy='prefix_dict_field' expects a "
                f"dict input, got {type(input_value).__name__}."
            )
        field_name = config.dict_field
        out = dict(input_value)
        prior = str(out.get(field_name, ""))
        out[field_name] = formatted_critique + "\n\n" + prior if prior else formatted_critique
        return out
    if strategy == "append_context":
        if not isinstance(input_value, dict):
            raise ValueError(
                f"reflexion: prepend_strategy='append_context' expects a "
                f"dict input, got {type(input_value).__name__}."
            )
        ctx_name = config.context_field
        out = dict(input_value)
        ctx = list(out.get(ctx_name, []))
        ctx.append(formatted_critique)
        out[ctx_name] = ctx
        return out
    if strategy == "custom":
        if prepend_fn is None:
            raise ValueError(
                "reflexion: prepend_strategy='custom' requires `prepend_fn=` to be supplied."
            )
        return prepend_fn(input_value, formatted_critique)
    raise ValueError(f"reflexion: unknown prepend_strategy {strategy!r}")


def _format_critique(
    *,
    loop_index: int,
    critique: str,
    template: str,
) -> str:
    """Render the critique through the configured template.

    Format placeholders: ``{loop_index}`` and ``{critique}``. Extra
    placeholders in the template are dropped via ``str.format_map`` over
    a defaulted dict so a custom template that references e.g.
    ``{prior_output_excerpt}`` won't KeyError when the wrapper doesn't
    provide it.
    """

    class _DefaultDict(dict[str, Any]):
        def __missing__(self, key: str) -> str:
            return "{" + key + "}"

    return template.format_map(_DefaultDict(loop_index=loop_index, critique=critique))


# ---------------------------------------------------------------------------
# Memory writes (ADR-030 / ADR-031 / ADR-045 §"Episodic-memory integration")
# ---------------------------------------------------------------------------


def _resolve_agent_name(body: Body, configured: str | None) -> str:
    """Resolve the LAR actor name to attribute episodic writes to.

    ``configured`` takes precedence; otherwise falls back to the body's
    ``__qualname__`` (e.g. ``"research_assistant.body"``). Final fallback
    is the string ``"<unknown-body>"`` for callables without a
    ``__qualname__`` (lambdas / partials).
    """
    if configured:
        return configured
    name = getattr(body, "__qualname__", None) or getattr(body, "__name__", None)
    return name or "<unknown-body>"


def _write_failure_entry(
    *,
    agent: str,
    loop_index: int,
    critique: str,
    output: Any,
    role: EpisodicRole,
) -> None:
    """Persist a failed attempt's critique to the episodic store.

    Soft-degrades on store failure: logs and continues. The Reflexion
    loop never blocks on memory-write errors — the loop's correctness
    does not depend on the persistence path.
    """
    try:
        entry = EpisodicEntry(
            agent=agent,
            role=role,
            content=critique,
            metadata={
                "reflexion_loop_index": loop_index,
                "output_excerpt": _excerpt(output),
            },
        )
        remember(entry)
    except Exception as exc:  # pragma: no cover — exercised by soft-degrade test
        logger.debug("reflexion: memory write failed (%s); continuing", exc)


def _write_summary_entry(
    *,
    agent: str,
    result: ReflexionResult,
) -> None:
    """Persist a final summary across all attempts (role=``reflection``).

    Written on loop end regardless of pass / fail so a future
    ``recall(agent, query=...)`` can surface the full trajectory.
    Soft-degrades like ``_write_failure_entry``.
    """
    try:
        summary = (
            f"[reflexion: summary] loops_run={result.loops_run} "
            f"passed={result.passed} attempts="
            + "; ".join(
                f"#{a.loop_index}:{'pass' if a.passed else 'fail'}" for a in result.attempts
            )
        )
        entry = EpisodicEntry(
            agent=agent,
            role="reflection",
            content=summary,
            metadata={
                "reflexion_summary": True,
                "loops_run": result.loops_run,
                "passed": result.passed,
                "evaluator_name": result.evaluator_name,
            },
        )
        remember(entry)
    except Exception as exc:  # pragma: no cover
        logger.debug("reflexion: summary memory write failed (%s); continuing", exc)


def _excerpt(value: Any, *, limit: int = 400) -> str:
    """Truncated string view of a body output for memory metadata."""
    s = str(value)
    return s if len(s) <= limit else s[:limit] + "…"


# ---------------------------------------------------------------------------
# Public API — run_with_reflexion + reflexion decorator
# ---------------------------------------------------------------------------


async def run_with_reflexion(
    body: Body,
    input_value: Any,
    *,
    evaluator: Evaluator | None = None,
    config: ReflexionConfig | None = None,
    prepend_fn: PrependFn | None = None,
    evaluator_name: str | None = None,
) -> ReflexionResult:
    """Run ``body`` with Reflexion: attempt -> evaluate -> on fail, reflect + retry.

    Async helper for the same loop the :func:`reflexion` decorator
    installs. Useful when the body callable is constructed dynamically
    from a factory, or when per-call kwargs would otherwise need to be
    baked into a decorator binding.

    The loop:

    1. Attempt 0: call ``body(input_value)`` (await if it's a coroutine).
    2. Call ``evaluator(input_value, output)`` (await if it's a
       coroutine). The evaluator returns ``(passed, critique)``.
    3. If ``passed`` and ``config.early_exit_on_pass``: return.
    4. Else: format the critique, prepend it to ``input_value`` per
       ``config.prepend_strategy``, write a failure entry to the
       episodic store (if ``config.store_each_attempt``), and loop.
    5. After ``config.max_loops`` attempts (or early exit), write a
       summary entry and return :class:`ReflexionResult`.

    Body or evaluator exceptions are caught: the offending attempt is
    recorded with ``body_error`` / ``evaluator_error``, the loop halts
    (body error) or treats the attempt as a fail (evaluator error).

    The function is ``async def`` regardless of whether ``body`` or
    ``evaluator`` are sync — ``inspect.isawaitable`` is used per call
    so callers can pass either.
    """
    config = config or ReflexionConfig()
    # Narrow Evaluator | None -> Evaluator. The cast is because mypy
    # treats Protocol satisfaction strictly for the plain-function
    # _default_evaluator; at runtime the structural match is fine.
    eval_fn: Evaluator = cast(
        Evaluator,
        evaluator if evaluator is not None else _default_evaluator,
    )
    agent_name = _resolve_agent_name(body, config.episodic_agent)
    resolved_name: str = (
        evaluator_name
        or getattr(eval_fn, "__qualname__", None)
        or getattr(eval_fn, "__name__", None)
        or "<unknown-evaluator>"
    )
    result = ReflexionResult(evaluator_name=resolved_name)

    current_input: Any = input_value
    # Optional cross-call recall (ADR-031 §"Episodic recall"). Lazy import
    # so the recall path is not exercised by callers who don't use it (and
    # so a missing pg/pgvector during local tests doesn't surface).
    if config.recall_prior:
        try:
            from lab.platform.memory_store import recall

            prior = recall(agent=agent_name, query=str(input_value), k=config.recall_k)
            if prior:
                prior_block = "[reflexion: prior reflections]\n" + "\n---\n".join(
                    str(getattr(p, "content", "")) for p in prior
                )
                current_input = _prepend_critique(
                    current_input,
                    prior_block,
                    config=config,
                    prepend_fn=prepend_fn,
                )
        except Exception as exc:  # pragma: no cover — soft-degrade on store err
            logger.debug("reflexion: recall_prior failed (%s); continuing", exc)

    for loop_index in range(max(1, config.max_loops)):
        attempt = ReflexionAttempt(loop_index=loop_index)

        # --- Body call ---
        try:
            body_out = body(current_input)
            if inspect.isawaitable(body_out):
                body_out = await body_out
            attempt.output = body_out
        except Exception as exc:
            attempt.body_error = f"{type(exc).__name__}: {exc}"
            result.attempts.append(attempt)
            result.loops_run = loop_index + 1
            result.error = attempt.body_error
            result.final_output = None
            break

        # --- Evaluator call ---
        try:
            ev_out = eval_fn(current_input, attempt.output)
            if inspect.isawaitable(ev_out):
                ev_out = await ev_out
            passed, critique = ev_out
            attempt.passed = bool(passed)
            attempt.critique = str(critique) if critique is not None else ""
        except Exception as exc:
            attempt.evaluator_error = f"{type(exc).__name__}: {exc}"
            attempt.passed = False
            attempt.critique = (
                f"[reflexion: evaluator error] {attempt.evaluator_error}; "
                f"treating attempt as failed."
            )
            result.error = attempt.evaluator_error

        result.attempts.append(attempt)
        result.loops_run = loop_index + 1
        result.final_output = attempt.output

        # --- Early exit on pass ---
        if attempt.passed and config.early_exit_on_pass:
            result.passed = True
            break

        # --- Otherwise: write failure + prepare next-loop input ---
        if config.store_each_attempt and not attempt.passed:
            _write_failure_entry(
                agent=agent_name,
                loop_index=loop_index,
                critique=attempt.critique,
                output=attempt.output,
                role=config.episodic_role,
            )

        # If this was the final allowed attempt, don't bother formatting
        # the next-loop input.
        if loop_index >= config.max_loops - 1:
            break

        # Format + prepend critique for the next attempt. Defensive:
        # prepend errors propagate (they indicate a configuration bug,
        # not a runtime fault the loop should swallow).
        formatted = _format_critique(
            loop_index=loop_index,
            critique=attempt.critique,
            template=config.critique_template,
        )
        current_input = _prepend_critique(
            current_input,
            formatted,
            config=config,
            prepend_fn=prepend_fn,
        )

    # Final `passed` reflects the LAST attempt's verdict (covers the
    # all-fail case where early_exit_on_pass never fired).
    if result.attempts:
        result.passed = result.attempts[-1].passed

    _write_summary_entry(agent=agent_name, result=result)
    return result


def reflexion(
    *,
    evaluator: Evaluator | None = None,
    max_loops: int = 3,
    critique_template: str = DEFAULT_CRITIQUE_TEMPLATE,
    prepend_strategy: PrependStrategy = "prefix_user",
    dict_field: str = "input",
    context_field: str = "context",
    episodic_agent: str | None = None,
    episodic_role: EpisodicRole = "failure",
    store_each_attempt: bool = True,
    recall_prior: bool = False,
    recall_k: int = 3,
    early_exit_on_pass: bool = True,
    prepend_fn: PrependFn | None = None,
    evaluator_name: str | None = None,
) -> Callable[[Body], Callable[..., Awaitable[ReflexionResult]]]:
    """Body decorator — wrap any ``Callable[[Input], Output]`` in Reflexion.

    Usage::

        from lab.platform.reflexion import reflexion
        from lab.bodies.verifier_battery import as_reflexion_evaluator

        @reflexion(evaluator=as_reflexion_evaluator(), max_loops=3)
        async def my_body(question: str) -> str:
            ...

        result = await my_body("Prove sqrt(2) is irrational.")
        # result is a ReflexionResult; result.final_output is the body's
        # last output, result.passed is the verifier verdict, and
        # result.attempts is the per-loop record.

    All keyword args map onto :class:`ReflexionConfig` fields. The
    decorator always returns an ``async`` callable (the body itself may
    be sync or async — the wrapper awaits as needed).

    ``evaluator_name`` overrides the auto-derived name; the trust gate
    (ADR-008) reads this to decide whether a passing result rolls
    forward to ``result_trust=verified`` (verifier-stack evaluators
    only) or ``validity_passed`` (LLM-judge evaluators per F-036/F-037).

    The wrapper preserves ``__name__`` / ``__qualname__`` / ``__doc__``
    via :func:`functools.wraps` so episodic-agent auto-resolution and
    stack traces remain readable.
    """
    config = ReflexionConfig(
        max_loops=max_loops,
        critique_template=critique_template,
        prepend_strategy=prepend_strategy,
        dict_field=dict_field,
        context_field=context_field,
        episodic_agent=episodic_agent,
        episodic_role=episodic_role,
        store_each_attempt=store_each_attempt,
        recall_prior=recall_prior,
        recall_k=recall_k,
        early_exit_on_pass=early_exit_on_pass,
    )

    def _decorator(body: Body) -> Callable[..., Awaitable[ReflexionResult]]:
        import functools

        @functools.wraps(body)
        async def _wrapped(input_value: Any) -> ReflexionResult:
            return await run_with_reflexion(
                body,
                input_value,
                evaluator=evaluator,
                config=config,
                prepend_fn=prepend_fn,
                evaluator_name=evaluator_name,
            )

        # Stash the config on the wrapper so callers can introspect it
        # (sweep runner, ship-checklist, tests) without re-parsing kwargs.
        _wrapped.__reflexion_config__ = config  # type: ignore[attr-defined]
        _wrapped.__reflexion_evaluator__ = evaluator  # type: ignore[attr-defined]
        return _wrapped

    return _decorator


__all__ = [
    "DEFAULT_CRITIQUE_TEMPLATE",
    "Body",
    "Evaluator",
    "PrependFn",
    "PrependStrategy",
    "ReflexionAttempt",
    "ReflexionConfig",
    "ReflexionResult",
    "reflexion",
    "run_with_reflexion",
]
