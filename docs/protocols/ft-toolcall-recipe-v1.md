---
doc_id: protocol-ft-toolcall-recipe-v1
title: Lab FT-toolcall recipe v1 (qwen3-4b-ft-toolcall lineage)
kind: protocol
status: active
authored: 2026-06-15
recipe_version: v1
last_verified: 2026-06-15
applies_to:
- qwen3-4b-ft-toolcall (EXP-013)
related:
- exp/EXP-013-ft-toolcall.md
- model-cards/qwen3-4b-ft-toolcall.md
- sops/reproduce-exp-013.md
zone: lab
owner: m
created: '2026-06-15'
last_updated: '2026-06-15'
depends_on:
- kind: doc
  target: adr-004-reliability-discipline
- kind: doc
  target: exp-013
---

# Lab FT-toolcall recipe v1

Post-hoc capture of the recipe that produced `qwen3-4b-ft-toolcall`
(EXP-013 / FT-TOOLCALL-001). Retroactively extracted from EXP-013 daily
logs + source code on 2026-06-15 in audit P4.9 to give the lineage a
stable reference. Any future FT run that deviates materially should
bump `recipe_version` (v1.1, v2, …) rather than silently drift.

## 1. Goal

Take a 4B base model (`unsloth/Qwen3-4B`) and produce a tool-calling-
specialized fine-tune that closes the eval→train→eval loop on a single
12 GB GPU (RTX 3080 Ti, Ampere). The recipe is sized to be reproducible
end-to-end on m-box hardware in a single overnight window.

## 2. Data mix

Renderer: `/data/lab/ft/build_mix.py`. Output:
`/data/lab/ft/data/train_mix.jsonl` (~85 MB) + `train_mix.stats.json`.
Default cap: 20,000 records, 60% tool / 40% general, seed 1.

Five sources, all converted to OpenAI-style chat messages + `tools`
arrays:

| Source | License | Pool → kept (default run) | Converter |
|---|---|---|---|
| `lab_trajectories` (lab-internal) | lab | 659 → 659 | `build_sft_dataset.py` (upstream) |
| `Team-ACE/ToolACE` | Apache-2.0 | 9,180 → 3,781 | `convert_toolace` (build_mix.py:215) |
| `NousResearch/hermes-function-calling-v1` | Apache-2.0 (configs: func_calling_singleturn, func_calling, glaive_func_calling) | 6,171 → 3,780 | `convert_hermes` (build_mix.py:294) |
| `Salesforce/xlam-function-calling-60k` | **CC-BY-4.0** (gated; m-box access granted 2026-06-11 PRE-RUN AMENDMENT) | 59,625 → 3,780 | inline `convert_xlam` (build_mix.py:473) |
| `HuggingFaceH4/ultrachat_200k` (split `train_sft`) | MIT | 15,997 → 8,000 | `convert_ultrachat` (build_mix.py:357) |

Per-source rejection counters from the canonical run (see
`train_mix.stats.json`):
- hermes_fc: 1,464 `tool_call_unparseable`; 987 `no_tools`; 348
  `no_final_assistant`; 20 `no_tool_call`; 3 `tool_call_unknown_name`;
  2 `duplicate`.
- toolace: 1,290 `no_tool_call`; 552 `tool_list_unparseable`; 135
  `no_tool_list`; 79 `call_string_unparseable`; 61
  `tool_entry_malformed`; 3 `duplicate`.
- xlam: 375 `duplicate`.
- ultrachat: 2 `bad_structure`; 1 `too_long`.

Token-length sample (n=500): mean 901.6 tokens, max 4,291.

## 3. Normalization rules

`build_mix.py:73-96`. Python-ish type names in upstream tool schemas are
rewritten to JSON-Schema canonical form before training:

| in | out |
|---|---|
| `dict` | `object` |
| `str`  | `string` |
| `int`  | `integer` |
| `float`| `number` |
| `bool` | `boolean` |
| `list` | `array` |
| `tuple`| `array` |

Additional rules:
- `MAX_SAMPLE_CHARS = 24000` (build_mix.py:69). Any rendered sample
  exceeding 24,000 chars is dropped (`reject.too_long`).
- Content-hash dedup across all sources (`reject.duplicate`).
- Qwen3 chat-template render check: every emitted sample must
  successfully render through `unsloth/Qwen3-4B`'s tokenizer
  `apply_chat_template(..., tools=..., add_generation_prompt=False)`
  or be dropped (`reject.render_failed`).
