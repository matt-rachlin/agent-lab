"""Synchronize the on-disk diffusion registry into ``gen_models``.

The YAML files remain canonical.  This module maintains migration 022's
database mirror without importing any model runtime or loading model weights.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator, Sequence
from contextlib import contextmanager, suppress
from pathlib import Path
from typing import Any

import yaml
from lab.diffusion.registry import ModelEntry, Registry, RegistryError
from pydantic import ValidationError

_MAPPED_COLUMNS = (
    "id",
    "family",
    "modality",
    "params",
    "quant",
    "path",
    "vram_class",
    "license_id",
    "commercial_ok",
    "revenue_or_mau_gate",
    "output_rights",
    "derivative_inherits",
    "base_model",
    "jurisdiction_exclusions",
    "provenance_source",
    "format",
    "scanned",
    "provenance_reviewed",
    "internal_only",
)
_BOOLEAN_COLUMNS = frozenset(
    {"derivative_inherits", "scanned", "provenance_reviewed", "internal_only"}
)


def _load_entries(registry_dir: Path) -> list[ModelEntry]:
    if not registry_dir.is_dir():
        raise RegistryError(f"models dir not found: {registry_dir}")

    paths = sorted(
        (*registry_dir.glob("*.yaml"), *registry_dir.glob("*.yml")),
        key=lambda path: path.name,
    )
    entries: list[ModelEntry] = []
    for path in paths:
        try:
            raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        except (OSError, yaml.YAMLError) as exc:
            raise RegistryError(f"{path}: invalid YAML ({exc})") from exc
        if not isinstance(raw, dict):
            raise RegistryError(f"{path}: expected a mapping, got {type(raw).__name__}")
        try:
            entries.append(ModelEntry.model_validate(raw))
        except ValidationError as exc:
            raise RegistryError(f"{path}: invalid model entry ({exc})") from exc

    # Reuse the registry's duplicate-id validation before touching the database.
    return Registry(entries).all()


def _commercial_text(value: bool | str) -> str:
    if value is True:
        return "true"
    if value is False:
        return "false"
    if value == "conditional":
        return value
    raise ValueError(f"unsupported commercial_ok value: {value!r}")


def _entry_values(entry: ModelEntry, *, dialect: str) -> tuple[Any, ...]:
    jurisdictions: list[str] | str = list(entry.jurisdiction_exclusions)
    if dialect == "sqlite":
        jurisdictions = json.dumps(jurisdictions, separators=(",", ":"))
    return (
        entry.id,
        entry.family,
        entry.modality,
        entry.params,
        entry.quant,
        entry.path,
        entry.vram_class,
        entry.license_id,
        _commercial_text(entry.commercial_ok),
        entry.revenue_or_mau_gate,
        entry.output_rights,
        entry.derivative_inherits,
        entry.base_model,
        jurisdictions,
        str(entry.provenance_source),
        entry.format,
        entry.scanned,
        entry.provenance_reviewed,
        entry.internal_only,
    )


def _canonical_row(row: Sequence[Any]) -> tuple[Any, ...]:
    canonical = list(row)
    for index, column in enumerate(_MAPPED_COLUMNS):
        if column in _BOOLEAN_COLUMNS:
            canonical[index] = bool(canonical[index])
        elif column == "jurisdiction_exclusions":
            value = canonical[index]
            if isinstance(value, str):
                with suppress(json.JSONDecodeError):
                    value = json.loads(value)
            canonical[index] = list(value) if isinstance(value, (list, tuple)) else value
    return tuple(canonical)


def _sqlite_path(url: str) -> str:
    if url in {"sqlite://", "sqlite:///:memory:"}:
        return ":memory:"
    prefix = "sqlite:///"
    if not url.startswith(prefix):
        raise ValueError(f"unsupported SQLite URL: {url!r}")
    return url[len(prefix) :].split("?", 1)[0]


@contextmanager
def _db_connection(db_url_or_engine: Any) -> Iterator[tuple[Any, str]]:
    """Yield a DB-API connection and dialect for a URL or SQLAlchemy engine."""
    owned = True
    if isinstance(db_url_or_engine, sqlite3.Connection):
        connection = db_url_or_engine
        dialect = "sqlite"
        owned = False
    elif isinstance(db_url_or_engine, str):
        if db_url_or_engine.startswith("sqlite:"):
            connection = sqlite3.connect(_sqlite_path(db_url_or_engine))
            dialect = "sqlite"
        else:
            import psycopg

            connection = psycopg.connect(db_url_or_engine)  # type: ignore[assignment]
            dialect = "postgresql"
    elif hasattr(db_url_or_engine, "raw_connection"):
        connection = db_url_or_engine.raw_connection()
        dialect = str(getattr(getattr(db_url_or_engine, "dialect", None), "name", ""))
        if dialect not in {"sqlite", "postgresql"}:
            connection.close()
            raise ValueError(f"unsupported database dialect: {dialect or 'unknown'}")
    else:
        raise TypeError("db_url_or_engine must be a database URL or SQLAlchemy Engine")

    try:
        yield connection, dialect
        connection.commit()
    except BaseException:
        connection.rollback()
        raise
    finally:
        if owned:
            connection.close()


def sync_registry(db_url_or_engine: Any, registry_dir: str | Path) -> tuple[int, int, int, int]:
    """Upsert registry YAMLs into ``gen_models`` and delete stale rows.

    Returns ``(inserted, updated, deleted, unchanged)``.  All comparisons,
    upserts, and deletions run in one transaction.  Updates name only columns
    sourced from YAML (plus ``updated_at``), preserving any other table columns.
    """
    entries = _load_entries(Path(registry_dir))

    with _db_connection(db_url_or_engine) as (connection, dialect):
        placeholder = "?" if dialect == "sqlite" else "%s"
        cursor = connection.cursor()
        try:
            cursor.execute(f"SELECT {', '.join(_MAPPED_COLUMNS)} FROM gen_models")
            existing = {row[0]: _canonical_row(row) for row in cursor.fetchall()}

            bound_values = {entry.id: _entry_values(entry, dialect=dialect) for entry in entries}
            desired = {
                model_id: _canonical_row(values) for model_id, values in bound_values.items()
            }
            inserted = len(desired.keys() - existing.keys())
            updated = sum(
                existing[model_id] != values
                for model_id, values in desired.items()
                if model_id in existing
            )
            unchanged = len(desired) - inserted - updated

            update_columns = _MAPPED_COLUMNS[1:]
            assignments = ", ".join(f"{column} = excluded.{column}" for column in update_columns)
            values_sql = ", ".join([placeholder] * len(_MAPPED_COLUMNS))
            upsert_sql = f"""
                INSERT INTO gen_models ({", ".join(_MAPPED_COLUMNS)})
                VALUES ({values_sql})
                ON CONFLICT (id) DO UPDATE SET
                    {assignments}, updated_at = CURRENT_TIMESTAMP
            """
            for model_id, values in desired.items():
                if model_id not in existing or existing[model_id] != values:
                    cursor.execute(upsert_sql, bound_values[model_id])

            if desired:
                key_placeholders = ", ".join([placeholder] * len(desired))
                cursor.execute(
                    f"DELETE FROM gen_models WHERE id NOT IN ({key_placeholders})",
                    tuple(desired),
                )
            else:
                cursor.execute("DELETE FROM gen_models")
            deleted = max(cursor.rowcount, 0)
        finally:
            cursor.close()

    return inserted, updated, deleted, unchanged


__all__ = ["sync_registry"]
