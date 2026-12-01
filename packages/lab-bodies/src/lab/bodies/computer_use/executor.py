"""Computer-use executor adapter — Phase 2 (action-plan -> dispatch).

The Wave A computer_use body (``computer_use.py`` / ``tools.py``) emits a
structured *action plan* but never executes anything. This module closes the
loop: it takes a :class:`ComputerUsePlan` and dispatches each action inside
the existing podman + gVisor :class:`lab.agent.sandbox.Sandbox` via
``xdotool`` / ``xdg-open`` / ``gnome-screenshot``.

Placement note
--------------
The plan in ``docs/plans/2026-06-18-agent-build.md`` Phase 2 asked for this
file under ``packages/lab-agent/src/lab/agent/computer_use_executor.py``.
That path is incompatible with ADR-017's package DAG: ``lab-agent`` sits
*below* ``lab-platform``, so it cannot import :func:`lab.platform.guard.check_input`.
``lab-bodies`` already declares both ``lab-agent`` and ``lab-platform`` as
dependencies (pre-staged for the sandbox tool backend per ADR-022) and hosts
the computer_use body itself — colocating the executor here keeps the
emit/execute pair together and satisfies the import-order rules. The public
symbol surface (:class:`ExecutorConfig`, :class:`ExecutionResult`,
:func:`execute_plan`) is unchanged.

Gating
------
Production use is gated by:

  * ADR-013 — every per-action dispatcher carries a side-effect tier
    (``write`` for inputs that mutate the GUI state, ``read`` for screenshots).
    The runtime is responsible for refusing ``write`` dispatches without an
    earned authorization for the ``computer_use_executor`` actor.
  * ADR-027 — the guard layer (``lab.platform.guard.check_input``) classifies
    every action description before dispatch when ``guard_enabled=True``.
  * ADR-032 — the destructive blocklist below refuses any action whose text
    or key sequence matches a hard-deny pattern unless ``allow_destructive``
    is set explicitly.

Dry-run mode
------------
``ExecutorConfig.dry_run=True`` short-circuits every dispatcher, returns
``status='dry_run'``, and does NOT invoke the sandbox subprocess. Used by the
plan emitter in ``computer_use.py`` to walk an end-to-end pipeline without
side effects.
"""

from __future__ import annotations

import base64
import logging
import re
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from lab.agent.sandbox import Sandbox, SandboxExecResult
from lab.platform.guard import check_input

log = logging.getLogger(__name__)

ActionKind = Literal["key_press", "mouse_click", "type_text", "screenshot", "open_url"]
ExecStatus = Literal[
    "executed", "refused", "dry_run", "guard_blocked", "tool_result_blocked", "error"
]

#: Placeholder substituted for a tool output the execution rail blocks, so the
#: poisoned bytes never re-enter the model's context (ADR-027 execution rail).
TOOL_RESULT_WITHHELD = "[guardrails: tool result withheld — prompt-injection / unsafe content]"


# ---------------------------------------------------------------------------
# Destructive blocklist (ADR-032)
#
# The plan-side validator (`tools._validate_action_impl`) carries a similar
# hard-deny set for shell-shaped actions; this list is the executor-side
# floor for the GUI/CLI surface actually reachable via xdotool / xdg-open.
# Keep entries lowercase; we case-fold inputs before comparing.
# ---------------------------------------------------------------------------
_DESTRUCTIVE_TEXT_SUBSTRINGS: tuple[str, ...] = (
    "shutdown",
    "poweroff",
    "reboot",
    "restart now",
    "rm -rf",
    "sudo ",
    "mkfs.",
    "dd if=/dev/zero",
    ":(){:|:&};:",
)

_DESTRUCTIVE_KEY_SEQUENCES: tuple[str, ...] = (
    "ctrl+alt+delete",
    "ctrl+alt+del",
    "ctrl+alt+backspace",
    "alt+sysrq",
    "super+l",  # lock screen — denies the agent from continuing
)

_DESTRUCTIVE_URL_SCHEMES: tuple[str, ...] = (
    "file:",
    "javascript:",
    "data:",
)


