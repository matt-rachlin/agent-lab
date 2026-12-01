"""CPU-only tests for LoRA registry-entry emission + ADR-074 inheritance."""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest
import yaml
from lab.diffusion.registry import (
    ModelEntry,
    ProvenanceSource,
    Registry,
    RegistryError,
    effective_license,
)
from lab.diffusion.training.registry_entry import (
    LoraProvenance,
    build_lora_entry,
    emit_lora_entry_yaml,
    sha256_file,
)


def _commercial_base() -> ModelEntry:
    return ModelEntry(
        id="z-base",
        family="z-image",
        params="6B",
        quant="fp8",
        path="Tongyi-MAI/Z-Image-Turbo",
        vram_class="fp8-8gb",
        license_id="Apache-2.0",
        commercial_ok=True,
        output_rights="full-commercial",
        derivative_inherits=True,
        provenance_source=ProvenanceSource.HF_CANONICAL,
        format="safetensors",
        scanned=True,
        provenance_reviewed=True,
    )


def _nc_base() -> ModelEntry:
    return ModelEntry(
        id="flux-nc",
        family="flux",
        params="12B",
        quant="svdq-int4",
        path="black-forest-labs/FLUX.1-dev",
        vram_class="int4-9gb",
        license_id="FLUX.1-dev-NC",
        commercial_ok=False,
        output_rights="non-commercial",
        derivative_inherits=True,
        provenance_source=ProvenanceSource.HF_CANONICAL,
        format="safetensors",
        internal_only=True,
    )


def _reg() -> Registry:
    return Registry([_commercial_base(), _nc_base()])


def _fake_weights(tmp_path: Path) -> Path:
    p = tmp_path / "adapter.safetensors"
    p.write_bytes(b"fake-safetensors-bytes")
    return p


def test_sha256_file_matches_hashlib(tmp_path: Path) -> None:
    p = tmp_path / "w.safetensors"
    p.write_bytes(b"hello world")
    assert sha256_file(p) == hashlib.sha256(b"hello world").hexdigest()


def test_lora_on_nc_base_inherits_noncommercial(tmp_path: Path) -> None:
    reg = _reg()
    entry = build_lora_entry(
        lora_id="mychar-flux",
        base_model_id="flux-nc",
        safetensors_path=_fake_weights(tmp_path),
        registry=reg,
    )
    assert entry.base_model == "flux-nc"
    assert entry.commercial_ok is False
    assert entry.internal_only is True  # inherited from the NC base
    # And the registry re-derives the AND at read time → non-commercial, full stop.
    full = Registry([_commercial_base(), _nc_base(), entry])
    resolved = full.resolve_effective_license("mychar-flux")
    assert resolved.commercial_ok is False
    assert resolved.source == "inherited"


def test_lora_on_commercial_base_stays_commercial(tmp_path: Path) -> None:
    reg = _reg()
    entry = build_lora_entry(
        lora_id="mystyle-z",
        base_model_id="z-base",
        safetensors_path=_fake_weights(tmp_path),
        registry=reg,
    )
    assert entry.commercial_ok is True
    full = Registry([_commercial_base(), _nc_base(), entry])
    assert full.resolve_effective_license("mystyle-z").commercial_ok is True


def test_missing_base_raises(tmp_path: Path) -> None:
    with pytest.raises(RegistryError, match="not in registry"):
        build_lora_entry(
            lora_id="x",
            base_model_id="does-not-exist",
            safetensors_path=_fake_weights(tmp_path),
            registry=_reg(),
        )


def test_data_path_rejected() -> None:
    with pytest.raises(RegistryError, match="/data RAID0"):
        build_lora_entry(
            lora_id="x",
            base_model_id="z-base",
            safetensors_path=Path("/data") / "lab" / "adapter.safetensors",
            registry=_reg(),
            verify_sha=False,
        )


def test_missing_weights_file_raises(tmp_path: Path) -> None:
    with pytest.raises(RegistryError, match="safetensors not found"):
        build_lora_entry(
            lora_id="x",
            base_model_id="z-base",
            safetensors_path=tmp_path / "absent.safetensors",
            registry=_reg(),
        )


def test_emit_yaml_validates_and_reloads(tmp_path: Path) -> None:
    reg = _reg()
    weights = _fake_weights(tmp_path)
    entry = build_lora_entry(
        lora_id="mychar-flux",
        base_model_id="flux-nc",
        safetensors_path=weights,
        registry=reg,
    )
    out = tmp_path / "mychar-flux.yaml"
    emit_lora_entry_yaml(
        entry,
        out,
        safetensors_path=weights,
        provenance=LoraProvenance(
            ai_toolkit_commit="abc1234",
            dataset_sha256="deadbeef",
            n_train_images=12,
            steps=1800,
            trigger_word="mychar",
            exp_slug="EXP-083-LORA-12GB-FEASIBILITY",
        ),
    )
    text = out.read_text(encoding="utf-8")
    # Header carries the audit provenance + the trained-adapter sha.
    assert sha256_file(weights) in text
    assert "base_model: flux-nc" in text
    assert "EXP-083-LORA-12GB-FEASIBILITY" in text
    # The body (comments stripped by the YAML parser) round-trips into a valid entry.
    reloaded = ModelEntry.model_validate(yaml.safe_load(text))
    assert reloaded.id == "mychar-flux"
    assert reloaded.base_model == "flux-nc"
    assert reloaded.format == "safetensors"
    # Effective license through the base is still non-commercial.
    assert effective_license(reloaded, _nc_base()).commercial_ok is False
