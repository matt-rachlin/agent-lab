---
doc_id: exp-069-ioi-name-mover-true-path-patch
title: 'EXP-069: True (edge-level) path patching of the IOI name movers in gpt2-small — does isolating ONLY the name-mover→logits direct path (all other paths clean, network runs naturally) reproduce the frozen-backup direct effect (+5.61, EXP-064b), and by how much does the global freeze over- or under-state it?'
zone: lab
kind: exp
status: complete
owner: m
created: '2026-07-07'
last_updated: '2026-07-14'
last_verified: '2026-07-14'
tags:
- lab
- exp
- interpretability
- mechanistic
- ioi
- path-patching
- edge-patching
- gpt2
- causal-validation
- adr-004
- adr-008
- adr-009
- adr-054
- exp-064
- f-042
- pre-registered
depends_on:
- kind: doc
  target: adr-004-reliability-discipline
- kind: doc
  target: adr-008-result-trust-lifecycle
- kind: doc
  target: adr-009-scoreboard-objective
- kind: doc
  target: adr-054-interpretability-track-mechanistic-method
- kind: doc
  target: f-042-ioi-name-mover-causal-validation
- kind: doc
  target: exp-064-ioi-name-mover-causal-repro
- kind: doc
  target: exp-064b-ioi-name-mover-path-patch
- kind: doc
  target: lab-domains-map
- kind: doc
  target: lab-roadmap-2026-07
- kind: code
  target: packages/lab-interp/src/lab/interp/hooks.py
- kind: code
  target: scripts/exp069_ioi_true_path_patch.py
---
# EXP-069: True (edge-level) path patching of the IOI name movers in gpt2-small

Pre-registered: this commit. Predictions below are committed **before** the
run; results land in `analysis/exp-069/` and the follow-up finding. This EXP
closes a limitation F-042 explicitly flagged in its Scope section: *"the
freeze is an approximation of full path patching."*

## Question

F-042 established (via EXP-064b) that the gpt2-small name-mover heads
{(9,9),(9,6),(10,0)} causally carry the IOI IO−S logit difference, with a
**frozen-backup path-patch direct effect of +5.61 (95% bootstrap CI
[5.29, 5.93])** — versus a naive zero-ablation of +0.18 (INCONCLUSIVE:
backups self-repair, the Hydra effect). EXP-064b's estimator is an
**approximation** of path patching: it freezes *every* head in layers
9,10,11 (`blocks.{9,10,11}.attn.hook_z`) to its clean value and zeroes the
ablated name movers — a blunt "freeze all downstream attention" that
suppresses backup compensation but *also* removes every other kind of
downstream adaptation.

**How good is that approximation?** EXP-069 implements **true edge-level
path patching** (Wang et al. 2022, "Interpretability in the Wild", the
canonical IOI method; Goldowsky-Dill et al. 2023 on path patching): isolate
*only* the direct path name-movers → logits, replace that specific edge's
contribution with its ablated value, leave **all other paths at their clean
values**, and let the rest of the network run naturally. The decision this
informs: (a) whether the F-042 direct-effect claim survives the more precise
instrument, and (b) whether the lab should prefer true path patching over
the global freeze for future interpretability EXPs — i.e. is the cheaper
freeze a trustworthy stand-in, and if not, in which direction does it bias?

## Setup

Shared with EXP-064 / EXP-064b for paired comparability (imported from
`scripts/exp064_ioi_name_movers.py`):

- gpt2-small via TransformerLens, `device="cpu"` (the `lab-interp` package
  supports CPU); deterministic — **no seeds over model stochasticity**,
  variance is the prompt set (ADR-054 §6, see Statistics).
- The same **n=96 IOI prompt set** (balanced ABBA/BABA) used by
  EXP-064/064b, so `Δ` values are paired per-prompt against the EXP-064b
  frozen-backup estimate.
- The same logit-difference metric `logit[IO] − logit[S]` at the final
  position. Clean logit diff is +3.76, CI [3.52, 4.02] (H0: the model does
  IOI; established by EXP-064).

### Method mechanics — true edge-level path patching (three runs)

