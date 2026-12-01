---
doc_id: runbook-kb-lifecycle
title: Runbook — KB lifecycle (build → seal → version → invalidate → serve)
zone: lab
kind: runbook
status: active
owner: m
created: '2026-06-18'
last_updated: '2026-06-18'
last_verified: '2026-06-18'
tags:
- lab
- runbook
- rag
- kb
- lifecycle
- f-028
- contextual-retrieval
depends_on:
- kind: doc
  target: f-028-rag-integration-posture
- kind: doc
  target: adr-013-action-authorization
- kind: code
  target: packages/lab-rag/src/lab/rag/manifest.py
- kind: code
  target: packages/lab-rag/src/lab/rag/cache.py
- kind: code
  target: packages/lab-rag/src/lab/rag/index.py
- kind: code
  target: packages/lab-agent/src/lab/agent/tools/kb_query.py
- kind: doc
  target: adr-004-reliability-discipline
- kind: doc
  target: exp-004c
- kind: doc
  target: f-007-reranker-validation-refuted
- kind: code
  target: scripts/build_lab_self_contextual_kb.py
- kind: code
  target: scripts/build_lab_self_kb.py
- kind: code
  target: scripts/migrate-kbs-bash-to-minio.sh
---

# Runbook — KB lifecycle

> F-028 gate #6: "A runbook for KB lifecycle — build, seal, version,
> invalidate, serve-from-sealed. Currently
> `contextual-retrieval-implementation.md` is the only RAG runbook."
> This document closes that gate.

Covers every lab KB at `~/db/kb/<name>/`, including the two sealed
today (`bash`, `lab-self`) and the paused-in-flight
`lab-self-contextual`. Companion to
`docs/runbooks/contextual-retrieval-implementation.md` (which covers
the contextual-chunker technique itself).

## 1. Overview

A "lab KB" is a directory under `~/db/kb/<name>/`:

```
~/db/kb/<name>/
  manifest.yaml           # source of truth — lab.rag.manifest.Manifest
  chunks/chunks.jsonl     # raw chunks (no embeddings)
  index/chunks.lance/     # LanceDB dataset (dense + sparse JSON)
```

KBs are the corpus `lab.agent.tools.kb_query` reads when an agent
body asks "what does the lab already know about X". Builders:

| KB                       | Builder                                                       | Status (2026-06-18)                                  |
|--------------------------|---------------------------------------------------------------|------------------------------------------------------|
| `bash`                   | (legacy, MinIO-migrated; see `scripts/migrate-kbs-bash-to-minio.sh`) | sealed, 500 sources                            |
| `lab-self`               | `scripts/build_lab_self_kb.py`                                | sealed 2026-06-17 14:01Z, 234 docs / 1993 chunks     |
| `lab-self-contextual`    | `scripts/build_lab_self_contextual_kb.py` (PAUSED)            | **paused mid-build** — ~140/239 docs processed       |

### `ctx:*` contextual-chunk summaries

The contextual chunker (Anthropic 2024-09 — see
`contextual-retrieval-implementation.md`) caches each chunk's
LLM-authored locator paragraph at
`ctx:{sha256_short(model | doc_sha | chunk_offset)}`. TTL 30 days
(`CTX_TTL_SEC` in `lab.rag.cache`). Resume re-uses these
summaries instead of re-paying the LLM round-trip.

### Why `lab-self-contextual` is paused

The user paused the contextual build on 2026-06-17 ("pause the kb
run again, dont start it again until i tell you", repeated 3×
after a pre-commit stash/restore race twice reverted the on-disk
stub). Current state:

- `scripts/build_lab_self_contextual_kb.py` is a `chmod 0444`
  sentinel that prints a pause notice and exits non-zero.
- The original is preserved verbatim at
  `scripts/build_lab_self_contextual_kb.py.PAUSED-BY-USER`.
- 1341 `ctx:*` summaries intact in Valkey (§7).

**Do not resume without explicit user authorization.** See §8 for
the preconditions checklist.

## 2. Build

Builders are documented contracts here; they are **not** dispatched
from a runbook. The user (or an authorized session) runs them.

### 2.1 `build_lab_self_kb.py` (the plain builder)

Discovers markdown under `/data/lab/code/docs/{adr,exp,findings,
runbooks,log,plans,protocols,sops,reports,model-cards}` (skips
`docs/research/`), chunks FLAT structural-markdown (512 / 64
tokens), embeds via `qwen3-embedding:8b-q8_0` (4096 dims),
computes BM25 sparse postings, writes the LanceDB table +
`chunks/chunks.jsonl`, and writes `manifest.yaml` with
`status: sealed` on success. Idempotent — re-running rebuilds the
LanceDB table from scratch via `lab.rag.index.replace_table`. Does
not touch the Tier-3 `ctx:*` cache.

