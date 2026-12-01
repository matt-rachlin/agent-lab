---
doc_id: dataset-xlam-60k
title: 'xLAM-60k: Salesforce synthetic function-calling pairs'
status: active
license: cc-by-4.0
license_url: 'https://creativecommons.org/licenses/by/4.0/'
attribution: |
  Trained on xLAM-60k (CC-BY-4.0 © Salesforce Research).
  Source: https://huggingface.co/datasets/Salesforce/xlam-function-calling-60k
upstream_url: 'https://huggingface.co/datasets/Salesforce/xlam-function-calling-60k'
upstream_revision: TODO-backfill
collected_year: 2024
size_records: 60000
size_bytes: TODO-backfill
modality: tool-call
contains_pii: unknown
contamination_with: []
used_by:
  exp: [EXP-013]
  findings: []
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

# xLAM-60k (Salesforce/xlam-function-calling-60k)

Salesforce Research's 60k-pair synthetic function-calling dataset.
Used as the primary tool-call lane of the EXP-013 train_mix.

## Motivation
Per the upstream card, xLAM-60k was built by Salesforce Research as a
high-quality function-calling training corpus for the xLAM family of
agent models. It provides synthetic but schema-rich tool-call examples
across many tool families.

## Composition
- 60,000 function-calling instances per upstream documentation; the
  lab's `train_mix.stats.json` records an `xlam.pool` of 59,625 after
  the lab's own load + dedup pass.
- Each instance pairs a user query with a structured assistant
  tool_calls response targeting one or more synthetic tools.
- 375 duplicates rejected during lab dedup (per stats).
- 3,780 records selected into the EXP-013 train_mix (after sampling).

## Collection
- Synthetic generation by Salesforce Research. No human participants
  in collection. Methodology documented in the Salesforce xLAM paper
  and on the upstream HF card.
- Pulled by the lab via `hf_hub_download(...)` in `build_mix.py`. No
  `revision=` pin (audit A4 finding #4); pin slot wired at
  `conf/models/hf_revisions.yaml` per P3.5.

## Uses
- Intended use: function-calling / tool-call SFT.
- Used by EXP-013 as the primary tool-call training lane.
- Should NOT be used as held-out function-calling eval if the model
  has been trained on it; BFCL serves as the lab's tool-call eval
  surface.

## Distribution
- HuggingFace public dataset, CC-BY-4.0.
- **CC-BY-4.0 attribution is REQUIRED in any downstream
  redistribution** including model weights that incorporate xLAM-derived
  training signal (audit A4 finding #7).

The attribution string (verbatim, used in downstream LICENSE blocks):

> Trained on xLAM-60k (CC-BY-4.0 © Salesforce Research).
> Source: https://huggingface.co/datasets/Salesforce/xlam-function-calling-60k

The attribution must appear in:

- `/data/lab/ft/Modelfile.ft-toolcall` LICENSE block.
- `docs/model-cards/qwen3-4b-ft-toolcall.md` (when authored in P4.9).
- Any public lab release of an FT'd model that includes xLAM-derived
  weights.

## Maintenance
- Upstream maintainer: Salesforce Research.
- Lab maintainer: none — consumed read-only via HF.
- Update cadence: upstream is largely static; lab updates only on
  explicit rebuild + revision-pin update.

## Contamination & PII notes (lab-specific)

**Contamination with lab eval suites:** no direct contamination known.
BFCL v3 and xLAM-60k are independent corpora; there is no programmatic
overlap detection between them in the lab today, but no shared task
distribution by construction.

**PII:** unknown. xLAM-60k is synthetic; the lab has not scanned for
PII patterns in the xLAM lane specifically. Audit A4 PII findings
(finding #5) focus on the ultrachat lane; xLAM is presumed clean by
upstream construction but unverified by lab.
