"""Read-only, fail-safe access to the lab model registry."""

from __future__ import annotations

import json
from collections.abc import Iterable
from typing import Any

import pandas as pd

from lib import db

CATALOG_COLUMNS = [
    "id",
    "litellm_id",
    "provider",
    "layer",
    "capabilities",
    "tags",
    "context_window",
    "output_max",
    "input_cost_per_million",
    "output_cost_per_million",
    "cost",
    "backend",
    "publisher",
    "name",
    "variant",
    "quant",
    "vram_gb",
    "license",
    "source_url",
    "notes",
    "retired_at",
]


def _as_text(value: Any) -> str:
    """Return a useful string for a possibly-null registry value."""
    if value is None:
        return ""
    try:
        if pd.isna(value):
            return ""
    except (TypeError, ValueError):
        pass
    return str(value).strip()


def _as_tags(value: Any) -> list[str]:
    """Normalize Postgres arrays, JSON arrays, and delimited tag strings."""
    if value is None:
        return []
    if isinstance(value, Iterable) and not isinstance(value, (str, bytes, dict)):
        return sorted({_as_text(item) for item in value if _as_text(item)})

    text = _as_text(value)
    if not text:
        return []
    if text.startswith("["):
        try:
            return _as_tags(json.loads(text))
        except (json.JSONDecodeError, TypeError):
            pass
    if text.startswith("{") and text.endswith("}"):
        text = text[1:-1]
    separator = "," if "," in text else ";"
    return sorted({part.strip().strip('"') for part in text.split(separator) if part.strip()})


def classify_layer(litellm_id: Any, backend: Any = "", registered_layer: Any = "") -> str:
    """Classify a registry row into the catalog's local/cloud layers."""
    explicit = _as_text(registered_layer).lower()
    if explicit == "local":
        return "local"
    if explicit in {"cloud", "frontier", "remote"}:
        return "cloud"

    haystack = f"{_as_text(litellm_id)} {_as_text(backend)}".lower()
    local_hints = (
        "ollama-local",
        "llama.cpp",
        "llamacpp",
        "vllm",
        "-local",
        "-gguf",
        "-q4",
        "-q5",
        "-q8",
    )
    return "local" if any(hint in haystack for hint in local_hints) else "cloud"


def _normalize(frame: pd.DataFrame) -> pd.DataFrame:
    """Give callers a stable catalog shape across compatible schema versions."""
    if frame.empty or "_error" in frame.columns:
        return frame

    result = frame.copy()
    for column in CATALOG_COLUMNS:
        if column not in result.columns:
            result[column] = None

    result["provider"] = result.apply(
        lambda row: _as_text(row["provider"]) or _as_text(row["publisher"]), axis=1
    )
    result["layer"] = result.apply(
        lambda row: classify_layer(row["litellm_id"], row["backend"], row["layer"]), axis=1
    )
    result["capabilities"] = result["capabilities"].map(_as_tags)
    result["tags"] = result["tags"].map(_as_tags)
    result["capability_tags"] = result.apply(
        lambda row: sorted(set(row["capabilities"]) | set(row["tags"])), axis=1
    )
    return result[[*CATALOG_COLUMNS, "capability_tags"]].sort_values(
        ["layer", "provider", "litellm_id"], na_position="last", ignore_index=True
    )


def load_model_catalog() -> pd.DataFrame:
    """Load active and retired models, degrading to an error frame on failure.

    Optional fields are read through ``to_jsonb`` so this query also works when
    a deployment's ``models`` table predates provider, layer, tags, or cost
    columns.  The known base columns come from the initial lab migration.
    """
    try:
        frame = db.pg_query(
            """
            SELECT
                m.model_id AS id,
                m.litellm_id,
                COALESCE(to_jsonb(m) ->> 'provider', m.publisher) AS provider,
                to_jsonb(m) ->> 'layer' AS layer,
                m.capabilities,
                to_jsonb(m) -> 'tags' AS tags,
                m.context_max AS context_window,
                m.output_max,
                COALESCE(
                    to_jsonb(m) ->> 'input_cost_per_million',
                    to_jsonb(m) ->> 'input_cost_per_1m'
                ) AS input_cost_per_million,
                COALESCE(
                    to_jsonb(m) ->> 'output_cost_per_million',
                    to_jsonb(m) ->> 'output_cost_per_1m'
                ) AS output_cost_per_million,
                to_jsonb(m) -> 'cost' AS cost,
                m.backend,
                m.publisher,
                m.name,
                m.variant,
                m.quant,
                m.vram_gb,
                m.license,
                m.source_url,
                m.notes,
                m.retired_at
            FROM models AS m
            ORDER BY m.litellm_id
            """
        )
        return _normalize(frame)
    except Exception as exc:  # dashboard helpers must render, never crash
        return pd.DataFrame({"_error": [str(exc)]})
