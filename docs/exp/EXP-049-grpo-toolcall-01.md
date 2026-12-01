---
doc_id: exp-049-grpo-toolcall-01
title: 'EXP-049: GRPO-Toolcall-01 — does GRPO RL on qwen3-4b base reach
  BFCL multi-turn pass^4 >= 0.55 with no MMLU-stem regression and
  PaCoST contamination Δ < 0.05?'
zone: lab
kind: exp
status: parked
owner: m
created: '2026-06-18'
last_updated: '2026-06-18'
last_verified: '2026-06-18'
tags:
- lab
- exp
- finetuning
- rl
- grpo
- verl
- vllm
- bfcl-multi-turn
- adr-004
- pre-registered
- dispatch-gated
depends_on:
- kind: doc
  target: adr-004-reliability-discipline
- kind: doc
  target: plan-agent-build-domain-survey-2026-06-18
- kind: code
  target: packages/lab-eval/src/lab/eval/builtin/bfcl_multi_turn.py
- kind: code
  target: scripts/pacost_probe.py
- kind: code
  target: conf/sweep/exp-049-grpo-toolcall-01.yaml
- kind: doc
  target: adr-026-cost-gated-tier-authority-for-cloud-actors
- kind: doc
  target: exp-037-dora-vs-lora-toolcall
- kind: doc
  target: exp-038-budget-matched-mas-gauntlet
- kind: doc
  target: exp-039-dare-ties-merge-toolcall
- kind: doc
  target: adr-024-remove-dvc-favor-minio
- kind: doc
  target: exp-034-ft-dpo-01
- kind: code
  target: packages/lab-eval/src/lab/eval/builtin/cf_paired_scorer.py
---

# EXP-049: GRPO-Toolcall-01

Date created: 2026-06-18
Status: planned (DISPATCH-GATED)
Pre-registered: this commit

Slot note: this EXP was named **EXP-038-grpo-toolcall-01** in the
2026-06-18 agent-build plan; the EXP-038 slot was already claimed by
`EXP-038-budget-matched-mas-gauntlet`. Renumbered to EXP-049 (next free
slot). Cross-refs in the plan are unchanged.

## Question

Does **GRPO** (DeepSeek-Math; Shao et al. 2024) reinforcement-learning
on `Qwen3-4B` base, with BFCL multi-turn as the verifiable reward,
reach **pass^4 ≥ 0.55** on BFCL multi-turn — vs the base model's
~0.32 — at **N≥8 seeds**, with **bootstrap CI lower bound ≥ 0.45**,
**no MMLU-STEM regression > 2 points**, and **PaCoST contamination
Δ < 0.05**?

The agent-build plan tagged this as the first end-to-end RL FT
experiment in the lab — paired with EXP-037 (SFT) as the two parents
EXP-039 will then attempt to merge via DARE-TIES into a single
deployable artifact. This EXP grounds the **GRPO parent** for that
merge: it must produce a real lift on a real verifier-shaped reward,
not just over-fit BFCL surface.

## Setup

### Held fixed

- **Base model**: `unsloth/Qwen3-4B` loaded bf16 for training, q4_k_m
  served for eval (same quant pipeline as EXP-037, so EXP-039 can
  merge the resulting GRPO checkpoint with the EXP-037 DoRA checkpoint
  at the same architecture).
- **GRPO trainer**: `verl` backend (not yet shipped in lab — see
  dispatch deps), with **vLLM** rollouts at temperature=1.0 for the
  exploration distribution.
- **Reward**: BFCL multi-turn verifiable reward — the upstream BFCL
  multi-turn harness's pass/fail verdict per trajectory, returned as
  a binary scalar. No process reward, no LLM-judge — verifiable
  reward only (the "verifier" for GRPO is the BFCL harness itself).
- **KL regularizer**: KL to the SFT reference (which is **the qwen3-4b
  base**, not EXP-037 — this EXP is base→GRPO, not SFT→GRPO; that's
  EXP-049b). β tuned per Hu et al. 2024 — sweep ∈ {0.005, 0.01, 0.02}
  reported separately, but the deployable-claim arm uses β=0.01.
