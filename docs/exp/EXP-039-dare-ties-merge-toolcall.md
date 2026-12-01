---
doc_id: exp-039-dare-ties-merge-toolcall
title: 'EXP-039: DARE-TIES merge of EXP-037 DoRA-SFT + EXP-049 GRPO checkpoints
  into a single deployable qwen3-4b tool-call artifact'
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
- model-merging
- dare-ties
- mergekit
- adr-004
- pre-registered
- dispatch-gated
depends_on:
- kind: doc
  target: adr-004-reliability-discipline
- kind: doc
  target: plan-agent-build-domain-survey-2026-06-18
- kind: doc
  target: exp-037-dora-vs-lora-toolcall
- kind: doc
  target: exp-049-grpo-toolcall-01
- kind: code
  target: packages/lab-bodies/src/lab/bodies/merge/merge.py
- kind: code
  target: packages/lab-eval/src/lab/eval/builtin/bfcl_ast_match.py
- kind: code
  target: conf/sweep/exp-039-dare-ties-merge-toolcall.yaml
- kind: doc
  target: adr-022-lab-bodies-package
- kind: doc
  target: adr-026-cost-gated-tier-authority-for-cloud-actors
watchdog_ack: 'parked pending L-1 FT-flywheel resurrect/kill decision; DPO/GRPO preference-pair data unfunded (audit B1) — un-ack when the flywheel EXP dispatches (audit X-4, 2026-07-11)'
---

# EXP-039: DARE-TIES merge of DoRA-SFT + GRPO into one deployable artifact

Date created: 2026-06-18
Status: planned (DISPATCH-GATED)
Pre-registered: this commit

## Question

Does a **DARE-TIES** merge (Yu et al. 2024 + Yadav et al. 2023) of the
EXP-037 DoRA-SFT winning seed and the EXP-049 GRPO winning seed —
both fine-tuned from the same `unsloth/Qwen3-4B` base — retain
**≥95% of each parent's task-specific performance** on its source eval
(BFCL AST match v1.0 for the SFT parent, BFCL multi-turn pass^4 for the
GRPO parent) at the same base architecture, while shipping as a single
GGUF artifact?

The agent-build plan tagged DARE-TIES as the merge-method gate: if it
holds, the lab has one deployable model that subsumes two SFT/RL training
pipelines instead of switching adapters at serve time. The
mergekit-style merge is a flag-flip experiment on top of EXP-037 +
EXP-049 results; the merge body lives at
`packages/lab-bodies/src/lab/bodies/merge/merge.py` (Phase 1+2 followup
— named in plan, NOT yet shipped).

## Setup

### Held fixed

