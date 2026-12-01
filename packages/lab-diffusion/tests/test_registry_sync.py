"""Database-isolated tests for the diffusion registry mirror."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

import yaml
from lab.diffusion.registry_sync import sync_registry


def _create_db(path: Path) -> str:
    with sqlite3.connect(path) as connection:
        connection.execute(
            """
            CREATE TABLE gen_models (
                id TEXT PRIMARY KEY,
                family TEXT NOT NULL,
                modality TEXT NOT NULL DEFAULT 'image',
                params TEXT,
                quant TEXT,
                path TEXT NOT NULL,
                vram_class TEXT,
                license_id TEXT NOT NULL,
                commercial_ok TEXT NOT NULL,
                revenue_or_mau_gate TEXT,
                output_rights TEXT NOT NULL,
                derivative_inherits BOOLEAN NOT NULL DEFAULT TRUE,
                base_model TEXT,
                jurisdiction_exclusions TEXT NOT NULL DEFAULT '[]',
                provenance_source TEXT NOT NULL,
                format TEXT NOT NULL,
                scanned BOOLEAN NOT NULL DEFAULT FALSE,
                provenance_reviewed BOOLEAN NOT NULL DEFAULT FALSE,
                internal_only BOOLEAN NOT NULL DEFAULT FALSE,
                updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                local_note TEXT
            )
            """
        )
    return f"sqlite:///{path}"


def _write_model(
    directory: Path,
    model_id: str,
    *,
    commercial_ok: bool | str = True,
    family: str = "test-family",
    suffix: str = ".yaml",
) -> Path:
    data: dict[str, Any] = {
        "id": model_id,
        "family": family,
        "modality": "image",
        "params": "1B",
        "quant": "fp16",
        "path": f"test-org/{model_id}",
        "vram_class": "test",
        "license_id": "Apache-2.0",
        "commercial_ok": commercial_ok,
        "revenue_or_mau_gate": None,
        "output_rights": "user-owned",
        "derivative_inherits": True,
        "jurisdiction_exclusions": [],
        "provenance_source": "hf-canonical",
        "format": "safetensors",
        "scanned": True,
        "provenance_reviewed": True,
        "internal_only": False,
    }
    path = directory / f"{model_id}{suffix}"
    path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
    return path


def test_upsert_commercial_mapping_and_idempotency(tmp_path: Path) -> None:
    db_url = _create_db(tmp_path / "registry.db")
    registry_dir = tmp_path / "models"
    registry_dir.mkdir()
    _write_model(registry_dir, "yes", commercial_ok=True)
    _write_model(registry_dir, "no", commercial_ok=False)
    _write_model(registry_dir, "gated", commercial_ok="conditional", suffix=".yml")

    assert sync_registry(db_url, registry_dir) == (3, 0, 0, 0)
    with sqlite3.connect(tmp_path / "registry.db") as connection:
        rows = connection.execute("SELECT id, commercial_ok FROM gen_models ORDER BY id").fetchall()
    assert rows == [("gated", "conditional"), ("no", "false"), ("yes", "true")]

    assert sync_registry(db_url, registry_dir) == (0, 0, 0, 3)


def test_update_preserves_unmapped_columns(tmp_path: Path) -> None:
    db_path = tmp_path / "registry.db"
    db_url = _create_db(db_path)
    registry_dir = tmp_path / "models"
    registry_dir.mkdir()
    model_path = _write_model(registry_dir, "changing")
    assert sync_registry(db_url, registry_dir) == (1, 0, 0, 0)

    with sqlite3.connect(db_path) as connection:
        connection.execute("UPDATE gen_models SET local_note = 'keep me' WHERE id = 'changing'")
    _write_model(registry_dir, "changing", family="new-family")

    assert sync_registry(db_url, registry_dir) == (0, 1, 0, 0)
    with sqlite3.connect(db_path) as connection:
        row = connection.execute(
            "SELECT family, local_note FROM gen_models WHERE id = 'changing'"
        ).fetchone()
    assert row == ("new-family", "keep me")
    assert model_path.exists()


def test_deletes_orphaned_rows(tmp_path: Path) -> None:
    db_path = tmp_path / "registry.db"
    db_url = _create_db(db_path)
    registry_dir = tmp_path / "models"
    registry_dir.mkdir()
    _write_model(registry_dir, "kept")
    orphan_path = _write_model(registry_dir, "orphan")
    assert sync_registry(db_url, registry_dir) == (2, 0, 0, 0)

    orphan_path.unlink()
    assert sync_registry(db_url, registry_dir) == (0, 0, 1, 1)
    with sqlite3.connect(db_path) as connection:
        ids = connection.execute("SELECT id FROM gen_models ORDER BY id").fetchall()
    assert ids == [("kept",)]
