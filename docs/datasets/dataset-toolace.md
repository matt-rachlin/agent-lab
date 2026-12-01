---
doc_id: dataset-toolace
title: 'ToolACE: Team-ACE synthetic tool-call corpus'
status: active
license: apache-2.0
license_url: 'https://www.apache.org/licenses/LICENSE-2.0'
attribution: |
  Trained on ToolACE (Apache-2.0 © Team-ACE).
  Source: https://huggingface.co/datasets/Team-ACE/ToolACE
upstream_url: 'https://huggingface.co/datasets/Team-ACE/ToolACE'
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

# ToolACE (Team-ACE/ToolACE)

Team-ACE's synthetic tool-call dataset used as a secondary function-calling
lane in the EXP-013 train_mix alongside xLAM-60k and Hermes-FC.

## Motivation
Built by Team-ACE as a research corpus for tool/function-calling SFT. Per
the upstream HF card, the corpus emphasizes schema coverage and bespoke
tool-call output formats designed to stress-test agent function selection.

## Composition
- Records are tool-call instances loaded from `data.json` in the upstream
  repo (see `/data/lab/ft/build_mix.py` `parse_toolace_calls` +
  `convert_toolace`).
- ToolACE assistant calls use the bespoke `[FuncName(a=1, b="x")]` string
  format. The lab converter normalizes these to OpenAI-style
  `tool_calls` lists.
- Exact record count: TODO-backfill (loaded in-process; counted at
  build time into `train_mix.stats.json`).

## Collection
- Synthetic. No human participants. Methodology per upstream card.
- Pulled via `hf_hub_download("Team-ACE/ToolACE", "data.json", revision=...)`
  with revision sourced from `conf/models/hf_revisions.yaml` per P3.5.

## Uses
- Intended: function-calling / tool-call SFT.
- Used by EXP-013 as a tool-call lane.
- Should NOT be used as held-out tool-call eval against models trained
  on it. BFCL serves the eval surface.

## Distribution
- HuggingFace public dataset.
- License: **Apache-2.0 per the lab FT recipe docstring**
  (`/data/lab/ft/build_mix.py`) — `verify_license: true` is set in
  frontmatter to flag that this should be re-confirmed against the
  upstream HF dataset card before any public model release that ships
  ToolACE-derived weights.

Attribution string (verbatim, for downstream LICENSE blocks):

> Trained on ToolACE (Apache-2.0 © Team-ACE).
> Source: https://huggingface.co/datasets/Team-ACE/ToolACE

Required in:
- `/data/lab/ft/Modelfile.ft-toolcall` LICENSE block.
- `docs/model-cards/qwen3-4b-ft-toolcall.md`.
- Any public release of an FT'd model containing ToolACE-derived signal.

## Maintenance
- Upstream maintainer: Team-ACE.
- Lab maintainer: none — consumed read-only via HF.
- Update cadence: upstream rarely changes; lab updates on explicit
  rebuild + revision-pin bump.

## Contamination & PII notes (lab-specific)

**Contamination:** no direct overlap with lab eval suites known. ToolACE
is independent of BFCL, xLAM-60k, and the pbs-agent-* suites by
construction.

**PII:** unknown. Synthetic by upstream construction; lab has not
explicitly scanned ToolACE for PII patterns. Audit A4 PII findings
(finding #5) target the ultrachat lane; ToolACE is presumed clean but
unverified by lab.
