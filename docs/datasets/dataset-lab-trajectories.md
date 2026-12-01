---
doc_id: dataset-lab-trajectories
title: 'lab-trajectories: rejection-sampled SFT trajectories from successful agent runs'
status: active
license: lab-internal
license_url: ''
attribution: |
  lab-trajectories (lab-internal, m-box / agent-lab). Rejection-sampled from
  successful agent runs over lab-built pbs-agent-* task suites. Underlying
  task fixtures derive from open-permissive upstream datasets; trajectories
  themselves are model output produced under lab conditions and are not
  redistributable externally without considering upstream trajectory consent.
upstream_url: 'file:///data/lab/ft/build_sft_dataset.py'
upstream_revision: TODO-backfill
collected_year: 2026
size_records: 659
size_bytes: TODO-backfill
modality: trajectory
contains_pii: unknown
contamination_with:
- pbs-agent-hard-v0.1
- pbs-agent-rag-v0.1
- pbs-agent-v0.1
used_by:
  exp: [EXP-013]
  findings: [F-019, F-021]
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

# lab-trajectories

Lab-built SFT dataset, rejection-sampled from successful agent
trajectories on lab task suites. Source code:
`/data/lab/ft/build_sft_dataset.py`. Stats artifact:
`/data/lab/ft/data/lab_trajectories.stats.json`.

## Motivation
Built to provide a tool-call / agent-trajectory training signal grounded
in the lab's own task distribution, for the EXP-013 fine-tune of
qwen3-4b into `qwen3-4b-ft-toolcall-q4-latest`. The hypothesis was that
mixing high-quality lab-grounded trajectories with upstream
function-calling corpora (xLAM, ToolACE, Hermes-FC) would lift
tool-call reliability on lab benchmarks without overfitting general
chat. Owned by m / agent-lab.

## Composition
- Each record is a multi-turn agent episode: a list of chat messages
  including user task prompt, assistant tool_calls (reconstructed from
  per-turn records), tool outputs, and final assistant answer.
- 659 exported episodes after dedup (from 1295 candidate runs; 622
  exact duplicates dropped, 14 rejected for `not_model_finished` or
  `recovered_text_call`).
- 2,686 total assistant turns; 2,124 total tool calls.
- 49 distinct task slugs (see `per_task` in
  `lab_trajectories.stats.json`):
  - code-*: `code-dijkstra-multifile`, `code-expr-parser-fix`,
    `code-fibonacci-bug-fix`, `code-find-and-fix-bug`,
    `code-interval-merge-fix`, `code-lru-cache-trace`,
    `code-param-count-analysis`, `code-read-and-explain`,
    `code-sample-variance-fix`, `code-topo-sort`,
    `code-write-and-execute` (11 slugs).
  - data-*: `data-csv-join-revenue-by-region`,
    `data-duplicate-transaction-count`, `data-inventory-turnover`,
    `data-json-flatten-top-spender`,
    `data-jsonl-session-median-duration`,
    `data-log-parse-p95-latency`,
    `data-multi-file-weighted-score`,
    `data-payment-reconciliation` (8 slugs).
  - fs-*: `fs-grep-extract-and-write`, `fs-read-and-copy`,
    `fs-write-csv-summary` (3 slugs).
  - http-*: `http-fetch-and-count`, `http-fetch-and-extract` (2 slugs).
  - multi-*: `multi-anomaly-detection-script`,
    `multi-config-driven-transform`, `multi-db-self-check`,
    `multi-etl-log-user-join`, `multi-event-session-http-enrich`,
    `multi-grep-weighted-todo`, `multi-http-catalog-pricing`,
    `multi-http-index-aggregate`, `multi-manifest-validate-compute`,
    `multi-words-and-hash` (10 slugs).
  - rag-bash-*: `rag-bash-cite-section-for-arrays`,
    `rag-bash-compare-test-bracket`, `rag-bash-faithful-answer-shopt`,
    `rag-bash-param-expansion-forms`,
    `rag-bash-redirection-operator` (5 slugs).
  - shell-*: `shell-access-log-slow-error-endpoints`,
    `shell-count-lines`, `shell-dept-salary-sum`,
    `shell-fragment-reassembly`, `shell-multifile-dedup-latest`,
    `shell-pipeline-extract`, `shell-sensitive-config-keys`,
    `shell-session-duration-per-user`, `shell-top-error-sources`,
    `shell-tsv-dedup-median-by-dept` (10 slugs).
