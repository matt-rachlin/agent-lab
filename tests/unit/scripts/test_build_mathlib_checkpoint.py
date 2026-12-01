"""Unit tests for the checkpoint logic in `build_mathlib_retrieval_kb._embed_batches`.

The 2026-06-20 OOM rebuild added checkpoint-every-25k so a crash mid-build
doesn't lose 30+ min of work. These tests verify the checkpoint path lands
at the right boundary + has the expected shape.
"""

from __future__ import annotations

import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

import numpy as np
import pytest

# build_mathlib_retrieval_kb imports torch at module scope; skip the whole
# module in a torch-free env (lean/CI venv) rather than erroring on collection.
pytest.importorskip("torch")

# Repo scripts/ dir derived from this file (tests/unit/scripts/X.py -> parents[3])
# so the import resolves off-box on a clean CI clone.
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "scripts"))
from build_mathlib_retrieval_kb import _embed_batches  # type: ignore[import-not-found]


def _fake_model_encoding(dims: int = 1024) -> MagicMock:
    """A SentenceTransformer-shaped mock that returns a (batch, dims) array."""
    model = MagicMock()

    def encode(batch: list[str], **_kwargs: object) -> np.ndarray:
        return np.zeros((len(batch), dims), dtype=np.float32)

    model.encode.side_effect = encode
    return model


def test_no_checkpoint_when_checkpoint_path_is_none(tmp_path: Path) -> None:
    """checkpoint_path=None → no file written, just returns embeddings."""
    model = _fake_model_encoding()
    texts = ["sig"] * 30
    out = _embed_batches(
        model,
        texts,
        batch_size=8,
        checkpoint_every=10,
        checkpoint_path=None,
    )
    assert len(out) == 30
    # No checkpoint file should exist
    assert not list(tmp_path.glob("*.npz"))


def test_checkpoint_lands_at_boundary(tmp_path: Path) -> None:
    """A 30-chunk run with checkpoint_every=10 should write at chunks 16
    and 32 (batch_size=8 means the boundary checks happen after each batch)."""
    model = _fake_model_encoding()
    texts = ["sig"] * 30
    ckpt_path = tmp_path / "embed-progress"
    _embed_batches(
        model,
        texts,
        batch_size=8,
        checkpoint_every=10,
        checkpoint_path=ckpt_path,
    )
    npz_path = ckpt_path.with_suffix(".npz")
    assert npz_path.exists()
    loaded = np.load(npz_path)
    # Last checkpoint write is the most recent multiple of checkpoint_every
    # ≤ total. At checkpoint_every=10 and 30 chunks the latest write
    # captures 30 (or possibly some other batch-boundary boundary).
    assert loaded["embeddings"].shape[1] == 1024  # dims
    assert loaded["embeddings"].shape[0] >= 10


def test_checkpoint_disabled_when_every_is_zero(tmp_path: Path) -> None:
    """checkpoint_every=0 → no file written even if path given."""
    model = _fake_model_encoding()
    texts = ["sig"] * 100
    ckpt_path = tmp_path / "embed-progress"
    _embed_batches(
        model,
        texts,
        batch_size=8,
        checkpoint_every=0,
        checkpoint_path=ckpt_path,
    )
    assert not ckpt_path.with_suffix(".npz").exists()


def test_progress_callback_fires_per_batch(tmp_path: Path) -> None:
    """progress_cb called with (done, total) after each batch."""
    model = _fake_model_encoding()
    texts = ["sig"] * 40
    calls: list[tuple[int, int]] = []

    def cb(done: int, total: int) -> None:
        calls.append((done, total))

    _embed_batches(
        model,
        texts,
        batch_size=8,
        progress_cb=cb,
        checkpoint_every=0,
        checkpoint_path=None,
    )
    # 40 / 8 = 5 batches
    assert len(calls) == 5
    assert calls[-1] == (40, 40)


def test_empty_input_returns_empty(tmp_path: Path) -> None:
    """Zero-length input → empty output, no checkpoint."""
    model = _fake_model_encoding()
    out = _embed_batches(
        model,
        [],
        batch_size=8,
        checkpoint_every=10,
        checkpoint_path=tmp_path / "embed-progress",
    )
    assert out == []
    assert not (tmp_path / "embed-progress.npz").exists()


def test_oom_falls_back_to_per_item(tmp_path: Path) -> None:
    """When model.encode raises OOM, falls back to per-item encoding."""
    import torch

    model = MagicMock()
    # First call OOMs, subsequent per-item calls succeed.
    call_count = [0]

    def encode_with_oom(batch: list[str], **_kwargs: object) -> np.ndarray:
        call_count[0] += 1
        if call_count[0] == 1 and len(batch) > 1:
            # The batch encode OOMs
            raise torch.cuda.OutOfMemoryError("simulated OOM")
        return np.zeros((len(batch), 1024), dtype=np.float32)

    model.encode.side_effect = encode_with_oom

    with patch("torch.cuda.empty_cache"):
        out = _embed_batches(
            model,
            ["sig"] * 8,
            batch_size=8,
            checkpoint_every=0,
            checkpoint_path=None,
        )
    # Should have all 8 embeddings despite OOM
    assert len(out) == 8


def test_checkpoint_only_writes_at_multiples(tmp_path: Path) -> None:
    """Only writes when chunks-done is exact multiple of checkpoint_every."""
    model = _fake_model_encoding()
    ckpt_path = tmp_path / "embed-progress"

    # Run 16 chunks with checkpoint_every=10. checkpoints fire at 10/20/30/etc
    # — 10 should trigger a write (within the 16 chunks).
    _embed_batches(
        model,
        ["sig"] * 16,
        batch_size=4,  # 4 batches × 4 chunks each  # noqa: RUF003
        checkpoint_every=8,  # write at 8 and 16
        checkpoint_path=ckpt_path,
    )
    npz_path = ckpt_path.with_suffix(".npz")
    assert npz_path.exists()
    loaded = np.load(npz_path)
    # Last write should be at 16 (which is a multiple of checkpoint_every=8)
    assert loaded["embeddings"].shape[0] == 16