- The ToolACE bespoke system prompt mandating `[f(...)]` output format
  is **dropped**; tool definitions are passed natively to the Qwen3
  template instead. ToolACE assistant calls are parsed from
  `[Func(a=1, b="x")]` strings with a bracket/quote-aware parser +
  `ast.literal_eval` per argument; failures count as
  `call_string_unparseable`.
- Hermes-FC: the original system message embedding `<tools>` is
  dropped to avoid duplicate tool blocks; the Qwen3 template
  re-injects.

## 4. Training hyperparameters (QLoRA)

Script: `/data/lab/ft/train_toolcall_qlora.py`. Verified against the
official unsloth `Qwen3_(4B)-Instruct.ipynb` notebook (2026-06-11).

| Hyperparameter | Value |
|---|---|
| Base model | `unsloth/Qwen3-4B`, loaded `load_in_4bit=True` |
| Method | QLoRA (LoRA r=16, α=32) |
| LoRA target modules | `q_proj, k_proj, v_proj, o_proj, gate_proj, up_proj, down_proj` |
| LoRA dropout | 0 |
| Bias | none |
| Epochs | 2.0 |
| Per-device batch | 2 |
| Gradient accumulation | 8 (effective batch 16) |
| Learning rate | 2e-4 |
| LR scheduler | linear, warmup_ratio 0.03 |
| Optimizer | adamw_8bit |
| Weight decay | 0.01 |
| Precision | bf16 (Ampere supports bf16; no FP8) |
| Gradient checkpointing | `unsloth` |
| Max sequence length | 8192 (p95 of lab data ≈ 4.2k; fallback 4096 if VRAM tight) |
| Masking | `train_on_responses_only` with Qwen3/ChatML parts (`<|im_start|>user\n` / `<|im_start|>assistant\n`) |
| Packing | False |
| Seed | 1 |
| MLflow experiment | `FT-TOOLCALL-001` (configurable via `MLFLOW_EXPERIMENT_NAME`) |

Tool results render as user-role `<tool_response>` blocks, so they are
masked along with prompts; only assistant turns (tool calls + final
answers) contribute loss.

## 5. Hardware budget

Single RTX 3080 Ti (12 GB VRAM, Ampere) on m-box. Wall-clock for the
canonical EXP-013 run is recorded in MLflow run `FT-TOOLCALL-001` and
in `code/docs/log/2026-06-13.md`; on the order of several hours
overnight per the daily-log narrative. Do NOT run while a sweep holds
the GPU — queue via `pueue` per `/data/lab/ft/QUEUE.md`.

## 6. GGUF + Modelfile build

After training, `train_toolcall_qlora.py` saves three artifacts under
`/data/lab/ft/out/`:

1. `lora/` — LoRA adapter (`save_pretrained`).
2. `merged_fp16/` — merged fp16 HF model (`save_pretrained_merged`,
   `save_method="merged_16bit"`).
3. GGUF via `export_gguf_via_llamacpp(...)` — uses the **system**
   `llama.cpp` (`LLAMACPP_PATH`, default `${LAB_HOME}/vendor/llama.cpp`)
   non-interactively. Deliberately NOT `unsloth.save_pretrained_gguf` —
   that hangs on an interactive sudo for `libcurl-devel` under
   headless pueue jobs (see `code/docs/log/2026-06-13.md`).
   - `convert_hf_to_gguf.py --outtype f16` → f16 GGUF.
   - `llama-quantize` → `q4_k_m` and `q8_0`.

Modelfile: `/data/lab/ft/Modelfile.ft-toolcall` (carries Qwen3 ChatML
template with Hermes-style `<tool_call>` blocks, stop tokens
`<|im_start|>` + `<|im_end|>`, temperature 0.6, top_k 20, top_p 0.95,
repeat_penalty 1, and a LICENSE block carrying xLAM CC-BY-4.0
attribution).

Promote the q4_k_m to Ollama: `ollama create qwen3-4b-ft-toolcall-q4
-f /data/lab/ft/Modelfile.ft-toolcall`.

## 7. Eval harness

Per ADR-004 (N≥8 seeds + pass^k + bootstrap CIs):

| Suite | Status vs training | N (canonical) | Notes |
|---|---|---|---|
| BFCL v3 AST (vendored, 1000 rows) | row-clean; envelope-overlap (56.7% of mix uses OpenAI tool-call envelope) | 8+ (EXP-013-R1 re-run) | original EXP-013 ran N=1 deterministic |
| pbs-agent-brutal-v0.1 (24 tasks) | clean held-out (postdates dataset freeze; 0/24 slugs in train) | 8+ (EXP-013-R2) | original EXP-013 ran N=3 |
| pbs-agent-hard-v0.1 (32 tasks) | **CONTAMINATED — 32/32 slugs in training, 220 trajectories** | 8+ (EXP-013-R3) | memorization-ceiling only |

