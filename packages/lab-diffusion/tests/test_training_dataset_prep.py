"""CPU-only tests for the LoRA dataset-prep pass (fake PIL images, tmp dirs)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from lab.diffusion.training.dataset_prep import (
    Captioner,
    ResizePolicy,
    prepare_dataset,
)

PIL = pytest.importorskip("PIL")
from PIL import Image, ImageDraw  # noqa: E402


def _boxed(path: Path, box: tuple[int, int, int, int], size: tuple[int, int] = (256, 256)) -> None:
    """Black canvas with a white rectangle — position-dependent perceptual hash."""
    img = Image.new("RGB", size, (0, 0, 0))
    ImageDraw.Draw(img).rectangle(box, fill=(255, 255, 255))
    img.save(path, format="PNG")


def _const_captioner(text: str = "a plain caption") -> Captioner:
    def _cap(image_path: Path) -> str:
        return text

    return _cap


def test_captioner_protocol_accepts_plain_callable() -> None:
    assert isinstance(_const_captioner(), Captioner)


def test_exact_duplicate_dropped(tmp_path: Path) -> None:
    src = tmp_path / "in"
    src.mkdir()
    raw = src / "a.png"
    _boxed(raw, (10, 10, 100, 100))
    # Byte-identical copy → exact-dedupe drop.
    (src / "b.png").write_bytes(raw.read_bytes())

    out = tmp_path / "out"
    manifest = prepare_dataset(src, out, captioner=_const_captioner(), near_dup_threshold=0)
    assert manifest.kept == 1
    assert len(manifest.dropped_exact) == 1


def test_near_duplicate_dropped(tmp_path: Path) -> None:
    src = tmp_path / "in"
    src.mkdir()
    # Same layout at two canvas sizes → distinct bytes (no exact dup) but
    # near-identical average-hash → near-dup drop.
    _boxed(src / "a.png", (60, 60, 190, 190), size=(256, 256))
    _boxed(src / "b.png", (68, 68, 210, 210), size=(280, 280))
    out = tmp_path / "out"
    manifest = prepare_dataset(src, out, captioner=_const_captioner(), near_dup_threshold=6)
    assert manifest.kept == 1
    assert len(manifest.dropped_near) == 1


def test_distinct_images_all_kept(tmp_path: Path) -> None:
    src = tmp_path / "in"
    src.mkdir()
    _boxed(src / "tl.png", (5, 5, 60, 60))  # top-left
    _boxed(src / "br.png", (196, 196, 251, 251))  # bottom-right
    _boxed(src / "mid.png", (100, 100, 156, 156))  # center
    out = tmp_path / "out"
    manifest = prepare_dataset(src, out, captioner=_const_captioner(), near_dup_threshold=4)
    assert manifest.kept == 3
    assert not manifest.dropped_near


def test_resize_downscales_longest_side_no_upscale(tmp_path: Path) -> None:
    src = tmp_path / "in"
    src.mkdir()
    _boxed(src / "big.png", (10, 10, 500, 500), size=(2000, 1000))
    _boxed(src / "small.png", (10, 10, 100, 100), size=(400, 300))
    out = tmp_path / "out"
    policy = ResizePolicy(target_resolution=1024, allow_upscale=False)
    manifest = prepare_dataset(
        src, out, captioner=_const_captioner(), resize=policy, near_dup_threshold=0
    )
    by_stem = {it.source_path.stem: it for it in manifest.items}
    # 2000x1000 → longest side clamped to 1024 → 1024x512.
    assert (by_stem["big"].width, by_stem["big"].height) == (1024, 512)
    # 400x300 stays as-is (upscaling disabled).
    assert (by_stem["small"].width, by_stem["small"].height) == (400, 300)


def test_caption_sidecar_written_with_trigger_and_tags(tmp_path: Path) -> None:
    src = tmp_path / "in"
    src.mkdir()
    _boxed(src / "x.png", (10, 10, 100, 100))
    out = tmp_path / "out"
    manifest = prepare_dataset(
        src,
        out,
        captioner=_const_captioner("a knight in armor"),
        trigger_word="mychar",
        tag_hints=["fantasy", "digital art"],
    )
    item = manifest.items[0]
    assert item.caption_path.exists()
    body = item.caption_path.read_text(encoding="utf-8").strip()
    assert body.startswith("mychar,")
    assert "a knight in armor" in body
    assert body.endswith("fantasy, digital art")


def test_recaption_false_copies_existing_sidecar(tmp_path: Path) -> None:
    src = tmp_path / "in"
    src.mkdir()
    _boxed(src / "x.png", (10, 10, 100, 100))
    (src / "x.txt").write_text("human written caption\n", encoding="utf-8")
    out = tmp_path / "out"
    manifest = prepare_dataset(src, out, captioner=None, recaption=False)
    assert manifest.items[0].caption == "human written caption"


def test_manifest_to_json_roundtrips(tmp_path: Path) -> None:
    src = tmp_path / "in"
    src.mkdir()
    _boxed(src / "x.png", (10, 10, 100, 100))
    out = tmp_path / "out"
    manifest = prepare_dataset(src, out, captioner=_const_captioner())
    payload = json.loads(manifest.to_json())
    assert payload["kept"] == 1
    assert payload["items"][0]["sha256"]
    assert isinstance(payload["items"][0]["image_path"], str)


def test_unreadable_file_skipped(tmp_path: Path) -> None:
    src = tmp_path / "in"
    src.mkdir()
    (src / "broken.png").write_bytes(b"not a real png")
    _boxed(src / "ok.png", (10, 10, 100, 100))
    out = tmp_path / "out"
    manifest = prepare_dataset(src, out, captioner=_const_captioner())
    assert manifest.kept == 1
    assert len(manifest.skipped_unreadable) == 1


def test_missing_source_dir_raises(tmp_path: Path) -> None:
    with pytest.raises(NotADirectoryError):
        prepare_dataset(tmp_path / "nope", tmp_path / "out", captioner=_const_captioner())
