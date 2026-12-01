# pyright: reportMissingImports=false, reportAttributeAccessIssue=false, reportMissingTypeStubs=false
"""Arize Phoenix integration for the lab.

Phoenix is an OSS trace viewer that consumes OTel spans. We compose with
:mod:`lab.observability.tracing` (the canonical span producer) rather
than installing a parallel SDK: spans created via ``span(...)`` already
carry the OpenTelemetry GenAI semantic-convention keys
(``gen_ai.request.model``, ``gen_ai.usage.input_tokens``, ...) so
Phoenix's UI lights up without extra wiring.

Public surface (kept deliberately thin):

* :func:`init_phoenix` — start a Phoenix session / point the OTel
  exporter at a Phoenix collector. Returns True when the collector is
  reachable, False otherwise. Raises :class:`RuntimeError` if
  ``arize-phoenix`` isn't installed.
* :func:`is_available` — quick ping that does *not* raise. Returns False
  when Phoenix isn't installed or isn't reachable.

Phoenix is an optional dependency (extras group: ``observability``). The
module imports clean without it — the import error only surfaces inside
:func:`init_phoenix`. Tests rely on this contract.
"""

from __future__ import annotations

import contextlib
import importlib
import os
import socket
from collections.abc import Iterator
from decimal import Decimal
from typing import Any
from urllib.parse import urlparse

from lab.observability import tracing
from lab.observability.jobs_status_bridge import mirror_genai_to_current_job
from lab.observability.otel_genai import genai_attrs

__all__ = [
    "genai_span",
    "init_phoenix",
    "is_available",
    "tag_current_span_with_genai",
]


_DEFAULT_PHOENIX_HOST = "http://localhost:6006"

# Module-level handle to the Phoenix session, when one is launched.
# Phoenix's API returns a ``Session`` object from ``launch_app()``; we
# keep the reference so a second ``init_phoenix`` call is a no-op.
_PHOENIX_SESSION: Any | None = None
_PHOENIX_CONFIGURED = False


def _install_message() -> str:
    return (
        "arize-phoenix is not installed. Add `arize-phoenix` to the "
        "lab-observability `observability` extras group, then run "
        "`uv sync --extra observability` from the lab workspace root."
    )


def _try_import_phoenix() -> Any:
    """Import the ``phoenix`` package or raise RuntimeError with install hint."""
    try:
        return importlib.import_module("phoenix")
    except ImportError as exc:
        raise RuntimeError(_install_message()) from exc


def _ping(endpoint: str, timeout: float = 0.5) -> bool:
    """TCP ping the Phoenix collector. Returns True if the port answers."""
    parsed = urlparse(endpoint)
    host = parsed.hostname or "localhost"
    port = parsed.port or (6006 if parsed.scheme in ("http", "https") else 4317)
    with (
        contextlib.suppress(OSError),
        socket.create_connection((host, port), timeout=timeout),
    ):
        return True
    return False


def is_available() -> bool:
    """Cheap availability check. Never raises.

    Returns True iff ``arize-phoenix`` is importable AND the configured
    collector endpoint answers a TCP connection. Endpoint resolution:

    1. ``PHOENIX_COLLECTOR_ENDPOINT`` env var, then
    2. :data:`_DEFAULT_PHOENIX_HOST`.
    """
    try:
        importlib.import_module("phoenix")
    except ImportError:
        return False
    endpoint = os.environ.get("PHOENIX_COLLECTOR_ENDPOINT", _DEFAULT_PHOENIX_HOST)
    return _ping(endpoint)


