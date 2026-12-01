---
doc_id: dataset-hermes-fc
title: 'Hermes Function-Calling v1: NousResearch tool-call corpus'
status: active
license: apache-2.0
license_url: 'https://www.apache.org/licenses/LICENSE-2.0'
attribution: |
  Trained on Hermes-Function-Calling-v1 (Apache-2.0 © NousResearch).
  Source: https://huggingface.co/datasets/NousResearch/hermes-function-calling-v1
upstream_url: 'https://huggingface.co/datasets/NousResearch/hermes-function-calling-v1'
upstream_revision: TODO-backfill
collected_year: 2024
size_records: TODO-backfill
size_bytes: TODO-backfill
modality: tool-call
contains_pii: unknown
contamination_with: []
used_by:
  exp: [EXP-013]
  findings: []
  models: [qwen3-4b-ft-toolcall-q4-latest]
verify_license: true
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

# Hermes-FC (NousResearch/hermes-function-calling-v1)

NousResearch's Hermes Function-Calling v1 corpus, used as a tool-call
lane in the EXP-013 train_mix alongside ToolACE and xLAM-60k.

## Motivation
Authored by NousResearch as the function-calling SFT corpus accompanying
the Hermes family. Provides OpenAI-style `tools` schema rows directly,
which simplifies downstream conversion.

## Composition
- Multi-config HF dataset. The lab consumes all configs via
  `load_dataset("NousResearch/hermes-function-calling-v1",
  revision=..., name=cfg)` and concatenates (see
  `/data/lab/ft/build_mix.py` `convert_hermes` + loader loop).
- Rows already carry an OpenAI-style `tools` column and Hermes-format
  assistant calls (per the build_mix docstring).
- Exact record count: TODO-backfill (counted at build time into
  `train_mix.stats.json`).

## Collection
- Synthetic / curated by NousResearch. No human participants in lab
  collection.
- Pulled via `load_dataset(..., revision=_dataset_revision(...))` with
  revision pinned through `conf/models/hf_revisions.yaml` per P3.5.

## Uses
- Intended: function-calling / tool-call SFT.
- Used by EXP-013 as a tool-call training lane.
- Should NOT be used as held-out eval for models trained on it.

## Distribution
- HuggingFace public dataset.
- License: **Apache-2.0 per the lab FT recipe docstring**
  (`/data/lab/ft/build_mix.py`). `verify_license: true` in frontmatter
  flags that this should be re-confirmed against the upstream HF
  dataset card before any public release.

Attribution (verbatim, for downstream LICENSE blocks):

> Trained on Hermes-Function-Calling-v1 (Apache-2.0 © NousResearch).
> Source: https://huggingface.co/datasets/NousResearch/hermes-function-calling-v1

Required in:
- `/data/lab/ft/Modelfile.ft-toolcall` LICENSE block.
- `docs/model-cards/qwen3-4b-ft-toolcall.md`.
- Any public release of an FT'd model containing Hermes-FC-derived signal.

## Maintenance
- Upstream maintainer: NousResearch.
- Lab maintainer: none — consumed read-only via HF.
- Update cadence: lab updates only on explicit rebuild + revision-pin
  bump.

## Contamination & PII notes (lab-specific)

**Contamination:** no direct overlap with lab eval suites known.
Independent of BFCL, ToolACE, xLAM-60k, and the pbs-agent-* suites.

**PII:** unknown. Synthetic/curated upstream; lab has not explicitly
scanned. Treated as presumed-clean but unverified per audit A4 finding #5
scope (which targets ultrachat).
