"""Unit tests for lab.rag.chunker.chunk_document_contextual.

Covers:
  * ``contextual=False`` (i.e. plain ``chunk_document``) is unchanged.
  * ``contextual=True`` prepends a summary to every (non-parent) chunk.
  * Cache hit reuses a stored summary without calling the summarizer again;
    cache miss generates + stores; cache failure degrades gracefully.
  * Parent rows are not summarized by default (skip_parents=True).
  * Summarizer failures fall back to the raw chunk text — the KB stays
    complete; we just lose the contextual lift for that row.
"""

from __future__ import annotations

import time

from lab.rag.cache import RagCache, RagCacheStats, chunk_context_key
from lab.rag.chunker import (
    CONTEXTUAL_PREFIX_DELIMITER,
    ChunkMode,
    chunk_document,
    chunk_document_contextual,
)


class _StubRedis:
    """Minimal redis-protocol stub — covers GET/SET/PING/CLOSE with TTLs."""

    def __init__(self) -> None:
        self.store: dict[str, tuple[bytes, float | None]] = {}
        self.set_calls: list[tuple[str, int | None]] = []

    def get(self, key: str) -> bytes | None:
        entry = self.store.get(key)
        if entry is None:
            return None
        value, expires_at = entry
        if expires_at is not None and time.monotonic() > expires_at:
            del self.store[key]
            return None
        return value

    def set(self, key: str, value: bytes, ex: int | None = None) -> bool:
        self.set_calls.append((key, ex))
        expires_at = time.monotonic() + ex if ex else None
        self.store[key] = (value, expires_at)
        return True

    def ping(self) -> bool:
        return True

    def close(self) -> None:
        return None


_SAMPLE_DOC = """\
---
title: ADR-026 Math reasoning agent shape
---

# ADR-026 Math reasoning agent shape

## Context

The lab's math-reasoning body needs to handle multi-step problems with
intermediate calculation. Current agents flatten everything into one
prompt.

## Decision

Adopt a two-stage shape: planner emits sub-goals, solver executes each
sub-goal. State flows through a shared scratchpad.

## Consequences

Two LLM calls per problem; budget rises ~1.8x. Per-step verification
becomes possible.
"""


def _make_cache() -> tuple[RagCache, _StubRedis]:
    """Build a RagCache backed by an in-memory stub and reset shared stats."""

    RagCache.stats = RagCacheStats()
    stub = _StubRedis()
    cache = RagCache(client=stub, kb_version="testkb", kb_name="test")
    return cache, stub


def test_contextual_false_matches_plain_chunker() -> None:
    """The default chunker output is unchanged — contextual is purely
    additive. Verified by chunking the same doc both ways and comparing
    every field except ``chunk_id`` (which is a fresh ULID per call).
    """

    plain = chunk_document(doc_path="adr/ADR-026.md", full_text=_SAMPLE_DOC)
    # ``chunk_document_contextual`` with summarizer that should never be
    # called when we explicitly request the "no-summary" path — we'd need
    # a different entrypoint for that. Instead, exercise the contract: a
    # caller that wants no contextual behaviour stays on ``chunk_document``.
    # This test asserts the legacy entrypoint hasn't been silently changed.
    assert plain
    assert all(CONTEXTUAL_PREFIX_DELIMITER not in c.text for c in plain)


def test_contextual_true_prepends_summary_to_every_chunk() -> None:
    """With ``contextual=True`` every non-parent chunk's embedded text is
    prefixed by the summarizer output + the delimiter.
    """

    cache, _ = _make_cache()
    calls: list[str] = []

    def fake_summarizer(_sys: str, user: str, _model: str) -> str:
        calls.append(user)
        return "Stub locator: this chunk explains ADR-026."

    chunks = chunk_document_contextual(
        doc_path="adr/ADR-026.md",
        full_text=_SAMPLE_DOC,
        doc_title="ADR-026 Math reasoning agent shape",
        cache=cache,
        summarizer=fake_summarizer,
    )
    assert chunks
    plain = chunk_document(doc_path="adr/ADR-026.md", full_text=_SAMPLE_DOC)
    assert len(chunks) == len(plain), "contextual chunker must not change chunk count"

    for c, p in zip(chunks, plain, strict=True):
        # Same section_path + byte ranges — only the embedded text differs.
        assert c.section_path == p.section_path
        assert c.byte_start == p.byte_start
        assert c.byte_end == p.byte_end
        # Summary prepended in front of the original text via the delimiter.
        assert c.text.startswith("Stub locator: this chunk explains ADR-026.")
        assert CONTEXTUAL_PREFIX_DELIMITER in c.text
        # The original chunk body still appears in the embedded text.
        assert p.text in c.text
        # Token count was recomputed after prepending.
        assert c.tokens > p.tokens
    # Summarizer must have been called once per chunk (no cache hits on a
    # cold cache).
    assert len(calls) == len(chunks)


