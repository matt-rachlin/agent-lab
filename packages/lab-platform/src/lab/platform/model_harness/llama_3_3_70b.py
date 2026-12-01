"""Harness for ``llama-3.3-70b-q4-local`` (Meta Llama-3.3 70B Q4 via llama-swap).

Surface verified 2026-06-28 by direct probe (llama-swap on :8080 →
litellm proxy on :4000):

- **No thinking surface.** Unlike devstral (Ollama 500s on
  ``extra_body.think``), llama.cpp's --jinja path *silently accepts*
  the param and produces identical output. The harness raises
  ``ValueError`` on ``thinking=True`` anyway — fail loud on the
  silent-drop bug class (the F-037 retraction's root cause).
- Native tool calling via llama.cpp's --jinja renderer. OpenAI-format
  ``tools`` + ``tool_choice`` + ``tool_calls``. ``tool_choice="required"``
  honored (verified in probe).
- **Context window: 8192**, NOT the model's native 128K. This is a
  llama-swap configuration choice (`--ctx-size 8192` in the
  serving config) to fit the hybrid CPU+GPU offload (10 layers on
  the 3080 Ti, the rest on host RAM). Raise this in
  ``llama-swap.yaml`` if a body needs more context — the harness
  capability flag will need updating to match.
- Inference is slow: ~38s cold load, ~1.8 tok/s steady-state (10/80
  layers on 12 GB VRAM, rest on CPU). Use only when other models
  can't deliver — this is the lab's "quality ceiling reference"
  per the llama-swap entry description.
- No JSON mode flag set: Llama 3.3 doesn't ship native
  ``response_format`` JSON enforcement; callers wanting structured
  output should prompt for it explicitly + validate.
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

_NAME = "llama-3.3-70b-q4-local"

_CAPABILITIES = ModelCapabilities(
    has_native_tools=True,
    has_thinking=False,
    thinking_default=False,
    # NOTE: 8192 is the llama-swap-side --ctx-size, not Llama 3.3's
    # native 128K. Raising the llama-swap config requires re-loading
    # the model under more CPU RAM pressure. Conservative default.
    max_context=8_192,
    safe_max_tokens=2048,
    cost_per_m_input_usd=0.0,
    cost_per_m_output_usd=0.0,
    max_output_tokens=8_192,
    has_json_mode=False,
    has_streaming=True,
    has_vision=False,
    is_agent_optimized=False,
)


class _Llama33_70bHarness:
    """Singleton harness for llama-3.3-70b-q4-local.

    Quality-ceiling reference model — high capability, slow. Use
    only when a smaller model can't deliver.
    """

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
        """Build a chat-completion request for llama-3.3-70b-q4-local.

        Raises ``ValueError`` on ``thinking=True`` — Llama 3.3 has no
        thinking surface and llama.cpp silently drops the param. We
        raise rather than silently no-op so callers learn the model
        has no reasoning surface to use (the F-037 lesson).
        """
        if thinking is True:
            raise ValueError(
                "llama-3.3-70b-q4-local has no thinking surface "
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
        return extract_parsed_response(resp, read_reasoning=False)


register(_NAME, _Llama33_70bHarness())
