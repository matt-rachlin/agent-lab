"""Artifact store content-addressing tests (filesystem only; no DB)."""

from __future__ import annotations

import hashlib
from pathlib import Path

from lab.diffusion.artifacts import ArtifactStore, content_address


def test_content_address_is_sha256() -> None:
    data = b"pixels"
    assert content_address(data) == hashlib.sha256(data).hexdigest()


def test_path_for_layout(tmp_path: Path) -> None:
    store = ArtifactStore(root=tmp_path)
    sha = "abcdef0123456789" + "0" * 48
    p = store.path_for(sha, "image", "png")
    assert p == tmp_path / "image" / "ab" / "cd" / f"{sha}.png"


def test_store_bytes_writes_content_addressed(tmp_path: Path) -> None:
    store = ArtifactStore(root=tmp_path)
    data = b"\x89PNG fake image bytes"
    rec = store.store_bytes(data, "image", "png", width=64, height=64)
    assert rec.sha256 == content_address(data)
    assert rec.path.exists()
    assert rec.path.read_bytes() == data
    assert rec.bytes == len(data)
    assert rec.width == 64
    assert rec.id is None  # no DB row yet


def test_store_bytes_is_idempotent(tmp_path: Path) -> None:
    store = ArtifactStore(root=tmp_path)
    data = b"same content"
    r1 = store.store_bytes(data, "image", "png")
    mtime1 = r1.path.stat().st_mtime_ns
    r2 = store.store_bytes(data, "image", "png")
    # same content address, same path, file not rewritten
    assert r1.path == r2.path
    assert r2.path.stat().st_mtime_ns == mtime1
    # only one file under the shard
    pngs = list(tmp_path.rglob("*.png"))
    assert len(pngs) == 1


def test_different_content_distinct_paths(tmp_path: Path) -> None:
    store = ArtifactStore(root=tmp_path)
    a = store.store_bytes(b"one", "image", "png")
    b = store.store_bytes(b"two", "image", "png")
    assert a.path != b.path
    assert len(list(tmp_path.rglob("*.png"))) == 2


def test_store_file_preserves_suffix(tmp_path: Path) -> None:
    src = tmp_path / "src.webp"
    src.write_bytes(b"webp-bytes")
    store = ArtifactStore(root=tmp_path / "store")
    rec = store.store_file(src, "image", run_ref="run-9")
    assert rec.path.suffix == ".webp"
    assert rec.run_ref == "run-9"
    assert rec.path.exists()


def test_no_tmp_files_left(tmp_path: Path) -> None:
    store = ArtifactStore(root=tmp_path)
    store.store_bytes(b"content", "image", "png")
    assert list(tmp_path.rglob("*.tmp")) == []