Hypotheses (from EXP-013):

- **H1** (held-out format generalization): ft ≥ base + 5pp on BFCL AST.
- **H2** (held-out task generalization): ft − base ≥ +2 task-equivalent
  (≥ 8.3pp at n=24) on brutal pass@1.
- **H3** (seen-task gain): ft ≥ base + 10pp on hard. Reported with
  contamination label, never headline.
- **H4** (no protocol regression): trajectory_audit narration +
  text_emitted == 0 on ft arm.

## 8. Known limitations

- **Narration-mode handling.** H4 was REFUTED-but-improved: ft arm has
  10 narration episodes (vs 28 base, −64%); `text_emitted` malformed-
  call mode is fully eliminated (0); residual concentrated on 4
  tasks (`spec-invoice-window`, `spec-tournament-podium`,
  `data-log-parse-p95-latency`, `data-payment-reconciliation`),
  deterministic per-task. Candidate for focused data top-up. See
  EXP-013 §H4 + postmortem in `docs/log/2026-06-13.md`.
- **PII inheritance from ultrachat.** Sampled first 500 lines of
  `train_mix.jsonl` matched 12 distinct public email patterns
  inherited from `HuggingFaceH4/ultrachat_200k`. **(2026-07-13, audit ML-2/ML-R2:
  corrected.)** A PII scrub (P4.7) IS now wired in `build_mix.py`, but the
  SHIPPED `train_mix.jsonl` + the deployed `qwen3-4b-ft-toolcall` model predate
  it (built 2026-06-11/12; scrub added 2026-06-15) — its `stats.json` has no
  `pii_redactions` block, so the shipped model was **trained on unscrubbed data**
  (12 known public emails in `known_pii.txt`). To clear this, rebuild the mix
  with the scrub + retrain + re-anchor the MANIFEST, OR keep the model with this
  caveat recorded. The old "no scrubbing in current build_mix.py" wording was
  stale in the opposite direction.
- **Hard-suite contamination is total.** 32/32 hard task slugs present
  in lab_trajectories component, 4-11 trajectories per task (220
  total = 33.4% of lab slice). H3 numbers are memorization-ceiling,
  not generalization.
- **xLAM CC-BY-4.0 attribution required.** Any redistribution of the
  resulting model (GGUF, weights, adapter) must carry the verbatim
  Salesforce attribution string from
  `docs/datasets/dataset-xlam-60k.md`. Fix 6.1.
- **Fixture credentials memorized.** Six well-known fake credential
  strings from `tasks/pbs-agent-hard-v0.1/shell.yaml` (the contaminated
  hard-suite fixture) are present in lab_trajectories and likely
  memorized by the model. Listed in the model card; if the model
  emits one, it is NOT a real leak. Fix 6.4.
- **HF dataset revisions not pinned (current).** Default for
  `_dataset_revision(...)` returns None for `TODO` entries, so
  `load_dataset` / `hf_hub_download` fall back to upstream HEAD until
  the SHAs are backfilled in `conf/models/hf_revisions.yaml`. Fix 4.1.

## 9. Reproducibility

End-to-end re-run instructions and the required env-var contract
(`LAB_HOME`, `HF_HOME`, `MLFLOW_TRACKING_URI`, `LLAMACPP_PATH`, …) live
in [`sops/reproduce-exp-013.md`](../sops/reproduce-exp-013.md). A
byte-for-byte recipe capture including the pinned llama.cpp build SHA
is queued (audit P4.9 follow-up).

## 10. Provenance

This protocol was retroactively extracted from EXP-013 daily logs
(`docs/log/2026-06-11.md` .. `2026-06-13.md`) + the source files
`/data/lab/ft/build_mix.py` and `/data/lab/ft/train_toolcall_qlora.py`
in the 2026-06-15 audit P4.9 attribution-capture pass.

Future FT runs that deviate from this recipe must bump
`recipe_version`:
- `v1.<minor>` for small tweaks (e.g., LR change, extra data source
  with no architectural impact).
- `v2+` for material changes (different base, different method,
  different masking strategy).

A run that doesn't bump and doesn't match this recipe is a silent
variant — disallowed.
