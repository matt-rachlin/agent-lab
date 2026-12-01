"""lab.bodies.browser — WebArena-style browser-driving body (Phase 2).

Emits typed browser actions (navigate/click/type/scroll/screenshot/wait/
done) against a :class:`BrowserBackend` Protocol. The backend is
unimplemented at scaffold time — a Playwright implementation is the
declared follow-up. Real browsers are out of process; this body is the
LLM-driven control loop only.

Guard integration: every ``navigate`` action's target URL is classified
by :func:`lab.platform.guard.check_input` before dispatch (Phase 1 D
guardrail layer). Unsafe URLs are skipped, the state is preserved, and
the trajectory records the block.

See :mod:`lab.bodies.browser.body` for the loop + types.
"""

from lab.bodies.browser.body import (
    BrowserAction,
    BrowserBackend,
    BrowserConfig,
    BrowserResult,
    BrowserState,
    Policy,
    browser,
)

__all__ = [
    "BrowserAction",
    "BrowserBackend",
    "BrowserConfig",
    "BrowserResult",
    "BrowserState",
    "Policy",
    "browser",
]
