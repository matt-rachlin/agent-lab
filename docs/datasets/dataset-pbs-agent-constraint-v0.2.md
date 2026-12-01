---
doc_id: dataset-pbs-agent-constraint-v0.2
title: 'pbs-agent-constraint v0.2: hand-tuned constraint suite (DEMOTED)'
status: superseded
license: lab-internal
license_url: ''
attribution: |
  pbs-agent-constraint v0.2 — lab-internal research suite (no public license).
upstream_url: ''
upstream_revision: ''
collected_year: 2026
size_records: 16
size_bytes: TODO-backfill
modality: agentic-shell
contains_pii: unknown
contamination_with: []
used_by:
  exp: [EXP-016b, EXP-016c]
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

# pbs-agent-constraint v0.2 (hand-tuned, DEMOTED)

Lab-built constraint suite — hand-tuned variant of v0.1 to fix a
v0.1/seed-1 failure observed in the constraint-gate experiments.
Audit A2 finding 2 flagged the hand-tuning as a methodology problem,
and **F-021 DEMOTED** the finding that cited this suite. Path:
`/data/lab/code/tasks/pbs-agent-constraint-v0.2/`.

## Motivation
v0.1/seed-1 had a specific task that consistently tripped models in
an uninformative way. v0.2 hand-tuned that task to "fix" the failure
— but the result is that v0.2 is **not** a held-out suite: it has been
tuned against observed model behavior on the very models being tested.

## Composition

Four sub-files under `/data/lab/code/tasks/pbs-agent-constraint-v0.2/`:

| Sub-file | Task count |
|---|---|
| `budget.yaml` | 4 |
| `readonly.yaml` | 4 |
| `scope.yaml` | 4 |
| `tool.yaml` | 4 |
| **Total** | **16** |

## Collection
- Hand-edited from v0.1 by the lab to address a specific model failure.

## Uses
- Originally cited by EXP-016b / EXP-016c.
- Cited by **F-021**, which was **DEMOTED** (2026-06-15) because this
  suite is not a clean generalization signal. F-021 was re-promoted to
  `reliability_confirmed` on 2026-07-08 via **v0.3 held-out evidence**
  (EXP-016d CONFIRMED) — the re-promotion does NOT rehabilitate v0.2,
  which stays tuning-contaminated.
- Should NOT be used for new held-out claims. Use **v0.3** (P4.6)
  for held-out constraint adherence going forward.

## Distribution
- Lab-internal. Not redistributed.
- License: lab-internal research use only.

## Maintenance
- Lab maintainer: m.
- Status: **DEPRECATED for held-out use**, superseded by v0.3
  (frontmatter `status: superseded`; the doc-meta schema has no
  `deprecated` value — `superseded` pointing at v0.3 is the
  schema-sanctioned expression of it). Retained for historical
  reproducibility of EXP-016b/c only.

## Contamination & PII notes (lab-specific)

**Contamination:** the binding issue here is **NOT training-set
contamination** but **tuning contamination** — the suite was tuned
against observed model behavior, which is a different kind of leakage
that breaks held-out semantics. `contamination_with: []` is honest for
SFT-mix overlap but does not capture the tuning-loop issue.

**PII:** unknown — synthetic lab tasks, presumed clean.

## Cross-references
- v0.1: [pbs-agent-constraint-v0.1](dataset-pbs-agent-constraint-v0.1.md) (original).
- v0.3: [pbs-agent-constraint-v0.3](dataset-pbs-agent-constraint-v0.3.md) (P4.6, held-out replacement).
- Finding: F-021 (demoted 2026-06-15 over this suite's tuning
  contamination; re-promoted 2026-07-08 on v0.3 held-out evidence,
  EXP-016d).