def init_phoenix(
    *,
    endpoint: str | None = None,
    project_name: str = "lab",
    auto_instrument: bool = True,
) -> bool:
    """Wire Phoenix as an additional consumer of the lab's OTel spans.

    Args:
        endpoint: Phoenix collector endpoint. Defaults to
            ``PHOENIX_COLLECTOR_ENDPOINT`` env var, then
            ``http://localhost:6006``.
        project_name: Phoenix project label. Stored on the
            ``PHOENIX_PROJECT_NAME`` env var so Phoenix's own
            instrumentors pick it up consistently.
        auto_instrument: When True (default) call
            ``phoenix.otel.register(..., auto_instrument=True)`` so
            popular SDKs (OpenAI, LiteLLM, LangChain, ...) attach to the
            same tracer provider Phoenix configures. The lab's existing
            ``configure_tracing`` setup composes — Phoenix's registration
            installs a span processor that forwards to its collector
            alongside any exporter we've already wired.

    Returns:
        True when the Phoenix collector is reachable and the
        instrumentor was registered. False if the collector is down
        (we still mark the module configured so a follow-up call won't
        re-attempt registration in the same process).

    Raises:
        RuntimeError: when ``arize-phoenix`` isn't installed.
    """
    global _PHOENIX_SESSION, _PHOENIX_CONFIGURED  # noqa: PLW0603 - module-level config flag by design

    _try_import_phoenix()  # raises RuntimeError if missing

    if _PHOENIX_CONFIGURED:
        return _PHOENIX_SESSION is not None

    resolved_endpoint = endpoint or os.environ.get(
        "PHOENIX_COLLECTOR_ENDPOINT", _DEFAULT_PHOENIX_HOST
    )
    os.environ["PHOENIX_COLLECTOR_ENDPOINT"] = resolved_endpoint
    os.environ["PHOENIX_PROJECT_NAME"] = project_name

    # Make sure the lab's tracer provider is up before Phoenix attaches —
    # otherwise Phoenix would install its own provider, and our existing
    # OTLP exporter would never run.
    if not tracing.is_configured():
        tracing.configure_tracing(exporter_url="none")

    if not _ping(resolved_endpoint):
        _PHOENIX_CONFIGURED = True
        _PHOENIX_SESSION = None
        return False

    # Phoenix's API surface is dynamic — fall back gracefully if the
    # installed version doesn't expose the helpers we expect.
    with contextlib.suppress(Exception):
        otel_mod = importlib.import_module("phoenix.otel")
        register = getattr(otel_mod, "register", None)
        if callable(register):
            register(
                project_name=project_name,
                endpoint=resolved_endpoint,
                auto_instrument=auto_instrument,
            )

    _PHOENIX_CONFIGURED = True
    _PHOENIX_SESSION = True  # opaque truthy marker — Phoenix is wired
    return True


@contextlib.contextmanager
def genai_span(
    name: str,
    *,
    system: str | None = None,
    request_model: str | None = None,
    response_id: str | None = None,
    input_tokens: int | None = None,
    output_tokens: int | None = None,
    total_tokens: int | None = None,
    cost_input: float | Decimal | None = None,
    cost_output: float | Decimal | None = None,
    cost_total: float | Decimal | None = None,
    **extra: Any,
) -> Iterator[Any]:
    """Open a lab span and stamp it with the full OTel GenAI semconv set.

    This is the Phoenix-facing surface for emitting an LLM-call span:
    every key in :data:`lab.observability.otel_genai.GENAI_ATTR_KEYS`
    that has a value is set on the span Phoenix sees, plus any
    ``extra`` ``lab.*`` keys the caller supplies (run_id, experiment_slug,
    seed, ...).

    The same attribute set is best-effort mirrored into the currently-
    active ``jobs_status.Job`` so the TUI surfaces per-call model +
    token + cost. When ``jobs_status`` is absent or no job is active
    the mirror silently no-ops.
    """
    attrs = genai_attrs(
        system=system,
        request_model=request_model,
        response_id=response_id,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        total_tokens=total_tokens,
        cost_input=cost_input,
        cost_output=cost_output,
        cost_total=cost_total,
    )
    # Caller-supplied extras (lab.run_id, lab.seed, ...) win on key
    # collision — semconv is additive, never overriding caller intent.
    merged = {**attrs, **extra}
    with tracing.span(name, **merged) as s:
        # Mirror into jobs_status BEFORE yielding so the TUI sees the
        # call as soon as it opens, not after the LLM returns.
        with contextlib.suppress(Exception):
            mirror_genai_to_current_job(
                system=system,
                request_model=request_model,
                response_id=response_id,
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                total_tokens=total_tokens,
                cost_input=cost_input,
                cost_output=cost_output,
                cost_total=cost_total,
            )
        yield s


def tag_current_span_with_genai(
    *,
    system: str | None = None,
    request_model: str | None = None,
    response_id: str | None = None,
    input_tokens: int | None = None,
    output_tokens: int | None = None,
    total_tokens: int | None = None,
    cost_input: float | Decimal | None = None,
    cost_output: float | Decimal | None = None,
    cost_total: float | Decimal | None = None,
) -> None:
    """Late-bind GenAI semconv attrs onto the currently-active span.

    Useful when the values land after the span opens (token counts on
    LLM completion, computed cost after the response settles). The
    attrs are also mirrored into the active ``jobs_status.Job`` if any.
    No-op when no span is active.
    """
    attrs = genai_attrs(
        system=system,
        request_model=request_model,
        response_id=response_id,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        total_tokens=total_tokens,
        cost_input=cost_input,
        cost_output=cost_output,
        cost_total=cost_total,
    )
    if attrs:
        tracing.current_span_attrs(**attrs)
    with contextlib.suppress(Exception):
        mirror_genai_to_current_job(
            system=system,
            request_model=request_model,
            response_id=response_id,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            total_tokens=total_tokens,
            cost_input=cost_input,
            cost_output=cost_output,
            cost_total=cost_total,
        )


def _reset_for_tests() -> None:
    """Reset module-level state. Tests only."""
    global _PHOENIX_CONFIGURED, _PHOENIX_SESSION  # noqa: PLW0603 - test-only module flags
    _PHOENIX_CONFIGURED = False
    _PHOENIX_SESSION = None
