"""Pipeline-recipe tests — pure helpers + the CPU upscale fallback (PIL only)."""

from __future__ import annotations

from pathlib import Path

import pytest
from lab.diffusion.artifacts import ArtifactStore
from lab.diffusion.pipelines import controlled_t2i, cutout, upscale


# ── ControlNet-Union index mapping ───────────────────────────────────────────
def test_control_union_index_known_conditions() -> None:
    assert controlled_t2i.control_union_index("canny") == 3
    assert controlled_t2i.control_union_index("depth") == 1
    assert controlled_t2i.control_union_index("OpenPose") == 0  # case-insensitive
    assert controlled_t2i.control_union_index("pose") == 0


def test_control_union_index_unknown_raises() -> None:
    with pytest.raises(KeyError):
        controlled_t2i.control_union_index("not-a-condition")


# ── upscale: persist the sidecar SR result (method carried through) ───────────
def test_upscale_persists_sidecar_result(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    from PIL import Image

    upscaled = Image.new("RGB", (32, 32), (10, 20, 30))
    monkeypatch.setattr(upscale, "_upscale_via_sidecar", lambda *_: (upscaled, "realesrgan-x4plus"))

    src = tmp_path / "in.png"
    Image.new("RGB", (16, 16), (200, 100, 50)).save(src)
    store = ArtifactStore(root=tmp_path / "store")
    result = upscale.upscale_image(src, scale=2, store=store, cert_dir=str(tmp_path / "cert"))
    assert result.method == "realesrgan-x4plus"
    assert (result.width, result.height) == (32, 32)
    assert result.sha256 is not None


# ── upscale: PIL-Lanczos fallback when the sidecar is unreachable ─────────────
def test_upscale_pil_lanczos_fallback(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(upscale, "_upscale_via_sidecar", lambda *_: (None, ""))
    from PIL import Image

    src = tmp_path / "in.png"
    Image.new("RGB", (16, 16), (200, 100, 50)).save(src)
    store = ArtifactStore(root=tmp_path / "store")
    result = upscale.upscale_image(src, scale=2, store=store, cert_dir=str(tmp_path / "cert"))
    assert result.method == "pil-lanczos"
    assert (result.width, result.height) == (32, 32)
    assert result.sha256 is not None
    path = store.path_for(result.sha256, "image", "png")
    assert path.exists()


# ── upscale: a dead socket degrades to (None, "") — the real client, no GPU ───
def test_upscale_via_sidecar_dead_socket_returns_none(tmp_path: Path) -> None:
    from lab.vision.client import VisionClient
    from PIL import Image

    src = tmp_path / "in.png"
    Image.new("RGB", (16, 16), (1, 2, 3)).save(src)
    client = VisionClient(socket_path=tmp_path / "nonexistent.sock")
    image, method = upscale._upscale_via_sidecar(src, 2, client)
    assert image is None
    assert method == ""


# ── cutout: persist the sidecar matte (alpha_mean carried through) ────────────
def test_cutout_persists_sidecar_result(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    from PIL import Image

    cut = Image.new("RGBA", (8, 8), (0, 0, 0, 128))
    monkeypatch.setattr(
        cutout, "_cutout_via_sidecar", lambda *_: (cut, "birefnet-dynamic", 0.5, "")
    )

    src = tmp_path / "in.png"
    Image.new("RGB", (8, 8), (0, 0, 0)).save(src)
    result = cutout.cutout_image(
        src, store=ArtifactStore(root=tmp_path / "store"), cert_dir=str(tmp_path / "cert")
    )
    assert result.method == "birefnet-dynamic"
    assert result.alpha_mean == 0.5
    assert result.sha256 is not None


# ── cutout: flagged opaque passthrough when the sidecar is unreachable ────────
def test_cutout_unavailable_passthrough(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(cutout, "_cutout_via_sidecar", lambda *_: (None, "", 1.0, ""))
    from PIL import Image

    src = tmp_path / "in.png"
    Image.new("RGB", (8, 8), (0, 0, 0)).save(src)
    result = cutout.cutout_image(
        src, store=ArtifactStore(root=tmp_path / "store"), cert_dir=str(tmp_path / "cert")
    )
    assert result.method == "unavailable"
    assert result.alpha_mean == 1.0
    assert result.sha256 is not None  # a flagged artifact IS produced (passthrough)
    assert "passthrough" in result.detail
