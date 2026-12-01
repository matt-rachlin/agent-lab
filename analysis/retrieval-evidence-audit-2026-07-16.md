# Retrieval evidence audit — CF-01 disposition ledger (2026-07-16)

Context Fabric layers-to-shipped, gap **CF-01** ("Quarantine or re-verify every
pre-fix retrieval claim"). This is the authoritative disposition ledger the
SHIPPED bar's specialized criterion (a) requires.

## The bug and the fix

lancedb 0.19.0 `Table.to_arrow()` silently returned only the first **10 rows**
while `count_rows()` reported the true count (see MEMORY: "lancedb to_arrow()
caps at 10 rows"). `hybrid_query`'s BM25/sparse candidate stage read the corpus
via `to_arrow()`, so on **any KB with more than 10 rows** the sparse half of
every fused result scored against ≤10 rows — gutting the BM25 contribution and
the fusion it feeds.

- **Fix commit:** `0ff979002e35a76bf9cb8c56caa930eea3702bc8` — *"fix(rag):
  full-corpus BM25 scan — lancedb 0.19.0 to_arrow() caps at 10 rows"*,
  **2026-07-14 08:19 -0400**. Switches `index.py::_stage1_candidates` and
  `eval_retrieval.py::run_eval` to `to_lance().to_table()`, with a regression
  test at `tests/unit/test_rag_index.py`.
- **Parent-fallback follow-up:** `8a0e75cfa690531dacd8e008533870403e85d9fe`
  (2026-07-14 19:46 -0400) fixed the residual `_load_parent_text` fallback.

Both fixes post-date every finding/EXP run of record listed below.

## Taint rule

A document is **tainted** when its result of record was produced **before
2026-07-14**, **reached `hybrid_query`** (directly or via `kb_query`) on a KB
with **>10 rows**, and its cited numbers depend on the **fused (BM25-inclusive)**
hit set. Dense-only reads and legs that never produced a fused result are not
tainted.

## Disposition policy

The GPU driver on this box is currently down, so **re-verification on the fixed
path is not possible in this batch**. Per the CF-01 required-closure rule, every
tainted document therefore receives the exact marker
**`DO-NOT-CITE (pre-0ff9790 retrieval path)`** at its point of citation
immediately, with a backlink to this ledger. A later post-fix re-run may
*replace* an old result but must not silently reinterpret it. The marker is a
quarantine, not a deletion: the finding/EXP content stays, but is not citeable
until re-verified.

**Named pending item (compute-blocked):** re-run EXP-003a/003b (bash KB),
EXP-044 (F-035), EXP-020 (F-054), and the EXP-053 family on the fixed
full-corpus path to either replace or retire each quarantined result. This is
gated on GPU availability and on CF-02 (the first current certification on the
fixed path).

## Ledger

Generated + verified by `analysis/retrieval_evidence_census.py` (run
`python analysis/retrieval_evidence_census.py --verify` — exit 0 means every
tainted document below carries the marker). 19 documents, **18 tainted**.

<!-- LEDGER-TABLE (regenerate via: python analysis/retrieval_evidence_census.py) -->

| Document | Run timestamp | KB | KB rows | Fusion / path | Reached `hybrid_query`? | Tainted? | Disposition |
|---|---|---|---|---|---|---|---|
| `docs/findings/F-006-rag-hybrid-wins-locals-need-kb.md` | 2026-05..2026-07-09 (EXP-003a/003b) | bash (sealed) | 4,620 chunks | hybrid alpha-blend + RRF (dense+BM25) | yes | **yes** | DO-NOT-CITE: hybrid-vs-endpoints + alpha-tuning claims scored BM25 against <=10 of 4,620 rows. kb_query-dependence (on/off) claim is directionally robust but the magnitude is tainted. Re-run required. |
| `docs/findings/F-007-reranker-validation-refuted.md` | 2026-05..2026-07-09 | bash (sealed) | 4,620 chunks | hybrid + cross-encoder rerank (dense+BM25 candidate set) | yes | **yes** | DO-NOT-CITE: reranker was scored over a hybrid candidate set whose BM25 half saw <=10 rows; the refutation baseline is tainted. Re-run required. |
| `docs/findings/F-035-exp-044-contextual-retrieval-ceiling.md` | 2026-06-19 (EXP-044) | lab-self | >10 (full self-corpus) | hybrid RRF + contextual prepend + HyDE | yes | **yes** | DO-NOT-CITE: recall@10 ceiling + contextual/HyDE lifts measured over a hybrid set with a gutted BM25 half. Re-run required. |
| `docs/findings/F-043-agent-portfolio-benchmark-no-further-archival.md` | 2026-07-05 (EXP-065b) | lab-self | >10 (full self-corpus) | kb_query rrf (dense+BM25) | yes | **yes** | DO-NOT-CITE (retrieval-dependent cells only): body-portfolio scores that route through kb_query used the pre-fix path. Non-retrieval capability findings in this doc are unaffected — see marker note. |
| `docs/findings/F-050-research-assistant-l1-not-deployable-verifier-contract-holds.md` | 2026-07-10 (EXP-053) | lab-self | >10 (full self-corpus) | kb_query rrf (dense+BM25), k=8 | yes | **yes** | DO-NOT-CITE: retrieval is load-bearing (+33.3pp on lookup); the L1 grounded-accuracy readout used the pre-fix BM25 half. Re-run required. |
| `docs/findings/F-051-research-assistant-l2-extractor-v2-gains-not-deployable.md` | 2026-07-10 (EXP-053c) | lab-self | >10 (full self-corpus) | kb_query rrf (dense+BM25), k=8 | yes | **yes** | DO-NOT-CITE: L2 extractor-v2 gains measured over the pre-fix retrieval path. Re-run required. |
| `docs/findings/F-052-research-assistant-citation-trust-guard-fired-reverted.md` | 2026-07-10 (EXP-053d) | lab-self | >10 (full self-corpus) | kb_query rrf (dense+BM25), k=8 | yes | **yes** | DO-NOT-CITE: citation-trust readout + H8 guard firing measured over the pre-fix retrieval path. Re-run required. |
| `docs/findings/F-054-exp-020-rag-held-out-reconfirms-f006-dependence.md` | 2026-07-08 (EXP-020) | pbs-agent-rag-held-v0.1 | >10 (held-out suite KB) | hybrid RRF (dense+BM25) | yes | **yes** | DO-NOT-CITE: held-out re-confirmation of F-006 dependence used the pre-fix hybrid path; the effect-size magnitude is tainted. Re-run required (contamination probe result is independent and stands). |
| `docs/exp/EXP-003a.md` | 2026-05..2026-07-09 | bash (sealed) | 4,620 chunks | hybrid alpha/top-k sweep (dense+BM25) | yes | **yes** | DO-NOT-CITE: source run for F-006 hybrid hyperparameter claims. |
| `docs/exp/EXP-003b.md` | 2026-05..2026-07-09 | bash (sealed) | 4,620 chunks | kb_query hybrid (dense+BM25) | yes | **yes** | DO-NOT-CITE: source run for F-006 agent-success claims. |
| `docs/exp/EXP-020-rag-held-out.md` | 2026-07-08 | pbs-agent-rag-held-v0.1 | >10 (held-out suite KB) | hybrid RRF (dense+BM25) | yes | **yes** | DO-NOT-CITE: source run for F-054. |
| `docs/exp/EXP-053-research-assistant-mvp.md` | 2026-07-10 | lab-self | >10 (full self-corpus) | kb_query rrf, k=8 | yes | **yes** | DO-NOT-CITE: source run for F-050. |
| `docs/exp/EXP-053b-research-assistant-l2.md` | 2026-07-10 | lab-self | >10 (full self-corpus) | kb_query rrf, k=8 | yes | **yes** | DO-NOT-CITE: L2 smoke-gate run used the pre-fix retrieval path. |
| `docs/exp/EXP-053c-research-assistant-extractor-v2.md` | 2026-07-10 | lab-self | >10 (full self-corpus) | kb_query rrf, k=8 | yes | **yes** | DO-NOT-CITE: source run for F-051. |
| `docs/exp/EXP-053d-research-assistant-citation-trust.md` | 2026-07-10 | lab-self | >10 (full self-corpus) | kb_query rrf, k=8 | yes | **yes** | DO-NOT-CITE: source run for F-052. |
| `docs/exp/EXP-053e-research-assistant-atomic-extraction-minicheck.md` | 2026-07-11 | lab-self | >10 (full self-corpus) | kb_query rrf, k=8 | yes | **yes** | DO-NOT-CITE: atomic-extraction run used the pre-fix retrieval path. |
| `docs/exp/EXP-065b-kb-grounded-bodies-benchmark.md` | 2026-07-05 | lab-self | >10 (full self-corpus) | kb_query rrf (dense+BM25) | yes | **yes** | DO-NOT-CITE: source run for F-043 retrieval-dependent cells. |
| `docs/exp/EXP-066-weak-bodies-n8-verdict.md` | 2026-07-05 | lab-self | >10 (full self-corpus) | kb_query rrf (research_pipeline + synthesizer cells) | yes | **yes** | DO-NOT-CITE (retrieval cells only): research_pipeline + synthesizer cells routed through the pre-fix kb_query path. |
| `docs/exp/EXP-065d-domain-specific-bodies-benchmark.md` | 2026-07-05 | mathlib4 | n/a (leg blocked) | kb_query attempted; blocked before a fused result | no | no | NOT TAINTED: the Mathlib kb_query leg hit two blocking issues (embedding-model/dim mismatch) and never produced a hybrid result, so no BM25-half number entered the record. No marker required; recorded here for census completeness. |


## Notes on partial-taint documents

- **F-043 / EXP-065b / EXP-066** — only the cells that route through `kb_query`
  are tainted. The non-retrieval capability findings and the real-bug findings
  in F-043, and the non-retrieval cells in EXP-066, are unaffected. The marker
  scopes this explicitly.
- **F-006** — the qualitative direction (locals depend on `kb_query` more than
  cloud) survives because it is an on/off comparison, not a fusion-quality
  comparison; the *magnitude* and the hybrid-vs-endpoints / alpha-tuning claims
  are tainted.
- **F-054** — the contamination-probe result (NEGATIVE) is independent of the
  BM25 bug and stands; only the held-out effect-size magnitude is quarantined.
- **EXP-065d** — recorded for census completeness but **not tainted**: its
  Mathlib `kb_query` leg hit an embedding-model/dim mismatch and never produced
  a fused result, so no BM25-half number entered the record.

## Relationship to other work

- **CF-02** mints the first current retrieval certification on the fixed path;
  its result is the reference against which quarantined findings can be re-run.
- **Trust Spine** promotion/disposition must sequence **after** this batch and
  must not re-promote a quarantined finding without a post-fix re-run.
- This ledger implements the required action recorded in the 2026-07-14 lab
  state audit (`docs/reports/2026-07-14-lab-state-audit.md`, §4 item 1, and
  the retrieval-evidence sub-section).
