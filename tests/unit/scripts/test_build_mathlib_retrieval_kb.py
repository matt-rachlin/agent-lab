"""Bounded, service-free coverage for the EXP-051 Mathlib KB builder."""

from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any

import lancedb
import numpy as np
import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO_ROOT / "scripts"))

from build_mathlib_retrieval_kb import (  # type: ignore[import-not-found]  # noqa: E402
    _contextualize_decls,
    _embed_batches,
    _extract_decls,
    _walk_lean_files,
    _write_kb,
)

PROMPT_SHA = "d2fa55745e0f73a1005724c28344ccfb47205a08f06418caec0ac4ed310b4a47"


class _TinyEmbedder:
    def encode(self, texts: list[str], **_kwargs: object) -> np.ndarray:
        return np.asarray([[float(len(text)), 1.0] for text in texts], dtype=np.float32)


def _config() -> dict[str, Any]:
    return {
        "embedder": {"model_id": "fixture/embedder", "revision": "abc"},
        "source": {"pinned_sha": "fixture-sha"},
        "contextual": {
            "enabled": True,
            "require_summary": True,
            "prompt_sha256": PROMPT_SHA,
            "driver": {"model_id": "fixture/context-writer"},
        },
    }


def test_tiny_contextual_fixture_builds_queryable_table(tmp_path: Path) -> None:
    root = tmp_path / "mathlib4"
    source = root / "Mathlib" / "Algebra" / "Tiny.lean"
    source.parent.mkdir(parents=True)
    source.write_text(
        "theorem tiny_add (n : Nat) : n + 0 = n := by simp\nlemma tiny_true : True := by trivial\n",
        encoding="utf-8",
    )

    files = _walk_lean_files(root, ["Mathlib/Algebra"], recurse=False)
    rows = _extract_decls(source.read_text(), files[0], source_root=root)
    rows = _contextualize_decls(
        rows,
        _config(),
        summarizer=lambda _system, _user, _model: "Mathlib Algebra declaration context.",
    )
    vectors = _embed_batches(_TinyEmbedder(), [r["embedding_text"] for r in rows], batch_size=2)
    kb_dir = tmp_path / "kb"
    _write_kb(kb_dir, rows, vectors, dims=2, config=_config())

    stored = lancedb.connect(kb_dir / "index").open_table("chunks").to_arrow().to_pylist()
    assert [row["chunk_id"] for row in stored] == [
        "Mathlib/Algebra/Tiny.lean::tiny_add",
        "Mathlib/Algebra/Tiny.lean::tiny_true",
    ]
    assert all(row["text"].startswith("Mathlib Algebra declaration context.") for row in stored)
    assert all(len(row["vector"]) == 2 for row in stored)
    manifest = yaml.safe_load((kb_dir / "manifest.yaml").read_text())
    assert manifest["build"]["contextual"]["driver"]["model_id"] == "fixture/context-writer"
    assert manifest["models"]["embedding"]["revision"] == "abc"


def test_contextual_prompt_pin_and_required_summary_fail_closed() -> None:
    rows = _extract_decls("theorem t : True := by trivial", Path("Tiny.lean"))
    bad = _config()
    bad["contextual"]["prompt_sha256"] = "stale"
    with pytest.raises(ValueError, match="prompt_sha256"):
        _contextualize_decls(rows, bad, summarizer=lambda *_args: "context")

    with pytest.raises(RuntimeError, match="summary missing"):
        _contextualize_decls(rows, _config(), summarizer=lambda *_args: "")


def test_admission_artifacts_have_frozen_schema_and_real_pairs() -> None:
    data_dir = REPO_ROOT / "docs" / "exp" / "_data"
    labelled = yaml.safe_load((data_dir / "minif2f-valid-retrieval-v0.1.yaml").read_text())
    twin = yaml.safe_load((data_dir / "minif2f-valid-retrieval-twin-v0.1.yaml").read_text())

    assert labelled["schema_version"] == "exp051.retrieval-labelled.v1"
    assert len(labelled["tasks"]) == 150
    assert Counter(t["category"] for t in labelled["tasks"])["induction"] == 6
    assert all(t["rubric"]["expected_doc_path"] for t in labelled["tasks"])
    failed = {
        cell["task_slug"]
        for evidence in labelled["provenance"]["failure_evidence"]
        for cell in json.loads((REPO_ROOT / evidence["path"]).read_text())["cells"]
        if cell["status"] in {"rejected", "timed_out"}
    }
    assert {t["slug"] for t in labelled["tasks"]} <= failed
    assert len(twin["pairs"]) == 100
    assert all(p["orig"]["query"] != p["perturbed"]["query"] for p in twin["pairs"])
    assert all(p["gold_document_paths"] for p in twin["pairs"])

    config = yaml.safe_load(
        (REPO_ROOT / "conf" / "sweep" / "exp-051-contextual-retrieval-quality.yaml").read_text()
    )
    assert config["admission"]["dispatch_allowed"] is False
    assert all(len(model["revision"]) == 40 for model in config["experiment"]["rerankers"])
