---
doc_id: adr-007-rag-registry
title: 'ADR-007: Content-addressed RAG registry (KB-as-view)'
zone: lab
kind: adr
status: parked
owner: m
created: '2026-05-27'
last_updated: '2026-07-24'
last_verified: '2026-07-24'
depends_on:
- kind: doc
  target: adr-001-storage-stack
- kind: doc
  target: adr-006-dvc-kb-versioning
- kind: doc
  target: 2026-05-27-rag-registry-spec
- kind: doc
  target: adr-024-remove-dvc-favor-minio
tags:
  - lab
  - adr
  - rag
  - kb
  - registry
  - tier-h
---

# ADR-007: Content-addressed RAG registry (KB-as-view)

Status: Parked 2026-06-15 (was: proposed 2026-05-27).
Date: 2026-05-27
Deciders: Matt Rachlin
Companion spec: `~/docs/specs/2026-05-27-rag-registry-spec.md`

## Context

After Phases 6h, 7-12, and the EXP-004 series, the lab has:
- One sealed KB (bash, ~4600 chunks) and a roadmap that adds at least 3
  more in the near term (kubectl, git, claude-code per the kb-builder
  proving plan; plus dataset-derived KBs from Tier H5 acquisitions).
- A per-KB pipeline (fetch → normalize → chunk → embed → enrich →
  LanceDB) at `~/code/experimental/kb-builder/` and `packages/lab-rag/`.
- DVC versioning per-KB directory (ADR-006).

Three forces are now pulling in the opposite direction from the per-KB
pattern:

1. **Compute waste.** Multiple KBs will draw on overlapping sources
   (e.g., a Python KB and a general-developer KB both reference common
   tooling docs). Per-KB pipelines re-fetch, re-chunk, and re-embed the
   same bytes. At our current embedding cost of ~30 GPU-minutes per
   bash-scale KB, this compounds quickly.

2. **Experiment friction.** EXP-003c (embedding-model ablation) and
   EXP-004d (rerank on noisier KB) need clean A/B over the *same chunks*
   with different models or different rerank configurations. The per-KB
   pipeline makes this expensive — every model swap is a rebuild.

3. **Provenance and cross-KB analytics.** "Which sources show up in the
   most KBs?" "Which chunks are dead weight?" "What's the dedup ratio
   across our content?" — none answerable without a centralized,
   content-addressed view.

## Decision

Adopt a **content-addressed RAG registry** as the source of truth for
all source documents, chunks, embeddings, and enrichments. Knowledge
bases become metadata-only **views** over the registry, defined by a
chunk-membership table plus per-KB metadata.

Architectural shape:
- Postgres holds the registry tables (source_docs, chunks, embeddings,
  chunkers, embedding_models, knowledge_bases, kb_chunks,
  enrichment_kinds, chunk_enrichments, enrichment_embeddings)
- LanceDB holds vector data, one table per embedding model
- MinIO holds raw bytes + normalized text blobs
- **Versioning is by content-addressed manifest, not DVC (ADR-024).** The
  registry is already content-addressed (every source doc / chunk / embedding
  keys on sha256), so a snapshot is a `registry-manifest.json` recording the
  per-artifact `{path, size, sha256, s3_url}` set — the same manifest shape
  ADR-024 adopted for `kbs/<name>/manifest.json` — plus the Postgres registry
  tables captured under `lab.core.manifest` v2 run-level hashing. Restore is
  `mc cp --recursive` against the manifest's S3 URLs; there is no `.dvc/`
  pointer layer. (Original 2026-05-27 draft said "DVC versions the registry
  as a single artifact bundle"; superseded by ADR-024 — see the 2026-07-24
  design-refresh below.)

Per-KB CLIs and the `kb` MCP surface stay the same; the implementation
delegates to `lab.rag.registry`.

Full schema, hashing conventions, license model, and acceptance
criteria are in the spec at
`~/docs/specs/2026-05-27-rag-registry-spec.md`.

## Consequences

### Positive
- Embed-once, reuse-everywhere; first 5 overlapping KBs expected to
  produce 1.5×-3× compute savings, compounding from there
- KB-as-view: new KBs over existing content are metadata-only operations
- Clean A/B for embedding models and chunkers on identical chunks
- Stable provenance: every chunk traces to source bytes, license,
  fetcher, timestamp
