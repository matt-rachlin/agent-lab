# CF-01 — retrieval quarantine ledger (2026-07-16)

Context Fabric layers-to-shipped, gap **CF-01** ("quarantine or re-verify every
pre-`0ff9790` retrieval claim"). This is the layers-to-shipped-scoped
claim-by-claim ledger over the full **affected-body census** the gap names. It
derives from — and stays row-for-row consistent with — the authoritative,
machine-verified census `analysis/retrieval-evidence-audit-2026-07-16.md`
(generated + checked by `analysis/retrieval_evidence_census.py`).

## The bug + the fix (taint origin)

lancedb 0.19.0 `Table.to_arrow()` silently returned only the first **10 rows**
while `count_rows()` reported the true count. `hybrid_query`'s BM25/sparse
candidate stage read the corpus via `to_arrow()`, so on **any KB with >10 rows**
the sparse half of every fused result scored against ≤10 rows — gutting BM25 and
the fusion it feeds.

- **Fix commit:** `0ff979002e35a76bf9cb8c56caa930eea3702bc8`
  ("fix(rag): full-corpus BM25 scan …"), **2026-07-14 08:19 -0400**.
- A document is **tainted** when its result of record was produced **before
  2026-07-14**, **reached `hybrid_query`** (directly or via `kb_query`) on a KB
  with **>10 rows**, and its cited numbers depend on the **fused
  (BM25-inclusive)** hit set. Dense-only reads and legs that never produced a
  fused result are **not** tainted.
- **EXP-053f is POST-fix** and is correctly **excluded** from the debt set
  (`docs/exp/EXP-053f-research-assistant-fact-recall-bespoke.md` carries no
  DO-NOT-CITE marker; census verify agrees).

## Disposition policy

The box GPU is scheduled compute (retrieval re-verification is CF-02, blocked),
so every tainted document receives the exact marker **`DO-NOT-CITE (pre-0ff9790
retrieval path)`** at its point of citation now, with a backlink to the census.
The marker is a **quarantine, not a deletion** — the finding/EXP content stays
but is not citeable until a post-fix re-run replaces or retires it. Old results
are **not silently reinterpreted**; they are marked.

## Ledger (CF-01 affected-body census)

| Document | Run timestamp | KB rows | Fusion / path | Reached `hybrid_query`? | Tainted (pre-`0ff9790`)? | Disposition |
|---|---|---|---|---|---|---|
| `docs/findings/F-006-rag-hybrid-wins-locals-need-kb.md` | 2026-05..2026-07-09 (EXP-003a/003b) | bash sealed, 4,620 chunks | hybrid alpha-blend + RRF (dense+BM25) | yes | **yes** | `DO-NOT-CITE`: hybrid-vs-endpoints + alpha-tuning claims scored BM25 vs ≤10/4,620 rows. The on/off kb_query-dependence direction survives; the magnitude is tainted. Re-run required. |
| `docs/exp/EXP-003b.md` | 2026-05..2026-07-09 | bash sealed, 4,620 chunks | kb_query hybrid (dense+BM25) | yes | **yes** | `DO-NOT-CITE`: source run for F-006 agent-success claims. |
| `docs/findings/F-054-exp-020-rag-held-out-reconfirms-f006-dependence.md` | 2026-07-08 (EXP-020) | pbs-agent-rag-held-v0.1, >10 | hybrid RRF (dense+BM25) | yes | **yes** | `DO-NOT-CITE`: held-out re-confirmation used the pre-fix hybrid path; effect-size magnitude tainted. Contamination-probe result (NEGATIVE) is BM25-bug-independent and stands. |
| `docs/exp/EXP-020-rag-held-out.md` | 2026-07-08 | pbs-agent-rag-held-v0.1, >10 | hybrid RRF (dense+BM25) | yes | **yes** | `DO-NOT-CITE`: source run for F-054. |
| `docs/exp/EXP-053-research-assistant-mvp.md` | 2026-07-10 | lab-self, >10 | kb_query rrf (dense+BM25), k=8 | yes | **yes** | `DO-NOT-CITE`: retrieval load-bearing (+33.3pp on lookup); L1 grounded-accuracy readout used the pre-fix BM25 half (source run for F-050). |
| `docs/exp/EXP-053b-research-assistant-l2.md` | 2026-07-10 | lab-self, >10 | kb_query rrf, k=8 | yes | **yes** | `DO-NOT-CITE`: L2 smoke-gate run used the pre-fix retrieval path. |
| `docs/exp/EXP-053c-research-assistant-extractor-v2.md` | 2026-07-10 | lab-self, >10 | kb_query rrf, k=8 | yes | **yes** | `DO-NOT-CITE`: source run for F-051 (L2 extractor-v2 gains). |
| `docs/exp/EXP-053d-research-assistant-citation-trust.md` | 2026-07-10 | lab-self, >10 | kb_query rrf, k=8 | yes | **yes** | `DO-NOT-CITE`: source run for F-052 (citation-trust readout + H8 guard). |
| `docs/exp/EXP-053e-research-assistant-atomic-extraction-minicheck.md` | 2026-07-11 | lab-self, >10 | kb_query rrf, k=8 | yes | **yes** | `DO-NOT-CITE`: atomic-extraction run used the pre-fix retrieval path. |
| `docs/findings/F-043-agent-portfolio-benchmark-no-further-archival.md` | 2026-07-05 (EXP-065b) | lab-self, >10 | kb_query rrf (dense+BM25) | yes | **yes (retrieval cells only)** | `DO-NOT-CITE`: body-portfolio scores routed through kb_query used the pre-fix path. Non-retrieval capability findings unaffected (scoped by the marker note). |
| `docs/exp/EXP-065b-kb-grounded-bodies-benchmark.md` | 2026-07-05 | lab-self, >10 | kb_query rrf (dense+BM25) | yes | **yes** | `DO-NOT-CITE`: source run for F-043 retrieval-dependent cells. |
| `docs/exp/EXP-066-weak-bodies-n8-verdict.md` | 2026-07-05 | lab-self, >10 | kb_query rrf (research_pipeline + synthesizer cells) | yes | **yes (retrieval cells only)** | `DO-NOT-CITE`: the `research_pipeline` + `synthesizer` cells routed through the pre-fix kb_query path. Non-retrieval cells unaffected. |
| `docs/exp/EXP-065d-domain-specific-bodies-benchmark.md` | 2026-07-05 | mathlib4, n/a (leg blocked) | kb_query attempted; blocked before a fused result | **no** | **no** | NOT TAINTED: the Mathlib `kb_query` leg hit an embedding-model/dim mismatch and never produced a hybrid result, so no BM25-half number entered the record. No marker required; recorded for census completeness. |

## Marker verification

All tainted documents in this census (and the wider census — F-007, F-035,
EXP-003a, F-050/051/052) carry the `DO-NOT-CITE` marker at their point of
citation. In this CF-01 pass no marker needed **adding** — the Wave-1 CF-01
commit (`08b9095c`) already placed every one; this ledger re-verifies them:

```
$ python analysis/retrieval_evidence_census.py --verify
# 19 documents, 18 tainted
All tainted documents carry the DO-NOT-CITE marker. OK
EXIT=0
```

If a future scan surfaces a newly-cited tainted result without a marker, the
required action is: add `DO-NOT-CITE (pre-0ff9790 retrieval path)` at the point
of citation with a backlink here — never rewrite the old number.

## Named pending (compute-blocked, CF-02)

Re-run EXP-003a/003b (bash KB), EXP-020 (F-054), and the EXP-053 family plus
EXP-065b/EXP-066 retrieval cells on the fixed full-corpus path to **replace or
retire** each quarantined result. Gated on GPU availability and on CF-02 (the
first current retrieval certification on the fixed path). EXP-065d's Mathlib leg
re-runs once the embedding-model/dim mismatch is resolved (also GPU-gated).
