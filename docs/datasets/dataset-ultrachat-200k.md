---
doc_id: dataset-ultrachat-200k
title: 'ultrachat_200k: distilled multi-turn dialogues for general-chat SFT'
status: active
license: mit
license_url: 'https://opensource.org/license/mit'
attribution: |
  HuggingFaceH4/ultrachat_200k (MIT). Distilled from the original
  UltraChat (Ding et al. 2023) project. Source:
  https://huggingface.co/datasets/HuggingFaceH4/ultrachat_200k
upstream_url: 'https://huggingface.co/datasets/HuggingFaceH4/ultrachat_200k'
upstream_revision: TODO-backfill
collected_year: 2023
size_records: 200000
size_bytes: TODO-backfill
modality: text
contains_pii: known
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

# ultrachat_200k

HuggingFace H4's filtered + distilled subset of the UltraChat
multi-turn dialogue dataset. Used as the general-chat lane of the
EXP-013 train_mix.

## Motivation
Provide a broad general-chat SFT signal for tool-call fine-tunes that
mitigates catastrophic forgetting on conversational ability. The H4
team built this 200k-dialogue subset by filtering UltraChat for
quality + license-cleanness for use in H4-family SFT recipes.

## Composition
- ~200,000 multi-turn dialogues.
- Synthesized by ChatGPT (gpt-3.5-turbo) interacting with itself across
  three high-level topic clusters per the upstream documentation
  (questions about the world, writing/creation, assistance with
  existing material).
- Standard HF chat-message schema: `messages: list[{role, content}]`.
- Splits per upstream: `train_sft`, `test_sft`, `train_gen`, `test_gen`.
  The lab consumes `train_sft` only (via `build_mix.py:convert_ultrachat`).

## Collection
- Generated synthetically by prompting ChatGPT. No human participants
  in collection; no consent process applies to the conversational
  content itself.
- Pulled by the lab via `load_dataset("HuggingFaceH4/ultrachat_200k",
  split="train_sft")` in `build_mix.py`. No `revision=` pin
  (audit A4 finding #4) — currently floats to upstream HEAD; pin
  slot wired at `conf/models/hf_revisions.yaml` per P3.5.

## Uses
- Intended use: SFT general-chat data, particularly for tool-call /
  agentic models that need a chat-fallback signal.
- Used by EXP-013 as the 40%-general-chat lane in `train_mix.jsonl`.
- Should NOT be used as held-out evaluation for chat or instruction
  following, since the data is distilled from a specific ChatGPT
  generation and inherits its biases.

## Distribution
- HuggingFace public dataset under MIT license.
- No restrictions beyond standard MIT.

## Maintenance
- Upstream maintainer: HuggingFace H4 team.
- Lab maintainer: none — consumed read-only via HF.
- Update cadence: upstream is largely static; lab updates only on
  explicit rebuild + revision-pin update.

## Contamination & PII notes (lab-specific)

**Contamination with lab eval suites:** none with current lab eval
(general-chat ≠ tool-call eval). The dataset does NOT contaminate
BFCL, hard-suite, rag-suite, or brutal-suite. But it does propagate
PII into the FT'd model — see below.

**PII (audit A4 finding #5): known.** Sampled first 500 lines of the
downstream `train_mix.jsonl` matched ≥12 distinct real-looking email
patterns, all attributable to this dataset:
- `redacted@example.com`
- `redacted@example.com`
- `redacted@example.com`
- `jane.doe@example.com` (clearly synthetic)
- `calendar-id@group.calendar.google.com`
- (and others — full enumeration is the P4.7 PII scrub deliverable)

The lab does NO scrubbing in the current `build_mix.py` ingest path.
A `qwen3-4b-ft-toolcall-q4-latest` trained against these emails could
surface a memorized address at inference time; lab inherits
responsibility for any emission in a downstream release. P4.7 PII
scrub addresses future rebuilds.
