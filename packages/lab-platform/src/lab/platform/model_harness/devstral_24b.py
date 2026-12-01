"""Harness for ``devstral-24b-local`` (Mistral Devstral 24B via Ollama).

Surface verified 2026-06-28 by direct probe (Ollama on :11434
through the LiteLLM proxy):

- **No thinking surface at all.** Ollama refuses requests with
  ``extra_body.think`` or ``reasoning_effort``, returning HTTP 500
  with body ``{"error":"\\"devstral:24b\\" does not support
  thinking"}``. The harness therefore raises ``ValueError`` if a
  caller passes ``thinking=True`` — fail fast, not silently drop
  (glm-5.2's silent-drop of OpenAI ``reasoning_effort`` showed why
  silent-drop is a debugging trap).
- Native tool calling via Ollama's renderer. OpenAI-format
  ``tools`` + ``tool_choice`` + ``tool_calls``. Confirmed on a
  BFCL-shape cell.
- Heavy prompt-token overhead (~1200 tokens injected by Ollama's
  system prompt + tool template for a 30-char user message). Not a
  knob the harness exposes; relevant for cost ledger sanity-checks.
- First-call latency ~19s (model warm), subsequent ~1-7s.
- Local — no API cost.
"""

from __future__ import annotations

from typing import Any

from lab.platform.model_harness import (
    ModelCapabilities,
    ParsedResponse,
    build_base_body,
    extract_parsed_response,
    register,
    reject_unknown_kwargs,
)

_NAME = "devstral-24b-local"

_CAPABILITIES = ModelCapabilities(
    has_native_tools=True,
    has_thinking=False,
    # Meaningless when has_thinking=False; kept for protocol shape.
    thinking_default=False,
    max_context=32_000,
    safe_max_tokens=2048,
    cost_per_m_input_usd=0.0,
    cost_per_m_output_usd=0.0,
)


class _Devstral24bHarness:
    """Singleton harness for devstral-24b-local."""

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
        **model_specific: Any,
    ) -> dict[str, Any]:
        """Build a chat-completion request for devstral-24b-local.

        Raises ``ValueError`` if ``thinking=True`` — devstral has no
        thinking surface and Ollama rejects the param with a 500.
        """
        if thinking is True:
            raise ValueError(
                "devstral-24b-local has no thinking surface "
                "(capabilities.has_thinking=False); cannot honor thinking=True"
            )
        reject_unknown_kwargs(self.name, model_specific)

        return build_base_body(
            model=self.name,
            messages=messages,
            temperature=temperature,
            max_tokens=max_tokens if max_tokens is not None else self.capabilities.safe_max_tokens,
            tools=tools,
            tool_choice=tool_choice,
            seed=seed,
        )

    def parse_response(self, resp: dict[str, Any]) -> ParsedResponse:
        # read_reasoning=False: defensive against future-build leakage
        # of a reasoning_content field this model never legitimately emits.
        return extract_parsed_response(resp, read_reasoning=False)


register(_NAME, _Devstral24bHarness())
