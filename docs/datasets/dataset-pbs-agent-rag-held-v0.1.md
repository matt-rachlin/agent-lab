---
doc_id: dataset-pbs-agent-rag-held-v0.1
title: 'pbs-agent-rag-held v0.1: provably-disjoint RAG held-out suite'
status: active
license: lab-internal
license_url: ''
attribution: |
  pbs-agent-rag-held v0.1 — lab-internal research suite (no public license).
upstream_url: ''
upstream_revision: ''
collected_year: 2026
size_records: 12
size_bytes: TODO-backfill
modality: agentic-shell
contains_pii: none
contamination_with: []
used_by:
  exp: [EXP-020]
  findings: []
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

# pbs-agent-rag-held v0.1 (held-out replacement)

Lab-built held-out replacement for `pbs-agent-rag-v0.1`. Authored by
audit P4.5 as part of the contamination remediation track. Path:
`/data/lab/code/tasks/pbs-agent-rag-held-v0.1/`. Single sub-file
`basics.yaml` (12 tasks).

## Motivation
`pbs-agent-rag-v0.1` had 5/6 tasks contaminated against the SFT mix
(audit A4 finding 3), eliminating its value as a held-out RAG
generalization signal. P4.5 authored this suite with provably-disjoint
task IDs and topic coverage.

## Composition
- `basics.yaml` — 12 tasks.

Topic coverage (different bash patterns from the v0.1 / lab-trajectories
overlap): `set -e` / `pipefail`, `BASH_REMATCH`, parameter expansion
edge cases, etc.

## Collection
- Authored by the lab as part of audit P4.5.
- Task IDs cross-checked against `lab_trajectories.stats.json` per_task
  records to verify disjointness before commit.

## Uses
- Intended: held-out RAG-agent generalization eval.
- Used by **EXP-020 (rag-held-out)**.
- Should be the primary held-out RAG signal going forward; v0.1 is
  retained only for backward-compat.

## Distribution
- Lab-internal. Not redistributed.
- License: lab-internal research use only.

## Maintenance
- Lab maintainer: m.
- Update cadence: a fresh held-out version (v0.2-held, etc.) should be
  authored whenever a RAG-tier model is retrained, so the held-out
  surface stays fresh.

## Contamination & PII notes (lab-specific)

**Contamination: clean.** `contamination_with: []`. Task IDs were
verified disjoint from `lab_trajectories.stats.json` per_task records
at commit time (P4.5, 2026-06-15). Code-enforced going forward via
P4.2 `EXCLUDED_SUITES`.

**PII:** none — synthetic lab tasks.

## Cross-references
- Replaces (for held-out use): [pbs-agent-rag-v0.1](dataset-pbs-agent-rag-v0.1.md).
- Sibling held-out suite: [pbs-agent-constraint-v0.3](dataset-pbs-agent-constraint-v0.3.md) (P4.6).
