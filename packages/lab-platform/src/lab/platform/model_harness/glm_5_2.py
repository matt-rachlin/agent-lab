"""Harness for ``glm-5.2-cloud`` (Z.ai GLM-5.2 served via Ollama Cloud).

Surface verified 2026-06-28 by direct probe (raw Ollama API + litellm
proxy) + capability research (Z.ai docs + MarkTechPost tutorial +
Ollama model card):

Architecture & limits:

- 744B total params / ~40B active (MoE), 1M-token context window
  (976K usable per Ollama), 131K max output tokens.
- MIT licensed; OpenAI-compatible and Anthropic Messages API.

Reasoning surface:

- Native Z.ai param: ``thinking: {"type": "enabled"|"disabled"}``
  alongside ``reasoning_effort: "high"|"max"``.
- Ollama-translated param: ``extra_body.think = true | false |
  "high"``. Litellm forwards either path.
- Probe-measured reasoning cost on this proxy (2026-06-28, 17*23
  query, max_tokens=2048):
    think=False:           0 reasoning chars
    think=True:          275 reasoning chars
    thinking={"enabled"}:311 reasoning chars
    reasoning_effort=max:350 reasoning chars
    think="high":        404 reasoning chars (most)
  Conclusion: on the Ollama path, ``think="high"`` produces more
  reasoning than ``reasoning_effort="max"``. The harness maps both
  ``reasoning_effort="max"`` and ``reasoning_effort="high"`` to
  ``think="high"`` so caller intent ("max effort") still gets the
  best available reasoning.

Other capabilities:

- Tool calling: OpenAI-standard ``tools`` + ``tool_calls`` shape.
- JSON mode: ``response_format={"type": "json_object"}`` accepted;
  the model returns JSON inside a markdown ``` ```json ``` ```
  fence on this proxy path. Caller must strip the fence (use
  :func:`strip_json_fence`).
- Streaming: supported via ``stream: true``.
- Agent-optimized: trained for tool-use loops; high scores on
  Terminal-Bench 2.1 (81.0) and SWE-bench Pro (62.1).
- MCP, context caching: documented as supported by Z.ai but not
  exercised by the harness (caller-level concerns).

Caller-facing knobs:

- ``thinking: True / False / None`` — generic Protocol kwarg.
  True → think=True; False → think=False (genuinely off); None →
  ``thinking_default`` (False).
- ``reasoning_effort: "low"|"medium"|"high"|"max" | None`` —
  shared caller-facing name with gpt-oss-120b; "low"/"medium" →
  think=True, "high"/"max" → think="high".
- ``response_format: dict | None`` — passes through unchanged for
  JSON mode + future structured-output variants.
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

_NAME = "glm-5.2-cloud"

_CAPABILITIES = ModelCapabilities(
    has_native_tools=True,
    has_thinking=True,
    thinking_default=False,
    max_context=1_000_000,
    safe_max_tokens=4096,
    cost_per_m_input_usd=0.20,
    cost_per_m_output_usd=0.80,
    max_output_tokens=131_072,
    has_json_mode=True,
    has_streaming=True,
    has_vision=False,
    is_agent_optimized=True,
)

ReasoningEffort = Literal["low", "medium", "high", "max"]
_VALID_EFFORTS: frozenset[str] = frozenset({"low", "medium", "high", "max"})
_FENCED_JSON_PREFIXES: tuple[str, ...] = ("```json", "```JSON", "```")
_FENCE_SUFFIX = "```"


def strip_json_fence(content: str) -> str:
    """Strip a leading ``` ```json ``` ``` or ``` ``` fence + trailing ``` ``` ``` ``` from glm-5.2 JSON output.

    The model returns JSON inside a markdown code fence even when
    ``response_format={"type": "json_object"}`` is set. This helper
    returns the inner JSON text suitable for ``json.loads``.

    Idempotent — returns ``content`` unchanged if no fence is
    present. Whitespace-trimmed.
    """
    s = content.strip()
    for prefix in _FENCED_JSON_PREFIXES:
        if s.startswith(prefix):
            s = s[len(prefix) :].lstrip("\n")
            break
    if s.endswith(_FENCE_SUFFIX):
        s = s[: -len(_FENCE_SUFFIX)].rstrip()
    return s


class _Glm52Harness:
    """Singleton harness for glm-5.2-cloud."""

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
        response_format: dict[str, Any] | None = None,
        **model_specific: Any,
    ) -> dict[str, Any]:
        """Build a chat-completion request for glm-5.2-cloud.

        Mapping:

          reasoning_effort="high"|"max"    -> extra_body.think = "high"
          reasoning_effort="medium"|"low"  -> extra_body.think = True
          thinking=True                    -> extra_body.think = True
          thinking=False                   -> extra_body.think = False  (off)
          thinking=None & no effort        -> extra_body.think = thinking_default (False)

        ``response_format`` (e.g. ``{"type": "json_object"}``) is
        passed through unchanged. Use :func:`strip_json_fence` on
        the response content if requesting JSON mode.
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

        think_value: bool | str
        if reasoning_effort is not None:
            if reasoning_effort not in _VALID_EFFORTS:
                raise ValueError(
                    f"reasoning_effort must be one of {sorted(_VALID_EFFORTS)}, "
                    f"got {reasoning_effort!r}"
                )
            think_value = "high" if reasoning_effort in {"high", "max"} else True
        elif thinking is None:
            think_value = self.capabilities.thinking_default
        else:
            think_value = thinking

        body["extra_body"] = {"think": think_value}
        if response_format is not None:
            body["response_format"] = response_format
        return body

    def parse_response(self, resp: dict[str, Any]) -> ParsedResponse:
        return extract_parsed_response(resp, read_reasoning=True)


register(_NAME, _Glm52Harness())
