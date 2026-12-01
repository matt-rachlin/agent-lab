"""The Agent-System Bundle references + validates a sealed body-scoped KB.

Covers the charter gap #2 wiring: seal a KB from a build_recipe (lab-rag), embed
its ``KnowledgeBaseRef`` in an ASB manifest, and confirm the Bundle validates,
round-trips, and mints a new digest when the KB digest changes.

The embedder is a deterministic bag-of-words fake — no model load.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from lab.heddle.bundle import (
    AgentSystemBundle,
    BodyRef,
    BundleValidationError,
    KnowledgeBaseRef,
    ModelPolicy,
    seal_knowledge_base,
)

from lab.rag.embedder import EmbedResult, tokenize_for_bm25
from lab.rag.kb_pipeline import BuildRecipe, RecipeSource

_CREATED = datetime(2026, 7, 24, 12, 0, 0, tzinfo=UTC)
_DIMS = 64


def _fake_vector(text: str) -> list[float]:
    vec = [0.0] * _DIMS
    for tok in tokenize_for_bm25(text):
        vec[int.from_bytes(tok.encode("utf-8"), "little") % _DIMS] += 1.0
    return vec


def _fake_embed(texts: list[str]) -> EmbedResult:
    return EmbedResult(model="fake", dimensions=_DIMS, vectors=[_fake_vector(t) for t in texts])


def _recipe(name: str = "assistant-kb", extra: str = "") -> BuildRecipe:
    return BuildRecipe(
        name=name,
        sources=(
            RecipeSource(
                source_id="charter",
                text="# Charter\n\nThe unit of success is a deployable local agent." + extra,
                title="Charter",
            ),
            RecipeSource(
                source_id="egress",
                text="# Egress\n\nAgents run deny-by-default; the allowlist names off-box hosts.",
                title="Egress",
            ),
        ),
        target_tokens=128,
        overlap_tokens=16,
        embedder_model="fake",
        embedder_dims=_DIMS,
    )


def _bundle(kb_ref: KnowledgeBaseRef | None, **overrides: Any) -> AgentSystemBundle:
    fields: dict[str, Any] = {
        "name": "assistant",
        "version": 1,
        "created_at": _CREATED,
        "body": BodyRef(name="coder", version="0.4"),
        "model": ModelPolicy(default="qwen3-coder-30b"),
        "knowledge_base": kb_ref,
    }
    fields.update(overrides)
    return AgentSystemBundle.declare(**fields)


def test_seal_knowledge_base_returns_ref_and_build(tmp_path: Path) -> None:
    ref, sealed = seal_knowledge_base(_recipe(), kb_root=tmp_path, embed_fn=_fake_embed)
    assert ref.name == "assistant-kb"
    assert ref.digest is not None
    assert ref.digest.startswith("sha256:")
    assert ref.digest == sealed.digest
    assert ref.build_recipe
    assert "assistant-kb" in ref.build_recipe
    assert sealed.kb_dir.is_dir()


def test_bundle_references_and_validates_sealed_kb(tmp_path: Path) -> None:
    ref, _ = seal_knowledge_base(_recipe(), kb_root=tmp_path, embed_fn=_fake_embed)
    bundle = _bundle(ref)
    bundle.check()  # structural validation passes
    assert bundle.knowledge_base is not None
    assert bundle.knowledge_base.digest == ref.digest
    # Round-trips through JSON with digest re-verification.
    restored = AgentSystemBundle.from_json(bundle.to_json())
    assert restored.knowledge_base is not None
    assert restored.knowledge_base.digest == ref.digest


def test_kb_digest_is_part_of_bundle_identity(tmp_path: Path) -> None:
    ref_a, _ = seal_knowledge_base(_recipe(), kb_root=tmp_path / "a", embed_fn=_fake_embed)
    ref_b, _ = seal_knowledge_base(
        _recipe(extra=" A new sentence changes the KB."),
        kb_root=tmp_path / "b",
        embed_fn=_fake_embed,
    )
    assert ref_a.digest != ref_b.digest
    assert _bundle(ref_a).digest != _bundle(ref_b).digest
    # No KB at all is a third distinct identity.
    assert _bundle(None).digest != _bundle(ref_a).digest


def test_same_recipe_same_kb_digest_same_bundle(tmp_path: Path) -> None:
    ref_a, _ = seal_knowledge_base(_recipe(), kb_root=tmp_path / "a", embed_fn=_fake_embed)
    ref_b, _ = seal_knowledge_base(_recipe(), kb_root=tmp_path / "b", embed_fn=_fake_embed)
    assert ref_a.digest == ref_b.digest
    assert _bundle(ref_a).digest == _bundle(ref_b).digest


def test_check_rejects_non_content_addressed_kb_digest() -> None:
    bad = KnowledgeBaseRef(name="kb", digest="deadbeef", build_recipe="{}")
    bundle = _bundle(bad)
    with pytest.raises(BundleValidationError, match="content address"):
        bundle.check()