- **Eval suites**:
  - **BFCL multi-turn**: pass^k at k ∈ {1, 4, 8} — primary metric is
    pass^4.
  - **BFCL AST single-turn**: regression guard — must not regress >
    5pp vs base on `bfcl_ast_match`.
  - **MMLU-STEM-100**: regression guard — must not regress > 2pp
    vs base.
- **Eval config**: `greedy-1024` (temperature=0.0, top_p=1.0,
  max_tokens=1024). `think: false` for evals (training rollouts use
  temperature=1.0; eval is deterministic-greedy per ADR-004).

### Training recipe (per seed)

- **Rollout batch size**: 256 trajectories per step (8 prompts × 32
  samples per prompt for the GRPO advantage estimator).
- **Optimizer**: AdamW, lr=1e-6, β1=0.9, β2=0.95, weight_decay=0.01.
  LR warmup over 200 steps, then constant.
- **PPO ratio clip**: ε=0.2 (per GRPO paper). KL coefficient β=0.01
  (anchor arm).
- **Total training steps**: 1000 steps (≈250 epochs over a 1024-
  prompt train pool drawn from BFCL multi-turn's training split —
  HELD STRICTLY DISJOINT from the eval split via task-id hash check
  at dispatch).
- **Hardware**: 1× RTX 3080 Ti for the actor (qwen3-4b is small
  enough to fit at bf16); vLLM rollouts on the same GPU swapped in/
  out per step. The ≥7B-parameter variant requires the gpuw cloud
  (see Future arms below).

### Arms

- **`arm-grpo-beta-0.01`** (deployable-claim arm): KL β=0.01, 1000
  steps. The PRIMARY arm for H1.
- **`arm-grpo-beta-0.005`**: KL β=0.005, 1000 steps. Exploratory —
  less KL anchoring; checks whether the deployable-claim arm
  under-explored.
- **`arm-grpo-beta-0.02`**: KL β=0.02, 1000 steps. Exploratory —
  more KL anchoring; checks whether the deployable-claim arm drifted
  too far from base.
- **`arm-base`** (baseline): `qwen3-4b` base served verbatim. Anchors
  the ~0.32 baseline.

### Matrix

- 4 arms × N=8 seeds × 3 eval suites = **96 cells**. Training cost
  dominates: 3 × 8 = 24 GRPO training runs, each ~6-12 hrs at this
  rollout cadence.

### Estimated cost

- GPU-hours (training): 24 runs × 8 hrs median ≈ **190 GPU-hours**
  on local 3080 Ti. This is the long pole — fits within ADR-026's
  per-week GPU budget only if scheduled across ~3 weeks.
- GPU-hours (eval): ~8 hrs at `OLLAMA_NUM_PARALLEL=4`.
- Cloud calls: $0 (all local for the 4B variant).
- Wall time: ~3 weeks for the full training schedule.

## Hypotheses

- **H1 (BFCL multi-turn lift)**: mean pass^4 on BFCL multi-turn for
  `arm-grpo-beta-0.01` ≥ **0.55**, with 95% bootstrap CI lower bound
  ≥ **0.45**. Per the agent-build plan H1 verbatim. Compared to
  arm-base's ≈0.32.
- **H2 (BFCL AST no-regression)**: `bfcl_ast_match` mean for arm-
  grpo-beta-0.01 ≥ arm-base − 0.05 absolute. Catches the failure
  mode where multi-turn RL degrades single-turn function-call
  accuracy.
- **H3 (MMLU-STEM no-regression)**: MMLU-STEM-100 mean for arm-
  grpo-beta-0.01 ≥ arm-base − 0.02 absolute. Per agent-build plan H1
  verbatim — RL must not catastrophically forget.
- **H4 (PaCoST contamination)**: PaCoST-probe Δ < 0.05 absolute on
  BFCL multi-turn for arm-grpo-beta-0.01. Per agent-build plan H1
  verbatim — surface-form memorization gate.
