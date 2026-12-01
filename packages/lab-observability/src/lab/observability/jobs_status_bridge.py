"""Mirror OTel GenAI semconv attributes into a labjobs ``Job`` hash (ADR-077).

Phase 0 #10 of plan-master-2026-06-18. The jobs-status TUI surfaces
the per-job Redis hash that the ``jobs_status.Job`` lifecycle keeps
warm at ``jobs-status:job:{job_id}``; mirroring ``gen_ai.*`` keys
into the same hash makes per-call model + token + cost visible
without a custom adapter.

The bridge is deliberately tolerant:

* ``jobs_status`` not installed → :func:`mirror_genai_to_job` is a
  no-op (the Phoenix exporter shim and the cell paths must not crash
  in CI where the package is absent).
* Redis unreachable → same no-op via the package's own silent-failure
  semantics.

No public state. Use either :func:`mirror_genai_to_job` directly with
a live ``Job`` handle, or :func:`mirror_genai_to_current_job` to look
up the currently-active job via :func:`jobs_status.current_job`.
"""

from __future__ import annotations

import importlib
from typing import Any

from lab.observability.otel_genai import GENAI_ATTR_KEYS, genai_attrs

__all__ = [
    "mirror_genai_to_current_job",
    "mirror_genai_to_job",
]


def _try_import_jobs_status() -> Any | None:
    """Return the labjobs client package (ADR-077) or ``None`` if absent."""
    try:
        return importlib.import_module("lab.platform.labjobs")
    except ImportError:
        return None


def _try_import_protocol() -> Any | None:
    """Return the labjobs protocol module for the ``KEY_JOB_HASH`` template."""
    try:
        return importlib.import_module("lab.platform.labjobs._protocol")
    except ImportError:
        return None


def _filter_to_genai(attrs: dict[str, Any]) -> dict[str, Any]:
    """Strip any non-``gen_ai.*`` keys from the input dict."""
    return {k: v for k, v in attrs.items() if k in GENAI_ATTR_KEYS}


def mirror_genai_to_job(job: Any, attrs: dict[str, Any]) -> bool:
    """Mirror ``gen_ai.*`` keys from ``attrs`` into ``job``'s Redis hash.

    Args:
        job: a ``jobs_status.Job`` instance (or any object exposing the
            same ``id`` + ``_r.hset`` shape). When ``job`` is falsy or
            disabled the function no-ops and returns ``False``.
        attrs: a dict of attributes; only keys in
            :data:`lab.observability.otel_genai.GENAI_ATTR_KEYS` are
            forwarded. Other keys (e.g. ``lab.run_id``) are ignored.

    Returns:
        ``True`` when the mirror was attempted against an enabled job
        (Redis is best-effort beyond that point — the package swallows
        connection failures silently), ``False`` otherwise.
    """
    if job is None:
        return False
    if not getattr(job, "enabled", False):
        return False

    payload = _filter_to_genai(attrs)
    if not payload:
        return False

    proto = _try_import_protocol()
    if proto is None:
        return False

    key_template = getattr(proto, "KEY_JOB_HASH", None)
    if not key_template:
        return False

    redis_handle = getattr(job, "_live", None) or getattr(job, "_r", None)
    hset = getattr(redis_handle, "hset", None)
    if hset is None:
        return False

    try:
        hset(key_template.format(job_id=job.id), payload)
    except Exception:
        return False
    return True


def mirror_genai_to_current_job(**kwargs: Any) -> bool:
    """Resolve the current ``jobs_status.Job`` and mirror semconv attrs.

    Convenience wrapper that builds the attribute dict from named
    arguments (passed through :func:`genai_attrs`) and mirrors it into
    whatever job is active for this context. No-op when no job is
    active, the package is missing, or no fields were provided.
    """
    payload = genai_attrs(**kwargs)
    if not payload:
        return False

    js_mod = _try_import_jobs_status()
    if js_mod is None:
        return False
    current = getattr(js_mod, "current_job", None)
    job = current() if callable(current) else None
    if job is None:
        return False
    return mirror_genai_to_job(job, payload)
