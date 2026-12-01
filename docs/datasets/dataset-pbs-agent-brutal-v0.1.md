---
doc_id: dataset-pbs-agent-brutal-v0.1
title: 'pbs-agent-brutal v0.1: lab-built brutal agent suite (held-out)'
status: active
license: lab-internal
license_url: ''
attribution: |
  pbs-agent-brutal v0.1 — lab-internal research suite (no public license).
upstream_url: ''
upstream_revision: ''
collected_year: 2026
size_records: 24
size_bytes: TODO-backfill
modality: agentic-shell
contains_pii: none
contamination_with: []
used_by:
  exp: [EXP-010, EXP-013]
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

# pbs-agent-brutal v0.1 (held-out by temporal accident → code-enforced)

Lab-built brutal-tier agent suite — the "held-out by temporal accident"
suite that turned out clean when the SFT mix was contamination-scanned.
Now **code-enforced as held-out** via P4.2 `EXCLUDED_SUITES`. Path:
`/data/lab/code/tasks/pbs-agent-brutal-v0.1/`.

## Motivation
Brutal-tier eval: longer-horizon, recovery-heavy agentic tasks.
Authored before the lab-trajectories SFT pipeline existed, so it
happened to be naturally held-out — a property that audit P4.2
hardened into a code-level invariant.

## Composition

Four sub-files under `/data/lab/code/tasks/pbs-agent-brutal-v0.1/`:

| Sub-file | Task count |
|---|---|
| `debug.yaml` | 6 |
| `longhaul.yaml` | 6 |
| `recovery.yaml` | 6 |
| `spec.yaml` | 6 |
| **Total** | **24** |

Each record: prompt + verifier covering long-horizon trajectories,
debug scenarios, recovery from failure, and spec adherence.

## Collection
- Authored by the lab. No external participants.

## Uses
- Intended: brutal-tier held-out agentic eval.
- Used by **EXP-010 (brutal-bench)** and **EXP-013 (H2 brutal)**, where
  the FT'd qwen3-4b-ft-toolcall achieved +22.2pp / ~9× improvement —
  the lab's strongest held-out generalization signal to date.
- Should remain held-out: any future SFT recipe MUST keep
  `pbs-agent-brutal-v0.1` in `EXCLUDED_SUITES` (P4.2).

## Distribution
- Lab-internal. Not redistributed.
- License: lab-internal research use only.

## Maintenance
- Lab maintainer: m.
- Status: **held-out, code-enforced** via P4.2 `EXCLUDED_SUITES`.
- Update cadence: rev only when held-out hygiene needs refresh.

## Contamination & PII notes (lab-specific)

**Contamination: clean.** `contamination_with: []`. Zero overlap with
SFT mix (`train-mix` / `lab-trajectories`) — verified via the audit
contamination scan, now enforced via P4.2 `EXCLUDED_SUITES` so it
**cannot** drift back into SFT.

**PII:** none — synthetic lab tasks.

## Cross-references
- Sibling lab-suites: [hard-v0.1](dataset-pbs-agent-hard-v0.1.md)
  (compromised), [rag-v0.1](dataset-pbs-agent-rag-v0.1.md)
  (compromised), [rag-held-v0.1](dataset-pbs-agent-rag-held-v0.1.md)
  (held-out), [constraint-v0.3](dataset-pbs-agent-constraint-v0.3.md)
  (held-out).
