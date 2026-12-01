"""``stats_consult`` — agent-as-tool wrapper around the stats_consultant body.

Exposes :func:`lab.bodies.stats_consultant.body.consult` as a FastMCP tool so
that a generalist orchestrator (researcher, supervisor, etc.) can delegate a
quantitative sub-question to the inner math specialist without composing the
pipeline explicitly. Per the math-reasoning runbook (Pattern B) and ADR-014
§1, wrapping the math specialist into a tool keeps the parent's authority
union at the parent's own tier — the consultant's ``python_consult`` is
``side_effect="read"`` (no-fs sandbox), so this tool is ``side_effect="read"``
as well.

Run as a FastMCP stdio server:

    python -m lab.agent.tools.stats_consult

Layering note
-------------

``lab-agent`` does NOT statically depend on ``lab-bodies`` (per the
dependency order in ``CLAUDE.md``: agent → eval → bodies). The
``consult`` function is therefore lazy-imported inside the tool body
rather than at module top-level. The workspace venv (which is what
runs ``python -m lab.agent.tools.stats_consult``) ships every
``lab-*`` package, so the lazy import resolves at runtime; static
import-graph analysis stays clean.
"""

from __future__ import annotations

import json
from typing import Any

from mcp.server.fastmcp import FastMCP

mcp: FastMCP = FastMCP("lab.stats_consult")

#: Max iterations of the consult loop. Mirrors the body's default per the
#: math-reasoning runbook (`max_tool_calls=8`).
_MAX_ITERATIONS = 8

#: Per-LLM-call wall-clock timeout (the body's `timeout=` parameter).
_DEFAULT_TIMEOUT_SEC = 120

#: Hard ceiling — even if the caller asks for longer, we cap here. Math
#: questions that need more than 5 minutes either need a different model or
#: should be split into smaller sub-questions.
_MAX_TIMEOUT_SEC = 300