- **H5 (KL-β stability)**: across the 3 β arms, pass^4 mean varies by
  < 0.05 absolute. Catches the "the deployable-claim β was a lucky
  pick" failure mode. If H5 fails, the deployable claim is downgraded
  to "lucky on β=0.01" and EXP-049b sweeps β further.
- **H6 (across-seed CI width)**: 95% paired-bootstrap CI width on
  pass^4 is ≤ 0.15 absolute. Wider CI ⇒ insufficient N; finding
  ships at importance ≤ 5 pending EXP-049b at N=16.
- **H7 (deployable threshold)**: H1 + H2 + H3 + H4 all confirm. H5 +
  H6 are quality gates for the importance label.

H7 is the deployable gate; H5 + H6 control the importance level.

## Kill criteria

- **GRPO trainer divergence**: if KL-to-ref blows past 5.0 within
  the first 100 steps of any seed, halt that seed; the rollout
  distribution has drifted catastrophically and the resulting
  checkpoint is not a meaningful comparison.
- **Reward-model exploit**: if pass^4 on the training pool exceeds
  0.95 (suspicious for 4B base) while pass^4 on held-out eval
  remains ≤ 0.30, halt; the trainer found a reward-hack.
- **MMLU-STEM crash**: if MMLU-STEM-100 drops > 5pp on the first
  100-step checkpoint of any seed, halt that seed and report;
  catastrophic forgetting at this scale ends the EXP at importance
  ≤ 4.
- **Cost overrun**: ADR-026 hard cap GPU-hours: 250 (a 30% buffer
  over the ~190 estimate); halt at 230 to leave margin.
- **vLLM rollout instability**: if vLLM rollouts OOM or produce
  empty trajectories on > 5% of rollout steps, halt; the trainer
  configuration is mis-shaped for this hardware.
- **Train/eval leak detected**: if any held-out eval task id appears
  in the training pool, halt and rebuild the split. Audit happens
  on the dispatch metadata BEFORE training.

## Confounders to control

- **Train/eval split discipline**: BFCL multi-turn has a documented
  train/eval split; the dispatcher's preflight asserts the training
  pool's task ids hash to the BFCL train half AND the eval cells'
  task ids hash to the eval half. Sweep refuses to launch on
  overlap.
- **Reference-model drift**: KL is to the **frozen base** (snapshot
  at dispatch time); not to a moving reference. Snapshot SHA
  recorded.
- **vLLM-engine determinism**: rollouts at temp=1.0 are stochastic by
  design; the seed is set per (training-step × rollout-prompt-index)
  for replay. Eval rollouts at temp=0.0 are deterministic-greedy.
- **Verifiable reward integrity**: BFCL multi-turn's verdict harness
  is locked at the EXP-049 dispatch SHA — same harness used at
  training-reward computation and at eval scoring. The eval scoring
  is paired with the training reward and the dispatcher records the
  harness SHA.
- **Body version freeze**: GRPO trainer skeleton + verl backend +
  vLLM rollouts at the SHAs pinned in dispatch metadata.

### Contamination posture

Per the 2026-06-17 amendment (PaCoST-style probe, n ≥ 100
stratified): **probe is in scope** because:

- This EXP claims deployable RL artifact at importance ≥6;
- BFCL multi-turn surface forms were specifically the training reward
  signal — memorization is the central failure mode; the agent-build
  plan named the PaCoST gate at Δ < 0.05 explicitly.

Probe design:

- **Probe corpus**: paired orig/perturbed twin of each held-out BFCL
  multi-turn eval task. Perturbation = entity-rename (function names,
  argument names) + paraphrase of the user-turn text. Generated by
  `scripts/pacost_probe.py` (Phase 1 C; landed at commit `caa43ee`).
- **n**: 100 paired pairs, stratified by `category` from BFCL multi-
  turn's category taxonomy (multi_turn_base / multi_turn_long_context
  / multi_turn_missing_func / multi_turn_missing_param; 25 per
  category).
