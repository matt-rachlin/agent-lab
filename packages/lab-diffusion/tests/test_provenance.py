"""Unit tests for lab.diffusion.provenance — C2PA + watermark stamping.

Pure-unit: no GPU, no DB, no network. Optional deps (c2pa-python, c2patool,
imwatermark) are forced absent via monkeypatch so the tests deterministically
exercise the flagged sidecar fallback + cert bootstrap regardless of what the
host happens to have installed. Cert generation uses the real ``cryptography``
backend (present in the lab venv).
"""

from __future__ import annotations

import json
import shutil
import stat
from pathlib import Path

import pytest
from lab.diffusion import provenance
from lab.diffusion.provenance import ensure_lab_cert, sign_asset, verify_asset


@pytest.fixture
def force_no_embed(monkeypatch: pytest.MonkeyPatch) -> None:
    """Make c2pa-python / c2patool / imwatermark all appear absent."""
    monkeypatch.setattr(provenance, "_load_module", lambda _name: None)
    monkeypatch.setattr(shutil, "which", lambda _name: None)


@pytest.fixture
def asset(tmp_path: Path) -> Path:
    path = tmp_path / "generated.png"
    path.write_bytes(b"\x89PNG\r\n\x1a\n-not-a-real-image-just-bytes")
    return path


# --- Cert bootstrap idempotency ----------------------------------------------
def test_ensure_lab_cert_creates_material(tmp_path: Path) -> None:
    cert_dir = tmp_path / "certs"
    cert = ensure_lab_cert(cert_dir)
    assert cert.created is True
    assert cert.method in {"cryptography", "openssl"}
    assert cert.cert_path.exists()
    assert cert.key_path.exists()
    # Directory 0700, private key 0600.
    assert stat.S_IMODE(cert_dir.stat().st_mode) == 0o700
    assert stat.S_IMODE(cert.key_path.stat().st_mode) == 0o600


def test_ensure_lab_cert_is_idempotent(tmp_path: Path) -> None:
    cert_dir = tmp_path / "certs"
    first = ensure_lab_cert(cert_dir)
    first_cert_bytes = first.cert_path.read_bytes()

    second = ensure_lab_cert(cert_dir)
    assert second.created is False
    assert second.method == "existing"
    assert second.cert_path == first.cert_path
    assert second.key_path == first.key_path
    # The existing material is untouched (not regenerated).
    assert second.cert_path.read_bytes() == first_cert_bytes


def test_ensure_lab_cert_honours_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    env_dir = tmp_path / "env-certs"
    monkeypatch.setenv("LAB_DIFFUSION_C2PA_DIR", str(env_dir))
    cert = ensure_lab_cert()
    assert cert.cert_path.parent == env_dir


# --- Sidecar fallback round-trip ---------------------------------------------
def test_sign_asset_sidecar_fallback(asset: Path, tmp_path: Path, force_no_embed: None) -> None:
    result = sign_asset(
        asset,
        generator_model="flux.1-schnell",
        prompt_hash="abc123",
        cert_dir=tmp_path / "certs",
    )
    assert result.c2pa_method == "sidecar"
    assert result.c2pa_embedded is False
    assert result.manifest_path is not None
    assert result.manifest_path.exists()
    assert result.manifest_path.name == "generated.png.c2pa.json"
    # imwatermark absent -> skipped-with-flag, never a silent skip.
    assert result.watermarked is False
    assert result.watermark_method == "skipped"
    assert result.signed is True

    payload = json.loads(result.manifest_path.read_text())
    assert payload["__lab_provenance__"] == "sidecar-fallback"
    assert payload["signed"] is True
    manifest = payload["manifest"]
    assert manifest["assertions"][1]["data"]["model"] == "flux.1-schnell"
    assert manifest["assertions"][1]["data"]["prompt_sha256"] == "abc123"
    assert manifest["assertions"][1]["data"]["ai_generated"] is True


def test_verify_asset_roundtrip_sidecar(asset: Path, tmp_path: Path, force_no_embed: None) -> None:
    cert_dir = tmp_path / "certs"
    sign_asset(asset, generator_model="qwen-image", prompt_hash="deadbeef", cert_dir=cert_dir)

    verified = verify_asset(asset, cert_dir=cert_dir)
    assert verified.method == "sidecar"
    assert verified.ai_generated is True
    assert verified.valid is True
    assert verified.manifest is not None


def test_verify_detects_tampered_sidecar_signature(
    asset: Path, tmp_path: Path, force_no_embed: None
) -> None:
    cert_dir = tmp_path / "certs"
    result = sign_asset(
        asset, generator_model="qwen-image", prompt_hash="deadbeef", cert_dir=cert_dir
    )
    assert result.manifest_path is not None

    # Tamper with the signed manifest without re-signing.
    payload = json.loads(result.manifest_path.read_text())
    payload["manifest"]["assertions"][1]["data"]["model"] = "spoofed-model"
    result.manifest_path.write_text(json.dumps(payload))

    verified = verify_asset(asset, cert_dir=cert_dir)
    # AI-generated declaration still parses, but the signature no longer matches.
    assert verified.ai_generated is True
    assert verified.valid is False


def test_verify_asset_no_provenance(asset: Path, tmp_path: Path, force_no_embed: None) -> None:
    verified = verify_asset(asset, cert_dir=tmp_path / "certs")
    assert verified.method == "none"
    assert verified.valid is False
    assert verified.ai_generated is False


def test_sign_asset_missing_file_raises(tmp_path: Path, force_no_embed: None) -> None:
    with pytest.raises(FileNotFoundError):
        sign_asset(
            tmp_path / "nope.png",
            generator_model="x",
            prompt_hash="y",
            cert_dir=tmp_path / "certs",
        )
