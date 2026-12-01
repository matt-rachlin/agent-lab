---
doc_id: exp-037-dora-vs-lora-toolcall
title: 'EXP-037: DoRA vs LoRA on qwen3-4b tool-call SFT (Phase 0 #4)'
zone: lab
kind: exp
status: planned
owner: m
created: '2026-06-18'
last_updated: '2026-06-18'
last_verified: '2026-06-18'
tags:
- lab
- exp
- finetuning
- dora
- lora
- peft
- adr-004
- pre-registered
- dispatch-gated
depends_on:
- kind: doc
  target: adr-004-reliability-discipline
- kind: doc
  target: plan-agent-build-domain-survey-2026-06-18
- kind: code
  target: /data/lab/ft/train_toolcall_qlora.py
- kind: code
  target: packages/lab-eval/src/lab/eval/builtin/bfcl_ast_match.py
- kind: code
  target: conf/sweep/exp-037-dora-vs-lora-toolcall.yaml
- kind: code
  target: scripts/bfcl_perturbed_twin.py
watchdog_ack: 'parked pending L-1 FT-flywheel resurrect/kill decision; DPO/GRPO preference-pair data unfunded (audit B1) — un-ack when the flywheel EXP dispatches (audit X-4, 2026-07-11)'
---

# EXP-037: DoRA vs LoRA on qwen3-4b tool-call SFT

Date created: 2026-06-18
Status: planned (DISPATCH-GATED)
Pre-registered: this commit

## Question

Within the lab's existing FT-TOOLCALL-001 recipe (Qwen3-4B QLoRA on the
tool-calling mix at `/data/lab/ft/data/train_mix.jsonl`), does
**Decoupled-LoRA (DoRA)** — `LoraConfig(..., use_dora=True)` — produce
a measurable BFCL pass-rate lift over vanilla LoRA at fixed compute,
fixed hyperparameters, and N=8 seeds?

