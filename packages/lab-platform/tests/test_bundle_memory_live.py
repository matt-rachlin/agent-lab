"""Real-Postgres certification for the durable per-Bundle memory subsystem.

Exercises :mod:`lab.platform.bundle_memory` against a genuine ``lab`` Postgres
with the real ``bundle_memory`` table + pgvector — no mock DB. Every test uses a
uuid-namespaced ``scope`` so it cannot collide with real agent memories, and a
module fixture hard-deletes those rows on teardown (as the owner). Self-skips
only if Postgres is genuinely unreachable.

Proves the Wave-4 contract:

1. write -> retrieve (recency + by stable key);
2. **scope isolation** — agent A cannot read agent B's memories;
3. keyed UPSERT (an evolving preference is one row, not an append log);
4. keyless exact-content dedup;
5. **semantic recall** — cosine ranking over a real undimensioned ``vector``
   column with the embedding model pinned (deterministic injected embedder, so
   the vector path runs without Ollama);
6. soft-delete (forget) is scoped and hides the row;
7. **R1** cross-embed-space recall — memories under a different/NULL embedder are
   surfaced by the lexical+recency top-up, never silently hidden;
8. **R2/R3** concurrent writers — atomic ON CONFLICT keyed upsert / keyless dedup
   collapse to one row with no UniqueViolation.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor

import psycopg
import pytest

from lab.core.settings import get_settings
from lab.platform.bundle_memory import (
    BundleMemory,
    EmbedFn,
    Memory,
    RecallResult,
    ensure_schema,
    scope_for_bundle,
)


def _reachable(dsn: str) -> bool:
    try:
        with psycopg.connect(dsn, connect_timeout=3):
            return True
    except Exception:
        return False


_DSN = get_settings().pg_dsn

pytestmark = pytest.mark.skipif(
    not _reachable(_DSN),
    reason="Postgres not reachable; skipping durable bundle-memory cert",
)


@pytest.fixture(scope="module", autouse=True)
def _schema() -> None:
    # Self-provision the table (idempotent) so the suite runs on a fresh DB too.
    ensure_schema()


@pytest.fixture
def scopes() -> Iterator[tuple[str, str]]:
    """Two disjoint, uuid-namespaced scopes; hard-cleaned on teardown."""
    tag = uuid.uuid4().hex
    a, b = f"bundle:test-A-{tag}", f"bundle:test-B-{tag}"
    yield a, b
    with psycopg.connect(_DSN, autocommit=True) as conn:
        conn.execute("DELETE FROM bundle_memory WHERE scope = ANY(%s)", ([a, b],))


# ── 1. write -> retrieve ──────────────────────────────────────────────────── #


def test_write_then_retrieve_by_recency_and_key(scopes: tuple[str, str]) -> None:
    scope_a, _ = scopes
    mem = BundleMemory(scope_a)

    mem.remember("The user's project is called Heddle.", kind="fact")
    mem.remember("Deploys run on an RTX 3080 Ti with 12 GB VRAM.", kind="fact")
    mem.remember("concise", kind="preference", key="tone")

    facts = mem.recent(kind="fact")
    assert {m.content for m in facts} == {
        "The user's project is called Heddle.",
        "Deploys run on an RTX 3080 Ti with 12 GB VRAM.",
    }
    # Most-recent-first ordering.
    assert facts[0].content == "Deploys run on an RTX 3080 Ti with 12 GB VRAM."

    pref = mem.get("tone", kind="preference")
    assert pref is not None
    assert pref.content == "concise"
    assert pref.kind == "preference"


# ── 2. scope isolation ────────────────────────────────────────────────────── #


def test_scope_isolation(scopes: tuple[str, str]) -> None:
    scope_a, scope_b = scopes
    a, b = BundleMemory(scope_a), BundleMemory(scope_b)

    a.remember("Secret belonging to agent A.", kind="fact")
    b.remember("Secret belonging to agent B.", kind="fact")

    a_view = {m.content for m in a.recent()}
    b_view = {m.content for m in b.recent()}

    assert a_view == {"Secret belonging to agent A."}
    assert b_view == {"Secret belonging to agent B."}
    # recall is top-k within a scope (no relevance floor), so the isolation
    # guarantee is that B's content NEVER surfaces in A's recall, ever — even
    # when A queries for B by name.
    assert all("agent B" not in m.content for m in a.recall("agent B", k=50))
    assert all("agent A" not in m.content for m in b.recall("agent A", k=50))
    # get() is scoped too.
    a.remember("v", kind="preference", key="shared_key")
    assert b.get("shared_key") is None


# ── 3. keyed UPSERT ───────────────────────────────────────────────────────── #


def test_keyed_upsert_is_one_row(scopes: tuple[str, str]) -> None:
    scope_a, _ = scopes
    mem = BundleMemory(scope_a)

    id1 = mem.remember("concise", kind="preference", key="tone")
    id2 = mem.remember("verbose", kind="preference", key="tone")
    assert id1 == id2  # same row, updated in place

    prefs = mem.recent(kind="preference")
    assert len(prefs) == 1
    assert prefs[0].content == "verbose"


# ── 4. keyless dedup ──────────────────────────────────────────────────────── #


def test_keyless_content_dedup(scopes: tuple[str, str]) -> None:
    scope_a, _ = scopes
    mem = BundleMemory(scope_a)
    id1 = mem.remember("Water boils at 100C at sea level.", kind="fact")
    id2 = mem.remember("  water  BOILS at 100C at sea level. ", kind="fact")  # whitespace/case
    assert id1 == id2
    assert len(mem.recent(kind="fact")) == 1


# ── 5. semantic recall (real pgvector, injected deterministic embedder) ───── #


def _fake_embed(text: str) -> tuple[list[float], str] | None:
    """Map keywords to orthogonal unit vectors so cosine ordering is decidable."""
    axes = {"weather": 0, "database": 1, "music": 2}
    vec = [0.0, 0.0, 0.0, 0.001]  # tiny 4th dim so nothing is exactly zero-norm
    for word, i in axes.items():
        if word in text.lower():
            vec[i] = 1.0
    return vec, "fake-embed/deterministic"


def test_semantic_recall_ranks_by_cosine(scopes: tuple[str, str]) -> None:
    scope_a, _ = scopes
    mem = BundleMemory(scope_a, embed_fn=_fake_embed)

    mem.remember("Notes about the weather forecast.", kind="context")
    mem.remember("Notes about the database schema.", kind="context")
    mem.remember("Notes about music theory.", kind="context")

    hits = mem.recall("tell me about the database", k=1)
    assert len(hits) == 1
    assert hits[0].content == "Notes about the database schema."

    hits2 = mem.recall("what's the weather", k=2)
    assert hits2[0].content == "Notes about the weather forecast."


def test_recall_soft_degrades_without_embedder(scopes: tuple[str, str]) -> None:
    scope_a, _ = scopes
    # embed_fn returns None -> no vector stored, lexical recall path.
    mem = BundleMemory(scope_a, embed_fn=lambda _t: None)
    mem.remember("The capital of France is Paris.", kind="fact")
    mem.remember("The capital of Japan is Tokyo.", kind="fact")

    hits = mem.recall("france")
    assert [h.content for h in hits] == ["The capital of France is Paris."]


# ── 7. R1 — cross-embed-space recall (no silent semantic amnesia) ─────────── #


def _embed_in(model: str) -> EmbedFn:
    """An embedder that tags every vector with a fixed model id."""

    def _e(text: str) -> tuple[list[float], str] | None:
        axes = {"weather": 0, "database": 1, "music": 2}
        vec = [0.0, 0.0, 0.0, 0.001]
        for word, i in axes.items():
            if word in text.lower():
                vec[i] = 1.0
        return vec, model

    return _e


def test_recall_surfaces_out_of_space_memories(scopes: tuple[str, str]) -> None:
    scope_a, _ = scopes
    # Three memories written under three different embedding situations.
    BundleMemory(scope_a, embed_fn=_embed_in("space-A")).remember(
        "Notes about the database schema.", kind="context"
    )
    BundleMemory(scope_a, embed_fn=_embed_in("space-B")).remember(
        "Notes about the weather forecast.", kind="context"
    )
    BundleMemory(scope_a, embed_fn=lambda _t: None).remember(
        "Notes about music theory.", kind="context"
    )

    # Recall under space-A: only the database note is in-space (cosine); the
    # weather note (space-B) and music note (NULL embedding) are out-of-space.
    reader = BundleMemory(scope_a, embed_fn=_embed_in("space-A"))
    hits = reader.recall("tell me about the database", k=5)

    assert isinstance(hits, RecallResult)
    contents = {m.content for m in hits}
    # The in-space cosine hit is present AND ranked first.
    assert hits[0].content == "Notes about the database schema."
    # The out-of-space memories are NOT hidden — they surface via the top-up.
    assert "Notes about the weather forecast." in contents  # space-B
    assert "Notes about music theory." in contents  # NULL embedding
    # Degradation is visible, not silent.
    assert hits.out_of_space_count == 2
    assert hits.in_space_count == 1


def test_recall_topup_respects_k_budget(scopes: tuple[str, str]) -> None:
    scope_a, _ = scopes
    BundleMemory(scope_a, embed_fn=_embed_in("space-A")).remember(
        "Notes about the database schema.", kind="context"
    )
    BundleMemory(scope_a, embed_fn=_embed_in("space-B")).remember(
        "Notes about the weather forecast.", kind="context"
    )
    reader = BundleMemory(scope_a, embed_fn=_embed_in("space-A"))
    # k=1 is filled entirely by the in-space cosine hit; no top-up budget left.
    hits = reader.recall("database", k=1)
    assert len(hits) == 1
    assert hits.out_of_space_count == 0


# ── 8. R2/R3 — concurrent writers (atomic ON CONFLICT) ────────────────────── #


def test_concurrent_keyed_upsert_collapses_to_one_row(scopes: tuple[str, str]) -> None:
    scope_a, _ = scopes

    # 12 threads race to remember the SAME not-yet-existing key with distinct
    # content. No UniqueViolation; exactly one live row survives.
    def _write(i: int) -> int:
        return BundleMemory(scope_a).remember(f"value-{i}", kind="preference", key="hot_key")

    with ThreadPoolExecutor(max_workers=12) as pool:
        ids = list(pool.map(_write, range(12)))

    assert len(set(ids)) == 1  # every writer resolved to the same row id
    prefs = BundleMemory(scope_a).recent(kind="preference")
    assert len(prefs) == 1
    assert prefs[0].key == "hot_key"


def test_concurrent_keyless_dedup_collapses_to_one_row(scopes: tuple[str, str]) -> None:
    scope_a, _ = scopes

    # 12 threads race to remember IDENTICAL content with no key. The partial
    # UNIQUE index + ON CONFLICT DO NOTHING guarantee a single row.
    def _write(_i: int) -> int:
        return BundleMemory(scope_a).remember("A duplicated fact.", kind="fact")

    with ThreadPoolExecutor(max_workers=12) as pool:
        ids = list(pool.map(_write, range(12)))

    assert len(set(ids)) == 1
    assert len(BundleMemory(scope_a).recent(kind="fact")) == 1


# ── 6. soft-delete ────────────────────────────────────────────────────────── #


def test_forget_is_scoped_and_hides_row(scopes: tuple[str, str]) -> None:
    scope_a, scope_b = scopes
    a, b = BundleMemory(scope_a), BundleMemory(scope_b)
    mid = a.remember("Ephemeral fact.", kind="fact")

    # B cannot forget A's row.
    assert b.forget(mid) is False
    assert len(a.recent()) == 1

    assert a.forget(mid) is True
    assert a.recent() == []
    # A retired row does not block a fresh insert of the same content.
    new_id = a.remember("Ephemeral fact.", kind="fact")
    assert new_id != mid


# ── scope_for_bundle helper (structural, no lab.heddle import) ────────────── #


class _FakeBundle:
    def __init__(self, name: str, address: str) -> None:
        self.name = name
        self.address = address


def test_scope_for_bundle_granularity() -> None:
    bundle = _FakeBundle("research_assistant", "sha256:deadbeef")
    assert scope_for_bundle(bundle) == "bundle:research_assistant"
    assert scope_for_bundle(bundle, granularity="digest") == "sha256:deadbeef"

    m = BundleMemory.for_bundle(bundle)
    assert m.scope == "bundle:research_assistant"


def test_digest_scope_must_be_content_address() -> None:
    # R5: a non-sha256 address is refused so the digest and bundle:<name>
    # namespaces can never collide.
    bad = _FakeBundle("x", "not-a-digest")
    with pytest.raises(ValueError, match="sha256"):
        scope_for_bundle(bad, granularity="digest")


def test_memory_model_shape() -> None:
    m = Memory(scope="bundle:x", content="hi")
    assert m.kind == "fact"
    assert m.metadata == {}
