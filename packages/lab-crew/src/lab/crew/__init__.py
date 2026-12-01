"""lab.crew — durable cross-session coordination (ADR-069, replaces claude-nexus).

One coordination fabric for the human + parallel Claude Code instances working
the lab: a **registry** (who is here), **claims** (what each session is writing,
with collision detection), and a durable **inbox** (message / hand off). Postgres
(db ``lab``) is the source of truth so state survives a Valkey outage and a
not-yet-live target session; Valkey pub/sub (``crew:events``) is an optional
real-time layer that degrades to a visible no-op when it is down.

Imports are **lazy** (PEP 562 ``__getattr__``): merely importing ``lab.crew`` —
or the ``lab.crew.hook`` submodule — must not pull in ``psycopg`` / ``redis`` /
``lab.core`` settings. The ``crew-hook`` per-turn path is a <10 ms hot budget
(importing ``redis`` alone cost ~97 ms in the sibling council hook), so the hook
stays stdlib-only for status/heartbeat and lazy-imports the Postgres store only
on the once-per-session register/unregister branches. Public symbols resolve on
first access and are cached in ``globals()``.
"""

from __future__ import annotations

import importlib
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from lab.crew.identity import SelfIdentity as SelfIdentity
    from lab.crew.identity import resolve_self as resolve_self
    from lab.crew.protocol import SYSTEM_NAME as SYSTEM_NAME

__all__ = ["SYSTEM_NAME", "SelfIdentity", "resolve_self"]

_LAZY = {
    "SYSTEM_NAME": "lab.crew.protocol",
    "SelfIdentity": "lab.crew.identity",
    "resolve_self": "lab.crew.identity",
}


def __getattr__(name: str) -> Any:
    module_path = _LAZY.get(name)
    if module_path is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    value = getattr(importlib.import_module(module_path), name)
    globals()[name] = value
    return value
