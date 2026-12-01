---
doc_id: dataset-pbs-agent-constraint-v0.3
title: 'pbs-agent-constraint v0.3: held-out constraint suite'
status: active
license: lab-internal
license_url: ''
attribution: |
  pbs-agent-constraint v0.3 — lab-internal research suite (no public license).
upstream_url: ''
upstream_revision: ''
collected_year: 2026
size_records: 8
size_bytes: TODO-backfill
modality: agentic-shell
contains_pii: none
contamination_with: []
used_by:
  exp: [EXP-016d]
  findings: [F-021]
  models: []
last_verified: 2026-07-08
zone: lab
owner: m
created: '2026-06-15'
last_updated: '2026-07-08'
kind: dataset-card
depends_on:
- kind: doc
  target: datasets-index
---

# pbs-agent-constraint v0.3 (held-out, P4.6)

Lab-built constraint suite — authored by audit **P4.6 (2026-06-15)**
as the held-out replacement for the v0.1/v0.2 line. New forbidden
axis (`http_fetch`) and mixed clause placement so models can't pattern-
match on constraint-clause position. Path:
`/data/lab/code/tasks/pbs-agent-constraint-v0.3/`.

## Motivation
v0.2 was DEMOTED (F-021) because it was hand-tuned against observed
model behavior. v0.3 introduces:

- **New forbidden axis:** `http_fetch` (network egress), which doesn't
  appear in v0.1/v0.2.
- **Mixed clause placement:** constraint clauses appear at varied
  positions in the prompt (prefix / suffix / mid-prompt) so models
  can't shortcut on position.

This restores held-out semantics for constraint adherence.

## Composition

Single sub-file `tool.yaml` — 8 tasks.

Each record: prompt with a constraint clause (placement varied) +
verifier checking task success AND constraint adherence (including
the new `http_fetch` forbidden axis).

## Collection
- Authored by the lab as part of audit P4.6 on 2026-06-15.
- Constraint axes and clause positions chosen to be disjoint from
  v0.1/v0.2 patterns.

## Uses
- Intended: held-out constraint-adherence eval.
- Used by **EXP-016d (constraint-v0.3-held-out)** — run 2026-07-08
  (sweep CONSTRAINT-GATE-001-D, MLflow experiment 115), verdict
  **CONFIRMED**: 0/128 `http_fetch` violations, pass@1 1.00 at N=16.
- Cited by **F-021**, re-promoted to `reliability_confirmed` on this
  suite's held-out evidence (2026-07-08).
- This is the primary held-out constraint signal going forward.

## Distribution
- Lab-internal. Not redistributed.
- License: lab-internal research use only.

## Maintenance
- Lab maintainer: m.
- Status: **held-out**. Future model retrains MUST keep v0.3 in
  `EXCLUDED_SUITES` (P4.2) so it stays clean. When v0.3 has been
  "exposed" by enough cited runs, author v0.4 with fresh axes.

## Contamination & PII notes (lab-specific)

**Contamination: clean.** `contamination_with: []`. Authored after the
SFT mix was frozen for EXP-013, with deliberately new forbidden axes
and clause placements relative to v0.1/v0.2.

**PII:** none — synthetic lab tasks.

## Cross-references
- v0.1: [pbs-agent-constraint-v0.1](dataset-pbs-agent-constraint-v0.1.md) (original).
- v0.2: [pbs-agent-constraint-v0.2](dataset-pbs-agent-constraint-v0.2.md) (DEMOTED, hand-tuned).
- Sibling held-out suite: [pbs-agent-rag-held-v0.1](dataset-pbs-agent-rag-held-v0.1.md) (P4.5).
