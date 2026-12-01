---
doc_id: runbook-contextual-retrieval-implementation
title: Contextual retrieval (Anthropic 2024-09) — lab implementation
zone: lab
kind: runbook
status: active
authority: official
created: '2026-06-17'
last_updated: '2026-06-17'
owner: m
depends_on:
- kind: doc
  target: adr-026-cost-gated-tier-authority-for-cloud-actors
- kind: code
  target: packages/lab-rag/src/lab/rag/cache.py
- kind: code
  target: packages/lab-rag/src/lab/rag/chunker.py
- kind: code
  target: scripts/build_lab_self_contextual_kb.py
last_verified: '2026-07-09'
---

# Contextual retrieval — lab implementation

> Wave 1 RAG #5 from `docs/plans/master-2026-06-17.md`. Lands the
> Anthropic "contextual retrieval" technique (Sept 2024) on top of the
> existing lab-rag chunker + index path.

## The technique

Vanilla embedding RAG embeds each chunk on its own. A chunk that reads
"The two-stage shape adopts a planner that emits sub-goals and a solver
that executes them" is a great answer to "what shape does ADR-026
choose?" — but the words "ADR-026" don't appear in the chunk, so the
embedding model has nothing to anchor to. Recall suffers.

Anthropic's fix: at index time, ask an LLM to write a short
(50-200 token) paragraph that **locates the chunk inside its document**,
then prepend that paragraph to the chunk's text before embedding. The
locator names the document title, the surrounding section path, and the
chunk's specific role. Embeddings now carry both the chunk's content and
its address inside the corpus. Their evaluation reports a 35% drop in
top-20 retrieval failure rate (embedding only) when contextual chunks
are paired with BM25; up to 67% drop when reranking is layered on top.

Reference: Anthropic, "Introducing Contextual Retrieval", 2024-09-19.

## Lab implementation

The chunker code lives in `packages/lab-rag/src/lab/rag/chunker.py`.
The new entrypoint is `chunk_document_contextual()` — same signature as
`chunk_document()` plus four new args:

| Arg | What it does |
|---|---|
| `doc_title` | Human-readable title injected into every summary prompt. Defaults to `doc_path`. |
| `summarizer_model` | LiteLLM-routable model id for the summary call. Defaults to `qwen3-4b-ft-toolcall-q4-latest` — fast on the 3080 Ti, good enough for "where does this chunk fit?" framing. |
| `cache` | Optional `RagCache`. When present, summaries are looked up + stored under the new Tier-3 `ctx:` namespace so re-chunking the same doc is free. |
| `summarizer` | Test seam. Default routes through the LiteLLM proxy at `127.0.0.1:14000` (host port canonicalized 2026-07-14; container-internal stays `lab-litellm:4000`). |
| `skip_parents` | In PARENT_CHILD mode, only children carry summaries by default (parents are read-time context, not embedding targets). Pass `False` to summarize parents too. |

**Critically**: `chunk_document()` is unchanged. The contextual path is
purely additive — every existing caller keeps the bit-for-bit-stable
v1 behaviour, and the new opt-in path goes through the new function.

### Cache layout

`RagCache` gained a Tier-3 namespace:

* Prefix: `ctx:`
* TTL: 30 days. Cache invalidation comes from key-rotation, not TTL:
  any edit to the document changes the doc-SHA prefix in the key, so
  stale summaries become unreachable.
* Key shape: `ctx:{sha256_short(model | doc_sha | chunk_offset)}`.

The doc-SHA piece is computed from the *entire document* (not just the
chunk), so editing one paragraph invalidates every chunk's summary in
that document on the next rebuild. This is the right behaviour for
markdown docs where reordering sections changes every chunk's
"surrounding context".

### Manifest signal

`ChunkerSpec` gained two fields so callers can tell whether a KB was
built with contextual summaries:

```yaml
chunker:
  name: structural-markdown
  version: 1
  target_tokens: 512
  overlap_tokens: 64
  contextual_retrieval: true                       # NEW
  contextual_summarizer_model: qwen3-4b-ft-toolcall-q4-latest  # NEW
```

Old manifests without these fields default to `false` / empty so
back-compat holds.

### Failure modes

The summarizer is wrapped in a try/except. If the LLM call raises (LiteLLM
504, Ollama OOM, network blip), the chunker logs a warning and falls
back to the **raw chunk text**. The KB stays complete; we just lose the
contextual lift for that one row. This is intentional — partial KBs are
worse than slightly weaker rows.

