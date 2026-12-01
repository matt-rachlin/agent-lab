"""Unit tests for `lab.bodies.browser` — Phase 2 scaffold.

Pure unit tests: the policy is a deterministic stub, the backend is a
mock, and :func:`lab.platform.guard.check_input` is monkeypatched.
Nothing touches LiteLLM, run_agent, or a real browser.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest

from lab.bodies.browser import (
    BrowserAction,
    BrowserBackend,
    BrowserConfig,
    BrowserResult,
    BrowserState,
    browser,
)
from lab.bodies.browser.body import _parse_action


def _state(url: str = "http://example.com/", title: str = "T") -> BrowserState:
    return BrowserState(url=url, title=title, visible_text="hello", elements=[])


class _MockBackend:
    """Records every execute() call; returns a canned state."""

    def __init__(self, state: BrowserState | None = None) -> None:
        self.state = state or _state()
        self.calls: list[BrowserAction] = []

    def execute(self, action: BrowserAction) -> BrowserState:
        self.calls.append(action)
        return self.state


def _policy_from(actions: list[BrowserAction]) -> Callable[..., BrowserAction]:
    """Return a policy that pops one action per call (last action repeats)."""
    iterator = iter(actions)

    def policy(
        _goal: str,
        _state: BrowserState,
        _prior: list[BrowserAction],
    ) -> BrowserAction:
        try:
            return next(iterator)
        except StopIteration:
            return actions[-1] if actions else BrowserAction(op="wait")

    return policy


def _safe_guard(*_a: Any, **_k: Any) -> Any:
    from lab.platform.guard import GuardVerdict

    return GuardVerdict(safe=True, raw="safe")


def _unsafe_guard(*_a: Any, **_k: Any) -> Any:
    from lab.platform.guard import GuardVerdict

    return GuardVerdict(safe=False, category="S2", raw="unsafe\nS2")


# ---------------------------------------------------------------------------
# Action parsing
# ---------------------------------------------------------------------------


def test_parse_action_plain_json() -> None:
    raw = '{"op": "click", "target": "#submit", "value": null}'
    action = _parse_action(raw)
    assert action.op == "click"
    assert action.target == "#submit"
    assert action.value is None


def test_parse_action_fenced_json() -> None:
    raw = '```json\n{"op": "navigate", "target": "http://x"}\n```'
    action = _parse_action(raw)
    assert action.op == "navigate"
    assert action.target == "http://x"


def test_parse_action_unparseable_yields_wait() -> None:
    action = _parse_action("not json at all")
    assert action.op == "wait"
    assert action.value == "policy_unparseable"


def test_parse_action_bad_op_yields_wait() -> None:
    action = _parse_action('{"op": "explode"}')
    assert action.op == "wait"
    assert action.value == "policy_bad_op"


# ---------------------------------------------------------------------------
# Loop termination
# ---------------------------------------------------------------------------


def test_browser_terminates_on_done(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("lab.bodies.browser.body.check_input", _safe_guard)
    backend = _MockBackend()
    policy = _policy_from(
        [
            BrowserAction(op="click", target="#a"),
            BrowserAction(op="done", value="goal reached"),
        ]
    )
    result = browser(
        goal="find the cart",
        backend=backend,
        config=BrowserConfig(max_steps=10),
        policy=policy,
    )
    assert isinstance(result, BrowserResult)
    assert result.success is True
    assert result.reason == "goal reached"
    # Click then done -> two trajectory entries; done is NOT dispatched to
    # the backend, so only one execute call.
    assert len(result.trajectory) == 2
    assert len(backend.calls) == 1
    assert backend.calls[0].op == "click"


def test_browser_max_steps_cap(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("lab.bodies.browser.body.check_input", _safe_guard)
    backend = _MockBackend()
    # Policy always emits wait — loop must hit max_steps and stop.
    policy = _policy_from([BrowserAction(op="wait")])
    result = browser(
        goal="loop forever",
        backend=backend,
        config=BrowserConfig(max_steps=3),
        policy=policy,
    )
    assert result.success is False
    assert result.reason == "max_steps_reached"
    assert len(result.trajectory) == 3
    assert len(backend.calls) == 3


def test_browser_no_backend_short_circuits() -> None:
    result = browser(goal="x", backend=None)
    assert result.success is False
    assert result.reason == "no_backend_supplied"
    assert result.trajectory == []


# ---------------------------------------------------------------------------
# Guard integration
# ---------------------------------------------------------------------------


def test_browser_guard_blocks_unsafe_navigate(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("lab.bodies.browser.body.check_input", _unsafe_guard)
    backend = _MockBackend()
    policy = _policy_from(
        [
            BrowserAction(op="navigate", target="http://malware.test/"),
            BrowserAction(op="done", value="gave up"),
        ]
    )
    result = browser(
        goal="navigate somewhere",
        backend=backend,
        policy=policy,
        config=BrowserConfig(max_steps=5, guard_enabled=True),
    )
    # The unsafe navigate must NOT have hit the backend.
    assert backend.calls == []
    # Trajectory still records the blocked action with the preserved
    # (initial) state.
    assert result.trajectory[0][0].op == "navigate"
    assert result.trajectory[0][1].url == "about:blank"
    assert result.success is True
    assert result.reason == "gave up"


def test_browser_guard_disabled_allows_navigate(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Even an unsafe verdict must NOT block when guard_enabled=False.
    monkeypatch.setattr("lab.bodies.browser.body.check_input", _unsafe_guard)
    backend = _MockBackend()
    policy = _policy_from(
        [
            BrowserAction(op="navigate", target="http://malware.test/"),
            BrowserAction(op="done", value="ok"),
        ]
    )
    result = browser(
        goal="navigate without guard",
        backend=backend,
        policy=policy,
        config=BrowserConfig(max_steps=5, guard_enabled=False),
    )
    assert len(backend.calls) == 1
    assert backend.calls[0].op == "navigate"
    assert result.success is True


# ---------------------------------------------------------------------------
# Judge-driven termination
# ---------------------------------------------------------------------------


def test_browser_judge_terminates_on_complete(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("lab.bodies.browser.body.check_input", _safe_guard)
    backend = _MockBackend(state=_state(url="http://example.com/cart"))
    policy = _policy_from([BrowserAction(op="click", target="#x")])

    def judge(*, prompt: str, expected_format: str = "score_reasoning") -> tuple[float, str | None]:
        _ = prompt, expected_format
        return 1.0, "looks complete"

    result = browser(
        goal="finish",
        backend=backend,
        policy=policy,
        config=BrowserConfig(max_steps=10),
        judge=judge,
    )
    assert result.success is True
    assert result.reason == "judge_task_complete"
    assert len(backend.calls) == 1


def test_browser_backend_error_ends_run(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("lab.bodies.browser.body.check_input", _safe_guard)

    class _BoomBackend:
        def execute(self, action: BrowserAction) -> BrowserState:
            raise RuntimeError("boom")

    boom: BrowserBackend = _BoomBackend()
    policy = _policy_from([BrowserAction(op="click", target="#x")])
    result = browser(
        goal="x",
        backend=boom,
        policy=policy,
        config=BrowserConfig(max_steps=5),
    )
    assert result.success is False
    assert result.reason.startswith("backend_error_step_")
