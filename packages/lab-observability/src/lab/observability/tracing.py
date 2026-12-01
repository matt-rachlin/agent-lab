"""OpenTelemetry span helpers for the lab.

Phase 16.2 module. We expose three things:

* ``configure_tracing(...)`` — wires the OTel SDK once at app start. The
  default exporter is OTLP gRPC at ``http://localhost:4317`` (Tempo's
  default port). Idempotent.

* ``span(name, **attrs)`` — context manager that opens a span and tags
  it with ``attrs``. Attributes are coerced to the allowed OTel set
  (str / int / float / bool); other values are stringified.

* ``current_span_attrs(**attrs)`` — bolt extra attributes onto the
  currently-active span. No-op if no span is active.

If tracing is never configured, ``span`` still works — it falls back to
the OTel ``NoOpTracer`` so the call-sites stay one shape. Tests get a
deterministic in-memory exporter by calling ``_install_test_exporter()``.
"""

from __future__ import annotations

import contextlib
import os
from collections.abc import Iterator
from typing import Any

from opentelemetry import trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import (
    BatchSpanProcessor,
    SimpleSpanProcessor,
)
from opentelemetry.sdk.trace.sampling import (
    ParentBased,
    Sampler,
    TraceIdRatioBased,
)
from opentelemetry.trace import Span, Status, StatusCode

__all__ = [
    "configure_mlflow_tracing",
    "configure_tracing",
    "current_span_attrs",
    "flush_mlflow_traces",
    "get_tracer",
    "is_configured",
    "span",
]


_GLOBAL_CONFIGURED = False
_TRACER_NAME = "lab"

# Module-level TracerProvider override for tests. When set, get_tracer
# pulls its tracer from this provider instead of the global SDK
# TracerProvider (which OTel only lets you set once per process).
_TEST_PROVIDER: TracerProvider | None = None


def is_configured() -> bool:
    """Return True iff configure_tracing has wired the SDK."""

    return _GLOBAL_CONFIGURED


def _resolve_sample_ratio() -> float:
    raw = os.environ.get("LAB_OTEL_SAMPLE_RATIO", "1.0")
    try:
        ratio = float(raw)
    except (TypeError, ValueError):
        return 1.0
    if ratio < 0.0:
        return 0.0
    if ratio > 1.0:
        return 1.0
    return ratio


def configure_tracing(
    *,
    exporter_url: str | None = None,
    service_name: str = "lab",
    sampler: Sampler | None = None,
) -> None:
    """Configure the OpenTelemetry SDK once at app start.

    Args:
        exporter_url: OTLP gRPC endpoint. Defaults to ``http://localhost:4317``
            (Tempo). Set to the literal string ``"none"`` to skip wiring
            an exporter (useful in unit tests where the in-memory exporter
            is installed via ``_install_test_exporter``).
        service_name: ``service.name`` resource attribute.
        sampler: optional custom sampler. Defaults to
            ``ParentBased(TraceIdRatioBased(LAB_OTEL_SAMPLE_RATIO))``.

    Idempotent: the second call is a no-op.
    """

    global _GLOBAL_CONFIGURED  # noqa: PLW0603 - module-level config flag by design
    if _GLOBAL_CONFIGURED:
        return

    if sampler is None:
        sampler = ParentBased(TraceIdRatioBased(_resolve_sample_ratio()))

    resource = Resource.create(
        {
            "service.name": service_name,
            "deployment.environment": "lab",
        }
    )

    provider = TracerProvider(resource=resource, sampler=sampler)

    endpoint = exporter_url
    if endpoint is None:
        endpoint = os.environ.get("LAB_OTEL_EXPORTER_URL", "http://localhost:4317")

    if endpoint and endpoint.lower() != "none":
        try:
            from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import (
                OTLPSpanExporter,
            )

            exporter = OTLPSpanExporter(endpoint=endpoint, insecure=True)
            provider.add_span_processor(BatchSpanProcessor(exporter))
        except ImportError:
            # The OTLP exporter is optional at runtime; if missing we keep
            # the provider wired but with no exporter so spans are still
            # created (and visible to test exporters) but never shipped.
            pass

    trace.set_tracer_provider(provider)
    _GLOBAL_CONFIGURED = True


def _install_test_exporter() -> Any:
    """Wire an InMemorySpanExporter for unit tests.

    Returns the exporter so tests can inspect finished spans. Installs a
    local TracerProvider that overrides the lab's get_tracer lookup — we
    never touch the OTel global provider here because that is process-
    wide and only settable once.
    """

    from opentelemetry.sdk.trace.export.in_memory_span_exporter import (
        InMemorySpanExporter,
    )

    global _TEST_PROVIDER, _GLOBAL_CONFIGURED  # noqa: PLW0603 - test-only module flags
    exporter = InMemorySpanExporter()
    provider = TracerProvider(resource=Resource.create({"service.name": "lab-test"}))
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    _TEST_PROVIDER = provider
    _GLOBAL_CONFIGURED = True
    return exporter


