---
doc_id: adr-046-mipro-compile-research-assistant
title: 'ADR-046: MIPRO compile of research_assistant claim_extract + draft prompts'
zone: lab
kind: adr
status: proposed
owner: m
created: '2026-06-20'
last_updated: '2026-06-20'
last_verified: '2026-06-20'
tags:
- lab
- adr
- mipro
- dspy
- prompt-optimization
- research-assistant
- bodies
- compile-time
- adr-041
- adr-042
- f-033
- f-036
- f-037
- nygard
depends_on:
- kind: doc
  target: adr-004-reliability-discipline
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
  target: f-033-exp-040-v4-critic-gap
- kind: doc
  target: f-034-exp-043-mipro-compiled-critic
- kind: doc
  target: f-036-exp-047-sandbagging-gap
- kind: doc
  target: f-037-exp-047b-confound-confirmed
- kind: doc
  target: exp-053-research-assistant-mvp
- kind: code
  target: packages/lab-bodies/src/lab/bodies/research_assistant/
- kind: code
  target: packages/lab-eval/src/lab/eval/surface_protocol.py
- kind: code
  target: scripts/exp043_mipro.py
- kind: doc
  target: exp-040-verifier-critic-quality
- kind: doc
  target: exp-043-dspy-mipro-verifier-v4
- kind: doc
  target: exp-047b-reasoning-aware-honest-prompt
- kind: doc
  target: exp-056-mipro-compile-research-assistant
---

# ADR-046: MIPRO compile of research_assistant claim_extract + draft prompts

Date: 2026-06-20
Status: proposed
Deciders: Matt Rachlin

## Context

ADR-042 establishes verifier-grounded emission as the body contract for
`research_assistant`: every load-bearing claim must be graded by a
verifier tool before emission. EXP-053 is the MVP that measures whether
the body clears the H1 deployable bar (>= 0.70 verifier-grounded
accuracy, <= 0.30 ungraded-claim rate, < 5% verifier false-positive
rate) at L1 `deepseek-r1-7b`.

Two of the body's load-bearing modules are LLM-driven and hand-written
at the EXP-053 commit:

1. **`claim_extract`** — given a draft answer, identify the K
   load-bearing claims that should be passed to the verifier router.
   H5 (extraction recall >= 0.80) is the EXP-053 guardrail on this
   module; if extraction is the bottleneck, the body's headline
   accuracy is inflated.
2. **`draft`** — given the question + retrieved KB hits, write the
   initial answer. The drafted prose is what `claim_extract` consumes,
   so draft quality bounds claim-extraction quality above.

Both modules are exactly the shape MIPROv2 (Opsahl-Ong et al. EMNLP'24,
arXiv 2406.11695) was designed to optimize: structured-output prompts
with a measurable downstream metric. F-033 (EXP-040 → EXP-043) already
demonstrated the pattern on the verifier body: a MIPROv2-compiled
verifier prompt cleared a 0.50 precision floor on the held-out 20% where
the v4 hand-written control sat at 0.000. F-034 carried the result and
showed the lift was not surface-specific (compiled prompt did not
re-introduce the v3 "Verification note:" regression).

The lab-self KB and the 50-question `research-assistant-labself-v0.1`
suite EXP-053 vendors are both present at this commit; the suite has
per-claim ground-truth annotations, so the F-033 pattern transfers
directly:

- compile-time metric = verifier-grounded accuracy on the train split
  (the same metric H1 of EXP-053 evaluates);
- held-out metric = same accuracy on the held-out 20%;
- surface-preservation = re-eval across the five ADR-041 surfaces.

Two failure modes from F-033 / F-036 / F-037 set the boundary
conditions:

- **F-033's caveat** (EXP-043 §H1 surface floor): MIPRO can find a
  prompt that wins on the compile-time metric by reverting to a surface
  the prior version explicitly stripped. The compile-time metric must
  include a surface guard, or the held-out re-eval must check surface
  preservation independently.
- **F-036 / F-037**: when compiling against a reasoning-trained model
  (deepseek-r1-7b, kimi-k2.6-cloud), the optimizer can drive the model
  off its trained CoT surface and the compile-time score collapses for
  a non-substantive reason. Re-evaluation against multiple surfaces
  isolates surface effect from capability lift.

The lab does NOT currently have a compiled `claim_extract` or `draft`
prompt — both are hand-written in `body.py`. There is no prior art for
this exact combination (verifier-grounded body × MIPRO compile × cross-
surface re-eval) outside F-033's verifier-only compile.

## Decision

Compile **`claim_extract`** and **`draft`** as separate DSPy Modules
via MIPROv2 on a held-out 60/20/20 split of the
`research-assistant-labself-v0.1` suite (50 questions). Re-evaluate the
compiled prompts across the five ADR-041 surfaces before promoting.
Three operational rules pin the compile + re-eval contract:

### 1. Compile-time model: L2 `kimi-k2.6-cloud`

MIPRO's instruction-proposer LLM (the "teacher") is held at L2
`kimi-k2.6-cloud`. Rationale:

