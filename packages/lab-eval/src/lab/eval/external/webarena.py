"""WebArena harness — thin scaffold for browser-body evaluation.

WebArena (Zhou et al. 2023, CMU) ships realistic web-app clones (shop,
forum, CMS, GitLab, OpenStreetMap) and a task suite that scores end-to-
end browser agents. This module is the lab-side wrapper:

* :class:`WebArenaTask` — task metadata: id, goal text, start URL, and a
  ``success_criteria`` substring the post-trajectory page state must
  satisfy.
* :func:`evaluate` — drives the supplied body callable against a task
  via the caller-supplied :class:`~lab.bodies.browser.BrowserBackend`,
  then judges success.
* :data:`STUB_TASKS` — three smoke tasks for unit/CI use, marked
  ``is_stub=True`` so a future loader of the real WebArena JSONs can
  coexist without confusion. Real WebArena task ingestion is a declared
  follow-up.

The harness intentionally takes the body as a callable so the same
plumbing can wrap alternative browser bodies (e.g. a future
``react-browser`` variant) without surgery.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING

from pydantic import BaseModel, ConfigDict, Field

if TYPE_CHECKING:  # pragma: no cover — typing-only imports.
    from lab.bodies.browser.body import (
        BrowserBackend,
        BrowserConfig,
        BrowserResult,
    )
    from lab.eval.framework import Judge


SUITE_NAME = "webarena-stub-v0.1"


class WebArenaTask(BaseModel):
    """A single WebArena-style task."""

    model_config = ConfigDict(frozen=True)

    task_id: str
    goal: str
    start_url: str
    success_criteria: str = Field(
        default="",
        description="Substring the post-trajectory state's visible_text "
        "OR url MUST contain to count as success. Empty string means "
        "fall back to the body's own success flag.",
    )
    is_stub: bool = Field(
        default=True,
        description="True for the in-repo smoke tasks; future loaders of "
        "the real WebArena JSONs should set False.",
    )


class TaskResult(BaseModel):
    """Per-task outcome."""

    model_config = ConfigDict(frozen=True)

    task_id: str
    success: bool
    steps: int
    reason: str
    final_url: str = ""
    final_title: str = ""


#: Stub task list — wired for smoke + as a contract example. The real
#: WebArena suite has 812 tasks across 6 site clones; ingestion of those
#: JSONs lives in the follow-up EXP.
STUB_TASKS: list[WebArenaTask] = [
    WebArenaTask(
        task_id="stub-login",
        goal="Go to localhost:8080 and click the Login button.",
        start_url="http://localhost:8080/",
        success_criteria="login",
    ),
    WebArenaTask(
        task_id="stub-shop-search",
        goal="On the shop site, search for the product 'lab notebook' and open the first result.",
        start_url="http://localhost:8082/",
        success_criteria="lab notebook",
    ),
    WebArenaTask(
        task_id="stub-cart-add",
        goal="From the open product page, add the item to the cart and navigate to the cart view.",
        start_url="http://localhost:8082/product/1",
        success_criteria="cart",
    ),
]


# Type alias for the body-callable the harness drives. We keep this
# loose at scaffold time — anything matching the ``browser()`` signature
# in :mod:`lab.bodies.browser.body` works, plus any future browser body
# variant that takes the same kwargs.
BodyCallable = Callable[..., "BrowserResult"]


def evaluate(
    body_callable: BodyCallable,
    task: WebArenaTask,
    backend: BrowserBackend,
    *,
    config: BrowserConfig | None = None,
    judge: Judge | None = None,
) -> TaskResult:
    """Run ``body_callable`` against ``task`` and grade success.

    Args:
        body_callable: a body matching the :func:`lab.bodies.browser.browser`
            signature. We forward ``goal``, ``backend``, ``config`` and
            ``judge`` as keyword arguments.
        task: the :class:`WebArenaTask` to drive.
        backend: caller-supplied :class:`BrowserBackend` (typically a
            Playwright session pointed at the WebArena docker stack, or
            a mock for tests).
        config: optional :class:`BrowserConfig` override. When ``None``,
            the body's defaults apply. We do not seed
            ``config.initial_state`` here — the body navigates to
            ``task.start_url`` itself.
        judge: optional :class:`Judge` forwarded to the body for
            per-step "task complete?" scoring.

    Returns:
        :class:`TaskResult` with the success flag, step count, and the
        final URL/title for triage.

    Success rule:
        1. If ``task.success_criteria`` is non-empty, the result is
           success when the post-trajectory state's ``visible_text`` OR
           ``url`` contains the substring (case-insensitive).
        2. Else, the body's own ``BrowserResult.success`` flag is used.
    """
    seeded_goal = f"{task.goal}\n\nStart at: {task.start_url}"
    result = body_callable(
        goal=seeded_goal,
        backend=backend,
        config=config,
        judge=judge,
    )

    final_url = ""
    final_title = ""
    final_text = ""
    if result.trajectory:
        _, final_state = result.trajectory[-1]
        final_url = final_state.url
        final_title = final_state.title
        final_text = final_state.visible_text

    if task.success_criteria:
        needle = task.success_criteria.lower()
        success = needle in final_text.lower() or needle in final_url.lower()
        reason = "success_criteria_matched" if success else "success_criteria_not_found"
    else:
        success = result.success
        reason = result.reason or ("body_success" if success else "body_failed")

    return TaskResult(
        task_id=task.task_id,
        success=success,
        steps=len(result.trajectory),
        reason=reason,
        final_url=final_url,
        final_title=final_title,
    )


__all__ = [
    "STUB_TASKS",
    "SUITE_NAME",
    "BodyCallable",
    "TaskResult",
    "WebArenaTask",
    "evaluate",
]
