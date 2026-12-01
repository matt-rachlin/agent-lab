---
doc_id: dataset-tau2-bench
title: 'tau2-bench (sierra-research/tau2-bench)'
status: active
license: mit
license_url: 'https://opensource.org/licenses/MIT'
attribution: |
  tau2-bench (MIT © 2025 Sierra Research).
  Source: https://github.com/sierra-research/tau2-bench
upstream_url: 'https://github.com/sierra-research/tau2-bench'
upstream_revision: 5ebebbe827b455b3ed04fcb9294235c6ef4e5fd6
collected_year: 2025
size_records: TODO-backfill
size_bytes: TODO-backfill
modality: agentic-trajectory
contains_pii: none
contamination_with: []
used_by:
  exp: []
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

# tau2-bench

Sierra Research's tau2-bench agentic-trajectory benchmark. Vendored at
`/data/lab/vendor/tau2-bench/` as a clean git checkout — the "good
model" for lab vendoring (LICENSE committed, git history intact).

## Motivation
tau2-bench provides multi-turn agentic trajectories with structured
verifiers, complementing the single-turn tool-call coverage of BFCL
and the shell-task coverage of Terminal-Bench. Roadmap-listed for
local-agent evaluation.

## Composition
- Multi-turn agentic-trajectory tasks per the upstream README at
  `/data/lab/vendor/tau2-bench/README.md`.
- Code under `src/`, tasks under `data/`, examples under `examples/`.
- Exact task count: TODO-backfill (read from upstream task index).

## Collection
- Curated upstream by Sierra Research.
- Lab vendoring: clean `git clone` into `/data/lab/vendor/tau2-bench/`
  with `.git` directory preserved. LICENSE, CHANGELOG, VERSIONING.md,
  AGENTS.md all present at the repo root.

## Uses
- Intended: multi-turn agentic-trajectory evaluation.
- Roadmap-listed for the lab agentic-trajectory measurement track.
- No EXP currently cites tau2-bench directly (grep across
  `docs/exp/` returns no hits). When an EXP picks it up, this card's
  `used_by.exp` list should be updated and `m docs touch` run.

## Distribution
- Public GitHub repo.
- **License: MIT, confirmed clean** — `LICENSE` file present at
  `/data/lab/vendor/tau2-bench/LICENSE` with header
  `MIT License / Copyright (c) 2025 Sierra Research`.

## Maintenance
- Upstream maintainer: Sierra Research (`sierra-research/tau2-bench`).
- Lab maintainer: vendored only.
- Update cadence: `git fetch && git checkout <tag>` on roadmap-driven
  refresh. Pin SHA above on any update.

## Contamination & PII notes (lab-specific)

**Contamination:** tau2-bench tasks are NOT in the lab SFT mix; no
direct training-set contamination. The corpus is downstream-of nothing
in the lab pipeline currently.

**Vendoring exemplar:** unlike `terminal-bench` (audit A4 finding #6,
unpinned vendor with no LICENSE), tau2-bench is the **reference example**
for how the lab should vendor third-party benchmarks — clean checkout,
LICENSE committed, git history intact, pin-able by commit SHA.

**PII:** none — synthetic agentic tasks.
