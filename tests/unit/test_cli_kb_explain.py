"""Tests for `lab kb explain` — the retrieval explanation surface (Codex EXPANSIONS).

``hybrid_query`` and ``count_rows`` are mocked so no KB / Ollama is needed; the
wiring under test is that per-candidate provenance (dense/sparse/rerank/stage-1)
and the reconstructed skip decision reach the output.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import patch

from typer.testing import CliRunner

from lab.cli.kb import kb_app
from lab.rag.index import Hit


def _hit(**kw: Any) -> Hit:
    base = {
        "chunk_id": "c1",
        "text": "t",
        "title": "T",
        "summary": "s",
        "source_url": "u",
        "retrieved_at": "",
        "section_path": ["A", "B"],
        "score": 0.5,
        "dense_score": 1.0,
        "sparse_score": 0.0,
        "authority": "official",
    }
    base.update(kw)
    return Hit(**base)  # type: ignore[arg-type]


def test_explain_surfaces_provenance_and_skip(tmp_path: Any) -> None:
    hits = [
        _hit(score=0.9, dense_score=1.0, sparse_score=0.1, stage1_rank=1, rerank_score=0.8),
        _hit(score=0.4, dense_score=0.0, sparse_score=1.0, stage1_rank=2, expanded_to_parent=True),
    ]
    manifest = tmp_path / "kb" / "manifest.yaml"
    manifest.parent.mkdir(parents=True)
    manifest.write_text("name: kb\n")
    with (
        patch("lab.cli.kb._kb_dir", return_value=manifest.parent),
        patch("lab.rag.index.count_rows", return_value=2000),
        patch("lab.rag.index.hybrid_query", return_value=hits),
    ):
        result = CliRunner().invoke(kb_app, ["explain", "kb", "some query"])
    assert result.exit_code == 0, result.output
    # provenance columns present
    assert "Dense" in result.output
    assert "Sparse" in result.output
    assert "Rerank" in result.output
    # rerank ran on at least one hit
    assert "ran=True" in result.output
    # parent-expansion marker surfaced
    assert "P" in result.output


def test_explain_empty_kb() -> None:
    from pathlib import Path

    with (
        patch("lab.cli.kb._kb_dir", return_value=Path("/nonexistent")),
    ):
        result = CliRunner().invoke(kb_app, ["explain", "kb", "q"])
    assert result.exit_code == 2, result.output