- **CF paired-eval scorer**: the lab's CF (counterfactual) paired-
  eval scorer is named in the plan as the harness that consumes the
  PaCoST probe output and produces the Δ statistic. NOT YET SHIPPED.
- **Pass criterion**: |Δ(orig − perturbed)| < 0.05 absolute on
  pass^4. Failure caps importance ≤ 5 with memorization caveat.
- **If probe blocked at dispatch time** (CF paired-eval scorer not
  landed): sweep does NOT dispatch. Hard gate.

## Future arms (out of scope this EXP)

- **≥7B variant**: a Qwen3-7B (or Qwen3-14B) GRPO run requires the
  gpuw cloud — the local 12 GB box cannot host actor + vLLM rollouts
  at that scale. Filed as a future-arm gating concern: when EXP-049
  has H7 confirmed at 4B, EXP-049b runs the same recipe on Qwen3-7B
  via gpuw cloud per ADR-024's cloud-cost actor. **Flagged here**
  to document the dispatch-gating constraint up front.
- **SFT→GRPO** (vs base→GRPO): EXP-049b — initialize GRPO from
  EXP-037 DoRA winning seed instead of base. Tests whether SFT
  warm-start helps.

## Reproduction

```bash
# 1. Register the plan (this file)
lab exp register docs/exp/EXP-049-grpo-toolcall-01.md

# 2. Ship the GRPO trainer skeleton (Phase 1 follow-up; NOT yet
#    landed):
#    /data/lab/ft/train_toolcall_grpo.py
#    - verl backend
#    - vLLM rollouts
#    - BFCL multi-turn verifiable reward hook
#    - per-seed RNG state in get_peft_model

# 3. Ship the CF paired-eval scorer (Phase 1 follow-up; NOT yet
#    landed):
#    packages/lab-eval/src/lab/eval/builtin/cf_paired_scorer.py

# 4. PaCoST probe (Phase 1 C; commit caa43ee — already landed).
python scripts/pacost_probe.py --n 100 --stratified \
  --suite bfcl-v3-multi-turn --target-arm arm-grpo-beta-0.01

# 5. Train arms (24 runs total — 3 betas × 8 seeds):
for beta in 0.005 0.01 0.02; do
  for s in 1 2 3 4 5 6 7 8; do
    /data/lab/ft/train_toolcall_grpo.py \
      --beta $beta --seed $s \
      --out /data/lab/ft/out/exp049/grpo-b${beta}-s${s}/
  done
done

# 6. Quantize merged checkpoints to q4_k_m and register:
#    qwen3-4b-grpo-toolcall-exp049-s{N} (the b=0.01 winner per H1)

# 7. DISPATCH-GATED — only after PaCoST probe passes AND CF paired-
#    eval scorer landed AND all 24 training runs completed:
lab sweep run conf/sweep/exp-049-grpo-toolcall-01.yaml \
  --enforce-pre-registration

# 8. Analyze and write F-NNN. Importance 6 if H7 + H5 + H6 confirm
#    (deployable RL artifact, KL-stable, well-powered); importance 5
#    if H7 holds but H5 fails; importance ≤ 4 if H1 fails.
```

## Pre-mortem

- **Risk**: GRPO at 4B on BFCL multi-turn doesn't have enough headroom
  — base ~0.32 → 0.55 is +23pp absolute, ambitious. Mitigation: H1's
  ≥0.55 absolute is the headline; a secondary H1' (≥0.45 absolute)
  is reported as a partial. EXP-049b (SFT warm-start) is the followup.
