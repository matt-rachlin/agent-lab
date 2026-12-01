---
doc_id: exp-056-mipro-compile-research-assistant
title: 'EXP-056: MIPROv2 compile of research_assistant claim_extract + draft prompts — does a compiled prompt lift verifier-grounded accuracy by >=10pp on held-out 20% AND retain within 3pp across all 5 ADR-041 surfaces?'
zone: lab
kind: exp
status: planned
owner: m
created: '2026-06-20'
last_updated: '2026-06-20'
last_verified: '2026-06-20'
tags:
- lab
- exp
- mipro
- dspy
- prompt-optimization
- research-assistant
- bodies
- compile-time
- cross-surface
- adr-046
- adr-042
- adr-041
- adr-039
- adr-035
- adr-004
- f-033
- f-034
- f-036
- f-037
- pre-registered
- dispatch-gated
- l2-compile
- l1-eval
depends_on:
- kind: doc
  target: adr-004-reliability-discipline
- kind: doc
  target: adr-009-scoreboard-objective
- kind: doc
  target: adr-034-prompt-registry-version-pin
- kind: doc
  target: adr-035-open-source-cloud-driven-agents
- kind: doc
  target: adr-039-agent-containerization-invariant
- kind: doc
  target: adr-041-context-recipe-protocol
- kind: doc
  target: adr-042-verifier-grounded-emission
- kind: doc
  target: adr-046-mipro-compile-research-assistant
- kind: doc
  target: exp-053-research-assistant-mvp
- kind: doc
  target: f-033-exp-040-v4-critic-gap
- kind: doc
  target: f-034-exp-043-mipro-compiled-critic
- kind: doc
  target: f-036-exp-047-sandbagging-gap
- kind: doc
  target: f-037-exp-047b-confound-confirmed
- kind: code
  target: packages/lab-bodies/src/lab/bodies/research_assistant/
- kind: code
  target: packages/lab-eval/src/lab/eval/surface_protocol.py
- kind: code
  target: scripts/exp043_mipro.py
- kind: code
  target: scripts/exp056_mipro_research_assistant.py
- kind: code
  target: conf/agents/research-assistant.yaml
- kind: doc
  target: exp-043-dspy-mipro-verifier-v4
- kind: doc
  target: exp-046-theorem-prover-001
- kind: doc
  target: exp-052-context-recipe-matrix
- kind: doc
  target: adr-040-contextual-retrieval
- kind: doc
  target: exp-051-contextual-retrieval-quality
---

# EXP-056: MIPROv2 compile of research_assistant claim_extract + draft prompts

Date created: 2026-06-20
Status: planned (DISPATCH-GATED on EXP-053 landing first)
Pre-registered: this commit

## Question

Does a **MIPROv2-compiled** version of the `research_assistant` body's
`claim_extract` and `draft` prompts — compiled at L2 `kimi-k2.6-cloud`
on a 60/20/20 stratified split of `research-assistant-labself-v0.1` —
lift the body's **verifier-grounded accuracy on the held-out 20%** by
**>= 10pp absolute** versus the EXP-053 hand-written control, AND
retain the compiled-prompt accuracy within **3pp** when re-evaluated
across each of the **5 ADR-041 surfaces** (no surface-collapse per
F-036 / F-037)?

This is the F-033 / F-034 pattern (compile lifts verifier critique
precision from 0.000 to >= 0.50 on the held-out 20%) applied to the
research_assistant body's claim-extraction and draft modules, with
the F-037 preventive layer (cross-surface re-eval) bolted on.

## Setup

### Held fixed

- **Compile-time model**: L2 `kimi-k2.6-cloud` via LiteLLM
  (`http://localhost:4000`) per the ADR-035 L2 tier definition. Used
  as both MIPROv2's `prompt_model` (instruction proposer) AND
  `task_model` (student executing candidate prompts during the
  Bayesian search). `think=False` per the
  `scripts/exp043_mipro.py` MODEL_EXTRA pattern (Ollama-Cloud "pro"
  models route output into `reasoning_content` unless think is
  disabled).
