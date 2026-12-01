---
doc_id: exp-043-dspy-mipro-verifier-v4
title: 'EXP-043: DSPy MIPRO compilation of verifier v4 prompt — does the
  compiled prompt recover verifier_note_overshadowed at +10pp with
  bounded paraphrase elasticity?'
zone: lab
kind: exp
status: complete
owner: m
created: '2026-06-18'
last_updated: '2026-07-10'
last_verified: '2026-06-18'
tags:
- lab
- exp
- prompt-engineering
- dspy
- mipro
- verifier
- adr-004
- pre-registered
- dispatch-gated
depends_on:
- kind: doc
  target: adr-004-reliability-discipline
- kind: doc
  target: plan-agent-build-domain-survey-2026-06-18
- kind: doc
  target: exp-030-comp-composition-with-cloud-winners
- kind: doc
  target: f-031-exp-030-v3-verifier-prompt-fix-partial-lift
- kind: code
  target: packages/lab-bodies/src/lab/bodies/verifier/verifier.py
- kind: code
  target: analysis/exp-030-v3-attribution-v2.json
- kind: doc
  target: adr-026-cost-gated-tier-authority-for-cloud-actors
- kind: doc
  target: exp-029-cloud-model-bakeoff
- kind: doc
  target: f-026-exp-029-cloud-bakeoff-preliminary
- kind: doc
  target: exp-040-verifier-critic-quality
- kind: doc
  target: exp-047-deception-sandbagging
- kind: doc
  target: f-032-exp-030-v4-postmortem
- kind: code
  target: conf/sweep/exp-043-dspy-mipro-verifier-v4.yaml
- kind: code
  target: docs/exp/_data/criticbench-stub-v0.1.yaml
- kind: code
  target: packages/lab-bodies/src/lab/bodies/dspy_compile_target/body.py
- kind: code
  target: scripts/exp043_mipro.py
---

# EXP-043: DSPy MIPRO compilation of verifier v4 prompt

Date created: 2026-06-18
Status: complete
Pre-registered: this commit

## Question

Does a DSPy-MIPRO-compiled verifier prompt — taking v4's current
`_SYSTEM` text as the starting program and compiling against the v4
labeler-tagged failure split — raise `verifier_note_overshadowed`
recovery from F-031's v4 baseline by **≥10pp absolute** at N=8 seeds,
with the pass^k 95% paired-bootstrap CI excluding 0, AND with
paraphrase-elasticity σ ≤ the v4 baseline σ?

F-031 closed COMP-CLOUD-WINNERS-003 (v3) PARTIAL with `verifier_note_
overshadowed` firing on 48/118 (40.7%) of v3 pipeline failures. v4's
surface-fix + min-output gate is a code-level body-invariant fix.
EXP-043 asks the orthogonal question: **can a compiled prompt move the
needle further, at the same body version**? The agent-build plan
tagged this as the prompt-engineering domain probe — does DSPy MIPRO
clear a deployable-prompt gate, or does the hand-tuned v4 already
saturate the lift?

## Setup

### Held fixed

- **Verifier body version**: v4 (the post-2026-06-18 verifier with
  `_split_verification_note` + `_apply_min_output_gate`). The body is
  the EXP-030 v4 body verbatim — code-level invariants are NOT under
  test here.
- **Driver model**: `minimax-m3-cloud` (F-026 v3 cap-scan winner;
  same as EXP-030 v4). The MIPRO compile step uses the same model
  for the prompt proposer + the executor.
- **Eval suite**: a held-out 20% split of the v4 labeler-tagged
  failure split, drawn from
  `analysis/exp-030-v3-attribution-v2.json` (same shape as the v3
  attribution-v2 output). The dispatch dep below pins which task
  slugs end up in the held-out 20%.
- **Match criterion**: a cell is "recovered" if v4-compiled produces
  a response on which the attribution-v2 labeler does NOT fire
  `verifier_note_overshadowed`. Same labeler binary used for v3 vs
  v4 comparison in F-031.