- Token-length distribution: n=1281 (assistant turns sampled), mean
  1528.6, p95 4216, max 12944.
- No recommended splits — entire artifact is intended as a training
  pool; the corresponding eval lives in `pbs-agent-*` suites and is
  contaminated (see below).

## Collection
- Source records: agent runs logged under
  `/data/lab/runs/<experiment>/<run-id>/` from sweeps including
  EXP-002, EXP-002b, EXP-003b, EXP-006, EXP-006b, plus the HARD-BENCH
  series and benchmark sweeps for cloud baseline + gemma4-12b +
  llama-70b. See `per_experiment` in the stats artifact for per-source
  counts.
- Filter: SQL `WHERE t.suite LIKE 'pbs-agent%' AND end_state == 1.0` —
  i.e. only successful trajectories. This is rejection sampling / STaR
  in spirit.
- Reconstruction pipeline: `build_sft_dataset.py:201-251` rebuilds
  assistant tool_calls from per-turn records because the logged chat
  messages drop `tool_calls` per `solver._dict_to_chat_message`. The
  rebuild involves ~10 reject reasons and a `_check_preview`
  prefix-match policy.
- No consent process — trajectories are model output; underlying task
  fixtures are lab-authored or derived from upstream open-permissive
  task families.
- No ethical review board; lab-internal.

## Uses
- Intended use: SFT training input for tool-calling fine-tunes (EXP-013
  family).
- Should NOT be used as held-out evaluation for any model trained on
  this mix — every contaminated suite below is graded with a known
  memorization advantage.
- Should NOT be published externally without further trajectory review
  for license-of-the-base-model entanglement (trajectories are model
  output from multiple base models — qwen3-*, gemma4-*, llama-70b — and
  any redistribution must consider each base model's license).

## Distribution
- Distribution scope: lab-internal only. Stored at
  `/data/lab/ft/data/lab_trajectories.jsonl` (RAID0, re-derivable
  from logged runs).
- License: lab-internal; not currently approved for external
  redistribution.

## Maintenance
- Maintainer: m / agent-lab.
- Update cadence: regenerated whenever `build_sft_dataset.py` is run
  against the current `/data/lab/runs/` corpus.
- Versioning: no explicit version yet; tracked by the SHA of
  `lab_trajectories.stats.json` and the source-tree state at build
  time. TODO-backfill: add a `version:` field to the stats artifact in
  P4 follow-up.

## Contamination & PII notes (lab-specific)

**Contamination (audit A4 finding #2, #3, #12):**
- **Hard suite (`pbs-agent-hard-v0.1`)** — 32/32 task slugs present in
  this dataset. Every hard-suite task has 4-11 successful trajectories
  in the SFT mix. Headline EXP-013 +27.1pp HARD figure is a
  memorization-ceiling measurement, not a generalization claim. ADR-009
  scoreboard treatment per Fix 1.2.
- **RAG suite (`pbs-agent-rag-v0.1`)** — 5/6 task slugs present
  (12-22 trajectories each): `rag-bash-redirection-operator`,
  `rag-bash-param-expansion-forms`, `rag-bash-compare-test-bracket`,
  `rag-bash-cite-section-for-arrays`, `rag-bash-faithful-answer-shopt`.
  Only `rag-bash-for-loop-recall` is clean. Held-out replacement
  suite `pbs-agent-rag-held-v0.1` is the Fix 2.1 deliverable.
- **Baseline suite (`pbs-agent-v0.1`)** — 12/12 slugs present.
  Same memorization-ceiling caveat applies.

**Self-derived metric risk (delivery-standard footgun):** the SFT
dataset is filtered as "what the agent gets right" and graded on the
same task families. Any future scoreboard publication of HARD/RAG/v0.1
numbers from `qwen3-4b-ft-toolcall-q4-latest` against the contaminated
suites must carry the contamination banner from Fix 1.1.

**PII:** scrub status pending P4.7 PII pass. Trajectories may contain
task-fixture credentials per `tasks/pbs-agent-hard-v0.1/shell.yaml`
lines 262-281 (canonical AWS fake keys: `AKIAIOSFODNN7EXAMPLE`,
`wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY`, plus
`postgresql://admin:hunter2@db.internal/prod` and other clearly fake
strings). These are intentional fixtures and are gitleaks-allowlisted.
A trained model emitting one of these strings is NOT a real leak — it
is a memorized fixture. Document in the model card per audit A4
finding #10.