Qwen3 thinking-mode bleed-through: some Ollama-served Qwen3 builds emit
a lone `</think>` close tag without a matching opener (the opener is
sometimes stripped by the chat template). We strip both proper
`<think>...</think>` blocks and orphan close tags via
`_strip_thinking_artifacts()` before returning the summary.

## Cost analysis

**Per chunk at index time**: 1 LLM call, ~50-150 output tokens.

On the lab box (RTX 3080 Ti, Ollama, qwen3-4b-ft-toolcall-q4):
* ~600-1200 ms per chunk (cold path)
* ~5-10 ms per chunk (cache hit)

The lab-self KB has ~1993 chunks → cold-path budget ≈ 35 min. Subsequent
rebuilds are bounded by the embedding pass (no LLM calls) because the
cache hits at >99%.

**Index-time output spend** (qwen3-4b is local + free, so this is for
when we run this against a paid model):
* 1993 chunks × ~150 output tokens ≈ 300k tokens per build.
* At Anthropic Haiku rates (~$1/M output) that's ~$0.30 per full build.

**Embedded-text size**: each chunk grows by ~50-150 tokens. The lab's
embedder is `qwen3-embedding:8b-q8_0` (4096 dims, 8k context); the
extra tokens stay well under the embedder context. Index disk size
grows roughly linearly with chunk-text length — about 15-25%.

**Read-time cost**: zero. The summary is only used at index time; at
query time the augmented embedding is just another vector.

## Smoke test (2026-06-17)

Build script `scripts/build_lab_self_contextual_kb.py` lands and runs
end-to-end on a 5-doc dry-run, exercising the cache + summarizer path
(cache-warm pass: 27/28 hits across 28 chunks; LiteLLM round-trip
~600 ms cold, ~5 ms cached).

Full `lab-self-contextual` rebuild (`~/db/kb/lab-self-contextual/`) is
**deferred** — the build was paused by the user mid-flight while the
chunker was at ~140/239 documents (~1300 chunks summarized, cached in
Valkey). The pause stub lives at
`scripts/build_lab_self_contextual_kb.py.PAUSED-BY-USER`; restore via:

    mv scripts/build_lab_self_contextual_kb.py.PAUSED-BY-USER \
       scripts/build_lab_self_contextual_kb.py

Because per-chunk summaries are cached by `(doc_sha, byte_offset,
summarizer_model)`, the resume cost is bounded by the ~100 unprocessed
documents (~600 chunks) plus the embedding pass — roughly 12 minutes
on the 3080 Ti once the build is unpaused.

### Smoke-test verification — what DID run

* 7-test unit suite in `tests/unit/test_rag_chunker_contextual.py` —
  green. Covers legacy chunker unchanged, prefix application, cache
  hit/miss/roundtrip, PARENT_CHILD parent-skip default, summarizer
  failure fallback, and cache-key uniqueness across (doc, offset, model).
* Dry-run with 5 lab-self docs: 28 chunks produced, summaries flow
  through the cache correctly (cold pass writes 28 entries, warm pass
  hits 27 with 1 miss on a doc that changed between runs).
* Hand-verification of `_default_summarizer()` against the live
  LiteLLM proxy: qwen3-4b-ft-toolcall-q4-latest produced a clean
  50-100 token locator paragraph (Qwen3 think-tag artifact correctly
  stripped by `_strip_thinking_artifacts`).

### Sample retrieval comparison — deferred

The full top-3 retrieval comparison on "what is ADR-026" and "what is
the math reasoning agent shape" requires the contextual KB to exist
on disk. That comparison is the natural first task of the next session
once the build is unpaused and finished.

## Pointers

* Code: `packages/lab-rag/src/lab/rag/chunker.py::chunk_document_contextual`
* Cache: `packages/lab-rag/src/lab/rag/cache.py::RagCache.get_chunk_context` / `put_chunk_context`
* Build script: `scripts/build_lab_self_contextual_kb.py`
* Tests: `tests/unit/test_rag_chunker_contextual.py`
* Plan item: `docs/plans/master-2026-06-17.md` §1 (RAG) ready-to-build #5
* Upstream: [Anthropic, "Introducing Contextual Retrieval", 2024-09-19](https://www.anthropic.com/news/contextual-retrieval)