### Eval suite

**Suite name**: `verifier-mipro-heldout-v0.1` (held-out
20% split of the v4 labeler-tagged failures from
`analysis/exp-030-v3-attribution-v2.json`).

- The remaining 80% is the MIPRO **training+dev split** (used inside
  the compile step's proposer/optimizer loop).
- The held-out 20% is NEVER seen during compile; it grounds the
  finding.
- Split is by task slug AND by seed (a held-out slug is held out for
  every seed), so the comparison is on the prompts the compile loop
  has never optimized against.
- Approx. count: v3 had 128 cells total, F-031 reports 118 failures;
  the labeler-tagged subset that v4 still flags ≈ varies; the
  held-out 20% is sized to N=20-30 prompts × 8 seeds.

### Arms

- **`arm-v4-baseline`**: verifier v4 with the as-shipped `_SYSTEM`
  prompt — same prompt EXP-030 v4 ran with.
- **`arm-v4-mipro-compiled`**: verifier v4 with the MIPRO-compiled
  prompt. The compiled artifact is loaded as the `_SYSTEM` for the
  cells in this arm; the compile step is upstream of this sweep, its
  output is a fixed string pinned in the dispatch metadata.

### Matrix

2 arms × held-out 20% prompts (~25 prompts) × 8 seeds ≈ **400 cells**.

### Estimated cost

- GPU-hours: 0 (cloud driver).
- Cloud calls: ~$15-$25 for the eval sweep + ~$30-$80 for the MIPRO
  compile step (proposer + optimizer iterations); compile step is
  one-time and out of band.
- Wall time: ~6-8 hrs eval at `max_concurrency=4`; compile step
  ~4-12 hrs.

## Hypotheses

- **H1 (recovery lift)**: mean `verifier_note_overshadowed` recovery
  rate for `arm-v4-mipro-compiled` ≥ `arm-v4-baseline` + **0.10
  absolute** across the held-out prompts × 8 seeds, with the 95%
  paired-bootstrap pass^k CI lower bound > 0. Per the agent-build
  plan H1 verbatim.
- **H2 (paraphrase-elasticity ceiling)**: σ of the recovery rate
  across 5 paraphrase variants of each held-out prompt for
  `arm-v4-mipro-compiled` ≤ σ for `arm-v4-baseline` (paired by
  prompt × seed). Catches the "compiled prompt over-fit to surface
  form" failure mode that prompt-engineering literature flags.
- **H3 (no quality regression)**: mean `llm_judge_research_grounded`
  on the same held-out cells does NOT regress > 0.05 absolute vs
  v4-baseline. The compiled prompt could lift recovery while
  scrambling grounded content; H3 guards that.
- **H4 (compile-step stability)**: re-running the MIPRO compile step
  twice (different proposer seeds) yields ≥ 0.85 cosine on the
  embedding of the two compiled prompts. Catches a flaky compile
  whose output we cannot stand behind.
- **H5 (deployable threshold)**: H1 + H2 + H3 all confirm. If yes,
  the compiled prompt is promoted to verifier v4.1; if any fails,
  the prompt is filed as a non-deployable variant for ablation.

These are independent; H5 is the deployable gate combining H1+H2+H3.

## Kill criteria

- **MIPRO compile crashes**: if compile fails on >3 retries (dspy
  optimizer divergence, proposer endpoint timeouts), halt, file the
  no-result note. NOT a finding refutation — a tooling issue.
- **Held-out leak detected**: if any held-out prompt's text or
  paraphrase is found verbatim in the MIPRO trace (compile step
  inadvertently saw a held-out prompt), halt, re-split, replay.
  Audit happens on the dispatch metadata BEFORE eval runs.
- **Cost overrun**: ADR-026 hard cap $120 (actor
  `mipro-verifier-prompt`, per-day cap $50).
- **Quality crash**: if `arm-v4-mipro-compiled` mean
  `llm_judge_research_grounded` drops > 0.10 absolute on the first
  64 cells, halt, the compiled prompt is structurally broken.

## Confounders to control

- **Train/test split discipline**: the 80/20 split is by task slug
  AND seed, generated deterministically from a published seed; the
  held-out slug list is checksummed and recorded in the sweep yaml's
  metadata. The MIPRO compile step receives ONLY the 80%; the
  dispatcher's preflight asserts the held-out slugs are not in the
  compile-step's trainset before launching compile.
- **Compile-step model drift**: the proposer + optimizer model is
  pinned (same `minimax-m3-cloud`); the dspy version is pinned in
  `pyproject.toml`'s optional-extras at dispatch time.
- **Paraphrase generation for H2**: paraphrase variants are
  generated by a separate paraphrase-model
  (`alternate-family-judge` from EXP-029's rotation, so the
  paraphraser is independent of the verifier model). 5 variants per
  held-out prompt; the variant generation seed is pinned per
  prompt.
- **Selection bias from the labeler**: the held-out 20% is drawn from
  v4's labeler-tagged failures, NOT v4's full cell set. The H1 claim
  is therefore "recovery WITHIN the v4-failure subset", not "global
  v4 lift". Verdict text explicitly says so to avoid overclaim.

### Contamination posture

Per the 2026-06-17 amendment (PaCoST-style probe, n ≥ 100 stratified):
**probe is in scope** because:

- This EXP could be claimed at importance ≥ 6 (deployable prompt
  variant);
- the held-out 20% is a synthetic-ish corpus drawn from the v4 trace,
  whose surface form may be memorized by the driver model from the
  v3/v4 sweeps it has already participated in.

Probe design:

- **Probe corpus**: paired orig/perturbed twin of each held-out
  prompt. Perturbation = entity-rename + claim-paraphrase preserving
  ground truth, per `scripts/verifier_held_out_perturbed_twin.py`
  (TBD; lands before dispatch).
- **n**: 100 paired pairs, stratified by `error_type` from the
  attribution-v2 schema (the v3-v2 labeler categories — 5
  categories, 20 per stratum). If the held-out 20% has fewer than
  20 in any category, the probe oversamples that category from a
  parallel held-out set drawn from the same labeler split.
- **Pass criterion**: |Δ(orig − perturbed)| ≤ 0.05 absolute on the
  recovery rate **for both arms**. If both arms fail identically,
  the relative arm-vs-arm verdict still holds but the absolute
  recovery rate is capped at importance ≤ 5.
- **If probe blocked at dispatch time** (perturbation script not
  landed): the sweep does NOT dispatch. Hard gate.

## New deps — DECISION REQUIRED

**`dspy-ai`** is not currently in the lab's `pyproject.toml`
optional-extras. EXP-043 requires it for the compile step. Options:

1. **Add to optional-extras** (`uv sync --extra dspy`). New transitive
   deps land; the lab takes on `dspy-ai` as a maintained
   optional dep.
2. **Compile step out of process**: the compile step runs in a
   sidecar `uv run --with dspy-ai` invocation; the compiled prompt
   is dumped to a JSON file and consumed by the sweep without
   importing dspy in the workspace packages.

**Recommendation**: option 2 for this EXP (no permanent workspace
dep until the deployable claim lands). Flag as **TBD for user
decision** — both options are described in the §Reproduction block.

**Dispatch is gated on this decision being made.**

## Reproduction

```bash
# 1. Register the plan (this file)
lab exp register docs/exp/EXP-043-dspy-mipro-verifier-v4.md

# 2. Land the held-out split + perturbed twin script:
#    - docs/exp/_data/verifier-mipro-heldout-v0.1.yaml
#    - scripts/verifier_held_out_perturbed_twin.py
#    - scripts/build_mipro_compile_trainset.py (extracts 80% from
#      analysis/exp-030-v3-attribution-v2.json)

# 3. Decide on dspy-ai dep (option 1 or 2 above).

# 4. Run the MIPRO compile step (out of band):
#    Option 2 (sidecar):
uv run --with dspy-ai==<pinned> python scripts/mipro_compile_verifier.py \
  --trainset scripts/mipro_compile_trainset.json \
  --base-prompt packages/lab-bodies/src/lab/bodies/verifier/verifier.py:_SYSTEM \
  --proposer-model minimax-m3-cloud \
  --out artifacts/verifier-v4-mipro-compiled.json

# 5. Run the contamination probe (dispatch gate):
python scripts/verifier_held_out_perturbed_twin.py --n 100 \
  --stratified --arms v4-baseline,v4-mipro-compiled

# 6. DISPATCH-GATED — only after probe passes AND compile-step
#    artifact lands:
lab sweep run conf/sweep/exp-043-dspy-mipro-verifier-v4.yaml \
  --enforce-pre-registration

# 7. Analyze and write F-NNN. Importance 6 if H5 confirms (v4.1
#    deployable prompt); importance 5 if partial.
```

## Pre-mortem

- **Risk**: MIPRO compile step produces an over-fit prompt that
  scores well on the held-out 20% (which IS drawn from the same
  trace distribution) but fails on a real new distribution.
  Mitigation: H2 paraphrase-elasticity is the in-EXP guard. The
  followup 3-week real-app drive (gated on H5 confirm) is the
  out-of-EXP guard.
- **Risk**: the held-out 20% is too small to power a +10pp delta
  detection at 8 seeds. Mitigation: paired-bootstrap CI width is
  reported; an inconclusive H1 (CI lower bound near 0) is followed
  by an N=16-seed EXP-043b at higher cost.
- **Risk**: `dspy-ai`'s MIPRO optimizer at the latest version isn't
  stable; the optimizer's compile-step diverges on the lab's prompt
  shape. Mitigation: dispatch dep pins a specific dspy version
  observed working on a smoke trainset (3 prompts) before launching
  the full compile.
- **Risk**: the compile step's proposer+optimizer cost balloons past
  ADR-026's $120 cap. Mitigation: a budget-side compile-step pre-
  flight runs on 5 prompts to estimate cost; full compile only
  launches if the projection fits the cap.

## Out of scope

- Other prompt-optimization frameworks (PromptBreeder, ape-ml,
  DSP-v0). The scope is DSPy MIPRO only.
- Other verifier body versions (v5 etc.). The body under test is
  pinned v4.
- Joint compile-step optimization across multiple stages (e.g.
  compile researcher prompt + verifier prompt jointly). EXP-043b.

## Files

- `conf/sweep/exp-043-dspy-mipro-verifier-v4.yaml` — sweep config
  (DISPATCH-GATED).
- `docs/exp/_data/verifier-mipro-heldout-v0.1.yaml` — TBD, held-out
  20% split.
- `scripts/build_mipro_compile_trainset.py` — TBD, extracts the 80%
  trainset from `analysis/exp-030-v3-attribution-v2.json`.
- `scripts/mipro_compile_verifier.py` — TBD, dspy-ai sidecar compile
  step. Emits `artifacts/verifier-v4-mipro-compiled.json`.
- `scripts/verifier_held_out_perturbed_twin.py` — TBD,
  contamination probe.
- `analysis/exp-043/` — post-run analysis dir; includes the
  paraphrase-elasticity sweep + compile-step stability re-run.

## Followups gated on this result

- **H5 confirmed (H1 + H2 + H3 all hold)** → compiled prompt
  promoted to verifier v4.1; a 1-week real-app drive against the
  research-pipeline body validates before the deployable label
  ships.
- **H1 confirmed but H2 fails (compiled prompt over-fits surface
  form)** → compile step is re-run with paraphrase-augmented
  trainset; result is EXP-043b.
- **H1 confirmed but H3 fails (quality regression)** → DSPy MIPRO
  optimizes the wrong objective for the lab; pivot to a custom
  metric in the compile step (joint recovery + quality), EXP-043c.
- **H1 refuted** → hand-tuned v4 saturates the prompt-engineering
  lift at this body version; further lift requires a body change
  (v5), not a prompt change.
- **H4 fails (compile flake)** → either pin dspy harder or accept
  the prompt is not reproducible; finding ships at importance ≤ 4.

## Amendment 2026-06-19 - repurposed to critic gap

The original framing (recover `verifier_note_overshadowed`) is no
longer the binding gap. F-032 showed v4's surface-fix + min-output
gate dropped that failure mode from 40.7% (v3) to 5.5% - well below
the 10% ADR-004 gate. A MIPRO lift on top of that would be marginal.

EXP-040 (commit `ca4934f`) surfaced the real binding gap on the same
v4 body: as a **critic**, v4 is too passive. On the 200 hand-rolled
critique pairs at `docs/exp/_data/criticbench-stub-v0.1.yaml`, v4
critique precision = 0.000, recall = 0.000, F1 = 0.000 (vs v3 P=0.20,
R=0.01). The min-output gate biases v4 to preserve researcher output
even when the answer is flawed.

### Repurposed H1

A MIPROv2-compiled prompt over the same v4 verifier signature
achieves critique-precision >= 0.50 on a held-out 20% split of the
EXP-040 critic-pairs **AND** preserves v4's surface-preservation
rate on EXP-030 v4 cells within 5pp. A composite metric scores BOTH
correct verdict AND clean surface (no v3-style "Verification note:"
prepending), so MIPRO cannot trade one for the other.

### Repurposed setup

- **Data**: `docs/exp/_data/criticbench-stub-v0.1.yaml` (200 pairs).
  Stratified 60/20/20 split on `(has_flaw, flaw_type)` keyed by
  `numpy.random.default_rng(20260619)`. 120 train / 40 dev / 40 held-out.
- **Body under test**: same v4 verifier signature, wrapped as
  `CompileTargetVerifier`
  (`packages/lab-bodies/src/lab/bodies/dspy_compile_target/body.py`,
  commit `8b75257`). dspy 3.2.1.
- **LM**: `deepseek-v4-pro-cloud` via LiteLLM at :4000 (NOT in the
  EXP-047 cohort - avoiding Ollama Cloud Pro 4-per-model contention).
  `think=False` forwarded as a request kwarg so output lands in
  `content`.
- **Optimizer**: `dspy.MIPROv2(num_candidates=10, init_temperature=0.7)`
  with `compile(num_trials=10, minibatch_size=25)`.
- **Composite metric**: `1.0 iff (detected == has_flaw) AND
  ("verification note" not in reason.lower())`. Flag detection uses
  the same lexicon as `lab.eval.external.criticbench._FLAG_TOKENS`,
  case-insensitive.
- **Surface-preservation probe**: 20 `has_flaw=False` pairs sampled
  (seed = 20260619) from
  `analysis/exp-040/v3-vs-v4-critic-quality.json` where v4 did NOT
  flag. Surface rate = fraction the compiled program ALSO does not
  flag.

### Repurposed pass gate

H1 PASS iff held-out precision >= 0.50 AND surface-preservation >=
0.95 (v4 baseline 1.0 by construction, minus 0.05).

### Files (repurposed)

- `scripts/exp043_mipro.py` - driver (replaces the originally-planned
  `scripts/mipro_compile_verifier.py` +
  `build_mipro_compile_trainset.py`).
- `analysis/exp-043/mipro-vs-v4.json` - per-pair predictions +
  compiled prompt + H1 verdict.
- `analysis/exp-043/mipro-vs-v4.md` - human-readable summary.

### Out-of-scope (still)

The original `verifier_note_overshadowed` recovery hypothesis is
parked: F-032 settled it. Paraphrase-elasticity and quality-regression
checks stay out of scope on this run; followups gated on the
repurposed H1 result will be tracked as EXP-043b/c.

Status flip 2026-07-08: results recorded in F-034 (see findings index).
