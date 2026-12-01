---
doc_id: dataset-bfcl-v3
title: 'BFCL v3: Berkeley Function Calling Leaderboard benchmark'
status: active
license: apache-2.0
license_url: 'https://www.apache.org/licenses/LICENSE-2.0'
attribution: |
  Berkeley Function-Calling Leaderboard v3 (Apache-2.0). Gorilla LLM,
  UC Berkeley. Source:
  https://huggingface.co/datasets/gorilla-llm/Berkeley-Function-Calling-Leaderboard
upstream_url: 'https://huggingface.co/datasets/gorilla-llm/Berkeley-Function-Calling-Leaderboard'
upstream_revision: TODO-backfill
collected_year: 2024
size_records: TODO-backfill
size_bytes: TODO-backfill
modality: tool-call
contains_pii: none
contamination_with: []
used_by:
  exp: [EXP-013]
  findings: [F-014, F-019]
  models: [qwen3-4b-ft-toolcall-q4-latest]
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

# BFCL v3 (Berkeley Function Calling Leaderboard v3)

Function-calling evaluation benchmark from the Gorilla LLM project at
UC Berkeley. The lab uses BFCL v3 as its primary public-leaderboard
anchor for tool-call quality, alongside lab-built suites
(`pbs-agent-*`).

## Motivation
BFCL provides a community-standard function-calling benchmark covering
single-tool, multi-tool, parallel, irrelevance, and various edge cases
(`simple`, `multiple_function`, `parallel_function`,
`parallel_multiple_function`, `irrelevance`, `live_*`, plus categories
introduced in v3). Its public leaderboard makes it a useful anchor for
positioning lab models against open and closed competition.

## Composition
- Multiple JSON files, one per category, each containing
  query/tool-list/expected-call records.
- The lab consumes categories selectively via the vendored adapter at
  `packages/lab-eval/src/lab/eval/external/bfcl.py`.
- Exact record count: TODO-backfill (the lab vendors per-category JSON
  on demand; no full-corpus count is materialized in the repo today).

## Collection
- Curated by the Gorilla LLM team at UC Berkeley from a mix of
  hand-authored and synthetic function-calling cases. Methodology
  documented on the upstream leaderboard.
- Lab fetch path: `packages/lab-eval/src/lab/eval/external/bfcl.py:37-66`
  pulls JSON via `urllib.request.urlopen` against URLs of the form
  `https://huggingface.co/datasets/gorilla-llm/Berkeley-Function-Calling-Leaderboard/resolve/main/...`
  The `/main` segment is mutable (audit A4 finding #4) — the lab had no
  revision pin pre-P3.5. P3.5 wired pinning into
  `conf/models/hf_revisions.yaml`; the actual SHA selected for the
  EXP-013 run is TODO-backfill.

## Uses
- Intended use: function-calling benchmark.
- Used by EXP-013 (BFCL N=8 H1 — +19.0pp FT-vs-base headline), F-014
  (judge calibration on BFCL slice), F-019 (perturbed-twin
  contamination probe, n=20 stratified).
- Should NOT be assumed clean when grading models trained on internet
  function-calling data — F-019 finds the base qwen3-4b is
  BFCL-contaminated (+30pp orig→twin gap at n=20). FT'd
  `qwen3-4b-ft-toolcall-q4-latest` REDUCES this gap, but the base-model
  contamination is real.

## Distribution
- HuggingFace public dataset, Apache-2.0 (per upstream card).
- No restrictions beyond Apache-2.0 notice retention.

## Maintenance
- Upstream maintainer: Gorilla LLM team, UC Berkeley.
- Lab maintainer: none — consumed read-only via HF.
- Update cadence: upstream updates roughly with each BFCL leaderboard
  version (v1 → v2 → v3); lab pins to v3.

## Contamination & PII notes (lab-specific)

**Contamination:** BFCL v3 itself does NOT overlap any lab training
data programmatically — neither lab-trajectories nor any pbs-agent-*
suite shares slugs with BFCL.

**But** — F-019 (`docs/findings/F-019-bfcl-perturbed-twin-contamination.md`)
finds that the base qwen3-4b checkpoint shows a large BFCL-original →
perturbed-twin gap (~+30pp at n=20 deterministic-first-by-slug),
implying the base model has seen BFCL data during its own
pre-training. FT'd `qwen3-4b-ft-toolcall-q4-latest` reduces (not
deepens) the gap. n=50 stratified upgrade is queued per F-019's
own caveats.

Implication: BFCL numbers from `qwen3-4b` lineage models must be
interpreted alongside the perturbed-twin probe; raw BFCL pass@1
overstates generalization.

**PII:** none expected (synthetic function-calling tasks, no user data).
