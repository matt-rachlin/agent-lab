---
doc_id: dataset-train-mix
title: 'train-mix: composite SFT corpus for EXP-013 qwen3-4b-ft-toolcall'
status: active
license: composite
license_url: ''
attribution: |
  Composite of: HuggingFaceH4/ultrachat_200k (MIT),
  Salesforce/xlam-function-calling-60k (CC-BY-4.0 © Salesforce Research),
  Team-ACE/ToolACE (Apache-2.0), NousResearch/hermes-function-calling-v1
  (Apache-2.0), and lab-trajectories (lab-internal). Most-restrictive
  license governs redistribution; in particular xLAM-60k's CC-BY-4.0
  attribution requirement binds any downstream model release.
upstream_url: 'file:///data/lab/ft/build_mix.py'
upstream_revision: TODO-backfill
collected_year: 2026
size_records: 20000
size_bytes: 89128960
modality: multi
contains_pii: known
contamination_with:
- pbs-agent-hard-v0.1
- pbs-agent-rag-v0.1
- pbs-agent-v0.1
used_by:
  exp: [EXP-013]
  findings: [F-019]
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

# train-mix (EXP-013 composite)

The 60/40 tool-call / general-chat SFT mix consumed by
`train_toolcall_qlora.py` for EXP-013. Renderer:
`/data/lab/ft/build_mix.py`. Output:
`/data/lab/ft/data/train_mix.jsonl` (~85 MB on disk). Stats:
`/data/lab/ft/data/train_mix.stats.json`.

## Motivation
Combine the lab's rejection-sampled trajectories with multiple
upstream tool-calling and general-chat datasets to provide a balanced
SFT signal for fine-tuning a small (4B) model into a reliable lab
tool-call agent under a 12 GB VRAM budget. The 60% tool / 40% chat
split was chosen to avoid catastrophic forgetting on general dialogue
while saturating the tool-call distribution.

## Composition
- 20,000 records (cap), with per-source contributions (`per_source` in
  stats JSON):
  - `ultrachat`: 8,000 records
  - `xlam`: 3,780 records
  - `hermes_fc`: 3,780 records
  - `toolace`: 3,781 records
  - `lab`: 659 records (entire lab-trajectories pool)
- Tool fraction (actual): 0.6.
- Token-length sample (n=500): mean 901.6, max 4291.
- Pool sizes and reject counters (selected) from stats:
  - xLAM pool 59,625; 375 duplicates rejected
  - Hermes-FC pool 6,171; rejects: 1,464 `tool_call_unparseable`,
    987 `no_tools`, 348 `no_final_assistant`, 20 `no_tool_call`,
    3 `tool_call_unknown_name`, 2 duplicates
  - ToolACE pool 9,180; rejects: 1,290 `no_tool_call`,
    552 `tool_list_unparseable`, 135 `no_tool_list`,
    79 `call_string_unparseable`, 61 `tool_entry_malformed`,
    3 duplicates
  - Ultrachat pool 15,997; 2 `bad_structure`, 1 `too_long`
  - Lab pool 659 (all accepted)
- Seed: 1. Cap: 20,000.
- Format: JSONL of OpenAI-style chat messages with `tools` arrays.

## Collection
- All upstream HuggingFace pulls go through `HF_HOME=/data/cache/hf` via
  `load_dataset(...)` / `hf_hub_download(...)` in `build_mix.py:436,
  442-443, 449, 510`. None of these calls currently pass `revision=`
  (audit A4 finding #4); future rebuilds will silently drift to upstream
  HEAD until Fix 4.1 lands.
- Lab trajectories are loaded from `data/lab_trajectories.jsonl`
  (see `dataset-lab-trajectories.md`).

**Bespoke normalization pipeline** (`build_mix.py:383-407`):
- Content-hash dedup across all sources.
- Character-bound truncation: `MAX_SAMPLE_CHARS = 24000`. Anything
  longer is dropped (`ultrachat.reject.too_long` etc.).
- Schema-type normalization via TYPE_MAP: `dict` → `object`,
  `str` → `string`, `tuple` → `array`, `float` → `number`, etc.
  This rewrites tool-spec `type` fields to JSONSchema canonical form
  before training.
- Qwen3-chat-template render-failure rejection: any sample whose
  rendered chat-template raises is dropped.

The same normalization runs only at TRAIN time. BFCL eval
(`packages/lab-eval/src/lab/eval/external/bfcl.py:114-136`) does an
INDEPENDENT translation. The two paths agree today but are silently
duplicated definitions — drift risk surfaced in audit A4 finding #8.

## Uses
- Intended use: SFT training input for EXP-013-family fine-tunes.
- Used only by EXP-013 to date.
- Should NOT be used as held-out eval (carries contamination from
  lab-trajectories — see below).
- Should NOT be redistributed without:
  - xLAM-60k CC-BY-4.0 attribution carried verbatim,
  - downstream license assessment per Fix 6.1.

## Distribution
- Lab-internal only; stored at `/data/lab/ft/data/train_mix.jsonl`.
- Not DVC-tracked (audit A4 finding #4) — only DVC-tracked artifacts
  in the repo are `kbs/bash/{index,chunks}.dvc`. The 85 MB blob that
  trained the shipped FT model is untracked.
- No sha256 of the JSONL is committed alongside the model card today
  (TODO-backfill: compute and commit after next rebuild, then carry
  in the EXP-013 model card per Fix 4.2).

## Maintenance
- Maintainer: m / agent-lab.
- Update cadence: rebuilt on demand from `build_mix.py`. Each rebuild
  produces a fresh `train_mix.stats.json`.
- Versioning: TODO-backfill — wire `revision=` pins (Fix 4.1) and a
  committed sha256 of the resulting JSONL.

## Contamination & PII notes (lab-specific)

**Contamination** (inherited from lab-trajectories component):
- `pbs-agent-hard-v0.1`: 32/32 slugs present.
- `pbs-agent-rag-v0.1`: 5/6 slugs present.
- `pbs-agent-v0.1`: 12/12 slugs present.

See `dataset-lab-trajectories.md` for detail; this composite inherits
every contamination flag from its `lab` component (659 records).

**PII (audit A4 finding #5):** known. Sampled first 500 lines of
`train_mix.jsonl` matched 12 distinct email patterns (e.g.
`redacted@example.com`, `redacted@example.com`,
`redacted@example.com`, `jane.doe@example.com`,
`calendar-id@group.calendar.google.com`) — inherited from
`HuggingFaceH4/ultrachat_200k`. The lab does no PII scrubbing in the
current `build_mix.py`. P4.7 PII scrub addresses future rebuilds.
`mattrachlin` / `/home/user/` not detected in any sampled record. Risk:
if `qwen3-4b-ft-toolcall-q4-latest` is published, the lab inherits
responsibility for any memorized email surfacing at inference.

**Fixture credentials:** the lab-trajectories component carries the
hard-suite fake-credential strings (see lab-trajectories card §PII).
Documented in the model card.
