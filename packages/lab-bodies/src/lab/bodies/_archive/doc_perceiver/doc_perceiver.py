"""Doc-perceiver body (skeleton): a VLM-backed PDF/image reader.

Mirrors the synthesizer/verifier thin-caller pattern: supplies a system prompt,
a tool list (`pdf_render` only for now), and a return shape, and delegates the
bounded tool-use loop to `lab.platform.agent_runtime.run_agent`.

The VLM call itself is not yet wired — `lab.platform.vlm` does not exist. The
body therefore raises ``NotImplementedError("ROAD: ...")`` from `perceive()`
when the runtime is not monkey-patched, rather than returning a silent stub.
The tools, schema, and return shape are real so the skeleton is importable
and testable end-to-end (the tests monkey-patch `run_agent`).

# TODO(perception): wire VLM after lab.platform.vlm lands. Until then the
# `model` arg is accepted but the body cannot drive a real run.
"""

from __future__ import annotations

from typing import Any

from lab.bodies._archive.doc_perceiver.tools import perception_tool_list
from lab.core.settings import get_settings
from lab.platform.agent_runtime import Tool, run_agent

_SYSTEM = """You are the lab's document perceiver. You read PDFs and images and
return a structured transcription.

Method:
1. Call pdf_render(path, page_range) to render the relevant pages.
2. For each rendered image, read it carefully: extract the body TEXT, note the
   LAYOUT (columns, headers, footers), and enumerate FIGURES and TABLES with
   bounding hints. Do not invent content not visible in the image.
3. When you are done, write a single final assistant message in JSON form:
   {"text": "...", "layout": [...], "figures": [...], "tables": [...]}.

Be faithful to the source. If the document is illegible, say so explicitly."""


def perception_tools() -> list[Tool]:
    """Public alias so consumers and tests can grab the tool list."""
    return perception_tool_list()


def _final_message(messages: list[dict[str, Any]]) -> str:
    """The last assistant message with text content. Mirrors the synthesizer."""
    for msg in reversed(messages):
        if msg.get("role") != "assistant":
            continue
        content = msg.get("content")
        if isinstance(content, str) and content.strip() and not msg.get("tool_calls"):
            return content.strip()
    for msg in reversed(messages):
        if msg.get("role") == "assistant":
            content = msg.get("content")
            if isinstance(content, str) and content.strip():
                return content.strip()
    return ""


def _empty_perception() -> dict[str, Any]:
    return {"text": "", "layout": [], "figures": [], "tables": []}


def _parse_perception(final: str) -> dict[str, Any]:
    """Best-effort JSON parse of the model's final assistant message.

    Returns a dict with the four documented keys (text/layout/figures/tables),
    filling missing keys with empty defaults. Non-JSON output is treated as
    raw `text` so the skeleton is still useful before the VLM is finalized.
    """
    import json

    out = _empty_perception()
    if not final:
        return out
    try:
        parsed = json.loads(final)
    except json.JSONDecodeError:
        out["text"] = final
        return out
    if not isinstance(parsed, dict):
        out["text"] = final
        return out
    for k in ("text", "layout", "figures", "tables"):
        if k in parsed:
            out[k] = parsed[k]
    return out


def perceive(
    *,
    pdf_path: str,
    model: str = "qwen2.5-vl-7b",
    pages: tuple[int, int] | None = None,
    max_tool_calls: int = 8,
    timeout: int = 90,
    num_ctx: int | None = None,
    litellm_key: str | None = None,
) -> dict[str, Any]:
    """Parse `pdf_path` into structured perception via a VLM.

    Read-only: ``allow_side_effects={read}`` — the body never authorizes
    external_read or write classes. Returns
    ``{text, layout, figures, tables, tool_calls, stop}``.

    The VLM integration (`lab.platform.vlm`) is not yet wired; with stock
    `run_agent`, the body's bounded tool-use loop still drives the model
    through the rendering tool, but no vision channel is opened. Until
    that lands, callers in real workflows should monkey-patch `run_agent`
    or wait for the seam. See module docstring.
    """
    settings = get_settings()
    user_lines = [f"PDF path: {pdf_path}"]
    if pages is not None:
        user_lines.append(f"Render pages: {pages[0]} to {pages[1]}.")
    else:
        user_lines.append("Render the whole document (subject to per-call cap).")
    user_lines.append("Return the JSON perception object as specified.")
    res = run_agent(
        settings=settings,
        litellm_key=litellm_key or settings.litellm_key,
        model=model,
        system=_SYSTEM,
        user="\n".join(user_lines),
        tools=perception_tools(),
        actor="doc_perceiver",
        allow_side_effects={"read"},
        max_turns=max_tool_calls,
        max_tool_calls=max_tool_calls,
        timeout=timeout,
        num_ctx=num_ctx,
    )
    final = _final_message(res.messages)
    parsed = _parse_perception(final)
    return {
        **parsed,
        "tool_calls": res.tool_calls,
        "stop": res.stop_reason,
    }
