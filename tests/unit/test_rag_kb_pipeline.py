"""Unit tests for lab.rag.kb_pipeline — body-scoped KB build → seal → digest.

The embedder is stubbed with a deterministic bag-of-words fake (no model load):
each text maps to a fixed-dim vector by hashing its BM25 tokens into buckets, so
two texts that share vocabulary get similar vectors and a probe query retrieves
its source. The SAME fake is used for the build (via ``embed_fn``) and for the
query side (via a monkeypatch of ``lab.rag.index.embed_texts``), so the retrieval
eval exercises the real hybrid-query path end-to-end.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from lab.rag.embedder import EmbedResult, tokenize_for_bm25
from lab.rag.kb_pipeline import (
    BuildRecipe,
    Probe,
    RecipeSource,
    certify_kb,
    compute_kb_digest,
    seal_kb,
)

_DIMS = 64


def _fake_vector(text: str) -> list[float]:
    """Deterministic bag-of-words embedding: token → bucket, value = count."""
    vec = [0.0] * _DIMS
    for tok in tokenize_for_bm25(text):
        bucket = int.from_bytes(tok.encode("utf-8"), "little", signed=False) % _DIMS
        vec[bucket] += 1.0
    return vec


def _fake_embed(texts: list[str]) -> EmbedResult:
    return EmbedResult(model="fake", dimensions=_DIMS, vectors=[_fake_vector(t) for t in texts])


# --- fixtures: a handful of tiny docs -------------------------------------- #

_DOCS = {
    "vram": (
        "# GPU memory\n\n"
        "The RTX 3080 Ti has twelve gigabytes of VRAM. Use quantization and tiled "
        "VAE to fit large diffusion models on limited GPU memory.\n"
    ),
    "postgres": (
        "# Database\n\n"
        "PostgreSQL is the durable source of truth. The lab database is named lab "
        "and stores job identity, crew rows, and bundle registry state.\n"
    ),
    "egress": (
        "# Network policy\n\n"
        "Agents run deny-by-default egress. The allowlist names off-box hosts the "
        "container proxy permits; changing it mints a new bundle digest.\n"
    ),
}


def _recipe(name: str = "body-kb") -> BuildRecipe:
    return BuildRecipe(
        name=name,
        sources=tuple(
            RecipeSource(source_id=sid, text=text, title=sid.title()) for sid, text in _DOCS.items()
        ),
        target_tokens=128,
        overlap_tokens=16,
        embedder_model="fake",
        embedder_dims=_DIMS,
    )


# --------------------------------------------------------------------------- #
# Recipe validation
# --------------------------------------------------------------------------- #


def test_source_requires_exactly_one_origin() -> None:
    with pytest.raises(ValueError, match="exactly one of text/path"):
        RecipeSource(source_id="x", text="a", path="/tmp/a")
    with pytest.raises(ValueError, match="exactly one of text/path"):
        RecipeSource(source_id="x")


def test_recipe_rejects_empty_and_duplicate_sources() -> None:
    with pytest.raises(ValueError, match="at least one source"):
        BuildRecipe(name="empty", sources=())
    with pytest.raises(ValueError, match="duplicate source_id"):
        BuildRecipe(
            name="dupe",
            sources=(
                RecipeSource(source_id="a", text="one"),
                RecipeSource(source_id="a", text="two"),
            ),
        )


def test_path_sources_are_read(tmp_path: Path) -> None:
    p = tmp_path / "doc.md"
    p.write_text("# Title\n\nhello from disk", encoding="utf-8")
    recipe = BuildRecipe(
        name="frompath",
        sources=(RecipeSource(source_id="disk", path=str(p)),),
        embedder_model="fake",
        embedder_dims=_DIMS,
    )
    resolved = recipe.resolved_sources()
    assert resolved[0]["text"] == "# Title\n\nhello from disk"
    assert len(resolved[0]["sha256"]) == 64


# --------------------------------------------------------------------------- #
# Sealing + content-addressed digest
# --------------------------------------------------------------------------- #


def test_seal_produces_sealed_kb_and_lands_content_addressed(tmp_path: Path) -> None:
    sealed = seal_kb(_recipe(), kb_root=tmp_path, embed_fn=_fake_embed)
    assert sealed.digest.startswith("sha256:")
    assert sealed.doc_count == 3
    assert sealed.chunk_count >= 3
    assert sealed.dims == _DIMS
    # Landed at <root>/<name>/<digest12>/ with a sealed manifest + lance index.
    assert sealed.kb_dir.parent.name == "body-kb"
    assert sealed.kb_dir.name == sealed.digest.split(":", 1)[1][:12]
    assert (sealed.kb_dir / "manifest.yaml").is_file()
    assert (sealed.kb_dir / "index").is_dir()
    assert (sealed.kb_dir / "chunks" / "chunks.jsonl").is_file()


def test_same_recipe_same_digest(tmp_path: Path) -> None:
    a = seal_kb(_recipe(), kb_root=tmp_path / "a", embed_fn=_fake_embed)
    b = seal_kb(_recipe(), kb_root=tmp_path / "b", embed_fn=_fake_embed)
    assert a.digest == b.digest, "identical recipe + source bytes must seal to one digest"
    assert a.recipe_json == b.recipe_json


def test_digest_is_independent_of_embedder_float_jitter(tmp_path: Path) -> None:
    """The digest addresses the deterministic build inputs, not the float vectors."""

    def _jittered(texts: list[str]) -> EmbedResult:
        base = _fake_embed(texts)
        vectors = [[v + 0.0001 for v in vec] for vec in base.vectors]
        return EmbedResult(model="fake", dimensions=_DIMS, vectors=vectors)

    a = seal_kb(_recipe(), kb_root=tmp_path / "a", embed_fn=_fake_embed)
    b = seal_kb(_recipe(), kb_root=tmp_path / "b", embed_fn=_jittered)
    assert a.digest == b.digest


def test_digest_changes_with_content(tmp_path: Path) -> None:
    base = seal_kb(_recipe(), kb_root=tmp_path / "a", embed_fn=_fake_embed)
    changed = _DOCS.copy()
    changed["vram"] = changed["vram"] + "\nExtra sentence changes the content."
    recipe2 = BuildRecipe(
        name="body-kb",
        sources=tuple(
            RecipeSource(source_id=sid, text=text, title=sid.title())
            for sid, text in changed.items()
        ),
        target_tokens=128,
        overlap_tokens=16,
        embedder_model="fake",
        embedder_dims=_DIMS,
    )
    other = seal_kb(recipe2, kb_root=tmp_path / "b", embed_fn=_fake_embed)
    assert other.digest != base.digest


def test_compute_kb_digest_matches_seal(tmp_path: Path) -> None:
    from lab.rag.kb_pipeline import _chunk_rows

    recipe = _recipe()
    resolved = recipe.resolved_sources()
    rows = _chunk_rows(recipe, resolved)
    expected = compute_kb_digest(recipe, rows)
    sealed = seal_kb(recipe, kb_root=tmp_path, embed_fn=_fake_embed)
    assert sealed.digest == expected


# --------------------------------------------------------------------------- #
# Retrieval-eval certification (real hybrid-query path, fake embedder)
# --------------------------------------------------------------------------- #


def test_certify_kb_returns_sensible_recall(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sealed = seal_kb(_recipe(), kb_root=tmp_path, embed_fn=_fake_embed)

    # Route the query-side embedding through the same deterministic fake.
    def _fake_embed_query(
        texts: list[str], *, model: str | None = None, batch_size: int = 8, **_: object
    ) -> EmbedResult:
        return _fake_embed(texts)

    monkeypatch.setattr("lab.rag.index.embed_texts", _fake_embed_query)

    probes = [
        Probe(query="how much VRAM does the GPU have", expected_source_id="vram"),
        Probe(query="what database stores the bundle registry", expected_source_id="postgres"),
        Probe(query="deny by default egress allowlist off-box hosts", expected_source_id="egress"),
    ]
    result = certify_kb(sealed.kb_dir, probes, k=3, model="fake")
    assert result.n_probes == 3
    assert 0.0 <= result.recall_at_1 <= 1.0
    assert result.recall_at_k >= 2 / 3, result.hits
    # On this separable tiny corpus the fake embedder should recall every source.
    assert result.passed, result.hits


def test_certify_empty_probes(tmp_path: Path) -> None:
    sealed = seal_kb(_recipe(), kb_root=tmp_path, embed_fn=_fake_embed)
    result = certify_kb(sealed.kb_dir, [], k=3, model="fake")
    assert result.n_probes == 0
    assert not result.passed


# --------------------------------------------------------------------------- #
# parent_child mode keeps a consistent, reproducible parent linkage
# --------------------------------------------------------------------------- #


def test_parent_child_mode_links_children_to_parents(tmp_path: Path) -> None:
    from lab.rag.kb_pipeline import _chunk_rows

    long_doc = "# Big\n\n" + "\n\n".join(
        f"## Section {i}\n\nSentence {i} about topic {i}. " * 6 for i in range(6)
    )
    recipe = BuildRecipe(
        name="pc-kb",
        sources=(RecipeSource(source_id="big", text=long_doc),),
        mode="parent_child",
        embedder_model="fake",
        embedder_dims=_DIMS,
    )
    rows = _chunk_rows(recipe, recipe.resolved_sources())
    parent_ids = {r["chunk_id"] for r in rows if r["is_parent"]}
    child_parent_refs = {r["parent_chunk_id"] for r in rows if r["parent_chunk_id"]}
    assert parent_ids, "parent_child mode should emit parent rows"
    # Every parent a child points at must actually be present as a parent row —
    # the deterministic re-key must preserve the linkage.
    assert child_parent_refs <= parent_ids
    # Sealing the same recipe twice yields the same digest despite ULID re-keying.
    a = seal_kb(recipe, kb_root=tmp_path / "a", embed_fn=_fake_embed)
    b = seal_kb(recipe, kb_root=tmp_path / "b", embed_fn=_fake_embed)
    assert a.digest == b.digest
