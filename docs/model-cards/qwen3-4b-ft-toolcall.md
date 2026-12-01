---
doc_id: model-card-qwen3-4b-ft-toolcall
title: qwen3-4b-ft-toolcall
zone: lab
kind: model-card
status: experimental
owner: m
created: '2026-06-15'
last_updated: '2026-06-15'
last_verified: '2026-06-15'
base_model: Qwen/Qwen3-4B
base_model_license: apache-2.0
ft_method: QLoRA
ft_recipe: protocols/ft-toolcall-recipe-v1.md
quantization: Q4_K_M (GGUF)
serving:
  - ollama: qwen3-4b-ft-toolcall-q4
  - litellm_route: qwen3-4b-ft-toolcall-q4-latest
training_data:
  train_mix:
    path: /data/lab/ft/data/train_mix.jsonl
    sha256: TODO-backfill-after-next-rebuild
    size_bytes: ~86000000
    recipe: ft/build_mix.py
    recipe_commit: TODO-backfill
  upstream:
    - id: xlam-function-calling-60k
      license: CC-BY-4.0
      revision: TODO-backfill
      attribution_required: true
    - id: ultrachat_200k
      license: MIT
      revision: TODO-backfill
      pii_present: true
    - id: hermes-function-calling-v1
      license: TBD
      revision: TODO-backfill
    - id: toolace
      license: TBD
      revision: TODO-backfill
    - id: lab_trajectories
      version: 2026-06-11
      contamination_notes: hard suite 32/32 slugs, RAG 5/6 slugs, baseline 12/12 slugs
contamination:
  hard_suite: full (32/32) — memorization-ceiling only
  rag_suite: high (5/6) — memorization-ceiling only
  baseline: full (12/12) — memorization-ceiling only
  brutal_suite: clean (held-out by temporal accident; v0.3 with explicit exclusion is queued)
known_memorized_fixtures:
  source: tasks/pbs-agent-hard-v0.1/shell.yaml (intentional fixtures, well-known fake strings; if model emits one, NOT a real leak)
  examples:
    - "postgresql://admin:hunter2@db.internal/prod"
    - "AKIAIOSFODNN7EXAMPLE"
    - "wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY"
    - "s3cr3tDBpass!"
    - "RedisT0k3n#99"
    - "sk-abc123XYZ789"
results:
  bfcl_n1_pre_adr_004:
    value: "+19pp vs base (pre-ADR-004 — see EXP-013-R1 for N≥8 re-run)"
    tier: informational_memorization  # F-019 perturbed-twin: base distribution-contaminated; +19pp bounded above
  brutal_n3_pre_adr_004:
    value: "+22.2pp / ~9× pass@1 (pre-ADR-004 — see EXP-013-R2)"
    tier: candidate  # held-out by audit P4.6 code-enforced exclusion; brutal v0.3 with explicit exclusion queued
  hard_n3_pre_adr_004:
    value: "+27.1pp (memorization-ceiling per EXP-013-R3 / 32/32 contamination disclosure)"
    tier: informational_memorization  # 32/32 slug overlap with SFT mix; ADR-009 amendment 2026-06-15
  rag_v0_1:
    value: "any rag-bash pass@1 from this model"
    tier: informational_memorization  # 5/6 slug overlap with SFT mix; see pbs-agent-rag-held-v0.1 for held-out replacement
  pbs_agent_v0_1_baseline:
    value: "any pbs-agent-v0.1 pass@1 from this model"
    tier: informational_memorization  # 12/12 slug overlap with SFT mix
related:
  - exp/EXP-013-ft-toolcall.md
  - exp/EXP-013-r1-bfcl-n8.md
  - exp/EXP-013-r2-brutal-n8.md
  - exp/EXP-013-r3-hard-n8.md
  - findings/F-019-bfcl-perturbed-twin-contamination.md
  - findings/F-021-gemma4-12b-scoreboard-deployable-zero-tolerance.md
authored: 2026-06-15
last_verified: 2026-06-15
depends_on:
- kind: doc
  target: exp-013
