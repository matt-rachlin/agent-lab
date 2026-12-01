"""Register a trained adapter as a servable row in the ``models`` table.

The registry write half of the pipeline. Once the adapter is an Ollama model with
a LiteLLM route, this UPSERTs the canonical ``models`` row (keyed on
``litellm_id``, ``UNIQUE`` per migration 001) so the rest of the lab — the sweep
runner's ``spec.models`` resolver, the scoreboard's ``JOIN models``, and a
**Bundle's ``model.default``** — can select the fine-tune by id.

This is a *provenance-carrying* single-row write, distinct from
``lab.models.register.sync_models`` (which rebuilds the table by scanning Ollama
``/api/tags`` and cannot know a row's base model / training dataset). Here the
base model, the training-dataset SHA-256, and the recipe land in ``notes`` +
``source_sha256`` so the fine-tune's lineage is auditable from the registry alone.

Reuses the exact column set + ON CONFLICT shape of
``lab.models.register.UPSERT_SQL`` so both writers stay schema-compatible.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import psycopg

from lab.core.settings import get_settings

__all__ = ["RegisteredModel", "register_adapter_model"]

# Same columns + conflict target as lab.models.register.UPSERT_SQL (keep in sync).
_UPSERT_SQL = """
INSERT INTO models
    (publisher, name, variant, quant, backend, litellm_id,
     source_sha256, ollama_tag, vram_gb, context_max, output_max,
     license, capabilities, notes)
VALUES
    (%(publisher)s, %(name)s, %(variant)s, %(quant)s, %(backend)s, %(litellm_id)s,
     %(source_sha256)s, %(ollama_tag)s, %(vram_gb)s, %(context_max)s, %(output_max)s,
     %(license)s, %(capabilities)s, %(notes)s)
ON CONFLICT (litellm_id) DO UPDATE SET
    publisher = EXCLUDED.publisher,
    name = EXCLUDED.name,
    variant = EXCLUDED.variant,
    quant = EXCLUDED.quant,
    backend = EXCLUDED.backend,
    source_sha256 = EXCLUDED.source_sha256,
    ollama_tag = EXCLUDED.ollama_tag,
    vram_gb = EXCLUDED.vram_gb,
    context_max = EXCLUDED.context_max,
    output_max = EXCLUDED.output_max,
    license = EXCLUDED.license,
    capabilities = EXCLUDED.capabilities,
    notes = EXCLUDED.notes,
    pulled_at = NOW()
RETURNING model_id;
"""


@dataclass(frozen=True)
class RegisteredModel:
    """The registry row identity handed back after a successful UPSERT."""

    model_id: int
    litellm_id: str
    ollama_tag: str


def build_registry_row(
    *,
    litellm_id: str,
    ollama_tag: str,
    publisher: str,
    name: str,
    variant: str | None,
    quant: str,
    capabilities: tuple[str, ...],
    base_model: str,
    dataset_sha256: str,
    lora_r: int,
    lora_alpha: int,
    use_dora: bool,
    n_train_rows: int,
    vram_gb: float | None,
    context_max: int | None,
    license_note: str,
) -> dict[str, Any]:
    """Build the ``models`` row dict for a trained adapter (pure — testable).

    The ``notes`` field is the audit trail: base model, LoRA rank, DoRA flag,
    training-row count, and the normalized-dataset SHA-256 — so the row alone
    answers "where did this fine-tune come from?".
    """
    recipe = "DoRA" if use_dora else "LoRA"
    notes = (
        f"lab fine-tune (lab.finetune) of {base_model}; "
        f"{recipe} r={lora_r} alpha={lora_alpha}; n_train_rows={n_train_rows}; "
        f"dataset_sha256={dataset_sha256}"
    )
    return {
        "publisher": publisher,
        "name": name,
        "variant": variant,
        "quant": quant,
        "backend": "ollama-local",
        "litellm_id": litellm_id,
        "source_sha256": dataset_sha256,
        "ollama_tag": ollama_tag,
        "vram_gb": vram_gb,
        "context_max": context_max,
        "output_max": None,
        "license": license_note or None,
        "capabilities": list(capabilities),
        "notes": notes,
    }


def register_adapter_model(row: dict[str, Any], *, pg_dsn: str | None = None) -> RegisteredModel:
    """UPSERT one adapter ``row`` into ``models`` and return its identity.

    Idempotent via ``ON CONFLICT (litellm_id)`` — re-running the pipeline updates
    the existing row (refreshing ``pulled_at``) rather than erroring.
    """
    dsn = pg_dsn or get_settings().pg_dsn
    with psycopg.connect(dsn) as conn, conn.cursor() as cur:
        cur.execute(_UPSERT_SQL, row)
        result = cur.fetchone()
        conn.commit()
    if result is None:  # pragma: no cover — RETURNING always yields on UPSERT
        raise RuntimeError(f"UPSERT of {row['litellm_id']!r} returned no model_id")
    return RegisteredModel(
        model_id=int(result[0]),
        litellm_id=row["litellm_id"],
        ollama_tag=row["ollama_tag"],
    )


def deregister_model(litellm_id: str, *, pg_dsn: str | None = None) -> bool:
    """Delete a ``models`` row by ``litellm_id`` (used to clean up smoke rows).

    Returns True if a row was deleted."""
    dsn = pg_dsn or get_settings().pg_dsn
    with psycopg.connect(dsn) as conn, conn.cursor() as cur:
        cur.execute("DELETE FROM models WHERE litellm_id = %s", (litellm_id,))
        deleted = cur.rowcount
        conn.commit()
    return deleted > 0