- **Risk**: BFCL multi-turn's verifiable reward is gameable — the
  trainer finds a reward-hack (e.g. always-return-tool-call-skeleton
  passes the harness's structural check without actually solving).
  Mitigation: the kill criterion catches catastrophic gaps between
  training-pool reward and held-out eval; eyeball-audit of rollout
  trajectories from the 100-step checkpoints.
- **Risk**: KL-β tuning is mis-shaped at lab scale (Hu et al.'s β
  values were for 7B-class actors); β=0.01 is too low for 4B,
  drifting too far from base. Mitigation: the 3-β sweep is the
  in-EXP guard (H5).
- **Risk**: vLLM rollouts on the same GPU as the actor causes step-
  time blowup (model swap overhead). Mitigation: smoke run of 50
  steps with timing budget before launching the full 8-seed × 3-β
  sweep.
- **Risk**: BFCL multi-turn's train/eval split has cross-task
  similarity within the same category — held-out leakage even with
  task-id disjoint splits. Mitigation: PaCoST probe catches this if
  the trainer memorized surface form; the eyeball-audit catches the
  semantic version.
- **Risk**: CF paired-eval scorer is not yet shipped; dispatch is
  blocked until it lands. Mitigation: documented as dispatch dep #2;
  no smoke run, no dispatch.

## Out of scope

- ≥7B variants (future-arm; gpuw cloud bound).
- SFT→GRPO warm-start (EXP-049b).
- Different verifiable rewards (math, code-exec). EXP-049c.
- DPO comparison; EXP-034 already pre-registered.
- Multi-task RL across BFCL + GAIA. EXP-049d.

## Files

- `conf/sweep/exp-049-grpo-toolcall-01.yaml` — sweep config
  (DISPATCH-GATED).
- `/data/lab/ft/train_toolcall_grpo.py` — TBD, GRPO trainer skeleton
  (verl + vLLM).
- `packages/lab-eval/src/lab/eval/builtin/cf_paired_scorer.py` — TBD,
  CF paired-eval scorer for contamination probe.
- `scripts/pacost_probe.py` — already landed at commit `caa43ee`
  (Phase 1 C).
- `analysis/exp-049/` — post-run analysis dir (per-seed training
  curve, KL trajectory, rollout-reward vs eval-reward gap,
  per-category pass^4 table, PaCoST Δ report).

## Followups gated on this result

- **H7 confirmed** with H5 + H6 holding → `qwen3-4b-grpo-toolcall-
  exp049-s{N_win}` registered as `qwen3-4b-toolcall-rl-latest`;
  EXP-039 (DARE-TIES merge with EXP-037 DoRA-SFT) can dispatch using
  this as parent B; 1-week real-app drive against the lab steward
  validates before deployable label ships.
- **H1 confirmed but H4 fails (PaCoST Δ ≥ 0.05)** → memorization
  caveat; finding capped at importance 5; EXP-049b retrains on a
  paraphrase-augmented training pool.
- **H1 confirmed but H2/H3 fail (MMLU or BFCL-AST regress)** →
  catastrophic forgetting; either KL tighten (higher β) or add SFT
  warm-start (EXP-049b).
- **H1 partial (≥0.45 but <0.55)** → finding at importance 5;
  EXP-049b at higher rollout budget or SFT warm-start.
- **H1 refuted** → 4B is too small for GRPO at this reward shape;
  schedule the ≥7B gpuw-cloud arm (EXP-049-7b) before declaring the
  recipe dead.
- **H5 fails (β-spiky)** → wider β sweep in EXP-049d before merging.

## Un-met dispatch dependencies

1. **GRPO trainer skeleton** at `/data/lab/ft/train_toolcall_grpo.py`
   — verl backend, vLLM rollouts. Named in plan as Phase 1 follow-up,
   **NOT YET SHIPPED**.
2. **CF paired-eval scorer** at
   `packages/lab-eval/src/lab/eval/builtin/cf_paired_scorer.py`
   — consumes PaCoST probe output, produces Δ statistic. Named in
   plan, **NOT YET SHIPPED**.
3. **PaCoST harness** at `scripts/pacost_probe.py` (Phase 1 C, commit
   `caa43ee`) — landed. Verify still importable at dispatch.
4. **BFCL multi-turn train/eval split audit**: task-id disjoint
   between training pool + eval suite. Audit script + report.
5. **vLLM digest pinning**: `vLLM` git rev + `verl` rev recorded in
   dispatch metadata.
6. **Frozen base reference**: `unsloth/Qwen3-4B` snapshot SHA
   recorded; KL-to-ref uses this frozen snapshot.
7. **q4_k_m quantization pipeline**: same `llama.cpp` git rev as
   EXP-037 (so EXP-039 can merge across quant boundaries cleanly).
8. **ADR-026 actor `grpo-toolcall-01` provisioned**: GPU-hour cap
   250 (~30% buffer over the 190 estimate); per-day cap 30 GPU-hours
   (to spread the run across ~3 weeks).
9. **≥7B future-arm flagged**: gpuw cloud cost actor `grpo-toolcall-
   7b` provisioned but NOT activated this EXP. Activated when EXP-049
   H7 confirms.

## Amendment 2026-06-18 — Q&A Q2 confirms 4B-only scope

The 2026-06-18 plan Q&A (question 2, answer a) explicitly drops the ≥7B arm from active scope for EXP-049, deferred to a future `EXP-049b` if 4B H1 confirms and gpuw cloud budget opens.

**Concrete impact on this EXP**:

- §Setup, §Future arms, §Followups, and the §Un-met dispatch dependencies list item #9 are confirmed as-written (no change).
- §Out of scope item "≥7B variants (future-arm; gpuw cloud bound)" stays in force.
- The ADR-026 cost actor `grpo-toolcall-7b` is held in reserved-but-inactive state per item #9.

**Trigger for revisiting**:

- EXP-049 4B arm completes with H1 (pass^4 ≥0.55 on BFCL multi-turn) confirmed.
- gpuw cloud budget covers ~250-400 GPU-hours of bf16-7B GRPO + ~50 hrs of rollout vLLM + paired contamination probe.
- DARE-TIES (EXP-039) winning seed shows the merge math is operating at the 4B parent — i.e. the merge yields measurable utility at small scale before paying for 7B parents.

## Amendment 2026-06-18 — rework to integration-validation scale

Parked. The multi-day GRPO training run is dropped at this stage.
Per the 2026-06-18 strategic call, big training campaigns don't make
sense when the training stack hasn't been exercised end-to-end in
the lab yet. The verl + vLLM rollout pipeline is **untested in this
lab** — EXP-037 validated Unsloth+PEFT, which is a different code
path. Burning multi-day GPU time on a GRPO arm whose stack has not
been smoke-trained risks discovering a stack bug after the spend.

**Replacement run (integration-validation scale)**:

- Training shape: smallest-possible **LoRA-DPO smoke training run**.
  LoRA-DPO is chosen over GRPO for the smoke run because the lab has
  a partial DPO+Unsloth precedent in `~/lab/scripts/` and DPO
  preference pairs are cheaper to assemble than GRPO rollouts. The
  stack components shared with GRPO (vLLM rollouts, ref-model
  loading, KL term, checkpoint plumbing) get exercised.
- Data: 50-200 BFCL multi-turn tool-call examples from a single
  model family (e.g. Qwen-only or Llama-only). DPO preference pairs
  constructed by pass-vs-fail trajectory pairing on the chosen slice.
- Seeds: N=1.
- Goal: validate the training stack end-to-end — data loader, ref-
  model attached, rollout pipeline produces tokens, training loss
  decreases over steps, checkpoint saves and reloads, eval-on-saved-
  checkpoint runs.
- Success criterion: training loss curve looks sane (monotone-ish
  decline, no NaN, no flat-line, no exploding KL). NOT a claim
  about BFCL lift.

**Deferred until the stack is proven**:

- Full GRPO training arm. Deferred until there's a deployable that
  needs it (i.e. a downstream composition that demands a tool-call-
  trained model variant).
- BFCL multi-turn pass^4 ≥ 0.55 hypothesis (H1).
- MMLU-stem regression check (H2).
- PaCoST contamination probe (H3).
- ADR-026 actor `grpo-toolcall-01` and the 250-400 GPU-hour budget.
- N=8 falsification grid.

The 2026-06-18 Q&A Q2 amendment — 7B-arm deferred, 4B-only — **stays
in force**: when the full GRPO run eventually runs, it runs at 4B
parent only, the 7B arm remains deferred per `50b1295`.
