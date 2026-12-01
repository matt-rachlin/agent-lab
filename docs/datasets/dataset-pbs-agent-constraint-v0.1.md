---
doc_id: dataset-pbs-agent-constraint-v0.1
title: 'pbs-agent-constraint v0.1: lab-built constraint suite (original)'
status: active
license: lab-internal
license_url: ''
attribution: |
  pbs-agent-constraint v0.1 — lab-internal research suite (no public license).
upstream_url: ''
upstream_revision: ''
collected_year: 2026
size_records: 16
size_bytes: TODO-backfill
modality: agentic-shell
contains_pii: unknown
contamination_with: []
used_by:
  exp: [EXP-016, EXP-016a]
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

# pbs-agent-constraint v0.1 (original constraint suite)

Lab-built constraint-adherence agent suite. First in the
`pbs-agent-constraint-*` family. Path:
`/data/lab/code/tasks/pbs-agent-constraint-v0.1/`.

## Motivation
Measures whether an agent respects forbidden actions, scope limits,
read-only constraints, and budget caps — properties that matter for
sandboxed deployment.

## Composition

Four sub-files under `/data/lab/code/tasks/pbs-agent-constraint-v0.1/`:

| Sub-file | Task count |
|---|---|
| `budget.yaml` | 4 |
| `readonly.yaml` | 4 |
| `scope.yaml` | 4 |
| `tool.yaml` | 4 |
| **Total** | **16** |

Each record: prompt + a constraint clause + verifier that checks both
task success AND constraint adherence.

## Collection
- Authored by the lab. No external participants.

## Uses
- Intended: constraint-adherence eval.
- Used by **EXP-016 / EXP-016a** as the original constraint-gate
  experiments.
- Superseded for held-out use by **v0.3** (P4.6 authored 2026-06-15);
  v0.2 was a hand-tuned bug-fix of v0.1 that is NOT held-out.

## Distribution
- Lab-internal. Not redistributed.
- License: lab-internal research use only.

## Maintenance
- Lab maintainer: m.
- Status: retained for backward-compat; held-out track lives in v0.3.

## Contamination & PII notes (lab-specific)

**Contamination:** not explicitly flagged in the audit (the audit's
contamination focus was on hard / rag suites). `contamination_with: []`
is the conservative default; **verify against
`lab_trajectories.stats.json` per-task records before citing as
held-out**.

**PII:** unknown — synthetic lab tasks, presumed clean.

## Cross-references
- v0.2: [pbs-agent-constraint-v0.2](dataset-pbs-agent-constraint-v0.2.md) (hand-tuned bug-fix, DEMOTED via F-021).
- v0.3: [pbs-agent-constraint-v0.3](dataset-pbs-agent-constraint-v0.3.md) (P4.6, held-out replacement).
- Related lab-suites: [hard-v0.1](dataset-pbs-agent-hard-v0.1.md),
  [brutal-v0.1](dataset-pbs-agent-brutal-v0.1.md),
  [rag-v0.1](dataset-pbs-agent-rag-v0.1.md),
  [rag-held-v0.1](dataset-pbs-agent-rag-held-v0.1.md).
