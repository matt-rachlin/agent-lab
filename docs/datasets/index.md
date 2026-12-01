---
doc_id: datasets-index
title: 'Datasets index'
zone: lab
kind: guide
status: active
owner: m
created: '2026-05-25'
last_updated: '2026-06-15'
last_verified: '2026-06-15'
tags: [lab, datasets, index]
depends_on:
- kind: doc
  target: lab-docs-index
---

# Datasets

Per-dataset cards using the Gebru/datasheets-for-datasets format
(Gebru et al. 2018, https://arxiv.org/abs/1803.09010). Template at
`docs/_templates/dataset-card.md`.

| Card | License | Modality | Cited by |
|---|---|---|---|
| [lab-trajectories](dataset-lab-trajectories.md) | lab-internal | trajectory | EXP-013, F-019, F-021 |
| [train-mix](dataset-train-mix.md) | composite | multi | EXP-013, F-019 |
| [ultrachat-200k](dataset-ultrachat-200k.md) | MIT | text | EXP-013 |
| [xlam-60k](dataset-xlam-60k.md) | CC-BY-4.0 | tool-call | EXP-013 |
| [bfcl-v3](dataset-bfcl-v3.md) | Apache-2.0 | tool-call | EXP-013, F-014, F-019 |
| [toolace](dataset-toolace.md) | Apache-2.0 (verify) | tool-call | EXP-013 |
| [hermes-fc](dataset-hermes-fc.md) | Apache-2.0 (verify) | tool-call | EXP-013 |
| [terminal-bench](dataset-terminal-bench.md) | TBD | agentic-shell | EXP-005, F-018 |
| [tau2-bench](dataset-tau2-bench.md) | MIT | agentic-trajectory | — |
| [pbs-agent-hard-v0.1](dataset-pbs-agent-hard-v0.1.md) | lab-internal | agentic-shell | EXP-008, EXP-009, EXP-013, EXP-014, F-021 |
| [pbs-agent-rag-v0.1](dataset-pbs-agent-rag-v0.1.md) | lab-internal | agentic-shell | F-006 |
| [pbs-agent-rag-held-v0.1](dataset-pbs-agent-rag-held-v0.1.md) | lab-internal | agentic-shell | EXP-020 |
| [pbs-agent-brutal-v0.1](dataset-pbs-agent-brutal-v0.1.md) | lab-internal | agentic-shell | EXP-010, EXP-013 |
| [pbs-agent-constraint-v0.1](dataset-pbs-agent-constraint-v0.1.md) | lab-internal | agentic-shell | EXP-016, EXP-016a |
| [pbs-agent-constraint-v0.2](dataset-pbs-agent-constraint-v0.2.md) | lab-internal | agentic-shell | EXP-016b, EXP-016c, F-021 (DEMOTED) |
| [pbs-agent-constraint-v0.3](dataset-pbs-agent-constraint-v0.3.md) | lab-internal | agentic-shell | EXP-016d |

## Held-out hygiene snapshot (audit P4.10)

- **Held-out (clean):** brutal-v0.1, rag-held-v0.1, constraint-v0.3.
- **Compromised (contaminated against SFT mix):** hard-v0.1 (33/33),
  rag-v0.1 (5/6).
- **Compromised (tuning leakage, not SFT):** constraint-v0.2 (DEMOTED).
- **Follow-up:** no held-out replacement for `pbs-agent-hard` is queued
  yet. Author `pbs-agent-hard-held-v0.1` next.
- Code-enforcement: P4.2 `EXCLUDED_SUITES` prevents held-out suites
  from drifting back into SFT.
- Version-pin gap: `terminal-bench` is the remaining unpinned vendor
  (A4 finding #6, P4.13). `tau2-bench` is the reference example for
  clean vendoring (LICENSE committed, git history intact).
