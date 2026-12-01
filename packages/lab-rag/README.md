# lab-rag

Retrieval-augmented generation primitives: chunker, embedder, LanceDB index,
fetchers (PDF/HTML/SPA), BM25 + dense hybrid, cross-encoder rerank, cache,
hype/expand, retrieval eval.

Namespace: `lab.rag.*`. Depends on lab-core. Below `lab.agent` / `lab.platform`
in the ADR-017 DAG (it cannot import them).

## Shared Context Fabric contract

`lab-rag` is the retrieval half of the **shared** Context Fabric. The
fleet-scoped `kb_name` / shared-KB-root boundary is what ships here. A
body-owned sealed KB, a Bundle knowledge declaration, and an artifact-local
retrieval namespace are explicitly **out of scope** (`→bundle-campaign`,
Decision K) — do not add per-agent vector DBs in this package.

- **Ingest** — `lab.rag.ingest.build_kb()` turns provenance-bearing sources into
  dense+BM25 LanceDB rows (retaining `source_id`, char span, section path) plus
  a versioned `Manifest` (KB/chunk formats, recipe, models, sources, stats,
  eval record).
- **Retrieve** — `lab.rag.index.hybrid_query()` (RRF or alpha fusion, optional
  rerank, parent expand/dedup, HyPE, opt-in multi-query). Rerank + multi-query
  are **off by default**. Agent-facing wrapper: `lab.agent.tools.kb_query`.
- **Typed context** — retrieval hits convert into the canonical
  `lab.platform.context_pack.ContextPack` via `EvidenceItem.from_kb_hit`
  (adapter lives above `lab.rag`; this package never imports the pack).

## Certified paths & known state (2026-07-16)

- **LanceDB 10-row BM25 bug** (`to_arrow()` capped at 10 rows) is **fixed** on
  the retrieval + eval paths (commit `0ff9790`, 2026-07-14; parent-fallback
  follow-up `8a0e75c`) and regression-tested (`tests/unit/test_rag_index.py`).
- **Pre-fix evidence is quarantined.** Every finding/EXP whose retrieval result
  predates `0ff9790` is marked `DO-NOT-CITE (pre-0ff9790 retrieval path)`; the
  disposition ledger is `analysis/retrieval-evidence-audit-2026-07-16.md`
  (census: `analysis/retrieval_evidence_census.py --verify`).
- **Query rewrite**: two live shapes (the production `hybrid_query(multi_query=
  True)` path via `lab.rag.expand`, and the ADR-047 `query_rewrite` abstraction
  whose default caller is a no-network stub). Reconciliation to one production
  route is **gated on EXP-057** (CF-03/CF-04), which is **compute-blocked** and
  not yet certified. Do not treat the ADR-047 modes as production until then.
- **Retrieval certification** on the fixed path (EXP-051, CF-02) is
  **compute-blocked / pending**; the c3-batch-D admission scaffolding
  (`dispatch_allowed: false`) is present but not run.

See `docs/runbooks/context-fabric.md` for the full shared-boundary contract and
`analysis/layers-to-shipped-2026-07-16/cert-context-fabric.md` for the current
maturity certificate.
