"""Wire a body-scoped KB into the Agent-System Bundle flow (charter gap #2).

The KB *build* machinery lives in :mod:`lab.rag.kb_pipeline` (lab-rag sits below
lab-heddle in the ADR-017 DAG, so this downward import is clean). This module is
the thin bridge that seals a KB from a recipe and hands back the
:class:`~lab.heddle.bundle.manifest.KnowledgeBaseRef` the ASB manifest embeds — so
a Bundle can *declare + seal + reference* its own knowledge by digest.

The KB digest becomes part of the content-addressed Bundle manifest: change the
recipe (or its source bytes) and the KB digest changes, which mints a new Bundle
digest. An agent cannot silently swap its knowledge.
"""

from __future__ import annotations

from pathlib import Path

from lab.heddle.bundle.manifest import KnowledgeBaseRef

from lab.rag.kb_pipeline import BuildRecipe, EmbedFn, SealedKB, seal_kb


def seal_knowledge_base(
    recipe: BuildRecipe,
    *,
    kb_root: Path | str | None = None,
    embed_fn: EmbedFn | None = None,
) -> tuple[KnowledgeBaseRef, SealedKB]:
    """Seal a body-scoped KB from ``recipe`` and return its ASB reference + build.

    Returns ``(ref, sealed)`` — ``ref`` is the :class:`KnowledgeBaseRef` to embed in
    ``AgentSystemBundle.declare(knowledge_base=ref)``; ``sealed`` carries the on-disk
    ``kb_dir`` (for a follow-on :func:`lab.rag.kb_pipeline.certify_kb` pass) and stats.

    ``embed_fn`` is the test injection seam; the default runs the real Ollama
    embedder (no feature flag disables it on the production path).
    """
    sealed = seal_kb(recipe, kb_root=kb_root, embed_fn=embed_fn)
    ref = KnowledgeBaseRef(
        name=sealed.name,
        digest=sealed.digest,
        build_recipe=sealed.recipe_json,
    )
    return ref, sealed