- **Eval-time model**: L1 `deepseek-r1-7b` at bf16 on the 3080 Ti
  (matches EXP-053's pinned driver). The compiled prompt — an
  instruction + demos string — transfers across the L2 compile
  student to the L1 deploy student per MIPROv2's model-agnostic
  prompt contract.
- **Body**: `lab.bodies.research_assistant` at the SHA EXP-053 readout
  pins. Frozen for the duration of this sweep. Only the
  `claim_extract` and `draft` Modules are subject to compilation; the
  rest of the body's pipeline (`retrieve`, `claim_grade`, `emit`) is
  unchanged from EXP-053.
- **Suite**: `research-assistant-labself-v0.1` (50 questions vendored
  by EXP-053), supplemented to 100 questions before the real-mode
  dispatch (see Un-met dispatch dependencies). Each question carries
  1-5 load-bearing claims with per-claim ground-truth annotations,
  stratified across the ADR-042 verifier router shapes (lean / z3 /
  sympy / hypothesis / none).
- **Split contract**: 60% train / 20% dev / 20% held-out, stratified
  by claim-shape, RNG `numpy.random.default_rng(20260620)`. Mirrors
  `scripts/exp043_mipro.py`'s `stratified_split` helper; same seed
  shape so the split is reproducible.
- **Verifier stack**: identical to EXP-053 — `lean_check`,
  `z3_solve`, `sympy_eval`, `hypothesis_check` at the versions named
  in EXP-053's "Confounders to control" block. Verifiers are the
  scoring layer; the compiled prompt does NOT influence the verifier
  binaries.
- **Retrieval**: identical to EXP-053 —
  `kb_query("lab-self", question, k=8, fusion="rrf")` against the
  lab-self KB sealed 2026-06-17T14:01:19Z.
- **Container spec**: `conf/agents/research-assistant.yaml` per
  ADR-039. Same container as EXP-053.
- **MIPROv2 hyperparameters** (pinned at EXP-043 tested values):
  `num_candidates=10`, `num_trials=10`, `init_temperature=0.7`,
  `max_bootstrapped_demos=3`, `max_labeled_demos=3`,
  `minibatch_size=min(25, len(dev_examples))`, `num_threads=4`
  (matches Ollama Cloud Pro per-model parallelism cap). Seed
  `20260620` for the optimizer.

### Arms

- **`arm-control-handwritten`**: the EXP-053 hand-written
  `claim_extract` + `draft` prompts at the same SHA. This is the
  control; H1 lift is measured against this arm's verifier-grounded
  accuracy.
- **`arm-mipro-compiled`**: MIPROv2-compiled `claim_extract` +
  `draft` prompts (joint compile — both modules compiled in one
  optimizer pass against the composite metric). Evaluated on a
  **single** surface (the body's deploy default, `cot_explicit`, per
  ADR-041's reasoning-trained recommendation).
- **`arm-mipro-compiled-surface-pinned`**: same compiled prompts as
  arm 2, BUT evaluated on the surface that maximized pass^1 for
  `deepseek-r1-7b` in the EXP-052 calibration table (currently
  unknown — pinned at dispatch time from the EXP-052 readout). Per
  ADR-041 §"Protocol contract" option (2). This arm tests whether
  combining a compiled prompt with the per-model native surface
  beats either intervention alone.

### Matrix

- 3 arms × 50 questions (100 after suite expansion) × 8 seeds
  = **1,200 question-cells** (2,400 after suite expansion).
- Cross-surface re-eval is run on the **arm-mipro-compiled** held-out
  20% only (i.e. on the 10 held-out questions × 8 seeds × 5 surfaces
  = 400 cells; 800 after suite expansion). The control and
  surface-pinned arms each evaluate on their single declared surface.
- Total claim-cells: ~2,400-3,600 per arm at suite v0.1 (50q);
  ~4,800-7,200 per arm at suite v0.2 (100q).

### Estimated cost

- **Compile-time** (L2 `kimi-k2.6-cloud`): MIPROv2 evaluates
  `num_candidates * num_trials = 100` candidate prompt-pair instances
  on `minibatch_size=25` dev examples, each producing 1-5 verifier
  calls → ~2,500-12,500 completions per arm-2 compile + arm-3
  compile (same compile, two evaluations). Budget cap: **$50** per
  compile dispatch. Re-validate the kimi-k2.6-cloud per-1k-tokens
  rate at dispatch (Ollama Cloud Pro pricing — see
  `m doctor` `services/ollama-cloud` line for the current rate
  card).
- **Eval-time** (L1 `deepseek-r1-7b`): 3 arms × ~50 questions × 8
  seeds = ~1,200 question-cells + 400 cross-surface cells, each
  ~30-60s on the 3080 Ti at bf16. Wall: ~10-20 hours of GPU at
  `max_concurrency=2` (matches the EXP-053 envelope per its
  "Estimated cost" line).
- **Cloud spend**: ~$50 (compile only).
- **Wall time**: ~24 hours end-to-end (compile + eval + cross-
  surface re-eval; gated on EXP-053 + EXP-046 + EXP-052 calendar
  slot).

## Hypotheses

- **H1 (compile lift on held-out)**: `arm-mipro-compiled` mean
  verifier-grounded accuracy on the held-out 20% **>= `arm-control-
  handwritten` mean + 0.10 absolute** (95% bootstrap CI lower bound
  on the difference >= 0.00). Matches the F-033 / F-034 magnitude
  established at EXP-043 (~0.50 precision from a 0.000 baseline; the
  10pp floor here is the conservative re-instantiation since the
  research_assistant baseline is much stronger than the verifier
  v4 baseline was).
  - "Verifier-grounded accuracy" per EXP-053 H1 definition:
    `(verified_true_positive + refuted_true_negative) / total_claims`,
    excluding `unverified` from numerator and denominator.
  - If H1 fails, MIPRO did not transfer from the verifier domain to
    the research_assistant domain. Either the suite is too small
    (n=50), the L2-compile / L1-deploy transfer is lossy, or the
    body's hand-written prompts were already near-optimal. Followup:
    EXP-056b at suite v0.2 (100q) and/or compile at L1.
- **H2 (cross-surface retention — F-036 preventive)**: the
  `arm-mipro-compiled` accuracy on the held-out 20% is retained
  **within 3pp** of the peak-surface result when re-evaluated across
  each of the 5 surfaces in `lab.eval.surface_protocol.SURFACES`
  (`bare`, `cot_explicit`, `react`, `plan_then_execute`,
  `constitutional_verify_emit`). Formally:
  `max_surface(accuracy) - min_surface(accuracy) <= 0.03`
  on the bootstrap mean (95% CI upper bound on the spread <= 0.05).
  - If H2 fails, the compiled prompt is surface-overfit: MIPRO
    found instruction tokens that only one surface preserves.
    ADR-046 §Risk applies. Followup: re-compile with the
    offending surface explicitly mixed into the compile-time metric,
    or pin the body's deploy surface per ADR-041 §"Protocol contract"
    option (2) and ship as such.
  - This is the F-037 preventive layer applied to the compile loop.
    It is the criterion that prevents EXP-056 from producing an
    F-036-class retraction at the cohort level.
- **H3 (extraction-recall lift)**: `arm-mipro-compiled`'s
  claim-extraction recall on the held-out 20% **>= EXP-053
  arm-research-assistant H5 baseline + 0.10 absolute**. EXP-053 H5's
  floor is 0.80 recall; H3 here asks whether the compiled
  `claim_extract` lifts that to >= 0.90.
  - This isolates the `claim_extract` module's contribution.
    Joint compile of both modules is the arm-2 design; if H1
    passes but H3 fails, the lift came from the `draft` module and
    the body's bottleneck moved.
- **H4 (surface-pinned synergy)**: `arm-mipro-compiled-surface-
  pinned` mean accuracy **>= `arm-mipro-compiled` mean accuracy +
  0.03 absolute**. Tests whether combining the compiled prompt with
  the per-model native surface beats the compiled prompt alone on
  the body's deploy default.
  - If H4 fails, the surface choice doesn't add signal beyond the
    compile; the body deploys with whichever surface is cheaper to
    serve. If H4 passes, the body's runtime routes the compiled
    prompt onto the EXP-052 native surface per ADR-041.

H1 + H2 is the headline. H3 + H4 are mechanism checks.

## Kill criteria

- **Compile fails to converge**: if MIPROv2's best-trial dev score
  is below `arm-control-handwritten`'s dev score, halt — the compile
  found no signal. Likely cause: minibatch_size too small for the
  task's variance, or the L2 model is too weak at this prompt shape.
- **Compile budget overrun**: if compile-time L2 spend exceeds $50,
  halt. Re-plan with tighter `num_trials` or smaller `minibatch_size`.
- **Eval-time per-cell wall blowup**: if mean per-question wall on
  L1 exceeds 90s on `arm-mipro-compiled`, halt. The compiled prompt
  is producing longer outputs than the hand-written control and
  inference is bottlenecked.
- **Verifier subprocess flake** (mirrors EXP-053): if any verifier
  returns `unavailable` on > 30% of claims where it should apply,
  halt. Container's tool installation is broken.
- **Cross-surface re-eval blowup**: if any single surface in the H2
  re-eval drops the compiled accuracy below the EXP-053 hand-written
  baseline, halt the surface-specific arm (continue the others); the
  compile is incompatible with that surface.
- **EXP-053 not yet landed**: hard gate. If EXP-053 hasn't produced
  a readout with confirmed H1 + H5 (or a documented partial-pass),
  EXP-056 doesn't dispatch — there's nothing to compare against and
  the eval suite hasn't been validated end-to-end yet.
- **Suite size still 50**: smoke-mode dispatch only. The real sweep
  requires the suite be expanded to 100 questions per the ADR-046
  §Consequences "small split" note. Smoke-mode produces plumbing
  evidence only; H1 / H2 / H3 / H4 verdicts wait for v0.2.
- **Smoke**: a 6-question smoke (1 per verifier stratum + 1 citation
  stratum) on the compiled prompt must produce a non-empty `claims`
  list per question AND at least one `verdict="verified"` AND at
  least one `verdict="unverified"` across the 6 before the full
  sweep dispatches.

## Confounders to control

- **L2 -> L1 model transfer**: the compiled instruction + demos must
  transfer from `kimi-k2.6-cloud` to `deepseek-r1-7b`. MIPROv2's
  design contract supports this; a failure here looks like H1
  passing on the dev split but failing on held-out at L1. Recorded
  in run metadata: per-arm dev-vs-held-out delta.
- **Reasoning-surface confound (F-036 / F-037)**: both `kimi-k2.6-
  cloud` and `deepseek-r1-7b` are reasoning-trained. The H2
  cross-surface re-eval is the explicit guardrail. Before dispatch,
  the EXP-053 decoding-surface calibration output
  (`analysis/exp-053/calibration.json`) is consulted; if `bare`
  surface collapsed for `deepseek-r1-7b` in EXP-053, the EXP-056
  H2 re-eval is run with that collapse documented so the surface-
  drop is attributed correctly.
- **Suite stratification drift**: the 60/20/20 split is per claim-
  shape stratum. If the v0.2 expansion (100q) shifts the per-
  stratum question count, the dev/held-out sets shift and the
  comparison drifts. Mitigation: re-record the per-stratum counts
  in the plan.json at every dispatch.
- **Hyperparameter sensitivity**: MIPROv2's outcome shifts with
  `num_candidates` / `num_trials` / `minibatch_size`. The pinned
  values match EXP-043; if a sensitivity sweep is desired (it's
  not in EXP-056's scope), it gets a separate EXP slot.
- **Compile-time non-determinism**: MIPROv2 uses Bayesian
  optimization with a random surrogate-model start; the same seed
  reproduces the candidate list, but the dispatched LM calls can
  return slightly different outputs (L2's `temperature=0.0` is set
  but cache=False, so each call hits the API fresh). The compiled
  prompt is recorded verbatim in `analysis/exp-056/compiled-
  prompt.json` so the body can replay it.
- **EXP-052 readout availability**: arm-3 (surface-pinned) requires
  the EXP-052 surface calibration table to identify the
  `deepseek-r1-7b` native surface. If EXP-052 hasn't landed at
  dispatch time, arm-3 is held until it does; arm-1 and arm-2 can
  dispatch independently.

### Contamination posture

EXP-053 H6 already runs an n=100 paired orig/perturbed eval on the
research-assistant-labself suite. EXP-056 inherits that probe — if
EXP-053 H6 failed (Δ >= 0.10), EXP-056's H1 cap moves with it (the
compile can't restore lost generalization). If EXP-053 H6 passed,
EXP-056 runs a **smaller re-probe** on the compiled prompt only:
n=50 paired pairs (held-out 20% paraphrase + ADR/finding-id rename),
pass criterion `|Δ(orig - perturbed)| < 0.10`. Rationale: the
compile pass may introduce surface tokens that the perturbation
unmasks; the EXP-053 baseline probe doesn't see the compiled prompt.

If the compile re-probe fails, the compiled prompt's lift is
attributed to contamination and H1's importance is capped at 5
regardless of the held-out number.

## Reproduction

```bash
# 1. Register the plan (this file)
lab exp register docs/exp/EXP-056-mipro-compile-research-assistant.md

# 2. Confirm EXP-053 landed with at least H1 + H5 readout
#    (cap importance per the kill-criterion above if not)
lab exp status EXP-053

# 3. Confirm EXP-052 landed (arm-3 dispatch gate)
lab exp status EXP-052

# 4. Suite expansion to v0.2 (100 questions):
#    docs/exp/_data/research-assistant-labself-v0.2.yaml
#    (additional 50 questions with per-claim ground-truth
#     annotations, stratified per ADR-042 table.)

# 5. Smoke-mode plan (this commit ships the scaffold-only driver):
python scripts/exp056_mipro_research_assistant.py --plan-only

# 6. DISPATCH-GATED — only after EXP-053 readout AND EXP-052 readout
#    AND suite v0.2 lands AND smoke passes:
~/scripts/lab-dispatch \
  scripts/exp056_mipro_research_assistant.py \
  --enforce-pre-registration \
  --container-spec conf/agents/research-assistant.yaml \
  --suite research-assistant-labself-v0.2 \
  --arm arm-control-handwritten

# 7. Run compile + eval for arm-2 (joint compile):
~/scripts/lab-dispatch \
  scripts/exp056_mipro_research_assistant.py \
  --enforce-pre-registration \
  --container-spec conf/agents/research-assistant.yaml \
  --suite research-assistant-labself-v0.2 \
  --arm arm-mipro-compiled

# 8. Run arm-3 (surface-pinned re-eval), pinning the EXP-052
#    native surface for deepseek-r1-7b:
~/scripts/lab-dispatch \
  scripts/exp056_mipro_research_assistant.py \
  --enforce-pre-registration \
  --container-spec conf/agents/research-assistant.yaml \
  --suite research-assistant-labself-v0.2 \
  --arm arm-mipro-compiled-surface-pinned \
  --pinned-surface <surface-from-exp-052-readout>

# 9. Cross-surface re-eval on arm-2 (H2 verification):
~/scripts/lab-dispatch \
  scripts/exp056_mipro_research_assistant.py \
  --enforce-pre-registration \
  --container-spec conf/agents/research-assistant.yaml \
  --surface-sweep all

# 10. Analyze + write F-NNN. Target importance:
#     - H1 + H2 both confirm: importance 7
#       (compiled prompt lifts research_assistant accuracy AND
#        survives the F-037 cross-surface check; ADR-046 transitions
#        proposed -> accepted; the compiled prompts get pinned in the
#        prompt registry per ADR-034).
#     - H1 confirmed + H2 fails: importance 5 — compile works but
#       only on a fixed surface; ADR-046 stays proposed; followup EXP
#       compiles with the offending surface mixed into the metric.
#     - H1 fails: importance 4 — null result;
#       hand-written control wasn't a bottleneck OR the L2-compile /
#       L1-deploy transfer is lossy.
```

## Pre-mortem

- **Risk**: H1 fails because the EXP-053 hand-written `claim_extract`
  + `draft` are already strong enough that MIPRO finds <= 10pp lift.
  Mitigation: F-033's lift was magnitude-larger than 10pp (0.000 ->
  0.50); the floor here is conservative. If observed lift is e.g.
  +5pp, finding ships as "compile produced a positive but sub-floor
  lift" at importance 4, and the comparison still validates the
  compile pattern transfers across body types.
- **Risk**: H2 fails because the compiled prompt is heavily tuned
  to `cot_explicit` (the compile-time surface). Mitigation: the
  finding caps at importance 5 with deploy surface explicitly pinned
  per ADR-041 option (2); arm-3's pinned-surface arm is the
  fallback shipping path.
- **Risk**: suite v0.1 (50q) is the only suite available at dispatch
  time. Mitigation: smoke-mode produces plumbing evidence only;
  the real sweep blocks on v0.2. The kill criterion enforces this.
- **Risk**: L2 compile cost overruns $50 due to kimi-k2.6-cloud
  pricing changes. Mitigation: re-validate the per-1k-tokens rate at
  dispatch; tighten `num_trials` or `minibatch_size` to stay under
  the cap; if still over, escalate to the user with a revised budget.
- **Risk**: the compiled prompt is meaningfully longer than the
  hand-written control and inference wall blows up on L1. Mitigation:
  kill criterion at 90s/question; followup compile pass adds a length
  penalty to the metric (matches the F-033 follow-on direction).
- **Risk**: H4 (surface-pinned synergy) fails because the
  EXP-052 native surface for `deepseek-r1-7b` collapses on this
  specific task type. Mitigation: arm-3 is mechanism-only; H1 + H2
  are the headline. Finding documents arm-3 as a null and the body
  ships with the deploy-default surface.
- **Risk**: the compile re-probe (n=50) detects contamination that
  EXP-053's broader probe missed because the compiled prompt
  exploits a memorized token. Mitigation: H1 importance capped at
  5; the compiled prompt is rejected; the body ships with the
  hand-written control. Followup EXP runs the compile against a
  perturbed-only train split.

## Out of scope

- Other optimizers (BootstrapFewShot, COPRO, MIPRO-Zero). The
  EXP-056 matrix is MIPROv2 only; cross-optimizer comparison gets
  a separate slot.
- Compile-time L1 (single-model compile + deploy). Per ADR-046, L2
  is the proposer; L1 self-compile gets a separate EXP if H1 fails
  at L2.
- L3 (frontier) compile or eval. EXP-056 holds at L1/L2; L3 is
  cost-gated and unjustified at this stage.
- Cross-KB retrieval (mathlib4, bash). Same as EXP-053 — lab-self
  is the single retrieval surface.
- Multi-turn / memory-aware compile. The body's signature is
  single-turn at the EXP-053 commit.
- Compile of the EXP-053 `retrieve` step (which is non-LLM:
  `kb_query` with fixed RRF fusion). Retrieval optimization belongs
  to EXP-051 / ADR-040.

## Files

- `scripts/exp056_mipro_research_assistant.py` — scaffold-only
  driver (this commit). Loads pre-reg, plans the 3-arm matrix,
  writes plan.json. NO compute, NO model calls, NO commits. Real
  --run mode lands when EXP-053 + EXP-052 readouts complete and the
  suite expands to v0.2.
- `analysis/exp-056/plan.json` — output of the scaffold (this
  commit's smoke target).
- `analysis/exp-056/compile-arm-2.json` — TBD: compiled instructions
  + demos verbatim from the joint compile.
- `analysis/exp-056/eval-arm-{1,2,3}.json` — TBD: per-arm verifier-
  grounded accuracy + per-claim breakdown.
- `analysis/exp-056/surface-reeval.json` — TBD: H2 cross-surface
  accuracy table (5 surfaces × 8 seeds × held-out cells).
- `analysis/exp-056/contamination-reprobe.json` — TBD: n=50 paired
  orig/perturbed re-probe on the compiled prompt.
- `analysis/exp-056/mipro-vs-handwritten.md` — TBD: the readout
  driving F-NNN.
- `docs/exp/_data/research-assistant-labself-v0.2.yaml` — TBD: 100-
  question suite expansion (50 additional questions + per-claim
  annotations per ADR-042 stratification).

## Followups gated on this result

- **H1 + H2 confirmed** → ADR-046 transitions `proposed -> accepted`;
  the compiled `claim_extract` + `draft` prompts land in the prompt
  registry per ADR-034 with the SHA pinned; the `research_assistant`
  body deploys the compiled prompts as its default; EXP-053b re-runs
  the EXP-053 H1 / H2 / H5 / H6 measurements with the compiled
  prompts in place to confirm the lift in the production-shaped
  configuration.
- **H1 confirmed + H2 fails** → ADR-046 stays `proposed`; the body's
  deploy surface is pinned per ADR-041 option (2) to whichever
  surface the compile was tuned to; the surface choice is documented
  in the body's runtime config and the EXP-052 calibration table.
- **H1 fails at suite v0.2** → EXP-056b dispatches with `claim_extract`
  and `draft` compiled separately (sequential compile rather than
  joint) to isolate which module's hand-written prompt was near-
  optimal; alternatively, an EXP-056c lifts `num_trials` (compile
  budget) and re-runs.
- **H1 + H2 + H3 + H4 all confirm** → the body's runtime routes the
  compiled prompt onto the EXP-052 native surface for the deploy
  model (currently `deepseek-r1-7b`'s native surface; portable per
  ADR-041 to other L1 models on calibration).
- **Compile contamination re-probe fails** → finding caps at
  importance 5; the compiled prompt is rejected; EXP-056d runs the
  compile against a perturbed-only train split to test whether
  the contamination is suite-wide or compile-introduced.
- **H4 fails (surface-pinning is neutral)** → the body ships with
  the compile-time surface (`cot_explicit`); the surface-pinned
  arm-3 is documented as a null result; ADR-046's deploy
  recommendation simplifies.

## Un-met dispatch dependencies (2026-06-20 update)

1. **EXP-053 readout** — at minimum H1 + H5 must confirm (or a
   documented partial-pass with a specific extraction-recall
   number). Without this baseline, the +10pp floor in H1 is not
   anchored.
2. **EXP-052 readout** — the surface calibration table for
   `deepseek-r1-7b` is required to identify the pinned surface for
   arm-3. Arm-1 and arm-2 can dispatch without it.
3. **Suite expansion to v0.2 (100 questions)** —
   `docs/exp/_data/research-assistant-labself-v0.2.yaml` with
   per-claim annotations per the ADR-042 stratification table.
4. **L2 LiteLLM proxy + auth** — `LAB_LITELLM_KEY` from
   `/data/lab/services/litellm-master-key`; `kimi-k2.6-cloud` route
   verified at `http://localhost:4000/v1`.
5. **DSPy version pin** — the body's `claim_extract` and `draft`
   Modules need to be wrapped in `dspy.ChainOfThought` (or
   equivalent) so MIPROv2 has a signature to optimize. Body refactor
   lands as part of EXP-056's dispatch prep, gated on EXP-053's
   readout.
6. **GPU calendar** — pueue 237 (EXP-046) must complete; pueue 238
   (exp043b) coordinated; the EXP-053 sweep must release the
   deepseek-r1-7b L1 slot before EXP-056's eval-time dispatch.
7. **Smoke run** — 6-cell smoke on the compiled prompt must pass
   the kill criteria before the full sweep dispatches.
8. **Contamination re-probe script** — `scripts/research_assistant_
   perturbed_twin.py` (TBD per EXP-053 §"Reproduction" step 4); the
   EXP-056 re-probe reuses it with `--n 50 --held-out`.
