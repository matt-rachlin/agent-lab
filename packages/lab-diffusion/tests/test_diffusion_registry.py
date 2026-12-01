"""Registry tests: YAML discovery, license/intent gating, safe-container format
gate, derivative inheritance, and disk routing (ADR-074)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from lab.diffusion.registry import (
    LOADABLE_FORMATS,
    PICKLE_FORMATS,
    ModelEntry,
    ProvenanceSource,
    Registry,
    RegistryError,
    effective_license,
    load_registry,
)
from lab.diffusion.request import Intent
from pydantic import ValidationError


def _entry_kwargs(**overrides: Any) -> dict[str, Any]:
    """A complete, valid ModelEntry kwarg set; override per test."""
    base: dict[str, Any] = {
        "id": "test-model",
        "family": "test",
        "params": "1B",
        "quant": "fp16",
        "path": "org/test-model",
        "vram_class": "12gb-native",
        "license_id": "Apache-2.0",
        "commercial_ok": True,
        "output_rights": "full-commercial",
        "provenance_source": ProvenanceSource.HF_CANONICAL,
        "format": "safetensors",
        "scanned": True,
        "provenance_reviewed": True,
    }
    base.update(overrides)
    return base


def _entry(**overrides: Any) -> ModelEntry:
    return ModelEntry.model_validate(_entry_kwargs(**overrides))


# ── YAML discovery ────────────────────────────────────────────────────────────
def test_seed_registry_loads() -> None:
    reg = load_registry()
    assert len(reg) >= 4
    for expected in ("sdxl-base", "z-image-turbo", "flux1-schnell-int4", "flux1-dev-int4"):
        assert expected in reg


def test_discovery_is_directory_based(tmp_path: Path) -> None:
    (tmp_path / "a.yaml").write_text(
        "\n".join(
            [
                "id: a",
                "family: t",
                "params: 1B",
                "quant: fp16",
                "path: org/a",
                "vram_class: x",
                "license_id: Apache-2.0",
                "commercial_ok: true",
                "output_rights: full",
                "provenance_source: hf-canonical",
                "format: safetensors",
            ]
        ),
        encoding="utf-8",
    )
    reg = load_registry(tmp_path)
    assert len(reg) == 1
    assert "a" in reg


def test_missing_license_field_is_invalid(tmp_path: Path) -> None:
    # No license_id → invalid entry → load raises (ADR-074 rule 1).
    (tmp_path / "bad.yaml").write_text(
        "id: bad\nfamily: t\nparams: 1B\nquant: fp16\npath: org/bad\n"
        "vram_class: x\ncommercial_ok: true\noutput_rights: full\n"
        "provenance_source: hf-canonical\nformat: safetensors\n",
        encoding="utf-8",
    )
    with pytest.raises(RegistryError):
        load_registry(tmp_path)


# ── license gating ────────────────────────────────────────────────────────────
def test_unknown_license_cannot_be_commercial() -> None:
    with pytest.raises(ValidationError):
        _entry(license_id="unknown", commercial_ok=True)
    # unknown + not-commercial is fine
    e = _entry(license_id="unknown", commercial_ok=False)
    assert e.commercial_ok is False


def test_agent_selectable_commercial_excludes_internal_and_noncommercial() -> None:
    reg = load_registry()
    pool = reg.agent_selectable(Intent.COMMERCIAL)
    ids = {e.id for e in pool}
    assert "z-image-turbo" in ids
    assert "sdxl-base" in ids
    assert "flux1-schnell-int4" in ids
    # flux1-dev is internal_only + non-commercial → excluded from commercial pool
    assert "flux1-dev-int4" not in ids
    assert all(e.commercial_ok is True and not e.internal_only for e in pool)


def test_agent_selectable_internal_includes_all_loadable() -> None:
    reg = load_registry()
    internal = reg.agent_selectable(Intent.INTERNAL)
    ids = {e.id for e in internal}
    assert "flux1-dev-int4" in ids
    assert len(internal) >= len(reg.agent_selectable(Intent.COMMERCIAL))


# ── safe-container / pickle gate (ADR-074 rule 2) ─────────────────────────────
@pytest.mark.parametrize("fmt", sorted(PICKLE_FORMATS))
def test_pickle_formats_refused(fmt: str) -> None:
    """Every pickle-class format is refused — the by-design RCE surface stays out."""
    e = _entry(format=fmt)
    assert not e.is_loadable
    with pytest.raises(RegistryError):
        e.ensure_loadable()
    assert "pickle-class" in (e.loadable_reason() or "")


def test_unknown_format_refused() -> None:
    """A format outside LOADABLE_FORMATS is refused (allow-list, not deny-list)."""
    e = _entry(format="onnx")
    assert not e.is_loadable
    with pytest.raises(RegistryError):
        e.ensure_loadable()


def test_safetensors_loadable() -> None:
    assert _entry(format="safetensors").is_loadable


def test_gguf_loadable_after_adr074_amendment() -> None:
    """GGUF is a safe container (header + tensor blobs, no opcode stream).

    Admitted by the ADR-074 amendment of 2026-07-15; a gguf entry naming its file
    and clearing the other rules loads.
    """
    e = _entry(format="gguf", gguf_file="flux1-dev-Q5_K_S.gguf")
    assert e.is_loadable
    e.ensure_loadable()  # must not raise


def test_loadable_formats_are_exactly_the_safe_containers() -> None:
    """The gate is an allow-list of safe containers and pickle is not in it.

    Pins the amendment's scope: widening LOADABLE_FORMATS again is an ADR
    decision, so this test is the tripwire that a data/code change must not move
    silently.
    """
    assert set(LOADABLE_FORMATS) == {"safetensors", "gguf"}
    assert not (LOADABLE_FORMATS & PICKLE_FORMATS)


def test_gguf_entry_without_file_is_invalid() -> None:
    """A GGUF repo ships many quants — an entry that names none is ambiguous."""
    with pytest.raises(ValidationError, match="requires gguf_file"):
        _entry(format="gguf")


def test_community_unverified_requires_scan_and_review() -> None:
    unreviewed = _entry(
        provenance_source=ProvenanceSource.COMMUNITY_UNVERIFIED,
        scanned=False,
        provenance_reviewed=False,
    )
    assert not unreviewed.is_loadable
    reviewed = _entry(
        provenance_source=ProvenanceSource.COMMUNITY_UNVERIFIED,
        scanned=True,
        provenance_reviewed=True,
    )
    assert reviewed.is_loadable


# ── disk routing ──────────────────────────────────────────────────────────────
def test_data_path_rejected() -> None:
    with pytest.raises(ValidationError):
        _entry(path="/data/lab/models/x")
    # a /home absolute path is fine
    assert _entry(path="/home/user/.cache/huggingface/x").path.startswith("/home")


# ── derivative inheritance ────────────────────────────────────────────────────
def test_flux_dev_lora_is_noncommercial_regardless_of_declared() -> None:
    base = _entry(
        id="flux-dev",
        license_id="FLUX.1-dev-Non-Commercial-v2.0",
        commercial_ok=False,
        internal_only=True,
        output_rights="outputs-usable",
    )
    # a LoRA author lies and declares commercial_ok=True
    lora = _entry(
        id="flux-dev-lora",
        base_model="flux-dev",
        license_id="MIT",  # author-claimed
        commercial_ok=True,  # author-claimed
        internal_only=False,
    )
    eff = effective_license(lora, base)
    assert eff.commercial_ok is False  # inheritance forces non-commercial
    assert eff.internal_only is True
    assert eff.source == "inherited"
    assert eff.license_id == base.license_id


def test_no_base_uses_own_license() -> None:
    e = _entry(id="solo", commercial_ok=True)
    eff = effective_license(e, None)
    assert eff.source == "own"
    assert eff.commercial_ok is True


def test_registry_resolves_effective_license_via_base_link() -> None:
    base = _entry(id="b", commercial_ok=False, internal_only=True)
    deriv = _entry(id="d", base_model="b", commercial_ok=True)
    reg = Registry([base, deriv])
    eff = reg.resolve_effective_license("d")
    assert eff.commercial_ok is False
    assert eff.source == "inherited"


def test_duplicate_ids_rejected() -> None:
    with pytest.raises(RegistryError):
        Registry([_entry(id="dup"), _entry(id="dup")])


# ── the shipped video entries must be pinned + name their weight ─────────────
# These four floated on `main` until 2026-07-15, which REQUIRES network: the /home
# diffusion cache stores each snapshot under its SHA with no refs/main, so an
# offline load of an unpinned entry fails outright. The SHAs are owned by
# scripts/diffusion_download.py's PINNED_REVISIONS (it is what fetched the bytes);
# this test pins the *invariant*, and cross-checks the two sources agree rather
# than duplicating the SHA literals here.
def test_shipped_video_entries_are_revision_pinned() -> None:
    reg = load_registry()
    for model_id in ("wan22-ti2v-5b", "wan21-1.3b", "vace-1.3b", "ltx-video-2b"):
        entry = reg.get(model_id)
        revision = (entry.revision or "").strip()
        assert len(revision) == 40, (
            f"{model_id} must carry a 40-char commit SHA in `revision:` — an "
            "unpinned entry needs network and cannot load offline"
        )
        assert revision != "main", f"{model_id}: `main` is a float, not a pin"


def test_video_entry_revisions_match_the_downloader_pins() -> None:
    """The registry and the downloader must not drift: one SHA per repo."""
    import re
    from pathlib import Path

    src = Path(__file__).resolve().parents[3] / "scripts" / "diffusion_download.py"
    block = re.search(r"PINNED_REVISIONS: dict\[str, str\] = \{(.*?)\n\}", src.read_text(), re.S)
    assert block is not None, "PINNED_REVISIONS block not found in diffusion_download.py"
    pins = dict(re.findall(r'"([^"]+)":\s*"([0-9a-f]{40})"', block.group(1)))

    reg = load_registry()
    for model_id in ("wan22-ti2v-5b", "wan21-1.3b", "vace-1.3b", "ltx-video-2b", "chatterbox"):
        entry = reg.get(model_id)
        assert entry.revision == pins[entry.path], (
            f"{model_id}: registry revision {entry.revision} != downloader pin "
            f"{pins.get(entry.path)} for {entry.path}"
        )


def test_ltx_names_its_single_file_out_of_a_multi_checkpoint_repo() -> None:
    """Lightricks/LTX-Video ships every release side by side — the repo id alone
    does not identify the weight (the same reason `gguf_file` exists)."""
    entry = load_registry().get("ltx-video-2b")
    assert entry.single_file == "ltxv-2b-0.9.8-distilled.safetensors"


def test_single_file_defaults_to_none_for_normal_diffusers_layouts() -> None:
    assert load_registry().get("wan22-ti2v-5b").single_file is None
    assert _entry().single_file is None