- **Base model**: `unsloth/Qwen3-4B` (the *common* base for both parents
  per ADR-022's same-base-required constraint on TIES-style merges).
- **Parent A (SFT)**: the **single best seed** of EXP-037's DoRA arm
  on `bfcl_ast_match` — pinned at dispatch as
  `qwen3-4b-ft-toolcall-exp037-dora-s{N}` for the winning N. Merged
  GGUF + the unmerged LoRA delta are both recorded.
- **Parent B (GRPO)**: the **single best seed** of EXP-049's GRPO arm
  on BFCL multi-turn pass^4 — pinned at dispatch as
  `qwen3-4b-grpo-toolcall-exp049-s{N}` for the winning N.
- **Merge method**: `dare_ties` per mergekit's YAML schema, applied to
  the *full-weight* checkpoints (LoRA + GRPO deltas pre-applied to the
  base before merge). Density and weight grids below.
- **Eval suites**:
  - **For parent A retention**: `bfcl-v3-ast`, scorer `bfcl_ast_match`
    v1.0 — same suite EXP-037 measured on.
  - **For parent B retention**: BFCL multi-turn pass^4 — same suite
    EXP-049 measured on.
  - **Generic regression**: `mmlu-stem-100` (100-item subset, paired
    seeds) — must not regress >2pp on either parent's mean.
- **Eval config**: `greedy-1024` (temperature=0.0, top_p=1.0,
  max_tokens=1024). `think: false` for both arms.

### Arms (the merge-grid + the parents)

Arms are the **merge variants** plus the two **parent baselines** as
ceiling references:

- **`arm-parent-A`** (DoRA-SFT-only): parent A served verbatim. Ceiling
  for the BFCL AST eval.
- **`arm-parent-B`** (GRPO-only): parent B served verbatim. Ceiling for
  the BFCL multi-turn eval.
- **`arm-merge-d0.5-w0.5`**: density=0.5, weight A=0.5, weight B=0.5.
  Default dare-ties anchor.
- **`arm-merge-d0.5-w0.6A`**: density=0.5, weight A=0.6, weight B=0.4.
  SFT-biased.
- **`arm-merge-d0.5-w0.6B`**: density=0.5, weight A=0.4, weight B=0.6.
  RL-biased.
- **`arm-merge-d0.3-w0.5`**: density=0.3, weight A=0.5, weight B=0.5.
  Sparser drop-and-rescale.

6 arms × N=8 seeds × 3 eval suites. The 4 merge arms are produced by
the merge script (one merged GGUF per arm); seeds for merge arms come
from serving non-determinism per ADR-004 (the merge weights themselves
are deterministic given parent ids + mergekit YAML).

### Matrix

- BFCL AST: 6 arms × 8 seeds = 48 cells.
- BFCL multi-turn: 6 arms × 8 seeds = 48 cells.
- MMLU-STEM-100 regression: 6 arms × 8 seeds = 48 cells.
- **Total: 144 cells.**

### Estimated cost

- GPU-hours (merge): ~0.5 hr per merge variant on local box (4 merges
  → ~2 hrs); merges run on CPU + RAM-shadowed weights, not VRAM-bound.
- GPU-hours (eval): all evals run via Ollama against q4-quantized
  variants; ~6 hrs total at `OLLAMA_NUM_PARALLEL=4`.
- Cloud calls: 0 (all local).
- Wall time: ~10-12 hrs end-to-end.

## Hypotheses

- **H1 (parent-A retention)**: best merge arm retains **≥95%** of
  parent A's mean `bfcl_ast_match` score — i.e.
  `mean(merge_best) ≥ 0.95 × mean(parent_A)` with the 95% paired-
  bootstrap CI lower bound on the relative-retention metric > 0.90.
- **H2 (parent-B retention)**: best merge arm retains **≥95%** of
  parent B's mean BFCL multi-turn pass^4 score — same shape as H1.
- **H3 (joint retention)**: there exists **at least one** merge arm
  satisfying H1 AND H2 simultaneously (i.e. one arm is the deployable
  artifact, not one arm per suite). If no single arm clears both,
  result is "no joint deployable merge at this method", refute joint.
- **H4 (no MMLU-STEM regression)**: best merge arm's mean MMLU-STEM-100
  does not regress >2pp absolute vs parent A's mean (parent A is
  closer to base on generic knowledge). Catches catastrophic
  forgetting.
- **H5 (density sensitivity)**: across the density grid {0.3, 0.5}, the
  retention metric is stable (Δmean ≤ 0.03 absolute). Catches a
  spiky merge surface that would be reproducibility-fragile.
- **H6 (deployable threshold)**: H1 + H2 + H3 + H4 all confirm.

H6 is the deployable gate. The agent-build plan tagged this as the
single-artifact composition gate for the finetuning domain.

## Kill criteria

- **Merge tooling failure**: if mergekit (or the lab's
  `packages/lab-bodies/.../merge/merge.py` wrapper) cannot produce a
  valid GGUF for any of the 4 merge arms after 3 retries, halt; the
  EXP cannot ground a comparison if the artifacts don't materialize.
  Not a finding refutation — a tooling block.
- **Parent regression on its own eval**: if a parent's score on its
  source eval at re-eval time has drifted >5pp from the EXP-037 /
  EXP-049 recorded mean (Ollama / quantization drift), halt; the
  retention baseline is corrupt.
- **Contamination probe fails**: per 2026-06-17 amendment, |Δ| > 0.05
  abs caps importance ≤ 5; if probe is not landed at dispatch, hard
  gate (no dispatch).