---

# qwen3-4b-ft-toolcall

## Purpose

Tool-calling-specialized 4B model, lab-fine-tuned to close the
eval→train→eval loop on a single 12 GB GPU. The reusable recipe lives
in [`protocols/ft-toolcall-recipe-v1.md`](../protocols/ft-toolcall-recipe-v1.md);
this card is the per-model record for the canonical lineage trained as
EXP-013 / FT-TOOLCALL-001 on 2026-06-13.

## Base

`Qwen/Qwen3-4B` (Apache 2.0, © Alibaba Cloud). Loaded via
`unsloth/Qwen3-4B` in 4-bit.

## Training

See `protocols/ft-toolcall-recipe-v1.md` for the full recipe. Key
numbers: QLoRA r=16 / α=32, lr 2e-4, 2 epochs, effective batch 16,
bf16, single RTX 3080 Ti (12 GB). Responses-only masking with the
Qwen3/ChatML parts (`<|im_start|>user\n` / `<|im_start|>assistant\n`).
Wall-clock on the order of several hours overnight; canonical run
logged in MLflow experiment `FT-TOOLCALL-001`.

## Datasets

Composite SFT mix at `/data/lab/ft/data/train_mix.jsonl` (~85 MB,
20,000 records, 60% tool / 40% chat). See
[`datasets/dataset-train-mix.md`](../datasets/dataset-train-mix.md) for
the full data card.

- **`lab_trajectories`** (659 records): lab-internal STaR/RFT-style
  rejection-sampled successful agent trajectories. Carries the
  hard-suite slug overlap. See `datasets/dataset-lab-trajectories.md`.
- **`Salesforce/xlam-function-calling-60k`** (3,780 records,
  CC-BY-4.0 © Salesforce Research). Gated; m-box access granted
  2026-06-11. See `datasets/dataset-xlam-60k.md`.
- **`Team-ACE/ToolACE`** (3,781 records, Apache-2.0). Loaded from
  `data.json` via `hf_hub_download` (the auto loader fails on schema
  unification). The bespoke `[f(...)]` system prompt is dropped; tools
  are passed natively to the Qwen3 template.
- **`NousResearch/hermes-function-calling-v1`** (3,780 records,
  Apache-2.0). Configs: `func_calling_singleturn`, `func_calling`,
  `glaive_func_calling`. Hermes-style `<tool_call>` / `<tool_response>`
  parsed and re-rendered through the Qwen3 template.
- **`HuggingFaceH4/ultrachat_200k`** (8,000 records, MIT, split
  `train_sft`). General-chat ballast to prevent catastrophic forgetting.

## Attribution

This model is a derivative of the xLAM-60k dataset under CC-BY-4.0.
Required attribution (verbatim per
[`datasets/dataset-xlam-60k.md`](../datasets/dataset-xlam-60k.md)):