This is the "flip a flag" experiment scoped by the
2026-06-18 agent-build plan (Phase 0 row #4). The PEFT mechanism is
already on the box (peft `LoraConfig.use_dora` is wired and forwarded
by unsloth through `**kwargs`), so the change surface is one toggle and
the post-train eval. No new deps.

## Setup

Held fixed across the two arms:

- **Base model**: `unsloth/Qwen3-4B` loaded 4-bit.
- **Recipe**: r=16, alpha=32, lr=2e-4, 2 epochs, bs=2 × grad-accum=8,
  bf16, `use_gradient_checkpointing="unsloth"`, optim=adamw_8bit,
  warmup_ratio=0.03, linear LR schedule, weight_decay=0.01.
- **Target modules**: `q_proj k_proj v_proj o_proj gate_proj up_proj down_proj`.
- **Data**: `/data/lab/ft/data/train_mix.jsonl` (same mix used by
  FT-TOOLCALL-001 / `qwen3-4b-ft-toolcall-q4-latest`). Excludes
  `pbs-agent-brutal-v0.1` per the explicit-exclusion contract
  (`tests/unit/ft/test_build_sft_dataset_excludes_brutal.py`).
- **Chat template + masking**: Qwen3 chat template via
  `train_on_responses_only` with the ChatML instruction/response parts
  (assistant-only loss; tool results are masked along with prompts).
- **Eval suite**: `bfcl-v3-ast`, scorer `bfcl_ast_match` v1.0
  (`packages/lab-eval/src/lab/eval/builtin/bfcl_ast_match.py`).
- **Eval config**: `greedy-1024` (temperature=0.0, top_p=1.0,
  max_tokens=1024, single_turn). `think: false` for both arms.

Varied:

- **`use_dora` ∈ {False, True}** — the only knob.
- **Seeds** ∈ {1, 2, 3, 4, 5, 6, 7, 8} per arm (training seed is the
  RNG state inside `FastLanguageModel.get_peft_model`; eval seeds are
  driven by serving non-determinism per ADR-004).

### Matrix

- 2 arms × 8 seeds × bfcl-v3-ast suite = 16 training runs + ≥16 eval
  runs.

### Estimated cost

- GPU-hours: ~16 hrs DoRA + ~14 hrs LoRA train (DoRA adds a small
  per-step overhead per the survey's `parameter_efficient.md` section;
  treat as ≤15% wall-clock tax).
- Cloud calls: none — both arms train and evaluate locally.
- Wall time: ~36-40 hrs total (back-to-back, single GPU lease).

## Hypotheses

- **H1 (DoRA lift)**: mean `bfcl_ast_match` pass-rate across the 8
  DoRA seeds is ≥ mean across the 8 LoRA seeds **+ 0.02 absolute**,
  with the 95% paired-bootstrap CI lower bound strictly > 0
  (per the agent-build plan H1 verbatim).
- **H2 (no catastrophic regression)**: DoRA arm pass-rate on
  `bfcl-v3-ast` ≥ LoRA arm − 0.01 on every individual seed (i.e. the
  per-seed paired difference floor). Failure of H2 with H1 holding
  means DoRA has unstable variance; we'd report mean lift but withhold
  deployable.
- **H3 (wall-clock tax)**: DoRA training wall-clock per seed is
  ≤ 1.20× LoRA training wall-clock per seed (median across the 8
  seeds). The survey points to DoRA being "free at zero extra VRAM
  in most cases; small extra wall-clock" — this bounds "small".

These are independent; each is judged on its own evidence.

## Kill criteria

- **Training crash** in either arm on 2+ seeds (e.g. DoRA OOM on the
  3080 Ti at r=16 — unexpected but tracked). → halt that arm, write
  a no-result note, do not partial-score.
- **DoRA first-seed pass-rate falls below LoRA mean − 0.05** on the
  first 2 seeds. → halt, inspect the wiring (the flag should be a
  drop-in; that magnitude of regression points to a bug, not a
  hypothesis result).
- **Eval-suite drift**: BFCL v3-ast scorer ships an amendment mid-run
  that changes scoring semantics. → halt, replay, re-score against the
  pinned scorer version (v1.0 declared above).

## Confounders to control

- **Data mix vintage**: train_mix.jsonl is held byte-identical across
  the two arms. The DoRA arm gets the same shuffle (random_state=seed)
  as its paired LoRA seed.
- **Tokenizer + chat template**: identical (same base model load).
- **Serving stack at eval**: both arms run through the same ollama
  endpoint with `OLLAMA_NUM_PARALLEL=4` so per-cell latency-jitter
  noise is paired.
- **Importance gating**: this finding is targeted at importance 6
  (recipe-knob comparison); not a scoreboard gate. Prompt-variant gate
  doesn't fire below importance 7.

### Contamination posture

Per the 2026-06-17 amendment (PaCoST-style probe, n ≥ 100 stratified):
**probe is in scope here despite this being a tool-call eval**, because
the agent-build plan tags EXP-037 finetuning-domain and the underlying
mix overlaps BFCL prompts.

- **Probe**: paired orig/perturbed pass-rate on the BFCL-v3-ast subset
  produced by `scripts/bfcl_perturbed_twin.py` (already on the box,
  used for `retag_scoreboard_contaminated_runs.py`).
- **n**: 100 paired pairs, stratified by category (simple / multiple /
  parallel / parallel_multiple / live), 20 per category.
- **Pass criterion**: |Δ(orig − perturbed)| ≤ 0.05 absolute on both
  arms, OR finding capped at importance ≤ 5 with an explicit
  "memorization-ceiling, not generalization" caveat in §Verdict.
- **If both arms fail the probe identically**: the DoRA-vs-LoRA
  comparison is still informative *relative* (the contamination is
  shared), but the absolute pass-rate is not claimable. Finding ships
  at importance 4 with a "delta-only, not absolute" rubric.

This is NOT a "skip-because-tool-call-not-knowledge-bench" exemption:
the train mix overlaps BFCL prompts; the probe is required.

## Reproduction

```bash
# 1. Register the plan (this file)
lab exp register docs/exp/EXP-037-dora-vs-lora-toolcall.md

# 2. Train both arms (DISPATCH-GATED — do NOT run before approval)
#    LoRA arm (default):
for s in 1 2 3 4 5 6 7 8; do
  python /data/lab/ft/train_toolcall_qlora.py \
    --seed $s --run-name "exp037-lora-s${s}" \
    --out /data/lab/ft/out/exp037/lora-s${s}
done
#    DoRA arm:
for s in 1 2 3 4 5 6 7 8; do
  python /data/lab/ft/train_toolcall_qlora.py \
    --use-dora --seed $s --run-name "exp037-dora-s${s}" \
    --out /data/lab/ft/out/exp037/dora-s${s}
done

# 3. Register the merged-GGUF artifacts as litellm models
#    (qwen3-4b-ft-toolcall-exp037-lora-s{N}, qwen3-4b-ft-toolcall-exp037-dora-s{N}).

# 4. Run the eval sweep (post-train):
lab sweep run conf/sweep/exp-037-dora-vs-lora-toolcall.yaml \
  --enforce-pre-registration

# 5. Contamination probe:
python scripts/bfcl_perturbed_twin.py --n 100 --stratified \
  --models qwen3-4b-ft-toolcall-exp037-{lora,dora}-s1

# 6. Analyze and write F-NNN.
```

## Pre-mortem

- **Risk**: DoRA implementation in this peft version differs subtly
  from the paper (e.g. magnitude initialization order).
  **Mitigation**: peft's `use_dora` has been stable since 0.10; freeze
  the peft version observed at dispatch time in the run metadata.
- **Risk**: 1.20× wall-clock budget gets blown because the 3080 Ti's
  kernel paths for DoRA's magnitude vector aren't optimized in this
  unsloth build. **Mitigation**: kill criteria on first 2 seeds bound
  it; if wall-clock is the only fail axis, finding ships at importance
  ≤ 5 with the latency note.
- **Risk**: Single-eval-suite gate (BFCL only) hides DoRA's
  capability-vs-MMLU tradeoff. **Mitigation**: out-of-scope for this
  Phase 0 wire; F-NNN flags an EXP-037b that adds MMLU-stem +
  brutal-bench as a generalization check.

## Out of scope

- **Hyperparameter co-tuning**. Only `use_dora` flips. Co-tuning r,
  alpha, dropout under DoRA is EXP-037b.
- **Other PEFT methods** (LoftQ, rsLoRA, adaLoRA). The plan scope is
  the DoRA flip, not a method comparison.
- **Multi-suite generalization**. BFCL-only is the gate for this
  Phase 0 deliverable; brutal / hard / tau-2 generalization is
  EXP-037c.

## Files

- `/data/lab/ft/train_toolcall_qlora.py` — recipe with the new
  `--use-dora` flag.
- `conf/sweep/exp-037-dora-vs-lora-toolcall.yaml` — eval sweep YAML.
- `tests/unit/ft/test_dora_flag.py` — smoke test pinning the
  build_peft_kwargs materialization for both flag values + the
  sweep yaml's two-arms shape.
- `scripts/bfcl_perturbed_twin.py` — contamination probe.