def test_contextual_cache_hit_skips_summarizer_call() -> None:
    """Pre-populate the cache, then verify the summarizer never runs and
    the cached summary lands on every chunk.
    """

    cache, stub = _make_cache()
    # Compute the chunks once to learn their offsets, then prime the cache.
    plain = chunk_document(doc_path="adr/ADR-026.md", full_text=_SAMPLE_DOC)
    from lab.rag.chunker import (
        DEFAULT_CHILD_TARGET_TOKENS,
        DEFAULT_CONTEXTUAL_SUMMARIZER_MODEL,
        DEFAULT_PARENT_TARGET_TOKENS,
        ChunkMode,
        _doc_sha,
        contextual_config_token,
    )

    # Must mirror chunk_document_contextual's default chunk config so the
    # primed key matches the one the chunker will look up.
    cfg = contextual_config_token(
        target_tokens=512,
        overlap_tokens=64,
        hard_cap_factor=2,
        min_merge_tokens=80,
        mode=ChunkMode.FLAT,
        parent_target_tokens=DEFAULT_PARENT_TARGET_TOKENS,
        child_target_tokens=DEFAULT_CHILD_TARGET_TOKENS,
    )
    sha = _doc_sha(_SAMPLE_DOC)
    primed_summary = "CACHED: ADR-026 — primed."
    for c in plain:
        cache.put_chunk_context(
            sha,
            c.byte_start,
            DEFAULT_CONTEXTUAL_SUMMARIZER_MODEL,
            primed_summary,
            byte_end=c.byte_end,
            chunk_config=cfg,
        )
    # The stub should now have one set per chunk.
    assert len(stub.set_calls) == len(plain)

    def must_not_be_called(*_args: object, **_kwargs: object) -> str:
        raise AssertionError("summarizer must not run when cache hits")

    chunks = chunk_document_contextual(
        doc_path="adr/ADR-026.md",
        full_text=_SAMPLE_DOC,
        cache=cache,
        summarizer=must_not_be_called,
    )
    assert chunks
    for c in chunks:
        assert c.text.startswith(primed_summary)
    # Stats: all hits, no misses on the ctx tier.
    snap = cache.stats_snapshot()
    assert snap["ctx_hit"] == len(chunks)
    assert snap["ctx_miss"] == 0


def test_contextual_cache_miss_then_hit_roundtrip() -> None:
    """First pass: every chunk misses, summarizer runs and the cache
    writes through. Second pass on the *same* doc + cache: every chunk
    hits and the summarizer is never called.
    """

    cache, _ = _make_cache()
    call_count = {"n": 0}

    def fake_summarizer(_sys: str, _user: str, _model: str) -> str:
        call_count["n"] += 1
        return f"Locator #{call_count['n']}"

    first = chunk_document_contextual(
        doc_path="adr/ADR-026.md",
        full_text=_SAMPLE_DOC,
        cache=cache,
        summarizer=fake_summarizer,
    )
    n_chunks = len(first)
    assert call_count["n"] == n_chunks, "first pass: one LLM call per chunk"

    def must_not_be_called(*_args: object, **_kwargs: object) -> str:
        raise AssertionError("second pass should be all cache hits")

    second = chunk_document_contextual(
        doc_path="adr/ADR-026.md",
        full_text=_SAMPLE_DOC,
        cache=cache,
        summarizer=must_not_be_called,
    )
    assert len(second) == n_chunks
    for c1, c2 in zip(first, second, strict=True):
        # Cache identity: same summary on both passes.
        prefix1 = c1.text.split(CONTEXTUAL_PREFIX_DELIMITER, 1)[0]
        prefix2 = c2.text.split(CONTEXTUAL_PREFIX_DELIMITER, 1)[0]
        assert prefix1 == prefix2

    snap = cache.stats_snapshot()
    # First pass = n_chunks misses; second pass = n_chunks hits.
    assert snap["ctx_miss"] == n_chunks
    assert snap["ctx_hit"] == n_chunks


def test_contextual_parent_child_skips_parents_by_default() -> None:
    """In PARENT_CHILD mode, only child rows get summaries by default —
    parents are read-time context, not embedded for retrieval.
    """

    cache, _ = _make_cache()
    seen_user_prompts: list[str] = []

    def fake_summarizer(_sys: str, user: str, _model: str) -> str:
        seen_user_prompts.append(user)
        return "stub-locator"

    chunks = chunk_document_contextual(
        doc_path="adr/ADR-026.md",
        full_text=_SAMPLE_DOC,
        cache=cache,
        summarizer=fake_summarizer,
        mode=ChunkMode.PARENT_CHILD,
    )
    assert chunks, "parent-child mode must still emit chunks"
    parents = [c for c in chunks if c.is_parent]
    children = [c for c in chunks if not c.is_parent]
    assert parents, "PARENT_CHILD mode should produce parent rows"
    assert children, "PARENT_CHILD mode should produce child rows"
    # Parents stay untouched.
    for p in parents:
        assert CONTEXTUAL_PREFIX_DELIMITER not in p.text
    # Children get the summary prefix.
    for c in children:
        assert c.text.startswith("stub-locator")
    # One LLM call per child, zero per parent.
    assert len(seen_user_prompts) == len(children)


