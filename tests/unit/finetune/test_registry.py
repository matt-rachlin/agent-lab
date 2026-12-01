"""Unit tests for lab.finetune.registry.build_registry_row — the provenance row.

The PG-writing functions (register_adapter_model / deregister_model) are exercised
by the pipeline smoke against real Postgres; here we pin the pure row builder so
the schema-compatible column set + provenance notes never drift silently.
"""

from __future__ import annotations

from lab.finetune.registry import build_registry_row

_MODELS_COLUMNS = {
    "publisher",
    "name",
    "variant",
    "quant",
    "backend",
    "litellm_id",
    "source_sha256",
    "ollama_tag",
    "vram_gb",
    "context_max",
    "output_max",
    "license",
    "capabilities",
    "notes",
}


def _row(**over: object) -> dict[str, object]:
    base: dict[str, object] = {
        "litellm_id": "qwen3-4b-myassistant-q4-latest",
        "ollama_tag": "qwen3-4b-myassistant-q4:latest",
        "publisher": "lab",
        "name": "qwen3-4b-myassistant",
        "variant": None,
        "quant": "Q4_K_M",
        "capabilities": ("tool_call", "json"),
        "base_model": "unsloth/Qwen3-4B",
        "dataset_sha256": "abc123",
        "lora_r": 16,
        "lora_alpha": 32,
        "use_dora": False,
        "n_train_rows": 42,
        "vram_gb": None,
        "context_max": 8192,
        "license_note": "lic",
    }
    base.update(over)
    return build_registry_row(**base)  # type: ignore[arg-type]


def test_row_has_exactly_the_models_columns() -> None:
    assert set(_row()) == _MODELS_COLUMNS


def test_row_records_provenance_in_notes_and_source_sha() -> None:
    row = _row()
    assert row["source_sha256"] == "abc123"
    assert "unsloth/Qwen3-4B" in row["notes"]  # type: ignore[operator]
    assert "LoRA r=16 alpha=32" in row["notes"]  # type: ignore[operator]
    assert "n_train_rows=42" in row["notes"]  # type: ignore[operator]
    assert "dataset_sha256=abc123" in row["notes"]  # type: ignore[operator]


def test_dora_flag_reflected_in_notes() -> None:
    assert "DoRA" in _row(use_dora=True)["notes"]  # type: ignore[operator]


def test_backend_and_capabilities_shape() -> None:
    row = _row()
    assert row["backend"] == "ollama-local"
    assert row["capabilities"] == ["tool_call", "json"]  # tuple → list for psycopg TEXT[]
