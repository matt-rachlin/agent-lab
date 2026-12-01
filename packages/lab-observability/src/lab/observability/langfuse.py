# pyright: reportMissingImports=false, reportAttributeAccessIssue=false, reportMissingTypeStubs=false
"""Langfuse integration for the lab.

Langfuse is an OSS LLM-trace store with annotation + eval pipelines on
top. It pairs well with Phoenix (Phoenix = inspection, Langfuse =
annotation + scoring + offline eval). We wire a thin client wrapper:

* :func:`init_langfuse` — initialise the Langfuse client. Keys default to
  ``LANGFUSE_PUBLIC_KEY`` / ``LANGFUSE_SECRET_KEY`` env vars; host
  defaults to ``LANGFUSE_HOST`` or ``http://localhost:3000``.
* :func:`log_trace` — fire-and-forget ``trace`` write. Returns the trace
  id on success, None on any failure (Langfuse down, dep missing,
  client error).
* :func:`is_available` — cheap reachability check that never raises.

Langfuse is an optional dependency (extras group: ``observability``). The
module imports clean without it; :func:`init_langfuse` raises
:class:`RuntimeError` with a clear install message when the package is
absent.
"""

from __future__ import annotations

import contextlib
import importlib
import os
import socket
import uuid
from typing import Any
from urllib.parse import urlparse

__all__ = ["init_langfuse", "is_available", "log_trace"]


_DEFAULT_LANGFUSE_HOST = "http://localhost:3000"

# Module-level handle to the Langfuse client. ``init_langfuse`` populates
# it; ``log_trace`` lazy-inits with env defaults if it hasn't been called.
_LANGFUSE_CLIENT: Any | None = None
_LANGFUSE_CONFIGURED = False


def _install_message() -> str:
    return (
        "langfuse is not installed. Add `langfuse` to the lab-observability "
        "`observability` extras group, then run `uv sync --extra observability` "
        "from the lab workspace root."
    )


def _try_import_langfuse() -> Any:
    """Import the ``langfuse`` package or raise RuntimeError with install hint."""
    try:
        return importlib.import_module("langfuse")
    except ImportError as exc:
        raise RuntimeError(_install_message()) from exc


def _ping(endpoint: str, timeout: float = 0.5) -> bool:
    """TCP ping the Langfuse host. Returns True if the port answers."""
    parsed = urlparse(endpoint)
    host = parsed.hostname or "localhost"
    port = parsed.port or (443 if parsed.scheme == "https" else 3000)
    with (
        contextlib.suppress(OSError),
        socket.create_connection((host, port), timeout=timeout),
    ):
        return True
    return False


def is_available() -> bool:
    """Cheap availability check. Never raises.

    Returns True iff:

    1. ``langfuse`` is importable, AND
    2. both ``LANGFUSE_PUBLIC_KEY`` and ``LANGFUSE_SECRET_KEY`` are set
       (we don't ping with empty creds — that wastes a TCP round-trip
       and Langfuse rejects unauthenticated requests anyway), AND
    3. the configured host answers a TCP connection.
    """
    try:
        importlib.import_module("langfuse")
    except ImportError:
        return False
    if not os.environ.get("LANGFUSE_PUBLIC_KEY") or not os.environ.get("LANGFUSE_SECRET_KEY"):
        return False
    host = os.environ.get("LANGFUSE_HOST", _DEFAULT_LANGFUSE_HOST)
    return _ping(host)


def init_langfuse(
    *,
    host: str | None = None,
    public_key: str | None = None,
    secret_key: str | None = None,
) -> bool:
    """Initialise the Langfuse client.

    Args:
        host: Langfuse server URL. Defaults to ``LANGFUSE_HOST`` env var,
            then ``http://localhost:3000``.
        public_key: Langfuse public key. Defaults to
            ``LANGFUSE_PUBLIC_KEY`` env var.
        secret_key: Langfuse secret key. Defaults to
            ``LANGFUSE_SECRET_KEY`` env var.

    Returns:
        True when the client built and the host is reachable. False if
        keys are missing or the host is down. The module is marked
        configured either way, so a follow-up call is a no-op.

    Raises:
        RuntimeError: when ``langfuse`` isn't installed.
    """
    global _LANGFUSE_CLIENT, _LANGFUSE_CONFIGURED  # noqa: PLW0603 - module-level config flag by design

    langfuse_mod = _try_import_langfuse()  # raises RuntimeError if missing

    if _LANGFUSE_CONFIGURED and _LANGFUSE_CLIENT is not None:
        return True

    resolved_host = host or os.environ.get("LANGFUSE_HOST", _DEFAULT_LANGFUSE_HOST)
    resolved_public = public_key or os.environ.get("LANGFUSE_PUBLIC_KEY", "")
    resolved_secret = secret_key or os.environ.get("LANGFUSE_SECRET_KEY", "")

    if not resolved_public or not resolved_secret:
        _LANGFUSE_CONFIGURED = True
        _LANGFUSE_CLIENT = None
        return False

    if not _ping(resolved_host):
        _LANGFUSE_CONFIGURED = True
        _LANGFUSE_CLIENT = None
        return False

    try:
        client_cls = getattr(langfuse_mod, "Langfuse", None)
        if client_cls is None:
            _LANGFUSE_CONFIGURED = True
            _LANGFUSE_CLIENT = None
            return False
        _LANGFUSE_CLIENT = client_cls(
            public_key=resolved_public,
            secret_key=resolved_secret,
            host=resolved_host,
        )
    except Exception:
        _LANGFUSE_CONFIGURED = True
        _LANGFUSE_CLIENT = None
        return False

    _LANGFUSE_CONFIGURED = True
    return True


def log_trace(
    *,
    name: str,
    input: dict[str, Any],
    output: dict[str, Any],
    metadata: dict[str, Any] | None = None,
) -> str | None:
    """Fire-and-forget Langfuse trace write.

    Args:
        name: Trace name (e.g. ``"agent_turn"``, ``"litellm_call"``).
        input: Input payload (will be JSON-serialised by Langfuse).
        output: Output payload (will be JSON-serialised by Langfuse).
        metadata: Optional metadata blob. Useful for correlating with
            lab run_id, MLflow run uuids, etc.

    Returns:
        The trace id on success. None on any failure — Langfuse not
        installed, client not initialised, host unreachable, server
        error. Never raises.
    """
    if _LANGFUSE_CLIENT is None:
        # Best-effort lazy init from env vars. If this fails (no keys,
        # no host), we silently return None.
        try:
            init_langfuse()
        except RuntimeError:
            return None
        if _LANGFUSE_CLIENT is None:
            return None

    trace_id = str(uuid.uuid4())
    try:
        client = _LANGFUSE_CLIENT
        # Langfuse exposes a few overlapping shapes across versions. Try
        # the v3 method first (``trace``), fall back to v2's ``create_trace``.
        trace_fn = getattr(client, "trace", None) or getattr(client, "create_trace", None)
        if trace_fn is None:
            return None
        trace_fn(
            id=trace_id,
            name=name,
            input=input,
            output=output,
            metadata=metadata or {},
        )
    except Exception:
        return None
    return trace_id


def _reset_for_tests() -> None:
    """Reset module-level state. Tests only."""
    global _LANGFUSE_CONFIGURED, _LANGFUSE_CLIENT  # noqa: PLW0603 - test-only module flags
    _LANGFUSE_CONFIGURED = False
    _LANGFUSE_CLIENT = None
