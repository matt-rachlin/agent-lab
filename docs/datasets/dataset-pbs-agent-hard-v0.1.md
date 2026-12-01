---
doc_id: dataset-pbs-agent-hard-v0.1
title: 'pbs-agent-hard v0.1: lab-built hard agent suite'
status: active
license: lab-internal
license_url: ''
attribution: |
  pbs-agent-hard v0.1 — lab-internal research suite (no public license).
upstream_url: ''
upstream_revision: ''
collected_year: 2026
size_records: 33
size_bytes: TODO-backfill
modality: agentic-shell
contains_pii: none
contamination_with: [lab-trajectories, train-mix]
used_by:
  exp: [EXP-008, EXP-009, EXP-013, EXP-014]
  findings: [F-021]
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

# pbs-agent-hard v0.1 (suite-family card)

Lab-built hard-agent suite covering shell, code, data, and multi-step
agentic tasks across four sub-files. Path:
`/data/lab/code/tasks/pbs-agent-hard-v0.1/`.

## Motivation
The "hard" lane of the lab's local agentic eval surface — harder than
basic agent suites but with a shorter wall-clock budget than
Terminal-Bench 2.0 (which F-018 found unviable at the 12B/12GB tier).

## Composition

Four sub-files under `/data/lab/code/tasks/pbs-agent-hard-v0.1/`:

| Sub-file | Task count |
|---|---|
| `code.yaml` | 8 |
| `data.yaml` | 8 |
| `multi.yaml` | 8 |
| `shell.yaml` | 9 |
| **Total** | **33** |

(Audit A4 finding 2 cites "32 tasks"; the directory listing today
contains 33 distinct `id:` entries — the one-task delta may be a
hand-tuned add post-audit. Pinned here as observed.)

Each record is a YAML task block: `id`, prompt, verifier, optional
setup steps. The verifier reads stdout / file state / exit code.

## Collection
- Authored by the lab. No external participants.
- Iteratively refined against early local-model runs.

## Uses
- Intended: hard-tier local agentic eval.
- Used by EXP-008, EXP-009, EXP-013 (H3 hard), EXP-014, and cited by
  **F-021** (DEMOTED finding on constraint suite v0.2 — hard suite
  used as contextual signal).
- Should NOT be used as a held-out generalization measurement against
  models trained on `lab-trajectories` (see Contamination below).

## Distribution
- Lab-internal. Not redistributed.
- License: lab-internal research use only.

## Maintenance
- Lab maintainer: m.
- Update cadence: versioned at the suite level
  (`pbs-agent-hard-vMAJOR.MINOR/`). Breaking changes bump MAJOR.
- Per ADR-022 / P4 audit: new versions should be authored as held-out
  whenever a hard-tier model is retrained.

## Contamination & PII notes (lab-specific)

**Contamination: SEVERE.** Per audit A4 finding 2, **32/32 task slugs
in v0.1 appear in the SFT mix** via lab-trajectories. This is a
**memorization-ceiling** suite for the FT'd qwen3-4b-ft-toolcall model
— EXP-013 H3 results on this suite must be read with that caveat.

The contamination is now code-enforced for replacement suites via
P4.2 `EXCLUDED_SUITES` (so future SFT builds will drop hard-suite
slugs before training).

**Held-out replacement:** **none yet queued.** P4.5 produced a
held-out replacement for the RAG suite (`pbs-agent-rag-held-v0.1`)
and P4.6 produced a held-out constraint suite
(`pbs-agent-constraint-v0.3`), but the hard suite has no held-out
counterpart in the docs as of 2026-06-15. **Follow-up:** queue a
`pbs-agent-hard-held-v0.1` build with provably-disjoint task IDs.

**PII:** none — synthetic lab tasks.