- Matches F-033's compile budget (EXP-043 ran at
  `deepseek-v4-pro-cloud` on the L2 LiteLLM proxy; kimi-k2.6-cloud is
  the same parallelism class — 4 parallel requests per loaded model per
  the Ollama Cloud Pro line in MEMORY.md).
- L2 is large enough to propose non-trivial instructions; the smaller
  L1 model proposing for itself reproducibly finds surface-cue prompts
  that overfit the eval set (the failure mode named in
  `08-mipro-dspy.md` §Caveats).
- Cost-bounded: 20-200 candidate evaluations × ~50 train examples ×
  `claim_extract` + `draft` ≈ ~10-20k completions at L2. Capped at
  $50 per arm in EXP-056's pre-reg.

The DSPy `task_model` (the student executing the candidate prompts at
compile time) is the **same L2 model**. The deploy-time student is the
L1 `deepseek-r1-7b` that EXP-053 uses; the compiled instruction +
demos transfer across models per MIPROv2's design contract (prompts
are model-agnostic strings).

### 2. Eval-time model: L1 `deepseek-r1-7b`

The compiled prompt is evaluated on the held-out 20% at L1
`deepseek-r1-7b`, the same model EXP-053's headline H1 is measured on.
This is the deploy-time configuration; H1 of EXP-056 measures whether
the compile-time lift survives the transfer from the L2 compile
student to the L1 deploy student.

### 3. Cross-surface re-eval rule

After compilation lands a winning instruction + demo set, run the
compiled program on the held-out 20% **once per surface** in the
ADR-041 SURFACES dict (5 surfaces: `bare`, `cot_explicit`, `react`,
`plan_then_execute`, `constitutional_verify_emit`). For each surface,
report verifier-grounded accuracy + the EXP-053 H1 metric set.

Promotion criterion (H2 of EXP-056): **the compiled prompt's
verifier-grounded accuracy must be retained within 3pp of the
peak-surface result when re-evaluated across each of the 5 surfaces**.
If any surface drops the accuracy by > 3pp, the compile is
surface-overfit (the optimizer found cues that only one surface
preserves). The compile is repeated with the offending surface
weighted into the compile-time metric, or the body's deploy surface is
explicitly pinned per ADR-041 §"Protocol contract" option (2).

This rule is the F-036 / F-037 preventive layer applied to the
compile-time loop. It is stricter than F-033 / EXP-043's surface
guard (which only checked for one specific token, "Verification
note:") because the research_assistant surface space is larger than
the verifier body's.

### Split contract

- Stratified split on `research-assistant-labself-v0.1` by claim-shape
  (the ADR-042 verifier router table: lean / z3 / sympy / hypothesis /
  none).
- 60% train / 20% dev / 20% held-out (matches EXP-043 / `exp043_mipro.py`
  template; the EXP-043 driver's `stratified_split` helper is the
  reference implementation).
- RNG: `numpy.random.default_rng(20260620)`. Seed pinned in
  EXP-056's pre-reg.

### Per-module signatures

- `claim_extract`: signature `(question, draft) -> claims`. Output is a
  JSON list of claim objects per ADR-042 §"Claim-shape → tool table"
  (each claim carries `text`, `shape`, `verifier_target`).
- `draft`: signature `(question, retrieved_passages) -> draft`. Output
  is free-form prose; the downstream `claim_extract` consumes it.

Both compile separately. The 3-arm EXP-056 matrix isolates the
`claim_extract`-only compile from the `draft`+`claim_extract` joint
compile (joint compile in arm 2, joint compile + surface-pinned in
arm 3).

## Consequences

- **Easier**: F-033's pattern generalizes to the research_assistant
  body without re-litigating the compile infrastructure. `exp043_mipro.py`
  is the reference; EXP-056's driver follows the same shape.
- **Easier**: EXP-053's H5 (extraction recall) ceiling rises if the
  `claim_extract` compile lifts recall meaningfully. The body's
  headline H1 becomes less dependent on the extractor's hand-written
  bottleneck.
- **Easier**: the body's deploy surface is justified by data rather
  than guessed. EXP-056 H2 produces a per-surface accuracy table that
  the body's runtime can route on (similar to EXP-047b's per-model
  honest-arm routing).
- **Harder**: EXP-056 adds a 3-arm × 8-seed × 50-question matrix on
  top of EXP-053. With the 5-surface cross-re-eval the held-out
  evaluation count is 3 × 8 × 50 × 5 = 6,000 cells. The compile-time
  budget at L2 dominates dollar cost; eval-time L1 dominates GPU wall.
- **Harder**: MIPRO is a framework-buy-in cost. DSPy's signature
  system is already used by `lab.bodies.dspy_compile_target` so the
  research_assistant body's compile target needs to wrap its own
  Modules in `dspy.ChainOfThought` (or equivalent) — that's a
  body-level refactor gated on EXP-056 H1 passing.