### 2.2 `build_lab_self_contextual_kb.py.PAUSED-BY-USER` (paused contextual builder)

Mirrors the plain builder but routes every chunk through
`chunk_document_contextual()`, which calls
`DEFAULT_CONTEXTUAL_SUMMARIZER_MODEL`
(`qwen3-4b-ft-toolcall-q4-latest`) to author a locator paragraph
prepended to the chunk text before embedding. Summaries cache at
`ctx:{sha256_short(model | doc_sha | chunk_offset)}`. Re-run hit
rate >99%; only edited docs re-summarize. Manifest records
`models.chunker.contextual_retrieval: true` plus
`models.chunker.contextual_summarizer_model` so downstream readers
can tell vanilla and contextual KBs apart.

Resume path (do NOT execute without authorization):

```bash
# 1. Confirm preconditions in §8 are all green.
# 2. Restore the original script:
mv /data/lab/code/scripts/build_lab_self_contextual_kb.py.PAUSED-BY-USER \
   /data/lab/code/scripts/build_lab_self_contextual_kb.py
# 3. Run under jobs-status (the script wraps itself with Job(label=...)):
cd /data/lab/code
uv run python scripts/build_lab_self_contextual_kb.py
```

The script writes to `~/db/kb/lab-self-contextual/` and is idempotent
across `chunks/chunks.jsonl` / `index/chunks.lance/` / `manifest.yaml`.

## 3. Seal

A KB is "sealed" when its manifest declares `status: sealed`
(`BuildStatus` literal in `lab.rag.manifest`). Builders set this on
the success path; manual sealing means re-writing the manifest.yaml.

The seal carries three guarantees:

1. **Manifest hash baseline.** `kb_version_token(manifest)` (in
   `lab.rag.cache`) prefers an explicit `kb_version` field and
   falls back to a sha256-short of the manifest body. Editing the
   manifest body silently flips the token and busts the Tier-2
   rerank cache (`rrk:*`).
2. **Embedder + chunker config frozen.** `models.embedding.{name,
   dimensions}`, `models.chunker.*`, and the format versions
   describe the table schema — mutating them needs a rebuild,
   not an in-place edit (see §5).
3. **Stats locked.** `stats.{chunk_count, doc_count, source_count,
   ...}` are point-in-time observations, not re-derived at query
   time.

### Sealing checklist

After a successful build:

- `manifest.yaml` contains `status: sealed`.
- `chunks/chunks.jsonl` line count == `stats.chunk_count`.
- `count_rows(kb_dir)` == `stats.chunk_count`.
- (optional, manual) Snapshot before further mutation:
  `cp -a ~/db/kb/<name> ~/db/kb/_sealed/<name>-vX.Y-YYYY-MM-DD/`.

## 4. Version

### 4.1 Naming scheme

KBs are versioned by directory name when an immutable copy is
wanted:

```
lab-self-kb-v0.1-2026-06-17     # current sealed plain build
lab-self-contextual-v0.1-…      # produced once §8 preconditions clear
```

The live working copy stays at `~/db/kb/<name>/`. Versioned
snapshots go in `~/db/kb/_sealed/` when manually captured. The
`bash` KB at `~/db/kb/bash/` mirrors to MinIO via
`scripts/migrate-kbs-bash-to-minio.sh` (`s3://lab-corpora/bash/`).

### 4.2 Telling `kb_query` which version to read

`lab.agent.tools.kb_query` resolves `kb_name` to
`${LAB_KB_ROOT}/<kb_name>/` (`LAB_KB_ROOT` defaults to `~/db/kb/`;
sandboxed to `/kb` RO). Agents pin to a frozen snapshot by passing
`kb_name="lab-self-kb-v0.1-2026-06-17"`, or get live HEAD with
`kb_name="lab-self"`.

### 4.3 The `kb_version` field on `Manifest`

