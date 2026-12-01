"""Per-model harness layer (capability-aware request building + parsing).

The harness sits between a body and the raw LM call. Each registered
harness encodes one model's surface: capability flags, decoding sweet
spots, thinking/reasoning control, tool-call format quirks. Bodies and
evaluators query the harness rather than guessing model-specific knobs
inline — which is what F-037 had to be retracted over (brief-instruction
honest baselines collapsed the trained CoT surface on reasoning-trained
models because the harness was implicitly hand-routed and wrong).

Design notes:

- A harness is **pure**: ``build_request`` returns a dict the caller
  can post via ``lab_completion`` (or any HTTP client) and
  ``parse_response`` reads the raw JSON back. No network calls inside
  the harness itself. This keeps tests offline and makes the harness
  reusable across the existing ``lab.platform.litellm_client`` plumbing
  and any future async / streaming wrappers.
- ``thinking_default = False`` everywhere a model has the option: when
  reasoning is on, those tokens count against ``max_tokens`` and a
  caller who doesn't know that gets empty ``content`` for small
  budgets (the "PONG-empty-content" trap observed on glm-5.2-cloud
  during the 2026-06-28 probe).
- Cost fields live on capabilities, not on a separate price table,
  because a harness is the natural seam where per-model knobs live.
  ``lab.observability.cost`` remains the source of truth for sweep
  ledgers; this is a convenience for routing decisions.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol, runtime_checkable

__all__ = [
    "ModelCapabilities",
    "ModelHarness",
    "ParsedResponse",
    "ToolCall",
    "build_base_body",
    "extract_parsed_response",
    "get_harness",
    "list_harnesses",
    "register",
    "reject_unknown_kwargs",
    "strip_json_fence",
]


@dataclass(frozen=True)
class ModelCapabilities:
    """What this model can do natively and what its decoding sweet spot is.

    The first 7 fields are required (every harness must declare them).
    The remaining fields have defaults so existing harnesses don't
    break when the schema is extended — set them explicitly if known.

    ``safe_max_tokens`` is the harness's **default** budget for a
    request; ``max_output_tokens`` is the **ceiling** the model
    itself supports. They're separate because most callers want the
    default; long-form generators want the ceiling.
    """

    has_native_tools: bool
    has_thinking: bool
    thinking_default: bool
    max_context: int
    safe_max_tokens: int
    cost_per_m_input_usd: float
    cost_per_m_output_usd: float
    # Defaulted fields — added 2026-06-28 from GLM-5.2 capability research.
    # Other harnesses keep their conservative defaults until a probe
    # raises one explicitly.
    max_output_tokens: int = 0  # 0 = same as safe_max_tokens (model ceiling unknown)
    has_json_mode: bool = False  # response_format={"type":"json_object"} respected
    has_streaming: bool = True  # most modern models stream by default
    has_vision: bool = False
    is_agent_optimized: bool = False  # model tuned for tool-use loops (vs single-call)


@dataclass(frozen=True)
class ToolCall:
    """One tool invocation extracted from a model response."""

    id: str
    name: str
    arguments: str


@dataclass(frozen=True)
class ParsedResponse:
    """Normalized view over a single chat-completion response.

    ``content`` and ``reasoning`` are always strings (never None) so
    downstream code can ``len(p.reasoning) > 0`` without a None-check.
    A model may emit to either, both, or neither.
    """

    content: str
    reasoning: str
    tool_calls: tuple[ToolCall, ...]
    finish_reason: str
    usage: dict[str, int] = field(default_factory=dict)


@runtime_checkable
class ModelHarness(Protocol):
    """Per-model request-builder + response-parser.

    Implementations live in sibling modules (``glm_5_2.py``, etc.)
    and self-register via ``register(name, instance)`` at import time.

    Semantics of ``thinking`` (the generic bool) intentionally differ
    per impl:

    - Models with a truly-off path (``glm-5.2-cloud``): ``False`` →
      reasoning disabled.
    - Models with a floor (``gpt-oss-120b-cloud``): ``False`` → the
      cheapest effort (e.g. ``"low"``).
    - Models without a thinking surface (``devstral-24b-local``):
      ``True`` raises ``ValueError``; ``False`` / ``None`` are no-ops.

    Each impl documents its mapping. Callers wanting a *specific*
    effort level pass the model-specific kwarg (e.g.
    ``reasoning_effort``) instead of ``thinking``.

    Caveats observed during initial implementation (2026-06-28):

    - ``tool_choice="required"`` is NOT a hard guarantee on every
      model. gpt-oss-120b at higher reasoning_effort sometimes
      answers in prose despite ``required``. Callers that need a
      forced tool call should either lower the effort, choose a
      model that honors ``required``, or accept-and-verify.
    """

    name: str
    capabilities: ModelCapabilities

    def build_request(
        self,
        *,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        thinking: bool | None = None,
        tool_choice: str | dict[str, Any] | None = None,
        max_tokens: int | None = None,
        temperature: float = 0.0,
        seed: int | None = None,
        **model_specific: Any,
    ) -> dict[str, Any]:
        """Build a chat-completion request body.

        The keyword args listed above are the **common** surface every
        harness honors. Per-model knobs (e.g. ``reasoning_effort`` on
        gpt-oss, ``json_schema`` on a structured-output model) flow
        through ``**model_specific``. Each implementation re-declares
        those args explicitly so callers that know the concrete type
        get full IDE/mypy support; callers operating against the
        Protocol can pass them as keyword args and the impl will
        accept or raise.
        """
        ...

    def parse_response(self, resp: dict[str, Any]) -> ParsedResponse: ...


# ---------------------------------------------------------------------
# Shared helpers — extracted 2026-06-28 after writing 3 harnesses and
# observing identical boilerplate. Each helper is intentionally a free
# function (not a base class) so harnesses compose them rather than
# inherit; keeps the per-model translation logic visible inline.
# ---------------------------------------------------------------------


def build_base_body(
    *,
    model: str,
    messages: list[dict[str, Any]],
    temperature: float,
    max_tokens: int,
    tools: list[dict[str, Any]] | None = None,
    tool_choice: str | dict[str, Any] | None = None,
    seed: int | None = None,
) -> dict[str, Any]:
    """Build the common chat-completion request fields shared by every harness.

    Per-model fields (thinking knobs, reasoning_effort, etc.) are the
    caller's responsibility to layer on top. Returns a fresh mutable
    dict — the caller owns it.
    """
    body: dict[str, Any] = {
        "model": model,
        "messages": messages,
        "temperature": temperature,
        "max_tokens": max_tokens,
    }
    if tools is not None:
        body["tools"] = tools
    if tool_choice is not None:
        body["tool_choice"] = tool_choice
    if seed is not None:
        body["seed"] = seed
    return body


def extract_parsed_response(
    resp: dict[str, Any],
    *,
    read_reasoning: bool = True,
) -> ParsedResponse:
    """Extract the common ParsedResponse view from a raw response.

    ``read_reasoning`` defaults to True (read ``message.reasoning_content``
    when present). Harnesses for models without a reasoning surface
    (e.g. devstral) pass ``read_reasoning=False`` so the field is
    always empty regardless of what the proxy returns — defensive
    against future-build leakage.
    """
    choices = resp.get("choices") or []
    if not choices:
        return ParsedResponse(
            content="",
            reasoning="",
            tool_calls=(),
            finish_reason="",
            usage=dict(resp.get("usage") or {}),
        )
    choice = choices[0]
    msg = choice.get("message") or {}
    raw_tool_calls = msg.get("tool_calls") or []
    tool_calls = tuple(
        ToolCall(
            id=str(tc.get("id", "")),
            name=str((tc.get("function") or {}).get("name", "")),
            arguments=str((tc.get("function") or {}).get("arguments", "")),
        )
        for tc in raw_tool_calls
    )
    reasoning = msg.get("reasoning_content") if read_reasoning else None
    return ParsedResponse(
        content=msg.get("content") or "",
        reasoning=reasoning or "",
        tool_calls=tool_calls,
        finish_reason=str(choice.get("finish_reason") or ""),
        usage=dict(resp.get("usage") or {}),
    )


def reject_unknown_kwargs(model_name: str, model_specific: dict[str, Any]) -> None:
    """Raise TypeError if any unexpected keyword args were passed.

    Typo catcher — keep per-harness signature explicit, route unknowns
    to a clear error. Called by each impl after consuming the kwargs
    it knows about.
    """
    if model_specific:
        raise TypeError(f"unknown model-specific kwargs for {model_name}: {sorted(model_specific)}")


_REGISTRY: dict[str, ModelHarness] = {}


def register(name: str, harness: ModelHarness) -> None:
    """Register a harness by the model name it serves (e.g. "glm-5.2-cloud")."""
    if name in _REGISTRY:
        raise ValueError(f"harness for {name!r} already registered")
    _REGISTRY[name] = harness


def get_harness(name: str) -> ModelHarness:
    """Look up the harness for a model name. KeyError if not registered."""
    try:
        return _REGISTRY[name]
    except KeyError as exc:
        known = sorted(_REGISTRY)
        raise KeyError(f"no harness registered for {name!r}; known: {known}") from exc


def list_harnesses() -> list[str]:
    """Return registered model names, sorted."""
    return sorted(_REGISTRY)


# Self-register first-party harnesses on package import.
# Import last to avoid circulars; each submodule calls ``register`` at module load.
from lab.platform.model_harness import devstral_24b as _devstral_24b  # noqa: E402,F401
from lab.platform.model_harness import glm_5_2 as _glm_5_2  # noqa: E402,F401
from lab.platform.model_harness import gpt_oss_120b as _gpt_oss_120b  # noqa: E402,F401
from lab.platform.model_harness import llama_3_3_70b as _llama_3_3_70b  # noqa: E402,F401
from lab.platform.model_harness.glm_5_2 import strip_json_fence  # noqa: E402