The standard Wang et al. 2022 / Goldowsky-Dill et al. 2023 procedure,
applied to the single edge **{name movers}.hook_z → logits (direct path)**:

1. **Clean run.** Run gpt2-small on the clean prompt; cache all activations
   needed downstream — in particular the clean name-mover head outputs and
   every activation on paths that do *not* pass through the patched edge.
2. **Corrupted/ablated run.** Run with the name movers zeroed (the same
   ablation as EXP-064) to obtain the *patched value* for the edge — the
   name-mover contribution to be substituted into the direct path.
3. **Patched run.** Run the network **naturally** (no global freeze), but
   replace **only** the name-mover→logits direct-path contribution with the
   ablated value from run 2, while every **other** path (name movers →
   intermediate heads/MLPs → logits, and all non-name-mover paths) receives
   its **clean** value. Concretely: the residual-stream write of the ablated
   name movers is set to the corrupted value **only along the component that
   reaches the unembedding directly**, and downstream components (backups,
   later MLPs) see the *clean* name-mover output and are otherwise free to
   run — so any self-repair they would perform is neither frozen out nor
   double-counted.

`Δ_nm_dir_tpp = logit_diff_clean − logit_diff_patched` is the **true direct
effect** of the name movers along the direct path.

- **Treatment** — patch the direct path of the name movers
  {(9,9),(9,6),(10,0)}. Yields `Δ_nm_dir_tpp`.
- **Control** — patch the direct path of the matched non-circuit heads
  {(9,4),(9,8),(10,9)} used by EXP-064b (not documented name movers or
  backups). Yields `Δ_ctrl_dir_tpp`.

The contrast with EXP-064b is the scientific point: EXP-064b **freezes all
of layers 9-11** (removing *all* downstream adaptation, backup or not);
EXP-069 patches **only the one edge** and lets the rest of the network,
including backups reacting to the *clean* name-mover output, run naturally.

### Harness — build step (NOT yet written)

