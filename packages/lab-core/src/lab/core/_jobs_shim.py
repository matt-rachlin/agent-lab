"""Optional labjobs integration: silently no-op when the client isn't importable.

Since ADR-077 the real client is ``lab.platform.labjobs`` (durable registry;
``Job`` keeps the v1 call surface). It is resolved lazily by name so lab-core
carries no static dependency edge on lab-platform (ADR-017 layering) and a lean
core-only install falls back to the no-op — preserving the documented "client
silently no-ops" contract. The legacy standalone ``jobs_status`` package is no
longer consulted (v1 stack retired, ADR-077).

Added by 2026-06-15 audit P1.4 (R-A3-F-2); repointed to labjobs v2 2026-07-15.
"""

from __future__ import annotations

import importlib
from typing import TYPE_CHECKING, Any

JOBS_STATUS_AVAILABLE: bool


class _NoopBar:
    def __init__(self, *args: object, **kwargs: object) -> None: ...
    def update(self, *args: object, **kwargs: object) -> None: ...
    def advance(self, *args: object, **kwargs: object) -> None: ...
    def __enter__(self) -> _NoopBar:
        return self

    def __exit__(self, *args: object) -> None:
        return None


class _NoopJob:
    def __init__(self, *args: object, **kwargs: object) -> None: ...

    # v2 constructors (ADR-077 §2). ``__getattr__`` below only covers *instance*
    # attribute lookup, so the classmethod entry points must be declared for the
    # no-op fallback to answer ``Job.submit(...)`` at all — on a lean core-only
    # install and under mypy/pyright, which alias ``Job = _NoopJob``.
    @classmethod
    def submit(cls, *args: object, **kwargs: object) -> _NoopJob:
        return cls()

    @classmethod
    def adopt(cls, *args: object, **kwargs: object) -> _NoopJob:
        return cls()

    @classmethod
    def attach(cls, *args: object, **kwargs: object) -> _NoopJob:
        return cls()

    def __enter__(self) -> _NoopJob:
        return self

    def __exit__(self, *args: object) -> None:
        return None

    def bar(self, *args: object, **kwargs: object) -> _NoopBar:
        return _NoopBar()

    def log(self, *args: object, **kwargs: object) -> None: ...
    def set_status(self, *args: object, **kwargs: object) -> None: ...

    # Defensive fallback: any other public method called on the shim (e.g.
    # future additions to the labjobs API) becomes a no-op rather than raising.
    def __getattr__(self, name: str) -> object:
        def _noop(*args: object, **kwargs: object) -> None:
            return None

        return _noop


def _resolve_job_cls() -> Any:
    try:
        # Runtime-lazy, string-named import: no static core->platform edge.
        return importlib.import_module("lab.platform.labjobs").Job
    except Exception:  # ImportError or transitive init failure — no-op fallback.
        return None


if TYPE_CHECKING:
    # Annotation-position uses (``job: Job | None``) across the repo need a
    # real *type*, and call sites construct it — alias the no-op class, whose
    # permissive signatures (__init__(*args), __getattr__) type-check every
    # valid use of the real client. The runtime binding below stays dynamic.
    Job = _NoopJob
    JOBS_STATUS_AVAILABLE = True
else:
    _real_job = _resolve_job_cls()
    JOBS_STATUS_AVAILABLE = _real_job is not None
    Job = _real_job if _real_job is not None else _NoopJob

__all__ = ["JOBS_STATUS_AVAILABLE", "Job"]
