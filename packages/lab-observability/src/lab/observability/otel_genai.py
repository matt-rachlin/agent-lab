"""OpenTelemetry GenAI semantic-convention attribute constants + helpers.

Phase 0 #10 of plan-master-2026-06-18. Centralises the
``gen_ai.*`` attribute keys that the lab emits on LLM-call spans and
mirrors into other observability sinks (Phoenix, Langfuse, jobs-status).

Reference: OpenTelemetry GenAI semantic conventions v1.27+ (the
``gen_ai.usage.*`` set is stable as of v1.27; the ``gen_ai.cost.*``
keys are an emerging convention as of mid-2026 — we emit them
additively so dashboards that don't know them are unaffected).

See: https://opentelemetry.io/docs/specs/semconv/gen-ai/

Keep this module dependency-free so every other observability shim can
import it without pulling in OTel or Phoenix transitively.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any, Final

__all__ = [
    "ATTR_COST_INPUT",
    "ATTR_COST_OUTPUT",
    "ATTR_COST_TOTAL",
    "ATTR_REQUEST_MODEL",
    "ATTR_RESPONSE_ID",
    "ATTR_SYSTEM",
    "ATTR_USAGE_INPUT_TOKENS",
    "ATTR_USAGE_OUTPUT_TOKENS",
    "ATTR_USAGE_TOTAL_TOKENS",
    "GENAI_ATTR_KEYS",
    "genai_attrs",
]


# --- Stable OTel GenAI keys (v1.27+) -------------------------------------
ATTR_SYSTEM: Final[str] = "gen_ai.system"
ATTR_REQUEST_MODEL: Final[str] = "gen_ai.request.model"
ATTR_RESPONSE_ID: Final[str] = "gen_ai.response.id"
ATTR_USAGE_INPUT_TOKENS: Final[str] = "gen_ai.usage.input_tokens"
ATTR_USAGE_OUTPUT_TOKENS: Final[str] = "gen_ai.usage.output_tokens"
ATTR_USAGE_TOTAL_TOKENS: Final[str] = "gen_ai.usage.total_tokens"

# --- Emerging convention (mid-2026) --------------------------------------
ATTR_COST_INPUT: Final[str] = "gen_ai.cost.input"
ATTR_COST_OUTPUT: Final[str] = "gen_ai.cost.output"
ATTR_COST_TOTAL: Final[str] = "gen_ai.cost.total"


GENAI_ATTR_KEYS: Final[frozenset[str]] = frozenset(
    {
        ATTR_SYSTEM,
        ATTR_REQUEST_MODEL,
        ATTR_RESPONSE_ID,
        ATTR_USAGE_INPUT_TOKENS,
        ATTR_USAGE_OUTPUT_TOKENS,
        ATTR_USAGE_TOTAL_TOKENS,
        ATTR_COST_INPUT,
        ATTR_COST_OUTPUT,
        ATTR_COST_TOTAL,
    }
)


def _coerce(value: Any) -> Any:
    """Coerce a value into something the OTel SDK + Redis can accept."""
    if value is None:
        return None
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, bool | int | float | str):
        return value
    return str(value)


def genai_attrs(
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
) -> dict[str, Any]:
    """Build a ``dict`` keyed by the OTel GenAI semconv attribute names.

    ``None`` values are dropped so the resulting dict never carries
    sentinel-bearing keys — callers can safely splat it into
    ``span(..., **attrs)`` or ``set_attribute`` loops.

    ``total_tokens`` is auto-derived from input+output when omitted (or
    when one of them is provided) so callers never have to duplicate the
    sum at every call site.
    """
    if total_tokens is None and input_tokens is not None and output_tokens is not None:
        total_tokens = int(input_tokens) + int(output_tokens)

    if cost_total is None and cost_input is not None and cost_output is not None:
        c_in = Decimal(str(cost_input))
        c_out = Decimal(str(cost_output))
        cost_total = c_in + c_out

    raw: dict[str, Any] = {
        ATTR_SYSTEM: system,
        ATTR_REQUEST_MODEL: request_model,
        ATTR_RESPONSE_ID: response_id,
        ATTR_USAGE_INPUT_TOKENS: input_tokens,
        ATTR_USAGE_OUTPUT_TOKENS: output_tokens,
        ATTR_USAGE_TOTAL_TOKENS: total_tokens,
        ATTR_COST_INPUT: cost_input,
        ATTR_COST_OUTPUT: cost_output,
        ATTR_COST_TOTAL: cost_total,
    }
    return {k: _coerce(v) for k, v in raw.items() if v is not None}