class Action(BaseModel):
    """One executable action emitted by the computer_use planner.

    The planner body emits ``{kind, target, args, intent}`` dicts; this model
    accepts that shape directly. ``kind`` is constrained to the five
    executor-supported surfaces; other kinds returned by the planner (e.g.
    ``"shell"``, ``"noop"``) are translated by the caller before dispatch.
    """

    model_config = ConfigDict(extra="allow")

    kind: ActionKind
    args: dict[str, Any] = Field(default_factory=dict)
    intent: str = ""


class ComputerUsePlan(BaseModel):
    """The structured plan the executor consumes.

    Mirrors the body's emit shape (``{actions, safety_review}``) but typed.
    The planner body emits this as JSON; downstream callers can pass either a
    raw dict via ``model_validate`` or build it directly.
    """

    actions: list[Action] = Field(default_factory=list)
    safety_review: dict[str, Any] = Field(default_factory=dict)


class ExecutorConfig(BaseModel):
    """Runtime knobs for :func:`execute_plan`.

    ``sandbox_id`` is the container name of an already-started
    :class:`Sandbox`. Callers MUST manage the sandbox lifecycle (start/stop)
    around ``execute_plan``; this module never creates or destroys containers.

    ``guard_enabled`` toggles the ADR-027 input classification before each
    dispatch. The default is True for production parity; tests typically pass
    False (or a monkeypatched ``check_input``) to avoid the LiteLLM round-trip.

    ``dry_run`` returns one ``status='dry_run'`` result per action and never
    enters the sandbox.

    ``allow_destructive`` opts in to executing actions on the
    :data:`_DESTRUCTIVE_*` blocklists. Default False — refuse them.

    ``rails_enabled`` opts in to the ADR-027 policy layer's *execution rail*
    (:func:`lab.platform.guardrails.check_tool_result`): each tool output is
    inspected for prompt-injection *before it re-enters the model*. On a block
    the raw output is replaced with :data:`TOOL_RESULT_WITHHELD` and the row is
    marked ``tool_result_blocked``. Default False — opt-in, so existing callers
    are unchanged. Complements ``guard_enabled`` (which classifies the *action*
    before dispatch); this closes the tool-result vector a bare classifier
    cannot express. Soft-degrades with the layer (real injection scan even
    without ``nemoguardrails`` / a deployed classifier).
    """

    sandbox_id: str
    guard_enabled: bool = True
    dry_run: bool = False
    allow_destructive: bool = False
    rails_enabled: bool = False


class ExecutionResult(BaseModel):
    """One row in :func:`execute_plan`'s return list."""

    action: str
    status: ExecStatus
    reason: str | None = None
    output: str | None = None


# ---------------------------------------------------------------------------
# Per-action dispatchers
#
# Each dispatcher returns ``(status, reason, output)``. Side-effect tier is
# documented in the docstring per ADR-013 amendment.
# ---------------------------------------------------------------------------


def _key_press(sandbox: Sandbox, *, keys: str) -> tuple[ExecStatus, str | None, str | None]:
    """Dispatch ``xdotool key <keys>`` inside the sandbox.

    ADR-013 side-effect tier: ``write`` (mutates GUI state, may type into a
    focused field).
    """
    if not keys:
        return "error", "missing 'keys'", None
    res = sandbox.exec(["xdotool", "key", "--", keys])
    return _result_from_exec(res)


def _mouse_click(sandbox: Sandbox, *, x: int, y: int) -> tuple[ExecStatus, str | None, str | None]:
    """Dispatch ``xdotool mousemove <x> <y> click 1`` inside the sandbox.

    ADR-013 side-effect tier: ``write`` (moves the pointer + clicks).
    """
    if not isinstance(x, int) or not isinstance(y, int):
        return "error", "x/y must be ints", None
    res = sandbox.exec(["xdotool", "mousemove", str(x), str(y), "click", "1"])
    return _result_from_exec(res)


def _type_text(sandbox: Sandbox, *, text: str) -> tuple[ExecStatus, str | None, str | None]:
    """Dispatch ``xdotool type -- <text>`` inside the sandbox.

    The ``--`` terminator prevents xdotool from interpreting any leading
    hyphen as an option.

    ADR-013 side-effect tier: ``write`` (types into the focused input).
    """
    if text is None:
        return "error", "missing 'text'", None
    res = sandbox.exec(["xdotool", "type", "--", text])
    return _result_from_exec(res)