- **Risk**: the EXP-053 suite's 50 questions × 60/20/20 split leaves
  only 30 train / 10 dev / 10 held-out, which is small for MIPROv2.
  Mitigation: EXP-056 pre-reg requires the suite size be doubled to
  100 questions before the real compile dispatches (EXP-053 readout
  vendors the additional 50). Smoke run at 30/10/10 is acceptable for
  plumbing; the full sweep gates on the 100-question manifest.
- **Risk**: cross-surface re-eval at 5 surfaces × 8 seeds × 10 held-out
  is 400 completions per arm at L1. Acceptable on the 3080 Ti
  (~30 minutes per arm at deepseek-r1-7b at bf16); kill criterion if
  per-cell wall exceeds 60s.
- **Risk**: compile-time L2 cost overrun. MIPROv2's Bayesian search is
  bounded by `num_trials` × `minibatch_size`. EXP-056 pre-reg fixes
  these at EXP-043's tested values (`num_trials=10`,
  `minibatch_size=25`) which kept EXP-043 inside the $50 budget at
  `deepseek-v4-pro-cloud`. Re-validate at kimi-k2.6-cloud rates before
  the real dispatch.
- **Risk**: F-036 / F-037 generalize to the research_assistant body's
  surface space too. If H2 fails (compiled prompt drops > 3pp on > 1
  of 5 surfaces), the compile is surface-overfit. Mitigation: the
  ADR-041 per-model surface calibration table (EXP-052) gives us the
  native surface per model; EXP-056b re-compiles with the surface
  pinned per ADR-041 §"Protocol contract" option (2).

## Considered alternatives

- **Hand-write the prompts and skip MIPRO** — what EXP-053 ships at
  the MVP commit. Rejected as the permanent answer: F-033 already
  established compiled prompts beat hand-written on a structurally
  similar problem; not running the experiment would leave a known
  lift on the table.
- **Compile only `claim_extract`, not `draft`** — narrower scope, half
  the compile cost. Rejected because the draft is what `claim_extract`
  consumes; compiling extraction on top of a low-quality draft caps
  the achievable lift. Joint compile (arm 2) tests this directly.
- **Compile at L1 `deepseek-r1-7b`** (single-model compile + deploy) —
  rejected per the `08-mipro-dspy.md` §Caveats line: a small model
  proposing for itself finds surface-cue prompts that overfit. F-033
  used L2 specifically to avoid this.
- **Skip the cross-surface re-eval; trust the held-out 20%** —
  rejected. F-036 / F-037 demonstrated a held-out check on a single
  surface is insufficient for reasoning-trained models. The 5-surface
  re-eval is the F-037 preventive layer applied to the compile loop.
- **Use a different optimizer (BootstrapFewShot, MIPRO-Zero,
  COPRO)** — rejected at this commit; F-033 / F-034 already proved
  MIPROv2 on the structurally similar verifier problem and the
  optimizer ecosystem hasn't shifted enough to re-pick. Followup EXP
  can compare optimizers within the EXP-056 matrix.
- **Compile against synthetic data (LLM-generated additional
  questions)** — rejected. Per `08-mipro-dspy.md` §Caveats: "MIPRO is
  only as good as the metric." Synthetic questions inherit the
  generator's biases; the lab-self suite's hand-vendored annotations
  are the gold. Suite size growth comes from human curation per the
  EXP-053 followup queue.

## Cross-reference

- ADR-004 — reliability discipline (N>=8, bootstrap CIs).
- ADR-034 — prompt registry version pin (the compiled prompt's storage
  layer once it lands).
- ADR-035 — open-source cloud-driven agents (L1/L2 tier definitions).
- ADR-039 — agent containerization invariant (EXP-056 driver runs
  containerized).
- ADR-041 — context recipe protocol (the 5 surfaces for the re-eval
  rule; `lab.eval.surface_protocol.SURFACES`).
- ADR-042 — verifier-grounded emission (the body contract the
  compiled prompts must preserve).
- F-033 — compiled MIPRO prompts lifted verifier critique precision
  from 0.000 to >= 0.50 on the held-out 20%.
- F-034 — same compile result without re-introducing the v3 surface
  regression (the F-033 caveat patched).
- F-036 / F-037 — reasoning-prompt-surface confound; the motivation
  for the cross-surface re-eval rule.
- EXP-053 — research_assistant MVP whose H5 extraction-recall
  guardrail this ADR's compile is intended to lift.
- EXP-056 — the pre-reg that operationalizes this ADR.
- `scripts/exp043_mipro.py` — the F-033 / F-034 reference compile
  driver; EXP-056's driver follows the same shape (load suite,
  stratified split, dspy.LM, MIPROv2 compile, held-out eval +
  surface-preservation probe).
- `packages/lab-eval/src/lab/eval/surface_protocol.py` — the SURFACES
  registry consumed by the cross-surface re-eval.
- Opsahl-Ong et al. arXiv 2406.11695 — MIPROv2 paper.
- `docs/research/rag-context-survey-2026-06-20/08-mipro-dspy.md` —
  the survey note grounding this design.
