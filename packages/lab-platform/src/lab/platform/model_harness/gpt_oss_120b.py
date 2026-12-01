"""Harness for ``gpt-oss-120b-cloud`` (OpenAI gpt-oss 120B via Ollama Cloud).

Surface verified 2026-06-28 by direct probe (raw Ollama API + litellm
proxy). Distinct from ``glm-5.2-cloud`` in two important ways:

- **Thinking control is ``reasoning_effort``** (top-level OpenAI
  param, accepting ``"low"`` / ``"medium"`` / ``"high"``). The
  Ollama-native ``extra_body.think`` knob that glm-5.2 uses is
  silently dropped on this path — confirmed by setting
  ``extra_body={"think": False}`` and observing identical reasoning
  to baseline.
- **Reasoning cannot be fully disabled**: ``"low"`` is the floor.
  Baseline (no effort set) emits ~93 reasoning chars; ``low`` emits
  ~71. Compare to glm-5.2 where ``think=False`` zeros it out.

Other observed quirks:

- At ``reasoning_effort="high"`` the model sometimes answers in
  prose instead of calling an available tool — even with
  ``tool_choice="required"`` (observed in e2e). Callers that need a
  forced tool call should keep effort at ``"low"`` or accept-and-
  verify.
- Bogus ``reasoning_effort`` values are silently accepted by the
  proxy but cause ~30s latency spikes. The harness validates the
  value caller-side.
"""

from __future__ import annotations

from typing import Any, Literal

from lab.platform.model_harness import (
    ModelCapabilities,
    ParsedResponse,
    build_base_body,
    extract_parsed_response,
    register,
    reject_unknown_kwargs,
)

_NAME = "gpt-oss-120b-cloud"

_CAPABILITIES = ModelCapabilities(
    has_native_tools=True,
    has_thinking=True,
    # "low" is the floor — cannot disable reasoning entirely. Default
    # is False because the harness contract treats False as "minimum
    # reasoning"; build_request maps it to reasoning_effort="low".
    thinking_default=False,
    max_context=128_000,
    safe_max_tokens=4096,
    cost_per_m_input_usd=0.20,
    cost_per_m_output_usd=0.80,
)

ReasoningEffort = Literal["low", "medium", "high"]
_VALID_EFFORTS: frozenset[str] = frozenset({"low", "medium", "high"})


class _GptOss120bHarness:
    """Singleton harness for gpt-oss-120b-cloud."""

    name: str = _NAME
    capabilities: ModelCapabilities = _CAPABILITIES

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
        reasoning_effort: ReasoningEffort | None = None,
        **model_specific: Any,
    ) -> dict[str, Any]:
        """Build a chat-completion request for gpt-oss-120b-cloud.

        ``reasoning_effort`` (model-specific) takes precedence over
        ``thinking``. Mapping when only ``thinking`` is set:

          thinking=True   -> reasoning_effort="high"
          thinking=False  -> reasoning_effort="low" (the floor)
          thinking=None & no effort -> omit param, use model baseline
        """
        reject_unknown_kwargs(self.name, model_specific)

        body = build_base_body(
            model=self.name,
            messages=messages,
            temperature=temperature,
            max_tokens=max_tokens if max_tokens is not None else self.capabilities.safe_max_tokens,
            tools=tools,
            tool_choice=tool_choice,
            seed=seed,
        )

        effort: str | None
        if reasoning_effort is not None:
            if reasoning_effort not in _VALID_EFFORTS:
                raise ValueError(
                    f"reasoning_effort must be one of {sorted(_VALID_EFFORTS)}, "
                    f"got {reasoning_effort!r}"
                )
            effort = reasoning_effort
        elif thinking is True:
            effort = "high"
        elif thinking is False:
            effort = "low"
        else:
            effort = None  # use the model's baseline

        if effort is not None:
            body["reasoning_effort"] = effort
        return body

    def parse_response(self, resp: dict[str, Any]) -> ParsedResponse:
        return extract_parsed_response(resp, read_reasoning=True)


register(_NAME, _GptOss120bHarness())