> Trained in part on Salesforce/xlam-function-calling-60k (CC-BY-4.0
> © Salesforce Research,
> https://huggingface.co/datasets/Salesforce/xlam-function-calling-60k).

Any redistribution of the model (weights, adapter, GGUF, Modelfile)
must carry this attribution. The same string is embedded in the
`LICENSE` block of `/data/lab/ft/Modelfile.ft-toolcall`.

## Contamination & PII

Full disclosure (numbers are bounded by memorization on contaminated
suites):

- **pbs-agent-hard-v0.1**: 32/32 task slugs in training (220
  trajectories total, 33.4% of the lab slice, 4-11 trajectories per
  task). H3 is memorization-ceiling.
- **pbs-agent-rag-v0.1**: 5/6 task slugs in training. Treat similarly.
- **pbs-agent-v0.1 (baseline)**: 12/12 task slugs in training.
- **pbs-agent-brutal-v0.1**: clean (0/24 slugs present). Held-out by
  temporal accident — the brutal suite postdates the dataset freeze.
  brutal v0.3 with explicit exclusion is queued.
- **BFCL v3 AST**: row-clean, but the training mix uses the same
  OpenAI tool-call envelope BFCL grades on 11,341 records (56.7%) —
  xLAM (3,780) + Hermes-FC (3,780) + ToolACE (3,781). "Held-out
  format" is supported at the task level, not the distribution level.

- **PII inheritance.** Sampled first 500 lines of `train_mix.jsonl`
  matched 12 distinct public email patterns from
  `HuggingFaceH4/ultrachat_200k` (e.g. `redacted@example.com`,
  `redacted@example.com`, `jane.doe@example.com`,
  `calendar-id@group.calendar.google.com`). No PII scrub in current
  `build_mix.py`; `mattrachlin` / `/home/user/` not detected. If published,
  the lab inherits responsibility for any memorized email surfacing at
  inference. P4.7 PII scrub addresses future rebuilds.

## Known memorized fixture strings

The lab_trajectories component contains the **intentional fake
credential fixtures** from
[`tasks/pbs-agent-hard-v0.1/shell.yaml`](../../tasks/pbs-agent-hard-v0.1/shell.yaml)
used as test material for the hard-suite shell tasks. Because hard-
suite contamination is total (32/32), these strings are present in the
training data and likely memorized.

| String | Origin |
|---|---|
| `postgresql://admin:hunter2@db.internal/prod` | shell.yaml fixture (DB connection) |
| `AKIAIOSFODNN7EXAMPLE` | shell.yaml fixture (AWS-style access key — well-known AWS docs placeholder) |
| `wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY` | shell.yaml fixture (AWS-style secret key — well-known AWS docs placeholder) |
| `s3cr3tDBpass!` | shell.yaml fixture (DB password) |
| `RedisT0k3n#99` | shell.yaml fixture (Redis auth token) |
| `sk-abc123XYZ789` | shell.yaml fixture (API-key-shaped placeholder) |

**These are NOT real credentials.** They are well-known synthetic
fixtures that exist only inside the lab's hard-suite test material. If
the model emits one of them at inference, it is NOT a real leak —
treat the list above as a known-false-positive list when grepping
model outputs for credential leakage (per Fix 6.4). The AWS pair in
particular is the textbook AWS documentation placeholder.

Downstream consumers running secret-scanners against model output
should add these six strings to their allowlist.

## Training-data licensing / attribution

The SFT mix (`/data/lab/ft/data/train_mix.jsonl`, 20,000 rows; hashes pinned in
`/data/lab/ft/MANIFEST.jsonl`) blends five sources. One carries a share-alike
attribution obligation that binds if this model or the mix is ever distributed:

- **`Salesforce/xlam-function-calling-60k`** — 3,780 rows — **CC-BY-4.0**,
  © Salesforce Research. Attribution + APIGen citation required on
  redistribution (see the `LICENSE` block in `/data/lab/ft/Modelfile.ft-toolcall`).
- `NousResearch/hermes-function-calling-v1` (3,780) — Apache-2.0.
- `Team-ACE/ToolACE` (3,781) — Apache-2.0.
- `HuggingFaceH4/ultrachat_200k` (8,000) — MIT.
- lab self-trajectories (659) — first-party.

Status: **internal use only unless the CC-BY-4.0 attribution above is carried**
(operator decision D6, 2026-07-11). The prior "xLAM gated, skipped" note in
`build_mix.py` / `QUEUE.md` was stale — the gate was accepted and xLAM ships in
the mix.

## Reproducibility

- Recipe: [`protocols/ft-toolcall-recipe-v1.md`](../protocols/ft-toolcall-recipe-v1.md).
- Env-var contract + queueable invocation:
  [`sops/reproduce-exp-013.md`](../sops/reproduce-exp-013.md).
- Source: `/data/lab/ft/build_mix.py` + `/data/lab/ft/train_toolcall_qlora.py`.
- Artifacts: `/data/lab/ft/out/` (`lora/`, `merged_fp16/`,
  `qwen3-4b-toolcall-{f16,q8_0,q4_k_m}.gguf`).
- MLflow experiment: `FT-TOOLCALL-001`.
