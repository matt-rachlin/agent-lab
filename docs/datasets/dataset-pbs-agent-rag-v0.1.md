---
doc_id: dataset-pbs-agent-rag-v0.1
title: 'pbs-agent-rag v0.1: lab-built RAG agent suite (compromised)'
status: active
license: lab-internal
license_url: ''
attribution: |
  pbs-agent-rag v0.1 — lab-internal research suite (no public license).
upstream_url: ''
upstream_revision: ''
collected_year: 2026
size_records: 6
size_bytes: TODO-backfill
modality: agentic-shell
contains_pii: none
contamination_with: [lab-trajectories, train-mix]
used_by:
  exp: []
  findings: [F-006]
  models: []
last_verified: 2026-06-15
zone: lab
owner: m
created: '2026-06-15'
last_updated: '2026-06-15'
kind: dataset-card
depends_on:
- kind: doc
  target: datasets-index
---

# pbs-agent-rag v0.1 (compromised — held-out replacement at v0.1-held)

Lab-built RAG-agent suite. Path:
`/data/lab/code/tasks/pbs-agent-rag-v0.1/`. Single sub-file
`basics.yaml` (6 tasks).

## Motivation
Early RAG-agent eval surface: shell-based agents answering questions
that require retrieving + synthesizing info from a small KB.

## Composition
- `basics.yaml` — 6 tasks.

Each record: prompt + KB pointer + verifier check on the agent's final
response.

## Collection
- Authored by the lab. No external participants.

## Uses
- Intended: RAG-agent baseline eval.
- Cited by **F-006** (rag-hybrid-wins-locals-need-kb).
- Should NOT be used as a held-out generalization measurement —
  superseded by `pbs-agent-rag-held-v0.1` for that purpose.

## Distribution
- Lab-internal. Not redistributed.
- License: lab-internal research use only.

## Maintenance
- Lab maintainer: m.
- Status: **superseded for held-out use** by `pbs-agent-rag-held-v0.1`.
  Retained for backward-compat re-runs and historical comparison.

## Contamination & PII notes (lab-specific)

**Contamination: HIGH.** Per audit A4 finding 3, **5 of 6 tasks**
appear in the SFT mix via lab-trajectories. The remaining 1 is
insufficient signal for held-out claims.

**Held-out replacement:** `pbs-agent-rag-held-v0.1` (authored by
audit P4.5) — 12 tasks, provably-disjoint from
`lab_trajectories.stats.json` per-task records. See its card for
details.

The contamination is now code-enforced for replacement suites via
P4.2 `EXCLUDED_SUITES`.

**PII:** none — synthetic lab tasks.

## Cross-references
- Held-out replacement: [pbs-agent-rag-held-v0.1](dataset-pbs-agent-rag-held-v0.1.md).
- Related suite-family: hard, brutal, constraint (v0.1/v0.2/v0.3).
