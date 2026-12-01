"""Compatibility wrapper for the lab-wide ADR-074 model registry.

The policy and data types live in :mod:`lab.platform.model_registry`.  This
module keeps the diffusion package's historical import path and supplies only
its package-local default YAML directory.
"""

from __future__ import annotations

from pathlib import Path

from lab.platform.model_registry import (
    LOADABLE_FORMATS,
    PICKLE_FORMATS,
    PICKLE_WEIGHT_SUFFIXES,
    EffectiveLicense,
    ModelEntry,
    ProvenanceSource,
    Registry,
    RegistryError,
    effective_license,
)
from lab.platform.model_registry import (
    load_registry as _load_registry,
)

DEFAULT_MODELS_DIR = Path(__file__).resolve().parent / "models"


def load_registry(models_dir: Path | None = None) -> Registry:
    """Load diffusion entries from their historical package-local directory."""
    return _load_registry(models_dir or DEFAULT_MODELS_DIR)


def load(model_id: str, *, models_dir: Path | None = None) -> ModelEntry:
    """Return one diffusion entry after every shared registry gate passes."""
    return load_registry(models_dir).load(model_id)


__all__ = [
    "DEFAULT_MODELS_DIR",
    "LOADABLE_FORMATS",
    "PICKLE_FORMATS",
    "PICKLE_WEIGHT_SUFFIXES",
    "EffectiveLicense",
    "ModelEntry",
    "ProvenanceSource",
    "Registry",
    "RegistryError",
    "effective_license",
    "load",
    "load_registry",
]