- **Cost overrun**: ADR-026 hard cap $30 (essentially zero, all-local).
- **Sandbox quantization mismatch**: the merged GGUF must be q4_k_m
  (matching parent A's serving quantization); if quant fails or the
  merged f16 weights blow past local VRAM during quant, halt.

## Confounders to control

- **Quantization gap**: parents A and B were trained in bf16 but
  served in q4_k_m. The merge happens on bf16 weights, then quantized
  once. Re-quantizing parents to q4_k_m at the EXP-039 time vs reusing
  the EXP-037/EXP-049 served GGUFs would double-count the quant noise;
  this EXP **reuses** the existing served q4 GGUFs for parent baselines
  and quantizes the merged weights once via the same `llama.cpp` quant
  pipeline at the same git rev.
- **Adapter staging order**: parent A is a DoRA adapter applied to base;
  parent B is a full-weight GRPO checkpoint. Before merge, parent A's
  DoRA delta is *merged into base* via `peft.merge_and_unload`, then
  the resulting full-weight A and parent B are passed to mergekit.
  The order is recorded in the dispatch metadata; deviation halts.
- **Seed-pinning across arms**: serving non-determinism is paired by
  seed across all 6 arms (same Ollama `seed` arg per cell).
- **Eval-vs-train data leakage between parents**: EXP-049's GRPO
  rollouts may have seen prompts that look like BFCL AST examples; the
  contamination probe is the guard.
- **Body version freeze**: the merge body (`lab.bodies.merge`) is
  pinned at the commit landing it; dispatcher records the SHA and
  refuses to launch on a different rev.

### Contamination posture

Per the 2026-06-17 amendment (PaCoST-style probe, n ≥ 100 stratified):
**probe is in scope** because:

- This EXP could be claimed at importance ≥6 (deployable artifact);
- BFCL AST + BFCL multi-turn were the *training rewards / SFT mixes*
  for parents A and B respectively; the surface forms are precisely
  what those parents optimized against, so memorization is structural.

Probe design:

- **Probe corpus**: paired orig/perturbed twin built by reusing the
  contamination probes from EXP-037 (BFCL AST) and EXP-049 (BFCL
  multi-turn). The merged artifact runs against the **union** of both
  probes. No new perturbation script needed for THIS EXP — both parent
  probes must land first.
- **n**: 100 paired pairs **per source eval** = 200 paired total, each
  stratified per the parent's stratification scheme.
- **Pass criterion**: |Δ(orig − perturbed)| ≤ 0.05 absolute on the
  retention metric (relative-to-parent) for the best merge arm. Both
  parents' probes must pass for the joint deployable claim. If
  either fails, importance ≤ 5 with memorization caveat.
- **If probe blocked at dispatch time** (EXP-037 or EXP-049
  contamination probes haven't landed): sweep does NOT dispatch.
  Hard gate.

## New deps — DECISION REQUIRED

**`mergekit`** is not currently in the lab's `pyproject.toml`
optional-extras. EXP-039 requires it for the merge step. Options:

1. **Add to optional-extras** (`uv sync --extra merge`). Workspace
   takes on `mergekit` as a maintained optional dep.
2. **Merge step out of process**: a sidecar `uv run --with mergekit`
   invocation. Compiled merged weights dumped to a local path; the
   sweep loads from there.

**Recommendation**: option 2 for this EXP (no permanent workspace dep
until joint deployable claim lands). Flag as **TBD for user decision**.

**Dispatch is gated on this decision being made.**

## Reproduction

```bash
# 1. Register the plan (this file)
lab exp register docs/exp/EXP-039-dare-ties-merge-toolcall.md

# 2. Wait for the prerequisite EXPs to land their winning seeds:
#    - EXP-037 DoRA-SFT winning seed picked + contamination probe ran
#    - EXP-049 GRPO winning seed picked + contamination probe ran

# 3. Land the merge body wrapper:
#    packages/lab-bodies/src/lab/bodies/merge/merge.py
#    (calls into mergekit via sidecar; pins parent ids + density/weight
#    grid; emits a merged f16 dir + a quantized q4_k_m GGUF.)

# 4. Decide on mergekit dep (option 1 or 2 above).

# 5. Build the 4 merge variants out of band:
uv run --with mergekit==<pinned> python scripts/dare_ties_merge.py \
  --parent-a qwen3-4b-ft-toolcall-exp037-dora-s<N> \
  --parent-b qwen3-4b-grpo-toolcall-exp049-s<M> \
  --grid conf/merge/exp-039-grid.yaml \
  --out /data/lab/ft/merged/exp039/

# 6. DISPATCH-GATED — only after BOTH parent contamination probes pass
#    AND all 4 merge GGUFs are registered as
#    qwen3-4b-merge-exp039-{d0.5-w0.5,d0.5-w0.6A,d0.5-w0.6B,d0.3-w0.5}:
lab sweep run conf/sweep/exp-039-dare-ties-merge-toolcall.yaml \
  --enforce-pre-registration

# 7. Analyze and write F-NNN. Importance 6 if H6 confirms (single
#    deployable artifact subsumes two pipelines); importance 5 if
#    only one of H1/H2 holds.
```

## Pre-mortem

- **Risk**: DARE-TIES interference between SFT-shaped and RL-shaped
  deltas is asymmetric — RL deltas tend to be sparser, so DARE's
  drop-and-rescale may over-corrupt the SFT signal. Mitigation: the
  weight grid includes SFT-biased (0.6A) and RL-biased (0.6B) anchors;
  H5 is the density-sensitivity check.
- **Risk**: both parents trained on overlapping tool-call mixes; the
  "joint deployable" claim may just mean "two redundant deltas merged
  into one" — no real composition. Mitigation: BFCL AST and BFCL
  multi-turn measure different capabilities (single-turn signature vs
  multi-step state); H1 + H2 retention is the real test.
- **Risk**: quantization noise on the merged weights swamps the
  retention signal. Mitigation: re-eval parent baselines from the
  same served GGUFs (no re-quant), and quantize the merged weights
  via the same llama.cpp git rev recorded in dispatch metadata.
- **Risk**: mergekit's dare_ties implementation is at a moving version
  the lab doesn't pin. Mitigation: pin to a specific git tag in
  the sidecar invocation; record the SHA in the merge artifact's
  metadata file.

## Out of scope

- Other merge methods (TIES-without-DARE, SLERP, model-soup linear).
  EXP-039b if H6 partial.
- 3-way merges (SFT + RL + base-model-stub). EXP-039c.
- Cross-architecture merges (e.g. qwen3-4b + qwen3-8b). Different EXP
  entirely (requires ADR amendment to ADR-022).
- Local 7B+ variants — gated on EXP-049's ≥7B arm landing, itself
  gpuw-cloud-bound.

## Files

- `conf/sweep/exp-039-dare-ties-merge-toolcall.yaml` — sweep config
  (DISPATCH-GATED).
- `packages/lab-bodies/src/lab/bodies/merge/merge.py` — TBD, mergekit
  wrapper.
- `conf/merge/exp-039-grid.yaml` — TBD, the 4-variant grid
  specification consumed by the merge script.
- `scripts/dare_ties_merge.py` — TBD, sidecar driver invoking mergekit.
- `analysis/exp-039/` — post-run analysis dir (retention plots,
  density-sensitivity plot, per-arm regression report).

## Followups gated on this result

- **H6 confirmed (single arm clears both H1 + H2 + H4)** → that arm
  is registered as `qwen3-4b-toolcall-merged-latest` and a 1-week
  real-app drive against the lab steward + finding-drafter validates
  before deployable label ships.
- **H1 confirmed but H2 fails (SFT retained, RL washed out)** → DARE-
  TIES is biased toward dense deltas; rerun with TIES-without-DARE in
  EXP-039b; or accept the SFT-only artifact and skip the merge.
- **H1 fails but H2 confirmed (RL retained, SFT washed out)** → the
  GRPO parent dominates; the lab can ship parent B alone and skip the
  merge entirely. Important null.
- **H3 fails (no joint deployable arm)** → DARE-TIES at this method
  doesn't compose these two pipelines; either pivot to MoE-routing
  (different EXP) or accept the adapter-switch-at-serve-time pattern.
- **H5 fails (density-sensitive)** → wider density sweep in EXP-039d
  before trusting any single merge.

## Un-met dispatch dependencies

1. EXP-037 DoRA-SFT winning seed must be picked + contamination probe
   landed.
2. EXP-049 GRPO winning seed must be picked + contamination probe
   landed.
3. `packages/lab-bodies/src/lab/bodies/merge/merge.py` — not yet
   shipped (Phase 1+2 followup).
4. `mergekit` dep decision (option 1 vs option 2) — TBD for user.
5. `scripts/dare_ties_merge.py` — sidecar driver — not yet shipped.
6. `conf/merge/exp-039-grid.yaml` — grid spec — not yet shipped.
7. Merged GGUFs (4 variants × q4_k_m) registered in `lab.models`.
8. ADR-026 actor `dare-ties-merge` provisioned (per-day cap $5,
   end-to-end hard cap $30 — essentially all-local).