@mcp.tool()
def stats_consult(
    question: str,
    data: dict[str, list[float]] | str | None = None,
    model: str = "qwen2.5-math-7b",
    max_iterations: int = _MAX_ITERATIONS,
    timeout_sec: int = _DEFAULT_TIMEOUT_SEC,
) -> dict[str, Any]:
    """Delegate a statistical sub-question to the inner math specialist body.

    Args:
        question: Natural-language statistical question, e.g.
            ``"Is the difference between arm A (mean=0.25, N=8) and arm B
            (mean=0.18, N=8) significantly nonzero given paired seeds?"``
        data: Optional ``{label: [values]}`` numeric arrays. When provided,
            the consultant runs the actual test via the no-fs Python
            sandbox. Accepts a JSON string as a convenience so MCP clients
            that struggle with structured args can pass arrays in. Pass
            ``None`` for design / methodology questions ("how many seeds do
            I need to detect a 0.05 effect at 80% power?").
        model: LiteLLM model id. Defaults to ``qwen2.5-math-7b`` (the HF
            GGUF Qwen2.5-Math lane). ``mathstral-7b``, ``deepseek-r1-7b``,
            etc. are alternates per the runbook.
        max_iterations: Cap on the consult loop (tool calls in tool-mode,
            ``<python>`` blocks in prompt-mode). Defaults to 8.
        timeout_sec: Per-LLM-call wall-clock timeout. Default 120s, max 300.

    Returns:
        ``{test_used, interpretation, result, assumptions_checked,
        confidence, consult_mode, tool_calls, stop}``. ``confidence == 0.0``
        means the body's JSON parser fell back to prose extraction; the
        caller should treat the result as advisory. ``consult_mode`` records
        which execution path (`"tool"` or `"prompt"`) produced the answer.
        On any error, the top-level ``error`` key holds the failure string
        and the consultation fields are empty / 0.
    """

    if not isinstance(question, str) or not question.strip():
        return {
            "error": "question must be a non-empty string",
            "test_used": "",
            "interpretation": "",
            "result": {},
            "assumptions_checked": [],
            "confidence": 0.0,
            "consult_mode": "",
            "tool_calls": 0,
            "stop": "",
        }
    try:
        timeout_int = int(timeout_sec)
    except (TypeError, ValueError):
        return {
            "error": f"timeout_sec must be an integer, got {timeout_sec!r}",
            "test_used": "",
            "interpretation": "",
            "result": {},
            "assumptions_checked": [],
            "confidence": 0.0,
            "consult_mode": "",
            "tool_calls": 0,
            "stop": "",
        }
    if timeout_int <= 0 or timeout_int > _MAX_TIMEOUT_SEC:
        return {
            "error": f"timeout_sec must be in [1, {_MAX_TIMEOUT_SEC}], got {timeout_int}",
            "test_used": "",
            "interpretation": "",
            "result": {},
            "assumptions_checked": [],
            "confidence": 0.0,
            "consult_mode": "",
            "tool_calls": 0,
            "stop": "",
        }
    try:
        iter_int = int(max_iterations)
    except (TypeError, ValueError):
        return {
            "error": f"max_iterations must be an integer, got {max_iterations!r}",
            "test_used": "",
            "interpretation": "",
            "result": {},
            "assumptions_checked": [],
            "confidence": 0.0,
            "consult_mode": "",
            "tool_calls": 0,
            "stop": "",
        }
    if iter_int <= 0 or iter_int > 32:
        return {
            "error": f"max_iterations must be in [1, 32], got {iter_int}",
            "test_used": "",
            "interpretation": "",
            "result": {},
            "assumptions_checked": [],
            "confidence": 0.0,
            "consult_mode": "",
            "tool_calls": 0,
            "stop": "",
        }

    # Accept either a dict or a JSON-encoded string for `data`. Some MCP
    # clients flatten complex args; keeping the string fallback means the
    # tool stays usable from those clients.
    parsed_data: dict[str, list[float]] | None
    if data is None:
        parsed_data = None
    elif isinstance(data, str):
        if not data.strip():
            parsed_data = None
        else:
            try:
                raw = json.loads(data)
            except json.JSONDecodeError as exc:
                return {
                    "error": f"data string is not valid JSON: {exc}",
                    "test_used": "",
                    "interpretation": "",
                    "result": {},
                    "assumptions_checked": [],
                    "confidence": 0.0,
                    "consult_mode": "",
                    "tool_calls": 0,
                    "stop": "",
                }
            if not isinstance(raw, dict):
                return {
                    "error": "data JSON must decode to an object {label: [values]}",
                    "test_used": "",
                    "interpretation": "",
                    "result": {},
                    "assumptions_checked": [],
                    "confidence": 0.0,
                    "consult_mode": "",
                    "tool_calls": 0,
                    "stop": "",
                }
            parsed_data = {}
            for k, v in raw.items():
                if isinstance(k, str) and isinstance(v, list):
                    try:
                        parsed_data[k] = [float(x) for x in v]
                    except (TypeError, ValueError):
                        continue
            if not parsed_data:
                parsed_data = None
    elif isinstance(data, dict):
        parsed_data = {}
        for k, v in data.items():
            if isinstance(k, str) and isinstance(v, list):
                try:
                    parsed_data[k] = [float(x) for x in v]
                except (TypeError, ValueError):
                    continue
        if not parsed_data:
            parsed_data = None
    else:
        return {
            "error": f"data must be dict, JSON string, or None; got {type(data).__name__}",
            "test_used": "",
            "interpretation": "",
            "result": {},
            "assumptions_checked": [],
            "confidence": 0.0,
            "consult_mode": "",
            "tool_calls": 0,
            "stop": "",
        }

    # Lazy import — see module docstring "Layering note".
    try:
        from lab.bodies.stats_consultant.body import consult as _consult
    except ImportError as exc:
        return {
            "error": f"lab.bodies.stats_consultant not importable: {exc}",
            "test_used": "",
            "interpretation": "",
            "result": {},
            "assumptions_checked": [],
            "confidence": 0.0,
            "consult_mode": "",
            "tool_calls": 0,
            "stop": "",
        }

    try:
        consultation = _consult(
            question=question,
            data=parsed_data,
            model=model,
            max_tool_calls=iter_int,
            timeout=timeout_int,
            mode="auto",
        )
    except Exception as exc:  # surface body errors as tool errors
        return {
            "error": f"{type(exc).__name__}: {exc}",
            "test_used": "",
            "interpretation": "",
            "result": {},
            "assumptions_checked": [],
            "confidence": 0.0,
            "consult_mode": "",
            "tool_calls": 0,
            "stop": "",
        }

    return {
        "error": None,
        "test_used": consultation.test_used,
        "interpretation": consultation.interpretation,
        "result": consultation.result,
        "assumptions_checked": consultation.assumptions_checked,
        "confidence": consultation.confidence,
        "consult_mode": consultation.mode,
        "tool_calls": consultation.tool_calls,
        "stop": consultation.stop,
    }


def main() -> None:
    mcp.run()


if __name__ == "__main__":
    main()