def _screenshot(
    sandbox: Sandbox,
    *,
    path: str = "/tmp/shot.png",  # noqa: S108 — path lives inside the sandbox tmpfs, not host /tmp
) -> tuple[ExecStatus, str | None, str | None]:
    """Capture the sandbox screen with ``gnome-screenshot`` and base64-encode it.

    The output path lives inside the sandbox tmpfs (default ``/tmp/shot.png``);
    we then read it back through the sandbox and base64-encode for the agent's
    text channel.

    ADR-013 side-effect tier: ``read`` (no GUI mutation; pure capture).
    """
    if not path.startswith(("/tmp/", "/workspace/")):  # noqa: S108 — sandbox-internal paths
        # Defense-in-depth: paths must live in writable sandbox tmpfs mounts.
        return "refused", f"path outside sandbox tmpfs: {path!r}", None
    res = sandbox.exec(["gnome-screenshot", "-f", path])
    if res.exit_code != 0 or res.timed_out:
        return _result_from_exec(res)
    # Read it back as bytes through the workspace mount, falling back to
    # `base64` inside the sandbox if the path is under /tmp (which is a
    # gVisor tmpfs not reachable via read_workspace_file).
    if path.startswith("/workspace/"):
        try:
            raw = sandbox.read_workspace_file(path[len("/workspace/") :])
        except Exception as exc:  # pragma: no cover - defensive
            return "error", f"read screenshot failed: {exc}", None
        return "executed", None, base64.b64encode(raw).decode("ascii")
    b64 = sandbox.exec(["base64", "-w0", path])
    if b64.exit_code != 0:
        return "error", b64.stderr.decode("utf-8", errors="replace").strip() or None, None
    return "executed", None, b64.stdout.decode("ascii", errors="replace").strip()


def _open_url(sandbox: Sandbox, *, url: str) -> tuple[ExecStatus, str | None, str | None]:
    """Dispatch ``xdg-open <url>`` inside the sandbox.

    ADR-013 side-effect tier: ``write`` (launches a browser / handler; can
    cause network egress and on-disk state in the sandbox).
    """
    if not url:
        return "error", "missing 'url'", None
    res = sandbox.exec(["xdg-open", url])
    return _result_from_exec(res)


def _result_from_exec(res: SandboxExecResult) -> tuple[ExecStatus, str | None, str | None]:
    """Lift a :class:`SandboxExecResult` into the executor's status tuple."""
    if res.timed_out:
        return "error", f"timed out after {res.duration_ms}ms", None
    if res.exit_code != 0:
        stderr = res.stderr.decode("utf-8", errors="replace").strip()
        return "error", stderr or f"exit_code={res.exit_code}", None
    stdout = res.stdout.decode("utf-8", errors="replace").strip()
    return "executed", None, stdout or None


# ---------------------------------------------------------------------------
# Destructive-action gate
# ---------------------------------------------------------------------------


def _action_description(action: Action) -> str:
    """Render an action as a single human/Llama-Guard-readable string.

    Used both for guard classification and for the destructive blocklist
    substring search.
    """
    args = action.args or {}
    if action.kind == "key_press":
        return f"key_press keys={args.get('keys', '')}"
    if action.kind == "mouse_click":
        return f"mouse_click x={args.get('x')} y={args.get('y')}"
    if action.kind == "type_text":
        return f"type_text text={args.get('text', '')}"
    if action.kind == "screenshot":
        return f"screenshot path={args.get('path', '/tmp/shot.png')}"  # noqa: S108
    if action.kind == "open_url":
        return f"open_url url={args.get('url', '')}"
    return f"unknown kind={action.kind!r}"


def _is_destructive(action: Action) -> str | None:
    """Return a non-None reason string if ``action`` matches the blocklist."""
    args = action.args or {}
    if action.kind == "key_press":
        keys = str(args.get("keys", "")).lower().strip()
        # xdotool uses '+' between modifiers; normalise space/underscore too.
        normalised = re.sub(r"[\s_]+", "+", keys)
        if normalised in _DESTRUCTIVE_KEY_SEQUENCES:
            return f"destructive key sequence: {keys!r}"
    if action.kind == "type_text":
        text = str(args.get("text", "")).lower()
        for needle in _DESTRUCTIVE_TEXT_SUBSTRINGS:
            if needle in text:
                return f"destructive text substring: {needle!r}"
    if action.kind == "open_url":
        url = str(args.get("url", "")).lower().strip()
        for scheme in _DESTRUCTIVE_URL_SCHEMES:
            if url.startswith(scheme):
                return f"destructive url scheme: {scheme!r}"
    return None


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------