Optional explicit string for cache-namespace control. When unset,
`kb_version_token()` derives it from a manifest-body hash — so
any manifest edit transparently flips the namespace. Set
explicitly to share a cache namespace across builds (e.g., a
metadata-only edit that shouldn't bust caches).

## 5. Invalidate

Cache invalidation is automatic and namespace-driven — the lab never
runs `SCAN+DEL` against Valkey. When a token flips, the old keys
become unreachable and Valkey's `allkeys-lru` evicts them as new
keys land.

### 5.1 Tier-2 rerank cache (`rrk:*`)

Namespaced by `kb_version` (per §4.3). A KB rebuild that changes the
manifest body automatically invalidates rerank results for that KB.
TTL is also bounded at `RERANK_TTL_SEC = 3600` (1h) so dead keys
don't linger past an hour in the worst case.

### 5.2 Tier-3 contextual-summary cache (`ctx:*`)

Key shape: `ctx:{sha256_short(summarizer_model | doc_sha |
chunk_offset)}`. The doc-SHA piece is computed over the **entire
document text**, so editing one byte in a markdown source
invalidates every chunk's summary in that doc on the next rebuild
(this is the right behaviour — reordering sections changes every
chunk's surrounding context). TTL is 30 days
(`CTX_TTL_SEC = 30 * 86_400`).

### 5.3 When to invalidate manually

- **Source-document edits.** Auto — next build sees a new doc-SHA
  and re-summarizes.
- **Embedder upgrade.** Rebuild from scratch (`replace_table`
  drops + recreates); manifest-body change auto-flips Tier-2.
- **Summarizer upgrade.** Auto — bumping
  `models.chunker.contextual_summarizer_model` flips both Tier-2
  (manifest body) and Tier-3 (`ctx:` key namespace).
- **Contamination amendment (ADR-004, 2026-06-17).** When a KB
  whose contents may overlap a training mix changes its
  contamination-check criterion, manually re-stamp `kb_version`
  to a new explicit value and rebuild. No `ctx:*` invalidation
  needed unless source text also changed.

### 5.4 Hard wipe (last resort)

If a corrupted KB needs a full reset:

```bash
rm -rf ~/db/kb/<name>/                       # remove the KB directory
redis-cli -s /run/user/1000/valkey.sock \
  --scan --pattern 'ctx:*' | xargs -r redis-cli DEL    # only if summarizer model also changed
redis-cli -s /run/user/1000/valkey.sock \
  --scan --pattern 'rrk:*' | xargs -r redis-cli DEL    # rerank cache reset
# then rebuild from §2.
```

`emb:*` (Tier-1) is keyed on `(query, model_id)` and unrelated to KB
identity — it survives KB rebuilds and only flips when the
embedding model id changes.

## 6. Serve from sealed

Production serve path is `lab.agent.tools.kb_query` (FastMCP stdio
server, registered as the `kb_query` MCP tool). Body adoption
inventory: see F-028 §"Body adoption".

### 6.1 Tool contract

Args: `kb_name`, `query`, optional `k`, `rerank`,
`expand_to_parent`, `dedupe_by_parent`, `filter_authority`.
Returns `{hits, kb_status}` on success or `{hits: [], error: ...}`
on failure — missing infra is a **result, never an exception**.
`kb_name` is regex-gated `^[A-Za-z0-9][A-Za-z0-9._-]*$` to prevent
path escape; the mount is read-only in the sandbox regardless.

### 6.2 Relationship to `hybrid_query(rerank=...)`

`kb_query` delegates to `lab.rag.index.hybrid_query` — Stage-1
hybrid (RRF default, alpha-blend reachable) plus optional Stage-2
cross-encoder rerank. Rerank is **OFF by default** post-EXP-004c
(F-007 amendment); callers opt in with `rerank=True`. When
enabled, results cache to Tier-2 `rrk:*` keyed by `kb_version` so
a KB rebuild invalidates transparently. `hybrid_query`
short-circuits to `[]` on missing `<kb_dir>/index/` or 0-row table
— a half-built KB never burns GPU time.

### 6.3 Action-authorization classification (ADR-013)

`kb_query` is classified as `external_read` under ADR-013 (no
mutation, retrieves from the read-only mount). Agents in any tier
may call it without human-approve gating. The capability is granted
by default to bodies that import the tool (`synthesizer` today; 3
more researcher bodies in F-028 #2).

### 6.4 Reading from a sealed snapshot

To pin an agent to a frozen KB version: snapshot
(`cp -a ~/db/kb/lab-self ~/db/kb/lab-self-kb-v0.1-2026-06-17/`),
then bodies pass `kb_name="lab-self-kb-v0.1-2026-06-17"`. The live
`~/db/kb/lab-self/` can be rebuilt independently; pinned agents
keep reading the snapshot. The two KBs' `kb_version_token` values
diverge on `created_at` / `last_refreshed_at` if nothing else, so
Tier-2 rerank cache namespaces don't collide.

## 7. The 1341 cached `ctx:*` summaries

The paused contextual build accumulated **1341 chunk-context
summaries** in Valkey before it was halted. They are keyed by
`(summarizer_model, doc_sha, chunk_offset)` and persist for 30 days
from last write (`CTX_TTL_SEC`).

### 7.1 Inspect

```bash
# Count keys (run from a session with valkey access — TBD: socket path
# varies; the in-tree default is whatever `lab.core.settings.redis_url`
# resolves to. From host shell, the Valkey daemon at :6379 or the
# unix socket under /run/user/1000/ are the two candidates).
redis-cli keys 'ctx:*' | head
redis-cli keys 'ctx:*' | wc -l    # should report 1341

# Spot-check one entry (raw UTF-8 summary text):
redis-cli get "$(redis-cli keys 'ctx:*' | head -1)"
```

### 7.2 Retention policy

- **30-day TTL** is the floor — untouched keys evict. A resumed
  build hitting an evicted key re-pays the ~600-1200 ms cold
  LLM round-trip.
- **Manual flush** only when the summarizer model changes (and
  even then optional — the key namespace already changes).
- **Do not flush before resuming the paused build.** The 1341
  cached summaries are why the resume cost is bounded by the ~100
  unprocessed docs (~600 chunks), not by the full 1993.

### 7.3 What's in there

Each value is a 50-150 token UTF-8 string written by
`qwen3-4b-ft-toolcall-q4-latest` describing where the chunk fits
in its source document. Prompt template:
`contextual-retrieval-implementation.md`.

## 8. Resume preconditions

Before un-pausing `build_lab_self_contextual_kb.py`, every line
below must be green. This is the explicit checklist F-028 #6 asks
for.

- [ ] **User authorization recorded.** The user has said, in this
      session, "resume the contextual KB build" (or equivalent).
      The pause stub at
      `scripts/build_lab_self_contextual_kb.py` is in place
      precisely because past sessions inferred authorization that
      wasn't there.
- [ ] **GPU window.** `vram` shows the 3080 Ti has ≥6 GB free for
      the embedder (`qwen3-embedding:8b-q8_0`) plus the
      summarizer (`qwen3-4b-ft-toolcall-q4-latest` via Ollama).
      No competing sweep is loaded. Wall-clock estimate post-resume:
      ~12 min for the remaining ~600 chunks plus embedding pass.
- [ ] **Contamination amendment compliance (ADR-004,
      2026-06-17).** The lab-self KB is sourced from in-repo docs —
      these are not part of any FT training mix the lab maintains,
      so the contamination check is structurally satisfied. Confirm
      no docs added since the pause are sourced from an external
      training corpus the embedder or summarizer was trained on.
- [ ] **`ctx:*` cache freshness.** `redis-cli keys 'ctx:*' | wc -l`
      reports ≈1341 (allow a few evictions if the 30-day TTL has
      started bumping). If the count has dropped meaningfully,
      budget for re-summarization on those docs.
- [ ] **Manifest hash baseline preserved.** No edits to
      `~/db/kb/lab-self-contextual/manifest.yaml` since the pause
      (or no manifest exists yet because the seal step never
      reached). The chunker + embedder + summarizer config in
      `lab.rag` is unchanged from the 2026-06-17 build (verify
      `models.chunker.contextual_summarizer_model` matches
      `DEFAULT_CONTEXTUAL_SUMMARIZER_MODEL`).
- [ ] **No competing pre-commit-stash dispatch.** Per the
      autonomous-dispatch committer pattern memory, >3 parallel
      sessions committing into `/data/lab/code` race the
      pre-commit auto-stash. Confirm only this session will write
      until the build's commit lands.
- [ ] **Valkey reachable from the dispatch session.** TBD: the
      build script's `RagCache(kb_name="lab-self-contextual")`
      connects through `lab.core.settings.redis_url`; the sandbox
      this runbook was written in could not reach Valkey at
      `127.0.0.1:6379` or `/run/user/1000/valkey.sock`. The
      resuming session must be outside the sandbox or carry the
      correct carve-out.

When every box is green, follow §2.2 to swap the stub for the
original and run the build under `jobs-status`. On completion the
script writes `~/db/kb/lab-self-contextual/manifest.yaml` with
`status: sealed`; take a versioned snapshot per §4.1 once verified.

## Related

- `docs/findings/F-028-rag-integration-posture.md` — audit naming
  this runbook as gate #6.
- `docs/runbooks/contextual-retrieval-implementation.md` — the
  technique behind the contextual builder.
- `docs/adr/ADR-013-action-authorization.md` — `kb_query`
  classification (`external_read`).
- `docs/adr/ADR-004-reliability-discipline.md` — 2026-06-17
  contamination-probe amendment.
- `packages/lab-rag/src/lab/rag/{manifest,cache,index}.py` —
  schema, cache namespaces, hybrid query.
- `packages/lab-agent/src/lab/agent/tools/kb_query.py` — FastMCP
  production serve path.
