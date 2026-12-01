---
doc_id: dataset-terminal-bench
title: 'Terminal-Bench 2.0 (laude-institute/terminal-bench)'
status: active
license: TBD
license_url: 'https://github.com/laude-institute/terminal-bench'
attribution: |
  Terminal-Bench 2.0 © Laude Institute. License TBD — verify upstream
  before any redistribution.
  Source: https://github.com/laude-institute/terminal-bench
upstream_url: 'https://github.com/laude-institute/terminal-bench'
upstream_revision: TODO-backfill
collected_year: 2025
size_records: TODO-backfill
size_bytes: TODO-backfill
modality: agentic-shell
contains_pii: none
contamination_with: []
used_by:
  exp: [EXP-005]
  findings: [F-018]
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

# Terminal-Bench 2.0

Upstream agentic-shell benchmark from the Laude Institute. Vendored at
`/data/lab/vendor/harbor-datasets/terminal-bench/` for offline runs.

## Motivation
Terminal-Bench is the dominant cloud-anchor agentic-shell benchmark used
in the wider community. The lab vendors it to (a) run against local
12B models for the lab roadmap, and (b) anchor cloud-lane scores.

## Composition
- ~80+ tasks at v2.0 (per the upstream README; lab vendor dir contains
  one directory per task — see `adaptive-rejection-sampler`,
  `bn-fit-modify`, `chess-best-move`, `compile-compcert`,
  `db-wal-recovery`, etc.).
- Each task is an isolated container scenario with a verifier.
- Exact task count: TODO-backfill (count from
  `ls /data/lab/vendor/harbor-datasets/terminal-bench/ | wc -l`).

## Collection
- Curated upstream by the Laude Institute.
- Lab vendoring path: git clone into
  `/data/lab/vendor/harbor-datasets/terminal-bench/`.

## Uses
- Intended: agentic-shell benchmark for cloud-anchor scoring.
- Cited by **F-018 / TB2-LOCAL-001 (2026-06-13)**: local 12B agents
  are **not viable** on TB2 within a 30-min/trial budget (17/17
  AgentTimeoutError). Lab uses shorter pbs-agent-hard / brutal suites
  for local measurement and reserves TB2 for the cloud lane.
- Should NOT be used as the primary metric for measuring local-model
  improvement on agentic tasks per F-018.

## Distribution
- Public GitHub repo.
- **License: TBD** — the LICENSE file is not present at
  `/data/lab/vendor/harbor-datasets/terminal-bench/LICENSE` and the
  vendored copy is not a git checkout (no `.git`), so upstream license
  must be re-fetched before any redistribution. Mark as TBD in any
  derived doc.

## Maintenance
- Upstream maintainer: Laude Institute (`laude-institute/terminal-bench`
  on GitHub).
- Lab maintainer: vendored only — no lab edits.
- Update cadence: lab updates only on explicit rebuild.

## Contamination & PII notes (lab-specific)

**Contamination:** TB2 tasks are NOT in the SFT mix, so direct
training-set contamination is not a concern. HOWEVER, per F-018, the
per-trial wall-clock budget is the binding constraint, not
contamination — the suite is unsuitable for measuring FT'd local
models at the lab's hardware tier regardless.

**Version pin gap (audit A4 finding #6, P4.13):** the current
vendored copy is **unpinned** — no `.git` history, no LICENSE, no
provenance.json. Remediation in P4.13:

- New clone instruction uses `git clone --branch <TAG>`.
- `scripts/capture-tb-provenance.sh` writes a `provenance.json`
  capturing upstream commit, tag, and timestamp.
- Until that runs, `upstream_revision: TODO-backfill` is the honest
  state.

**PII:** none — synthetic shell/coding tasks.