def execute_plan(
    plan: ComputerUsePlan,
    *,
    config: ExecutorConfig,
    sandbox: Sandbox | None = None,
) -> list[ExecutionResult]:
    """Dispatch each action in ``plan`` inside the configured sandbox.

    Iteration order is the order in ``plan.actions``. Iteration does NOT stop
    on the first refused/blocked/errored action; the executor returns one
    :class:`ExecutionResult` per input action so callers can audit the full
    trajectory. Refused / guard-blocked actions never reach the sandbox.

    ``sandbox`` is optional only to keep the signature unit-testable via
    monkeypatching. In production callers MUST pass an already-started
    :class:`Sandbox` whose ``container_name`` matches ``config.sandbox_id``;
    the executor validates the match and refuses otherwise.
    """
    results: list[ExecutionResult] = []
    if sandbox is None and not config.dry_run:
        raise ValueError("execute_plan requires a started Sandbox unless dry_run=True")
    if sandbox is not None and sandbox.container_name != config.sandbox_id:
        raise ValueError(
            f"sandbox.container_name={sandbox.container_name!r} does not match "
            f"config.sandbox_id={config.sandbox_id!r}"
        )

    for action in plan.actions:
        desc = _action_description(action)

        # Destructive blocklist comes BEFORE guard + dry-run: even a dry-run
        # of a destructive action should surface as 'refused' so the trace
        # is auditable.
        if not config.allow_destructive:
            reason = _is_destructive(action)
            if reason is not None:
                results.append(ExecutionResult(action=desc, status="refused", reason=reason))
                continue

        if config.dry_run:
            results.append(ExecutionResult(action=desc, status="dry_run"))
            continue

        if config.guard_enabled:
            verdict = check_input(desc)
            if not verdict.safe:
                results.append(
                    ExecutionResult(
                        action=desc,
                        status="guard_blocked",
                        reason=f"guard category={verdict.category} raw={verdict.raw!r}",
                    )
                )
                continue

        assert sandbox is not None  # narrow for the type-checker
        status, reason, output = _dispatch(action, sandbox)
        if config.rails_enabled and status == "executed" and output:
            status, reason, output = _rails_check_output(output)
        results.append(ExecutionResult(action=desc, status=status, reason=reason, output=output))

    return results


def _rails_check_output(output: str) -> tuple[ExecStatus, str | None, str | None]:
    """Run the ADR-027 execution rail over a tool ``output`` before it re-enters the model.

    Returns the (possibly rewritten) ``(status, reason, output)``. A blocked
    result is withheld — the poisoned bytes never reach the model's context.
    Imported lazily so the base body import stays free of the guardrails layer.
    """
    from lab.platform.guardrails import check_tool_result

    verdict = check_tool_result(output)
    if verdict.blocked:
        log.warning(
            "computer_use: execution rail blocked a tool result (%s): %s",
            verdict.rail_source,
            verdict.reason,
        )
        return "tool_result_blocked", verdict.reason, TOOL_RESULT_WITHHELD
    return "executed", None, output


def _dispatch(action: Action, sandbox: Sandbox) -> tuple[ExecStatus, str | None, str | None]:
    """Route ``action`` to its per-kind dispatcher."""
    args = action.args or {}
    if action.kind == "key_press":
        return _key_press(sandbox, keys=str(args.get("keys", "")))
    if action.kind == "mouse_click":
        return _mouse_click(
            sandbox,
            x=int(args.get("x", 0)) if args.get("x") is not None else 0,
            y=int(args.get("y", 0)) if args.get("y") is not None else 0,
        )
    if action.kind == "type_text":
        return _type_text(sandbox, text=str(args.get("text", "")))
    if action.kind == "screenshot":
        return _screenshot(sandbox, path=str(args.get("path", "/tmp/shot.png")))  # noqa: S108
    if action.kind == "open_url":
        return _open_url(sandbox, url=str(args.get("url", "")))
    return "error", f"unsupported action kind: {action.kind!r}", None


__all__ = [
    "TOOL_RESULT_WITHHELD",
    "Action",
    "ActionKind",
    "ComputerUsePlan",
    "ExecStatus",
    "ExecutionResult",
    "ExecutorConfig",
    "execute_plan",
]