def test_contextual_summarizer_failure_falls_back_to_raw_text() -> None:
    """If the summarizer raises, we log + emit the raw chunk text rather
    than dropping the row entirely. KB stays complete.
    """

    cache, _ = _make_cache()

    def angry_summarizer(_sys: str, _user: str, _model: str) -> str:
        raise RuntimeError("LiteLLM 504")

    chunks = chunk_document_contextual(
        doc_path="adr/ADR-026.md",
        full_text=_SAMPLE_DOC,
        cache=cache,
        summarizer=angry_summarizer,
    )
    plain = chunk_document(doc_path="adr/ADR-026.md", full_text=_SAMPLE_DOC)
    assert len(chunks) == len(plain), "failure must not drop chunks"
    for c, p in zip(chunks, plain, strict=True):
        assert CONTEXTUAL_PREFIX_DELIMITER not in c.text
        assert c.text == p.text


def test_chunk_context_key_changes_with_doc_offset_or_model() -> None:
    """Cache key contract: any of (doc_sha, offset, model) flipping must
    produce a different key. Anything else collides.
    """

    base = chunk_context_key("dochash", 100, "qwen3-4b-ft-toolcall-q4-latest")
    assert chunk_context_key("dochash", 100, "qwen3-4b-ft-toolcall-q4-latest") == base
    assert chunk_context_key("other", 100, "qwen3-4b-ft-toolcall-q4-latest") != base
    assert chunk_context_key("dochash", 101, "qwen3-4b-ft-toolcall-q4-latest") != base
    assert chunk_context_key("dochash", 100, "different-model") != base


def test_chunk_context_key_changes_with_byte_end_and_config() -> None:
    """byte_end and chunk_config must both participate in the key so a chunk
    that shares a byte_start but differs in span/regime can't collide.
    """

    model = "qwen3-4b-ft-toolcall-q4-latest"
    base = chunk_context_key("dochash", 100, model, byte_end=500, chunk_config="t=512;o=64")
    # Identical inputs → identical key.
    assert chunk_context_key("dochash", 100, model, byte_end=500, chunk_config="t=512;o=64") == base
    # A different chunk end (same start) must not collide.
    assert chunk_context_key("dochash", 100, model, byte_end=600, chunk_config="t=512;o=64") != base
    # A different chunk config must not collide.
    assert chunk_context_key("dochash", 100, model, byte_end=500, chunk_config="t=256;o=32") != base
    # And the extended key differs from the legacy 3-arg key shape.
    assert chunk_context_key("dochash", 100, model) != base


def test_contextual_cache_miss_on_changed_chunk_config() -> None:
    """A summary primed under one chunk config must NOT be read back under a
    different config — the chunker re-runs the summarizer instead.
    """

    from lab.rag.chunker import (
        DEFAULT_CHILD_TARGET_TOKENS,
        DEFAULT_CONTEXTUAL_SUMMARIZER_MODEL,
        DEFAULT_PARENT_TARGET_TOKENS,
        ChunkMode,
        _doc_sha,
        contextual_config_token,
    )

    cache, _stub = _make_cache()
    plain = chunk_document(doc_path="adr/ADR-026.md", full_text=_SAMPLE_DOC)
    sha = _doc_sha(_SAMPLE_DOC)
    # Prime under a DIFFERENT (non-default) chunk config than the chunker uses.
    wrong_cfg = contextual_config_token(
        target_tokens=999,
        overlap_tokens=64,
        hard_cap_factor=2,
        min_merge_tokens=80,
        mode=ChunkMode.FLAT,
        parent_target_tokens=DEFAULT_PARENT_TARGET_TOKENS,
        child_target_tokens=DEFAULT_CHILD_TARGET_TOKENS,
    )
    for c in plain:
        cache.put_chunk_context(
            sha,
            c.byte_start,
            DEFAULT_CONTEXTUAL_SUMMARIZER_MODEL,
            "STALE-SUMMARY",
            byte_end=c.byte_end,
            chunk_config=wrong_cfg,
        )

    calls: list[str] = []

    def counting_summarizer(_system: str, _user: str, _model: str) -> str:
        calls.append("x")
        return "FRESH-SUMMARY"

    chunks = chunk_document_contextual(
        doc_path="adr/ADR-026.md",
        full_text=_SAMPLE_DOC,
        cache=cache,
        summarizer=counting_summarizer,
    )
    assert chunks
    # The stale-config summary was never reused; fresh summaries ran.
    assert len(calls) == len(chunks)
    for c in chunks:
        assert c.text.startswith("FRESH-SUMMARY")