def _reset_for_tests() -> None:
    """Reset module-level state. Tests only."""

    global _GLOBAL_CONFIGURED, _TEST_PROVIDER, _MLFLOW_TRACING_ENABLED  # noqa: PLW0603 - test-only module flags
    if _TEST_PROVIDER is not None:
        _TEST_PROVIDER.shutdown()
    _TEST_PROVIDER = None
    _GLOBAL_CONFIGURED = False
    _MLFLOW_TRACING_ENABLED = False


def get_tracer() -> trace.Tracer:
    """Return the lab's tracer (configures with defaults if unwired)."""

    if _TEST_PROVIDER is not None:
        return _TEST_PROVIDER.get_tracer(_TRACER_NAME)
    if not _GLOBAL_CONFIGURED:
        # Don't auto-export at import time — we don't want a stray import
        # in a unit test to spin up a real OTLP connection. We install a
        # provider with no exporter; spans are created but discarded.
        configure_tracing(exporter_url="none")
    return trace.get_tracer(_TRACER_NAME)


def _coerce_attr(value: Any) -> str | int | float | bool:
    """Coerce a value to an OTel-allowed attribute type."""

    if isinstance(value, str | int | float | bool):
        return value
    if value is None:
        return ""
    return str(value)


# --- OpenTelemetry GenAI semantic-conventions mirror -------------------------
# Wave 1 item 5 from plan-master-2026-06-17: dual-emit standard
# ``gen_ai.*`` attribute keys alongside the lab's existing ``lab.*`` keys
# so generic LLM-observability tools (Phoenix, Langfuse, Datadog APM, etc.)
# can consume our traces without a custom adapter. We do NOT remove the
# ``lab.*`` keys — every existing query / report depends on them, and the
# GenAI keys carry less context (no run_id, no experiment_slug).
#
# Reference: OpenTelemetry GenAI semantic conventions v1.27+ (2024-2025
# stable). See:
#   https://opentelemetry.io/docs/specs/semconv/gen-ai/
#
# Map only the keys with a stable GenAI equivalent. lab-specific keys
# (lab.run_id, lab.experiment_slug, lab.seed, ...) have no GenAI analog
# and stay as-is — they're trace correlation, not LLM semantics.
_GENAI_KEY_ALIASES: dict[str, str] = {
    "lab.model": "gen_ai.request.model",
    "lab.litellm_id": "gen_ai.request.model",
    "lab.tokens_in": "gen_ai.usage.input_tokens",
    "lab.tokens_out": "gen_ai.usage.output_tokens",
    "lab.publisher": "gen_ai.system",
}


def _genai_mirror(attrs: dict[str, Any]) -> dict[str, Any]:
    """Build the additive ``gen_ai.*`` attributes from a lab attrs dict.

    Returned dict carries ONLY the standard-convention keys; callers merge
    it into the original attrs so the span gets both. Existing attribute
    values are not modified; only keys present in :data:`_GENAI_KEY_ALIASES`
    contribute. Empty dict when no lab-key match.
    """
    mirror: dict[str, Any] = {}
    for lab_key, value in attrs.items():
        if value is None:
            continue
        genai_key = _GENAI_KEY_ALIASES.get(lab_key)
        if genai_key is None:
            continue
        # Don't overwrite a caller-supplied gen_ai.* attr (lets a caller
        # pin a different value if they need to).
        if genai_key in attrs:
            continue
        mirror[genai_key] = value
    return mirror


@contextlib.contextmanager
def span(name: str, **attrs: Any) -> Iterator[Span]:
    """Open a span named ``name`` with ``attrs`` as attributes.

    Errors raised inside the ``with`` block are recorded on the span as
    ``ERROR`` status with ``error.message`` / ``error.type`` attributes,
    then re-raised. Skipped attributes (``None`` values) are omitted so
    cardinality stays bounded.

    Wave 1 item 5 from plan-master-2026-06-17: any attr in
    :data:`_GENAI_KEY_ALIASES` (e.g. ``lab.model``, ``lab.tokens_in``,
    ``lab.tokens_out``) is **also** emitted under its standard OTel GenAI
    semantic-convention key (``gen_ai.request.model``,
    ``gen_ai.usage.input_tokens``, ...). Existing ``lab.*`` keys stay
    intact so every existing query keeps working.
    """

    tracer = get_tracer()
    attrs_with_mirror = {**attrs, **_genai_mirror(attrs)}
    coerced = {k: _coerce_attr(v) for k, v in attrs_with_mirror.items() if v is not None}
    with tracer.start_as_current_span(name, attributes=coerced) as s, _mlflow_span(name, coerced):
        try:
            yield s
        except BaseException as exc:
            s.set_status(Status(StatusCode.ERROR, str(exc)))
            s.set_attribute("error.type", type(exc).__name__)
            s.set_attribute("error.message", str(exc))
            raise


