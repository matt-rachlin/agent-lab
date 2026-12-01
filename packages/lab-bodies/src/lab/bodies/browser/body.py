"""Browser body — WebArena-style typed-action loop (Phase 2 scaffold).

The body itself is the LLM-driven control loop. It is decoupled from any
real browser by the :class:`BrowserBackend` Protocol; the Playwright
implementation is a declared follow-up. At scaffold time we DO NOT ship
a default backend, and ``browser()`` returns a descriptive
``BrowserResult`` if none is supplied.

Action surface (closed alphabet, matches the EXP-046 / Phase 2 plan):

* ``navigate``   — go to ``action.target`` (a URL).
* ``click``      — click ``action.target`` (a CSS selector).
* ``type``       — type ``action.value`` into ``action.target``.
* ``scroll``     — scroll the page by ``action.value`` (pixels or token).
* ``screenshot`` — capture a screenshot; backend returns its handle in
  the state's ``elements`` payload.
* ``wait``       — passive wait; backend resolves any pending navigation.
* ``done``       — sentinel; the loop terminates with success per the
  ``value`` reason. The backend is NOT called for ``done``.

Termination:

1. The policy emits a ``done`` action.
2. The judge returns ``passed=True`` against the current state.
3. ``config.max_steps`` is hit.

Guard integration:

* Every ``navigate`` action's ``target`` URL is classified by
  :func:`lab.platform.guard.check_input` when
  ``BrowserConfig.guard_enabled`` is True. An unsafe verdict skips the
  action — the prior state is preserved and the trajectory records the
  block. The classifier soft-degrades to safe when the LiteLLM proxy is
  not configured (see :mod:`lab.platform.guard`).

Determinism / tests:

* The policy is a callable injected by the caller. The default policy
  is a single-turn LLM call via :func:`lab.platform.agent_runtime.run_agent`
  emitting JSON, but tests substitute a deterministic stub and never
  touch LiteLLM.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from typing import TYPE_CHECKING, Any, Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field

from lab.platform.guard import check_input

if TYPE_CHECKING:
    # ADR-017 DAG: lab-eval sits ABOVE lab-bodies (ARCH-1). `Judge` is a
    # type-annotation-only symbol; import it under TYPE_CHECKING to avoid a
    # forbidden upward runtime edge (import-linter: exclude_type_checking_imports).
    from lab.eval.framework import Judge

logger = logging.getLogger(__name__)

#: Closed alphabet of operations the policy may emit. ``done`` is a
#: sentinel handled by the loop, not the backend.
BrowserOp = Literal[
    "navigate",
    "click",
    "type",
    "scroll",
    "screenshot",
    "wait",
    "done",
]


class BrowserAction(BaseModel):
    """A single typed action emitted by the policy."""

    model_config = ConfigDict(frozen=True)

    op: BrowserOp
    target: str | None = Field(
        default=None,
        description="CSS selector for click/type, URL for navigate.",
    )
    value: str | None = Field(
        default=None,
        description="Text payload for type, scroll amount, reason string for done, etc.",
    )


class BrowserState(BaseModel):
    """Backend-reported page state after an action."""

    model_config = ConfigDict(frozen=True)

    url: str
    title: str
    visible_text: str = Field(
        default="",
        description="DOM text rendered for the user, cleaned of script/style.",
    )
    elements: list[dict[str, Any]] = Field(
        default_factory=list,
        description="Focusable elements; each carries at least "
        "tag/role/id keys when known to the backend.",
    )


class BrowserBackend(Protocol):
    """Executes a :class:`BrowserAction` and reports the resulting state.

    Implementations own the live browser session: Playwright, an HTTP
    mock, or a recorded-trace replayer. The body never assumes a
    particular driver. The ``execute`` method MUST be safe to call once
    per action — the body does not retry.
    """

    def execute(self, action: BrowserAction) -> BrowserState:  # pragma: no cover
        ...


class BrowserConfig(BaseModel):
    """Loop knobs."""

    model_config = ConfigDict(frozen=True)

    max_steps: int = Field(default=20, ge=1, le=500)
    guard_enabled: bool = Field(
        default=True,
        description="When True, every navigate action's URL is classified "
        "by lab.platform.guard.check_input before dispatch.",
    )
    initial_state: BrowserState | None = Field(
        default=None,
        description="Optional starting state shown to the policy on step 0. "
        "When None, a blank about:blank state is synthesised.",
    )


class BrowserResult(BaseModel):
    """Body output."""

    model_config = ConfigDict(frozen=True)

    trajectory: list[tuple[BrowserAction, BrowserState]] = Field(
        default_factory=list,
        description="Per-step (action, post-action state). For blocked "
        "navigate actions, the state is the pre-block state preserved.",
    )
    success: bool = False
    reason: str = ""


#: Policy callable signature. Caller supplies a function that maps the
#: current ``(goal, state, prior_actions)`` triple to the next action.
#: The default implementation wraps a single-turn ``run_agent`` call.
Policy = Callable[[str, BrowserState, list[BrowserAction]], BrowserAction]


_DEFAULT_BLANK_STATE = BrowserState(url="about:blank", title="", visible_text="")


_DEFAULT_POLICY_SYSTEM = """You are the browser-driving policy for a \
WebArena-style harness. You see a goal, the current page state, and the \
list of prior actions. Emit ONE next action as a JSON object with \
fields {op, target, value}. Allowed ops: navigate, click, type, scroll, \
screenshot, wait, done. Set op=done when the goal is achieved; put the \
reason in value. Output ONLY the JSON object."""


def _parse_action(raw: str) -> BrowserAction:
    """Parse a policy response (JSON object) into a :class:`BrowserAction`.

    Falls back to a ``wait`` action when the response is unparseable; the
    loop's ``max_steps`` cap then terminates the run rather than
    spinning. The fallback is deliberately conservative — a free-text
    LLM emission should not be silently interpreted as a click.
    """
    text = raw.strip()
    if text.startswith("```"):
        # Strip a single ```json fence if present.
        text = text.removeprefix("```json").removeprefix("```").strip()
        if text.endswith("```"):
            text = text[: -len("```")].strip()
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        logger.debug("policy emitted unparseable response: %r", raw[:200])
        return BrowserAction(op="wait", value="policy_unparseable")
    if not isinstance(parsed, dict):
        return BrowserAction(op="wait", value="policy_unparseable")
    op = parsed.get("op")
    if op not in (
        "navigate",
        "click",
        "type",
        "scroll",
        "screenshot",
        "wait",
        "done",
    ):
        return BrowserAction(op="wait", value="policy_bad_op")
    target = parsed.get("target")
    value = parsed.get("value")
    return BrowserAction(
        op=op,
        target=str(target) if target is not None else None,
        value=str(value) if value is not None else None,
    )


def _default_policy(
    *,
    model: str = "qwen3.6-35b-a3b",
    timeout: int = 60,
    litellm_key: str | None = None,
) -> Policy:
    """Build a single-turn ``run_agent``-backed policy.

    Imported lazily so test runs can construct a body without touching
    LiteLLM or :mod:`lab.platform.agent_runtime`.
    """
    from lab.core.settings import get_settings
    from lab.platform.agent_runtime import run_agent

    def policy(
        goal: str,
        state: BrowserState,
        prior: list[BrowserAction],
    ) -> BrowserAction:
        settings = get_settings()
        key = litellm_key or settings.litellm_key
        user_payload = {
            "goal": goal,
            "state": state.model_dump(),
            "prior_actions": [a.model_dump() for a in prior],
        }
        res = run_agent(
            settings=settings,
            litellm_key=key,
            model=model,
            system=_DEFAULT_POLICY_SYSTEM,
            user=json.dumps(user_payload),
            tools=[],
            actor="browser",
            max_turns=1,
            max_tool_calls=1,
            timeout=timeout,
        )
        for msg in reversed(res.messages):
            if msg.get("role") != "assistant":
                continue
            content = msg.get("content")
            if isinstance(content, str) and content.strip():
                return _parse_action(content)
        return BrowserAction(op="wait", value="policy_empty_response")

    return policy


def _guard_blocks(url: str) -> tuple[bool, str]:
    """Return ``(blocked, reason)``. Soft-degrade verdicts pass through."""
    verdict = check_input(url)
    if verdict.safe:
        return False, ""
    return True, f"guard_blocked_{verdict.category or 'unknown'}"


def browser(
    *,
    goal: str,
    backend: BrowserBackend | None = None,
    config: BrowserConfig | None = None,
    judge: Judge | None = None,
    policy: Policy | None = None,
) -> BrowserResult:
    """Run the typed-action browser loop until termination.

    Args:
        goal: natural-language description of the task. Passed to the
            policy each step.
        backend: required for any non-trivial run. When ``None`` we
            return a descriptive ``BrowserResult`` rather than guess.
            (No default backend is wired at scaffold time — Playwright
            lands in the follow-up EXP.)
        config: :class:`BrowserConfig`. Defaults applied when ``None``.
        judge: optional LLM-as-judge. After each backend execution we
            call ``judge`` with a prompt rendered from goal + state. A
            ``score >= 0.5`` terminates with ``success=True``.
        policy: optional :data:`Policy` override. Defaults to a
            ``run_agent``-backed single-turn caller (lazily imported).

    Returns:
        :class:`BrowserResult` carrying the full trajectory, success
        flag, and a short reason string.
    """
    cfg = config or BrowserConfig()
    if backend is None:
        return BrowserResult(
            trajectory=[],
            success=False,
            reason="no_backend_supplied",
        )

    policy_fn = policy or _default_policy()
    current_state = cfg.initial_state or _DEFAULT_BLANK_STATE
    trajectory: list[tuple[BrowserAction, BrowserState]] = []
    prior_actions: list[BrowserAction] = []

    for step in range(cfg.max_steps):
        action = policy_fn(goal, current_state, prior_actions)

        if action.op == "done":
            trajectory.append((action, current_state))
            prior_actions.append(action)
            return BrowserResult(
                trajectory=trajectory,
                success=True,
                reason=action.value or "policy_done",
            )

        if action.op == "navigate" and cfg.guard_enabled and action.target is not None:
            blocked, why = _guard_blocks(action.target)
            if blocked:
                logger.info(
                    "browser: guard blocked navigate to %r (%s)",
                    action.target,
                    why,
                )
                trajectory.append((action, current_state))
                prior_actions.append(action)
                continue

        try:
            new_state = backend.execute(action)
        except Exception as exc:
            logger.warning("browser: backend raised on %s: %s", action.op, exc)
            return BrowserResult(
                trajectory=trajectory,
                success=False,
                reason=f"backend_error_step_{step}",
            )

        trajectory.append((action, new_state))
        prior_actions.append(action)
        current_state = new_state

        if judge is not None:
            prompt = _judge_prompt(goal, current_state)
            score, _ = judge(prompt=prompt, expected_format="score_reasoning")
            if score >= 0.5:
                return BrowserResult(
                    trajectory=trajectory,
                    success=True,
                    reason="judge_task_complete",
                )

    return BrowserResult(
        trajectory=trajectory,
        success=False,
        reason="max_steps_reached",
    )


def _judge_prompt(goal: str, state: BrowserState) -> str:
    """Render the per-step judge prompt."""
    return (
        "You are evaluating whether a browser agent has completed its "
        "goal.\n\n"
        f"Goal:\n{goal}\n\n"
        f"Current page URL: {state.url}\n"
        f"Current page title: {state.title}\n\n"
        f"Visible text:\n{state.visible_text[:2000]}\n\n"
        "Score 1.0 if the goal has clearly been achieved given the page "
        "state above. Score 0.0 if the goal is not yet achieved. Score "
        "between 0 and 1 for partial progress."
    )