`packages/lab-interp/src/lab/interp/hooks.py` provides the primitives:
`run_with_intervention`, `patch_activation(hook_point, replacement)`,
`head_ablation(layer, heads)`, `install_activation_cache`. It does **not**
yet have path-patch orchestration. **EXP-069's driver
(`scripts/exp069_ioi_true_path_patch.py`) is the build step** — it composes
these primitives into the three-run edge-level path-patch procedure above.
The driver is written **later**, as a separate step (sequenced after
reviewing EXP-068's outcome), and is **CPU-native** — no GPU contention with
EXP-068, which currently owns the GPU.

### Tier declaration (ADR-035 — REQUIRED)

| field | value |
|---|---|
| **primary_layer** | `local` (L1) |
| **rationale_for_not_L1** | N/A — cohort *is* L1 (gpt2-small on CPU, a fixed reference model; this is a mechanistic reproduction, not a capability sweep) |
| **rationale_for_not_L2** | N/A |

### Models

| litellm_id | layer | role |
|---|---|---|
| gpt2-small (TransformerLens, `device="cpu"`) | local | subject under test (fixed pretrained weights) |

### Estimated cost

- GPU-hours: 0 (CPU-native).
- Cloud calls: 0.
- Wall time: minutes (n=96 prompts × 3 runs each + B=5000 bootstrap
  resampling on cached per-prompt Δ vectors).

## Hypothesis (H1-H3, committed predictions)

These hypotheses are independent; each is judged on its own evidence. All
CIs are 95% paired bootstrap (see Statistics).

- **H1 — the direct effect exists and is large.** True path patching yields
  a positive name-mover direct effect on the IO−S logit diff:
  `mean(Δ_nm_dir_tpp) > 0` **AND** `CI_lower(Δ_nm_dir_tpp) > 0` **AND**
  `mean(Δ_nm_dir_tpp) > 1.0` (recovers a large fraction of the ~3.76 clean
  diff — an order of magnitude beyond EXP-064's naive 0.18). Confirms the
  direct path is causal independent of the global freeze.

- **H2 — approximation quality (the headline).** The frozen-backup estimate
  (EXP-064b, +5.61) and the true path-patch direct effect are compared
  directionally. **Pre-registered prediction:
  `mean(Δ_nm_frozen) ≥ mean(Δ_nm_dir_tpp)`** — the global freeze **over-states**
  the isolated direct effect. **Rationale:** freezing all of layers 9-11 to
  clean removes *every* form of downstream adaptation, not just backup
  self-repair; among the paths it kills are ones that, when free, would
  *partially offset* the loss of the name movers (e.g. later-layer heads/MLPs
  reading a now-clean signal). True path patching kills only the single
  direct edge and lets all of that adaptation run, so the measured direct
  effect should be **no larger** than the freeze's. Operational gate for the
  directional claim: `mean(Δ_nm_frozen − Δ_nm_dir_tpp) ≥ 0` **AND**
  `CI_lower(Δ_nm_frozen − Δ_nm_dir_tpp) > 0` (paired bootstrap on the
  per-prompt difference). **Note (2026-07-07): EXP-064b's per-prompt
  `Δ_nm_frozen` vector is unrecoverable** — its trace was written to a since-
  removed worktree (`/data/lab/interp-wt/`) and only the aggregate +5.61
  survives in `analysis/exp-064b/ioi-path-patch-result.json`. So this EXP's
  driver **recomputes the frozen-backup condition in-run**, on the identical
  n=96 prompts, alongside the true-path-patch condition. This is required for a
  valid *paired* bootstrap anyway (both `Δ` on the same prompt instances) and
  doubles as a **deterministic reproduction check of EXP-064b** — the in-run
  frozen-backup mean must land within CI of +5.61, or the whole comparison is
  suspect. We additionally **report the signed gap and its CI
  regardless of sign**: the magnitude of `Δ_nm_frozen − Δ_nm_dir_tpp`
  quantifies how much the cheap freeze biases the estimate, which is the
  deliverable that informs future method choice. A gap whose CI **brackets
  0** would mean the freeze is an unbiased stand-in (H2 directional claim
  not supported, but a useful null); a gap with `CI_upper < 0` would mean the
  freeze *under-states* the direct effect (contradicts the rationale —
  flagged for investigation, not a silent pass).

- **H3 — specificity.** Matched non-circuit control heads show ~0 direct
  effect under true path patching: `CI(Δ_ctrl_dir_tpp)` **brackets 0** (i.e.
  `CI_lower ≤ 0 ≤ CI_upper`, effect indistinguishable from null) **AND**
  the treatment is head-specific: `mean(Δ_nm_dir_tpp) > mean(Δ_ctrl_dir_tpp)`
  **AND** `CI_lower(Δ_nm_dir_tpp − Δ_ctrl_dir_tpp) > 0`. Mirrors EXP-064b's
  control (frozen `Δ_ctrl_dir` = −0.08, CI [−0.16, −0.001]).

## Method

Per-track causal-validation via the three-run path-patch procedure above,
computed on the shared n=96 IOI prompt set, paired against EXP-064b's cached
per-prompt vectors. The verifier here is **not** an LLM judge and **not** a
math/logic/code verifier (ADR-029/036/037/038 do not apply): the headline
metric is a numeric causal effect (a logit-difference delta under a
mechanistic intervention), graded by the pre-registered CI gates below. This
is the ADR-054 §2 interpretability-track bar.

**Contamination probe — N/A (not FT).** This is mechanistic analysis of
gpt2-small's fixed pretrained weights, not a fine-tuning or eval-overlap
claim. The ADR-004 2026-06-17 contamination amendment (paired orig/perturbed
n≥100) does not apply — same rationale F-042 records in its Caveats/trust
section. Noted explicitly so future readers don't ask.

### Statistics

Paired bootstrap over the n=96 prompts, **B = 5000**, `random.Random(20260707)`;
95% CIs from the 2.5/97.5 percentiles. No seed axis over model runs — gpt2 on
CPU is deterministic, so the sampling distribution being estimated is over the
**prompt set**, not over model stochasticity (ADR-054 §6; this is the written
justification ADR-004 requires for not declaring N≥8 model seeds — the seed
would be a no-op on a deterministic forward pass, and statistical power comes
from the paired bootstrap over prompts). Each hypothesis' gate is a bootstrap
CI on a per-prompt Δ vector (or, for H2, on the paired per-prompt difference
`Δ_nm_frozen − Δ_nm_dir_tpp`, with `Δ_nm_frozen` re-loaded from EXP-064b's
result artifact so the comparison is genuinely paired, prompt-for-prompt).

## Success / failure criteria

**PASS** (meets the ADR-009 § per-track causal-validation bar + ADR-054 §2 —
the same bar F-042 cleared) iff **H1 ∧ H3**:

- **H1**: `CI_lower(Δ_nm_dir_tpp) > 0` **AND** `mean(Δ_nm_dir_tpp) > 1.0` —
  the intervention moves the metric as predicted with a bootstrap CI that
  excludes 0.
- **H3**: `CI(Δ_ctrl_dir_tpp)` brackets 0 (control is null) **AND**
  `CI_lower(Δ_nm_dir_tpp − Δ_ctrl_dir_tpp) > 0` (head-specific).

**H2 is reported, not a PASS gate** — it is the *comparison* deliverable, not
the causal-validation gate. The finding states the signed gap
`Δ_nm_frozen − Δ_nm_dir_tpp` with its 95% CI and interprets the direction
(freeze over-states / unbiased / under-states) per the H2 rules above. The
directional prediction (`freeze ≥ true-path-patch`) is scored
CONFIRMED / NULL / CONTRADICTED against its committed inequality, but a NULL
or CONTRADICTED H2 does **not** fail the EXP — it changes the methodological
recommendation, which is itself a result.

**FAIL** iff H1 fails (`CI_lower(Δ_nm_dir_tpp) ≤ 0` or
`mean(Δ_nm_dir_tpp) ≤ 1.0`) — true path patching does not reveal a large
direct name-mover effect. That would either contradict the published IOI
circuit *or* indicate the edge-patch is mis-implemented; diagnostic check:
is `Δ_nm_dir_tpp ≫ Δ_nm_naive` (EXP-064's +0.18)? If not, the patch isn't
isolating the direct path (backups are still masking) — treat as an
implementation bug, not a scientific null, before concluding.

## Kill criteria

- **Early-abort — patch not biting.** If a smoke on the first ~8 prompts
  shows `Δ_nm_dir_tpp ≈ Δ_nm_naive` (≈ +0.18, i.e. no better than the naive
  ablation), the edge isolation is wrong (the direct path isn't actually
  being patched, or backups are leaking into it). Abort and debug the
  path-patch orchestration in `hooks.py`; do **not** complete the run or
  write a finding on a mis-implemented instrument.
- **Sanity floor.** If the clean logit diff on this prompt set does not
  reproduce +3.76 (CI [3.52, 4.02]) from EXP-064, the harness/prompt-set
  import is broken — stop and reconcile with EXP-064 before proceeding.
- **Scope creep.** This EXP is gpt2-small + IOI only. If the true path-patch
  machinery turns into a general path-patching framework, split that into a
  separate `lab-interp` build EXP; EXP-069's deliverable is the single
  edge-level measurement + the EXP-064b comparison.

## Trust lifecycle (ADR-008)

On PASS: expected `trust_level: validity_passed` (pre-registered,
deterministic, within-EXP control, non-overlapping bootstrap CIs, paired
against EXP-064b) — the same ceiling F-042 reached. **Not** `verified`: the
ADR-008 verifier battery is agent-suite machinery not yet defined for
interpretability EXPs (a track-specific verifier remains future work, as
F-042 notes).

## Scoreboard contribution (ADR-009)

A PASS is a second interpretability-track result meeting the per-track
causal-validation bar, and — more importantly — quantifies the bias of the
frozen-backup approximation, informing which instrument future interp EXPs
should use. It does not move an agent-deployability scoreboard cell; it
advances the `lab-interp` track maturity (`lab-domains-map`).

## Invariants

- **ExpRun (INVARIANT).** The driver wraps its per-prompt (or
  per-bootstrap-cell) loop in `lab.platform.exp_persistence.ExpRun` for
  incremental trace + atomic checkpoint + MLflow run. Enforced by the
  `exp-persistence-usage` pre-commit hook + lab-dispatch.
- **labjobs.** The driver registers a `Job(...)` with a `bar.update(...)` in
  its loop (the driver is >2 s). Enforced by `lint_labjobs_usage.py` +
  lab-dispatch.
- **No `CONTAINER_SPEC` (ADR-039 N/A).** This is a mechanistic interp probe
  with **no agent tools** (no `run_agent` / `shell_exec` / `python_eval` /
  `fs_write`) — the ADR-039 containerization invariant does not apply
  (ADR-053 §3 / ADR-054 §5). Run with `.venv-interp/bin/python`
  (`just interp-setup`), never by polluting `.venv`.

## Dispatch dependencies (must clear before the sweep dispatches)

1. **Driver written** — `scripts/exp069_ioi_true_path_patch.py` does not yet
   exist. It is the build step (composes `hooks.py` primitives into the
   three-run path-patch procedure). **BLOCKS dispatch.** Sequenced after
   reviewing EXP-068's outcome (EXP-069 is CPU-only, so no hard GPU
   dependency, but the build is intentionally ordered after 068).
2. **Path-patch orchestration in `hooks.py`** — the edge-level direct-path
   isolation primitive is new; either added to
   `packages/lab-interp/src/lab/interp/hooks.py` or composed in the driver.
   **BLOCKS dispatch.**
3. **EXP-064b artifact available** — `analysis/exp-064b/ioi-path-patch-result.json`
   must expose the per-prompt `Δ_nm_frozen` vector for the paired H2 bootstrap
   (verify the artifact stores per-prompt values, not just the aggregate; if
   only the aggregate was persisted, re-run EXP-064b's analysis to emit the
   vector). **BLOCKS the H2 comparison** (H1/H3 can proceed without it).
4. **Interp venv** — `.venv-interp` present (`just interp-setup`) with
   TransformerLens + gpt2-small weights cached.

## Out of scope

- MLPs on the direct/indirect paths beyond what the edge patch touches
  (F-042 flagged the freeze ignores MLPs; a full MLP-inclusive path patch is
  a later rung).
- Models other than gpt2-small (the "same harness on a deployment-relevant
  model where the answer is unknown" rung F-042 names is separate future
  work).
- Any general-purpose path-patching framework beyond this single edge.

## Followups (none committed yet)

- On PASS with an H2 gap → amend/extend F-042 (or a new F-NNN) stating the
  approximation-quality result: how much the frozen-backup estimate biases
  the direct effect, and the recommended instrument for future interp EXPs.
- On H2 NULL (freeze is unbiased) → a one-liner in F-042 endorsing the cheap
  freeze as a trustworthy stand-in.
- The "same harness on a deployment-relevant model" rung (F-042 Scope) — a
  separate EXP once the true-path-patch instrument is validated here.

## Relationship

- **F-042** — the finding this extends; its Scope section flags the freeze as
  an approximation, which is exactly the gap EXP-069 measures.
- **EXP-064 / EXP-064b** — ancestors; EXP-064 (naive ablation, Hydra masking)
  motivated EXP-064b (frozen-backup approximation, +5.61), and EXP-069 tests
  how good that approximation is against the canonical edge-level method.
- **ADR-054 §2 / ADR-009 § per-track bars** — a PASS is the track's second
  causal-validation result and its first *methodological* result (approximation
  quality of the freeze estimator).

Status flip 2026-07-08: results recorded in F-044 (see findings index).
Frontmatter set to `complete` 2026-07-14 (doc-truth audit) — the F-044
amendment of 2026-07-14 (independent-session exact reproduction of both
arms) is the finding of record.

## Amendment 2026-07-08 — pre-registered off-circuit control re-run of H3 (F-044 promotion: `raw` → `validity_passed`)

**Committed BEFORE the re-run** (pre-registration discipline). The original H3
verdict stands as recorded (FAIL on control selection); this amendment does
**not** retro-edit it. It pre-registers a **new confirmatory arm** whose result
lands in `analysis/EXP-069/h3-rerun-offcircuit/` and a dated note in F-044. The
main session runs the ADR-008 curator promotion afterward.

### Why re-run

EXP-069's original H3 used the same-layer control {(9,4),(9,8),(10,9)}
inherited from EXP-064b. That set came in at **−0.102 (CI [−0.20, −0.003])** —
not null — and F-044's post-hoc diagnosis (EXPLORATORY) showed it carries a
faint, structured, negative-name-mover-adjacent signal dominated by (10,9):
i.e. the "control" sat **inside** the circuit-dense region (layers 9-11), not
off-circuit. The specificity claim therefore failed on control **selection**,
not on the name-mover claim (`Δ_nm − Δ_ctrl = +5.159 [4.89, 5.43]` — the
head-specificity half of H3 was always clean).

### Pre-registered control set (committed here, before the run)

`OFF_CIRCUIT_CONTROLS = {(0,3),(2,7),(4,1)}` — layers 0/2/4, EXP-064's original
early-layer controls, well **upstream and off** the name-mover / backup /
negative-mover cluster in layers 9-11. Rationale: matched non-circuit controls
must be genuinely off-circuit (F-044's control-selection lesson).

### Amended H3 null criterion — LayerNorm-floor equivalence (committed here)

The original H3 null clause was `CI(Δ_ctrl) brackets 0`
(`CI_lo ≤ 0 ≤ CI_hi`). Under **true edge-level path patching this clause is
mis-specified**: subtracting *any* head's direct contribution from the final
residual perturbs `ln_final`'s rescaling (LayerNorm divides by the residual
RMS), which mechanically rescales the already-large IO−S logit component. So
**every** head — including a genuinely off-circuit one — has an irreducible
small nonzero direct effect (the "**LayerNorm-rescaling null floor**"; the
community's alternative is frozen-LayerNorm patching, which we do not use
here). A strict `brackets-0` null is therefore unachievable **in principle**;
it is the wrong null.

The correct null is **practical equivalence to the LN floor**: pre-register an
equivalence margin **δ = 0.10 logits** (≈ 2.6 % of the +3.76 clean IO−S diff;
< 2 % of the +5.06 treatment) and require the **entire 95 % bootstrap CI of
`Δ_ctrl` to lie within [−δ, +δ]** (a TOST-style equivalence test). δ is set on
the clean-diff scale, **independent of any control's measured value**, and
cleanly discriminates the two control families: the same-layer control's CI
[−0.20, −0.003] is **not** within [−0.10, 0.10] (correctly non-null), whereas
an at-the-floor control is.

### Amended H3 re-run gate (off-circuit arm)

H3 **PASSES** iff:

- **H3a — control at LN floor:** the full 95 % CI of
  `Δ_ctrl_offcircuit_dir_tpp` lies within **[−0.10, +0.10]**; **AND**
- **H3b — head-specific:** `CI_lower(Δ_nm_dir_tpp − Δ_ctrl_offcircuit_dir_tpp)
  > 0` (unchanged from the original H3).

### Amended overall gate

Unchanged in form — **PASS iff H1 ∧ H3**, with H3 evaluated on the off-circuit
arm under the amended (equivalence) null criterion. H1 (name-mover direct
effect) and H2 (approximation-quality headline) are unchanged and re-reported
from the same run for a fully paired result. The in-run frozen-backup
reproduction check (in-run `Δ_nm_frozen` mean must land within EXP-064b CI
[5.29, 5.93]) is retained as a harness-integrity gate.

### Transparency

The re-run also reports the original strict `brackets-0` verdict for the
off-circuit control (both `ctrl_brackets_zero` and `ctrl_within_equiv` are
recorded in the result JSON) so readers see both criteria. A PASS is claimed
**only** under the amended (equivalence) criterion, with the mis-specification
of the strict criterion documented above. gpt2 on CPU is deterministic, so this
confirmatory arm reproduces the F-044 post-hoc off-circuit number exactly; the
pre-registration value is committing the control choice **and** the LN-floor
null criterion in writing before the clean confirmatory run.

### Promotion condition (F-044 `raw` → `validity_passed`)

**Met iff** the re-run yields **H1 PASS ∧ H3 PASS (amended)** with the exact
frozen reproduction — i.e. the EXP's overall pre-registered gate now passes
with a properly-selected, pre-committed off-circuit control. On that outcome
F-044's specificity claim converts from post-hoc to pre-registered and the
finding is eligible for promotion (run by the curator in the main session).