def current_span_attrs(**attrs: Any) -> None:
    """Attach extra attributes to the currently-active span.

    No-op if no span is active or the active span is the OTel no-op
    sentinel. Same GenAI-mirroring rule as :func:`span` applies — keys
    in :data:`_GENAI_KEY_ALIASES` are also set under their standard
    ``gen_ai.*`` name.
    """

    s = trace.get_current_span()
    if not s or not s.is_recording():
        return
    attrs_with_mirror = {**attrs, **_genai_mirror(attrs)}
    for key, value in attrs_with_mirror.items():
        if value is None:
            continue
        s.set_attribute(key, _coerce_attr(value))
    if _MLFLOW_TRACING_ENABLED:
        _mlflow_current_span_attrs(attrs_with_mirror)


# --- MLflow Tracing dual-emit (best-effort) -----------------------------------
# When configure_mlflow_tracing() succeeds, every `span()` also opens an MLflow
# span, mirroring the OTel hierarchy (sweep:* -> agent_turn -> litellm_call /
# tool:*) into MLflow Tracing so it shows in the experiment's Traces tab.
# Strictly best-effort: any MLflow failure is swallowed and never affects the
# OTel span or the agent run.
_MLFLOW_TRACING_ENABLED = False


def _settings_mlflow_url() -> str | None:
    """Resolve the lab MLflow URL from settings (matches MlflowMirror)."""
    try:
        from lab.core.settings import get_settings

        return get_settings().mlflow_url or None
    except Exception:
        return None


def configure_mlflow_tracing(tracking_uri: str | None, experiment: str) -> bool:
    """Enable dual-emit of ``span()`` into MLflow Tracing for ``experiment``.

    Returns True when enabled. Disabled (False) if LAB_MLFLOW_TRACE=0, no
    tracking_uri, or MLflow init fails. Forces synchronous trace export so a
    trace lands on the server as each root span ends.
    """
    global _MLFLOW_TRACING_ENABLED  # noqa: PLW0603 - module-level config flag by design
    _MLFLOW_TRACING_ENABLED = False
    if os.environ.get("LAB_MLFLOW_TRACE", "1") == "0":
        return False
    uri = tracking_uri or os.environ.get("LAB_MLFLOW_URL") or _settings_mlflow_url()
    if not uri:
        return False
    try:
        os.environ.setdefault("MLFLOW_ENABLE_ASYNC_TRACE_LOGGING", "false")
        import mlflow

        mlflow.set_tracking_uri(uri)
        mlflow.set_experiment(experiment)
        _MLFLOW_TRACING_ENABLED = True
    except Exception:
        _MLFLOW_TRACING_ENABLED = False
    return _MLFLOW_TRACING_ENABLED


def flush_mlflow_traces() -> None:
    """Best-effort flush of buffered MLflow traces."""
    if not _MLFLOW_TRACING_ENABLED:
        return
    with contextlib.suppress(Exception):
        import mlflow

        fn = getattr(mlflow, "flush_trace_async_logging", None)
        if callable(fn):
            fn()


@contextlib.contextmanager
def _mlflow_span(name: str, attrs: dict[str, Any]) -> Iterator[None]:
    """Mirror an OTel span into MLflow. No-op when disabled; never raises."""
    if not _MLFLOW_TRACING_ENABLED:
        yield
        return
    cm = None
    sp = None
    try:
        import mlflow

        cm = mlflow.start_span(name=name)
        sp = cm.__enter__()
        if sp is not None and attrs:
            with contextlib.suppress(Exception):
                sp.set_attributes(attrs)
    except Exception:
        cm = None
        sp = None
    try:
        yield
    except BaseException as exc:
        if cm is not None:
            with contextlib.suppress(Exception):
                if sp is not None:
                    sp.set_attributes({"error.type": type(exc).__name__, "error.message": str(exc)})
                cm.__exit__(type(exc), exc, exc.__traceback__)
            cm = None
        raise
    finally:
        if cm is not None:
            with contextlib.suppress(Exception):
                cm.__exit__(None, None, None)


def _mlflow_current_span_attrs(attrs: dict[str, Any]) -> None:
    """Bolt attributes onto the active MLflow span. Best-effort."""
    with contextlib.suppress(Exception):
        import mlflow

        sp = mlflow.get_current_active_span()
        if sp is None:
            return
        coerced = {k: _coerce_attr(v) for k, v in attrs.items() if v is not None}
        if coerced:
            with contextlib.suppress(Exception):
                sp.set_attributes(coerced)
