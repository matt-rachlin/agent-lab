"""Unit tests for `lab.eval.external.webarena` — Phase 2 scaffold."""

from __future__ import annotations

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
from lab.eval.external.webarena import (
    STUB_TASKS,
    SUITE_NAME,
    TaskResult,
    WebArenaTask,
    evaluate,
)


def _safe_guard(*_a: Any, **_k: Any) -> Any:
    from lab.platform.guard import GuardVerdict

    return GuardVerdict(safe=True, raw="safe")


class _StubBackend:
    """Backend that pretends the agent landed on a specific URL/text."""

    def __init__(self, url: str, text: str) -> None:
        self._state = BrowserState(
            url=url,
            title="Stub",
            visible_text=text,
            elements=[],
        )

    def execute(self, action: BrowserAction) -> BrowserState:
        _ = action
        return self._state


def test_stub_task_count_matches_contract() -> None:
    # Phase 2 plan calls for 3-5 stub tasks; check we shipped within range.
    assert 3 <= len(STUB_TASKS) <= 5
    assert SUITE_NAME == "webarena-stub-v0.1"
    assert all(t.is_stub for t in STUB_TASKS)
    # IDs must be unique.
    assert len({t.task_id for t in STUB_TASKS}) == len(STUB_TASKS)


def test_evaluate_success_on_substring_match(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("lab.bodies.browser.body.check_input", _safe_guard)
    backend: BrowserBackend = _StubBackend(
        url="http://localhost:8082/login",
        text="Welcome — please login to continue.",
    )

    # A minimal policy that clicks once then says done.
    def policy(
        _goal: str,
        _state: BrowserState,
        _prior: list[BrowserAction],
    ) -> BrowserAction:
        return BrowserAction(op="click", target="#login")

    def body_callable(
        *,
        goal: str,
        backend: BrowserBackend | None,
        config: BrowserConfig | None = None,
        judge: Any = None,
    ) -> BrowserResult:
        return browser(
            goal=goal,
            backend=backend,
            config=config or BrowserConfig(max_steps=1),
            judge=judge,
            policy=policy,
        )

    task = STUB_TASKS[0]
    res = evaluate(body_callable, task, backend, config=BrowserConfig(max_steps=1))
    assert isinstance(res, TaskResult)
    assert res.success is True
    assert res.reason == "success_criteria_matched"
    assert res.task_id == task.task_id
    assert res.steps == 1
    assert res.final_url.endswith("/login")


def test_evaluate_failure_when_criteria_missing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("lab.bodies.browser.body.check_input", _safe_guard)
    backend = _StubBackend(
        url="http://localhost:8082/",
        text="Home page with no matching content.",
    )

    def policy(
        _goal: str,
        _state: BrowserState,
        _prior: list[BrowserAction],
    ) -> BrowserAction:
        return BrowserAction(op="wait")

    def body_callable(
        *,
        goal: str,
        backend: BrowserBackend | None,
        config: BrowserConfig | None = None,
        judge: Any = None,
    ) -> BrowserResult:
        return browser(
            goal=goal,
            backend=backend,
            config=config or BrowserConfig(max_steps=2),
            judge=judge,
            policy=policy,
        )

    task = WebArenaTask(
        task_id="t-missing",
        goal="find the thing",
        start_url="http://localhost:8082/",
        success_criteria="cart-checkout",
    )
    res = evaluate(body_callable, task, backend, config=BrowserConfig(max_steps=2))
    assert res.success is False
    assert res.reason == "success_criteria_not_found"
    assert res.steps == 2


def test_evaluate_falls_back_to_body_success(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """When ``success_criteria`` is empty, body's own success flag wins."""
    monkeypatch.setattr("lab.bodies.browser.body.check_input", _safe_guard)
    backend = _StubBackend(url="http://x/", text="anything")

    def policy(
        _goal: str,
        _state: BrowserState,
        _prior: list[BrowserAction],
    ) -> BrowserAction:
        return BrowserAction(op="done", value="ok")

    def body_callable(
        *,
        goal: str,
        backend: BrowserBackend | None,
        config: BrowserConfig | None = None,
        judge: Any = None,
    ) -> BrowserResult:
        return browser(
            goal=goal,
            backend=backend,
            config=config or BrowserConfig(max_steps=1),
            judge=judge,
            policy=policy,
        )

    task = WebArenaTask(
        task_id="t-bodyflag",
        goal="just say done",
        start_url="http://x/",
        success_criteria="",
    )
    res = evaluate(body_callable, task, backend)
    assert res.success is True
    assert res.reason == "ok"
