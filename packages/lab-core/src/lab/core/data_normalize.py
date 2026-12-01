"""Shared data normalization for build_mix.py (training) and BFCL evaluator (eval).

Pre-audit A4 §F8: build_mix's ``TYPE_MAP`` (``/data/lab/ft/build_mix.py:80-88``)
and the BFCL evaluator's inline translation
(``packages/lab-eval/src/lab/eval/external/bfcl.py:127-173``) lived as
separate sources of truth — silent drift risk between training data and
eval-time tool specs.

This module is the canonical version for both call sites. The original
behavior is preserved exactly. **CRITICAL:** This refactor MUST NOT change
``train_mix.jsonl``'s sha256. Both originals are lifted verbatim; only the
import-site changes.

Added by 2026-06-15 audit P7.12.
"""

from __future__ import annotations

from typing import Any

# ---------------------------------------------------------------------------
# Canonical TYPE_MAP — verbatim from build_mix.py (training side)
# ---------------------------------------------------------------------------

#: Python-ish type names → JSON-Schema type names. Used by ToolACE/xLAM-style
#: tool schemas to translate before training and at eval-time.
TYPE_MAP: dict[str, str] = {
    "dict": "object",
    "str": "string",
    "int": "integer",
    "float": "number",
    "bool": "boolean",
    "list": "array",
    "tuple": "array",
}

#: Maximum rendered sample length for one training row (chars). Used by the
#: dedup/length gate in ``build_mix.build_pool``. Lifted verbatim from
#: ``build_mix.py:76``.
MAX_SAMPLE_CHARS: int = 24000


def normalize_arg_type(t: str) -> str:
    """Apply TYPE_MAP to a single argument type string.

    Behavior: ``t.strip().lower()`` looked up in TYPE_MAP; falls back to the
    original ``t`` (unstripped, unlowered) when not present. This matches
    ``build_mix._normalise_schema`` line 97 exactly.
    """
    return TYPE_MAP.get(t.strip().lower(), t)


def normalise_schema(node: Any) -> Any:
    """Recursively map python-ish type names in ToolACE/xLAM schemas to JSON schema.

    Verbatim copy of ``build_mix._normalise_schema``. Both training and eval
    sides import this; do NOT change behavior without rebuilding train_mix.jsonl
    (sha256 is anchored).
    """
    if isinstance(node, dict):
        out = {}
        for k, v in node.items():
            if k == "type" and isinstance(v, str):
                out[k] = normalize_arg_type(v)
            else:
                out[k] = normalise_schema(v)
        return out
    if isinstance(node, list):
        return [normalise_schema(v) for v in node]
    return node


# ---------------------------------------------------------------------------
# Eval-side BFCL tool-spec normalization — verbatim from bfcl.py
# ---------------------------------------------------------------------------

#: The eval-time mapping is a narrower subset (BFCL examples only contain
#: float/dict/tuple/any in practice). Kept separate from TYPE_MAP to preserve
#: the eval-side behavior exactly. ``any → string`` only appears here.
_BFCL_ARG_TYPE_MAP: dict[str, str] = {
    "float": "number",
    "dict": "object",
    "tuple": "array",
    "any": "string",
}


def _convert_bfcl_props(props: dict[str, Any]) -> dict[str, Any]:
    """Recursive prop converter mirroring ``bfcl._to_litellm_tool_spec._convert_props``.

    Behavior pinned verbatim; do NOT alter without re-running the eval-side
    regression suite. The ``items`` / nested ``properties`` recursion is
    preserved exactly.
    """
    out: dict[str, Any] = {}
    for k, v in props.items():
        if not isinstance(v, dict):
            out[k] = v
            continue
        v2 = dict(v)
        t = v2.get("type")
        if isinstance(t, str) and t in _BFCL_ARG_TYPE_MAP:
            v2["type"] = _BFCL_ARG_TYPE_MAP[t]
        if "items" in v2 and isinstance(v2["items"], dict):
            v2["items"] = _convert_bfcl_props({"x": v2["items"]})["x"]
        if "properties" in v2 and isinstance(v2["properties"], dict):
            v2["properties"] = _convert_bfcl_props(v2["properties"])
        out[k] = v2
    return out


def to_litellm_tool_spec(fn: dict[str, Any]) -> dict[str, Any]:
    """Wrap a BFCL ``function`` block in the OpenAI tool-call envelope.

    BFCL examples use ``parameters.properties[*].type ∈ {"string",
    "integer", "float", "boolean", "array", "dict", "any", "tuple"}``.
    OpenAI's tool schema expects JSON-Schema types: we translate the
    Python-specific ones (``float`` → ``number``, ``dict`` → ``object``,
    ``tuple`` → ``array``, ``any`` → ``string``).

    Behavior pinned verbatim from ``bfcl._to_litellm_tool_spec``.
    """
    params = fn.get("parameters") or {}
    parameters = {
        "type": "object",
        "properties": _convert_bfcl_props(params.get("properties") or {}),
        "required": params.get("required") or [],
    }
    return {
        "type": "function",
        "function": {
            "name": fn["name"],
            "description": fn.get("description", ""),
            "parameters": parameters,
        },
    }


__all__ = [
    "MAX_SAMPLE_CHARS",
    "TYPE_MAP",
    "normalise_schema",
    "normalize_arg_type",
    "to_litellm_tool_spec",
]