- Re-embedding is incremental: enumerate missing `(chunk, model)` pairs
- Cross-KB analytics become trivial SQL
- License-policy enforcement at attach time

### Negative
- Schema migration of the bash KB is one-shot work (see spec
  §Migration) and must be verified retrieval-eval-equivalent before
  cutover
- Storage grows linearly with `chunker × model` combinations; needs
  garbage collection discipline
- A single registry tier becomes a coupling point — bugs affect every
  KB; canary discipline is required
- LanceDB single-table-per-model design needs sharding strategy beyond
  ~10M chunks (deferred until measured)
- Registry snapshots grow the MinIO object count linearly with
  `chunker × model` combinations; the manifest-hash layer (ADR-024) needs
  garbage-collection discipline just as the DVC cache would have

### Neutral
- LanceDB stays as the vector backend
- `lab.rag` surface (chunker, embedder, fetchers, rerank, cache, hype,
  expand) stays; the orchestration of these moves through the registry
- The `kb` MCP server surface stays identical to consumers

## Alternatives considered

1. **Status quo (per-KB pipelines)**. Lowest implementation cost; highest
   ongoing compute cost; blocks the experiments we want to run.

2. **LangChain `CacheBackedEmbeddings` only**. Caches at the embedding
   layer but leaves chunking + source duplication unsolved. Half-measure.

3. **External feature store (FEAST, Hopsworks)**. Right shape but
   over-engineered for our scale (10M-100M chunks predicted, not
   billions). Operational overhead unjustified.

4. **Per-source-domain physical sharding** (e.g., one Postgres + LanceDB
   per source domain). Higher dedup at the cost of cross-domain analytics
   and KB construction. Deferred until measured to be needed.

5. **Vector lakehouse (Iceberg + LanceDB)**. Promising 2024-26 trend
   but tooling immature for our scale. Revisit at the 10M+ chunk
   threshold.

## Implementation tracking

- Spec: `~/docs/specs/2026-05-27-rag-registry-spec.md` (this ADR codifies
  it)
- Slot: Tier H, sub-phase H2.5 (~5-8 dev-days)
- Bash KB migration is the acceptance gate; experiments in Tier C
  (EXP-003c, EXP-004d) benefit immediately afterward

## Revisions to prior ADRs

- **ADR-006** (DVC for KB versioning, MinIO remote) — already **superseded
  by ADR-024** (DVC removed lab-wide in favour of MinIO + manifest hashes).
  This ADR no longer inherits ADR-006's DVC pattern; it versions the registry
  with the ADR-024 manifest-hash model instead (see Decision, architectural
  shape). ADR-006 remains in the doc graph as historical context.

## Triage 2026-06-15

Moved from `proposed` to `parked` during the first-pass ADR triage
(`docs/adr/_triage-2026-06-15.md`). The decision content is sound but
the implementation slot (Tier H sub-phase H2.5) has not started, and
no current experiment is blocked on this ADR landing. Parking
acknowledges the registry pattern is still our intended direction
without forcing a premature accept of a multi-week piece of work that
the roadmap has not made room for. ADR-024 (DVC removal in favour of
MinIO, already `accepted`) shifts the storage-tier shape underneath
this ADR; when H2.5 reopens, ADR-007 will need a follow-up checking
whether registry-bundle DVC is still the right approach given that
DVC is on its way out. `packages/lab-rag/CLAUDE.md` continues to mark
`lab.rag.registry` as "(planned, Tier H2.5)" — left as-is to match
this parked-but-still-intended status.

## Design-refresh 2026-07-24

The follow-up the 2026-06-15 triage promised. ADR-024 (accepted 2026-06-15)
removed DVC lab-wide in favour of MinIO + `manifest.json` sha256 provenance,
which shifted the storage-tier shape underneath this ADR's original
"registry-bundle DVC" versioning choice. That choice is now refreshed: the
registry versions via a content-addressed `registry-manifest.json` (the same
`{path, size, sha256, s3_url}` shape ADR-024 adopted for `kbs/<name>/`) plus
`lab.core.manifest` v2 run-level hashing — **no DVC layer**. This is a
design-coherence refresh only: the ADR **stays `parked`** (the Tier-H2.5
implementation slot has not reopened and no current experiment is blocked on
it), and the registry pattern remains the intended direction. The Decision,
Consequences, and "Revisions to prior ADRs" sections above were updated in
place to match; nothing about the KB-as-view architecture itself changed.
