---
doc_id: f-066-exp-074-toolcall-ft-diffuse-not-localized
title: >-
  F-066: EXP-074 — the qwen3-4b tool-call SFT is NOT localized but IS
  behaviorally tool-specific. The base→FT shift is diffuse across depth
  (loc_frac 0.470, CI [0.459, 0.480], top quarter of layers carries under
  half the effect), MLP-weighted (mlp_share 0.632), highly stable across seeds
  (Spearman ρ 0.960, CI [0.953, 0.967]), and — under the amended behavioral Δp
  gate — tool-specific (H4 PASSES: dp_nontool ≈ 1.5e-10 ≪ 1e-6). The prior
  "not tool-specific" reading is RETRACTED: it rested on a raw cross-model
  logit gap the re-run confirms is a per-model scale artifact. A real,
  interpretable NEGATIVE result on localization — overall verdict FAIL /
  DIFFUSE-NULL, not an instrument crash.
zone: lab
kind: finding
status: active
owner: m
created: '2026-07-20'
last_updated: '2026-07-23'
last_verified: '2026-07-23'
trust_level: raw
importance: 7
confidence: medium
experiment_slug: EXP-074
run_ids:
- da7e4caffbff
- 1e63eb22290c
tags:
- lab
- finding
- interpretability
- mechanistic
- activation-patching
- model-diffing
- fine-tuning
- tool-calling
- qwen3
- negative-result
- diffuse
- l1-local
- adr-004
- adr-008
- adr-009
- adr-035
- adr-054
- exp-074
depends_on:
- kind: doc
  target: exp-074-toolcall-ft-mech-diff
- kind: doc
  target: f-042-ioi-name-mover-causal-validation
- kind: doc
  target: f-044-ioi-true-path-patch-freeze-bias
- kind: doc
  target: adr-054-interpretability-track-mechanistic-method
- kind: doc
  target: adr-053-scope-expansion-ai-ml-research-lab
- kind: doc
  target: adr-009-scoreboard-objective
- kind: doc
  target: adr-008-result-trust-lifecycle
- kind: doc
  target: adr-004-reliability-discipline
- kind: doc
  target: adr-035-open-source-cloud-driven-agents
- kind: code
  target: scripts/exp074_toolcall_ft_mech_diff.py
- kind: code
  target: packages/lab-interp/src/lab/interp/hooks.py
- kind: code
  target: packages/lab-interp/src/lab/interp/probes.py
- kind: artifact
  target: analysis/EXP-074/mech-diff-result.json
- kind: artifact
  target: analysis/EXP-074/trace-1e63eb22290c.jsonl
- kind: artifact
  target: analysis/EXP-074/trace-da7e4caffbff.jsonl
---

# F-066: EXP-074 — the tool-call SFT is diffuse across depth (not a graftable band) but behaviorally tool-specific

trust_level: **raw** (held; see §Correction & promotion history) — the named
blocker to `validity_passed` (close H4 under the amended behavioral Δp gate) is
now **CLOSED** by the 2026-07-23 re-run: H4 PASSES (dp_nontool ≈ 1.5e-10 ≪ the
1e-6 margin), so the change **is** behaviorally tool-specific and the EXP's own
pre-registered `validity_passed` condition — **a clean diffuse NULL with H3 ∧ H4
both sound** (`docs/exp/EXP-074-toolcall-ft-mech-diff.md`, §"Trust lifecycle
(ADR-008)") — is now literally met. The finding is nonetheless **held at `raw`**
because its *core* claim (H1 "diffuse across depth") still rests on **raw,
unmatched cross-model logits** — the exact per-model logit-scale artifact class
this re-run just confirmed falsified the H4 raw metric (amendment item 1,
scale-matching H1/H2, is NOT implemented). Promoting the diffuse headline while
its basis carries an unaudited instance of a just-confirmed artifact would be
incoherent, and two same-day trust reversals on sibling findings counsel
caution. This downgrades the blocker list from four items to a **single named
blocker** (H1/H2 basis). ADR-008 (`docs/adr/ADR-008-result-trust-lifecycle.md`).
See §Caveats and §Correction & promotion history.

Date: 2026-07-23 (re-run; original 2026-07-20)

Source: EXP-074, pre-registered at commit
`4a52231b06b7193266e5c92eca370f8f5df75086`; the amended behavioral Δp gate was
implemented at commit `0523b799`. **Authoritative run = the 2026-07-23 re-run**
(full pre-reg grid): captured 2026-07-23T02:25:30Z, ExpRun `1e63eb22290c`, git
`af38eabc` (tree dirty at capture — unrelated in-flight diffusion work), env-lock
SHA-256 `ebe63324…9ec4c3e`, wall 7979 s (~2.2 h), disk-spill fix held (no OOM),
N=8 seeds, n_pairs_used=249, target tokens `t_tc=151657` / `t_nl=785`. Primary
evidence is the on-disk artifact `analysis/EXP-074/mech-diff-result.json` plus
the per-cell trace `analysis/EXP-074/trace-1e63eb22290c.jsonl`; see §Evidence on
the MLflow linkage. The original run (`da7e4caffbff`, 2026-07-20, loc_frac 0.470)
returned the **same diffuse H1 verdict**, so the localization NULL is now
reproduced across two independent full-grid runs.

## TL;DR

Cross-model activation patching of base **qwen3-4b** against its tool-call SFT
(`qwen3-4b-ft-toolcall`, merged fp16) over the full 36-layer × 3-component grid,
N=8 prompt-resample seeds, finds that the fine-tune installed a change that is
**diffuse across depth but behaviorally confined to tool-requiring prompts**.
The top quarter of layers carries only **loc_frac = 0.470** (CI [0.459, 0.480])
of the recoverable base→FT effect — under half, far from the pre-registered
≥0.80/≥0.60 bar — so localization **H1 FAILS** (diffuse); the effect is
**MLP-weighted** (mlp_share **0.632**, H2 CONFIRMED) and **highly stable across
seeds** (sufficiency/necessity Spearman ρ **0.960**, CI [0.953, 0.967], H3
PASSES), so it is a real mechanism, not noise. Under the amended behavioral gate
the specificity control now **PASSES**: the FT changes the tool-call-token
*probability* on matched non-tool prompts by essentially zero (**dp_nontool =
1.5e-10**, CI [1.3e-10, 1.8e-10] ≪ the 1e-6 margin, **H4 PASS**), so the change
**is tool-specific**. The prior "not tool-specific" reading is **RETRACTED**: it
rested on the raw cross-model logit gap (gap_nontool CI hi **6.76**), which the
re-run confirms is a per-model logit-*scale* artifact (a huge raw gap with zero
behavioral effect) — exactly the confound the 2026-07-14 amendment flagged.
Overall verdict **FAIL**, outcome **DIFFUSE-NULL** — meaning the *localization*
hypothesis (H1) failed, **not** that the effect leaks onto non-tool prompts. The
honest headline: a real, interpretable negative result on localization — the SFT
installed a *diffuse-across-layers, MLP-weighted, cross-seed-stable, and
behaviorally tool-confined* mechanism.

## Evidence

| Hypothesis | statistic | pre-reg bar | result (mean, 95% CI) | verdict |
|---|---|---|---|---|
| **H1** localization (headline) | `loc_frac` (top-9/36 layers' share of recovery mass) | mean ≥0.80 AND CI-lo ≥0.60 | **0.470** [0.459, 0.480] | **FAIL** — diffuse |
| **H2** component attribution | `mlp_share` | mean ≥0.55 (reported, not gated) | **0.632** [0.623, 0.640] | **CONFIRMED** — MLP-weighted |
| **H3** suf/nec consistency (instrument guard) | Spearman ρ(r^suf, r^nec) | mean ≥0.5 AND CI-lo >0 | **0.960** [0.953, 0.967] | **PASS** — instrument sound, pattern stable |
| **H4** specificity control — **gated on `dp`** | TOST behavioral `dp_nontool` (tool-call-token Δprobability on non-tool prompts), margin **1e-6** | whole CI within [−1e-6, +1e-6] | **1.54e-10** [1.33e-10, 1.76e-10] | **PASS** — tool-specific (Δp ≈ 0) |
| H4 raw-logit continuity (reported, **NOT** gated) | TOST `gap_nontool` (raw cross-model logit gap), margin 0.10 | (continuity only) | CI [4.06, **6.76**], `gap_nontool_pass=False` | **artifact** — confirms the per-model scale confound |

Overall verdict **FAIL** (gate = H1 ∧ H3 ∧ H4; fails on **H1 only** — H3 ∧ H4
now both PASS), outcome **DIFFUSE-NULL**
(`analysis/EXP-074/mech-diff-result.json`, `h4_specificity.gated_on = "dp"`,
`dp_pass = true`, `pass = true`). The raw-logit `gap_nontool` is still reported
alongside (`gap_nontool_pass = false`) precisely to document that the huge raw
gap coincides with a ~zero behavioral effect — i.e. it **is** the diagnosed
scale artifact, not a real broad-SFT effect. All statistics are seed-level: each
of the 8 seeds (independent stratified 96-pair draws) yields one value; the CI is
the bootstrap over the 8 replicates. Per-seed spread is tight and one-sided —
loc_frac ∈ [0.443, 0.494] (never approaches 0.80), ρ ∈ [0.941, 0.973],
`dp_nontool` ∈ [1.1e-10, 2.0e-10] on every seed (all ≪ 1e-6, so every seed passes
H4), while the raw `gap_nontool` CI-hi ∈ [6.14, 7.70] on every seed — so no seed
rescues H1, and no seed's raw gap is anything but the scale artifact.

**MLflow linkage.** ExpRun writes to MLflow, but the result JSON carries only
the ExpRun id `1e63eb22290c` (re-run; original `da7e4caffbff`) and no resolvable
MLflow run id, and the run was captured with a dirty tree (`git_dirty: true`).
Per the importance-≥7 evidence rule this finding therefore cites the **on-disk
`mech-diff-result.json` + `trace-1e63eb22290c.jsonl` + ExpRun id** as the
evidence link, and does **not** invent an MLflow id. If a resolvable MLflow run
is later confirmed, add it to `run_ids` and re-verify.

## Background

The lab fine-tuned qwen3-4b for tool-calling (QLoRA on FT-TOOLCALL-001; EXP-037
recipe). On a tool-requiring prompt the FT emits a structured tool call where the
base answers in natural language. EXP-074 asked **where in the network** that
change was installed, via cross-model activation patching (the instrument
F-042/F-044 validated on gpt2-small IOI), and pre-registered that the shift would
be carried by a compact band of layers (H1), reported which component carries it
(H2), guarded the measurement with a sufficiency/necessity rank-consistency check
(H3), and controlled specificity on matched non-tool prompts (H4). The metric is
a per-prompt tool-call logit difference at the first assistant-generation
position; the localization statistic is the concentration of single-site recovery
mass across depth. This is the interpretability track's **first application on a
deployment-relevant model the lab fine-tuned itself** — the rung F-042's Scope
named as future work (same harness, answer unknown).

## Interpretation

1. **The tool-call SFT is diffuse across depth, not graftable at layer
   granularity.** loc_frac 0.470 means the top 9 of 36 layers carry under half of
   the recoverable effect; the mass is spread broadly (the pre-reg's diffuse
   competitor is ~0.25, the localized bar ≥0.80). There is no compact band a
   future merge/graft/ablation study could target at layer resolution. This is
   the pre-registered **NULL / diffuse** outcome for H1 — a legitimate,
   publishable result, explicitly distinguished in the pre-reg from an instrument
   failure.
2. **The effect is real and stable, not measurement noise.** H3 ρ=0.960 says the
   layers that *install* the behavior (sufficiency FT→base) and those whose
   removal *destroys* it (necessity base→FT) agree in rank across all 36 layers,
   consistently across all 8 seeds — the instrument is sound and the diffuse
   pattern is reproducible. The seed axis (which tool prompts were drawn) barely
   moves any statistic. So "diffuse" here is a measured property of the FT, not a
   failure to measure.
3. **The change is MLP-weighted.** mlp_share 0.632 (H2 CONFIRMED) — most of the
   effect flows through MLP components rather than attention routing, consistent
   with SFT installing feature/lookup edits distributed across depth rather than a
   re-routing of attention into a few heads.
4. **The change IS behaviorally tool-specific (H4 now PASSES — prior reading
   retracted).** Under the amended gate, the FT changes the tool-call-token
   *probability* on matched non-tool prompts by essentially zero: `dp_nontool =
   1.54e-10`, CI [1.33e-10, 1.76e-10], four orders of magnitude inside the 1e-6
   equivalence margin (`dp_pass = true`, `gated_on = "dp"`). So the fine-tune's
   effect is **confined to tool-requiring contexts** — it does not reshape
   general next-token behavior. The **prior finding's "not tool-specific" claim
   is RETRACTED.** That claim rested on the raw cross-model logit `gap_nontool`
   (CI hi 6.76), which the 2026-07-14 amendment had flagged as confounded by a
   per-model ~1.4× logit-scale difference (base runs hotter than FT). The re-run
   reports both metrics side by side, and the pairing is decisive: a **huge raw
   logit gap coincides with a ~zero behavioral Δp**. A real broad-SFT effect
   would move the tool-call probability; this one does not. The raw gap is
   therefore **confirmed to be the scale artifact**, not evidence of broad
   reshaping — closing the amendment's item 2 and the finding's single
   most-important open question.

Together: the honest headline is a **real, interpretable negative result on
localization** — the SFT installed a change that is diffuse across depth,
MLP-weighted, cross-seed-stable, and **behaviorally tool-confined**. The
`FAIL` / `DIFFUSE-NULL` verdict means the *localization* hypothesis (H1) failed,
not that the effect leaks onto non-tool prompts. It refutes the pre-registered
localization hypothesis rather than crashing the instrument. **Caveat on the
core claim:** H1's "diffuse" verdict still uses raw, unmatched cross-model
logits — the same artifact class just confirmed for the H4 raw gap — so its
*magnitude/concentration* carries a residual scale caveat pending amendment item
1 (see §Caveats). loc_frac is a within-metric concentration ratio and the
diffuse verdict reproduced across two runs, which bounds but does not eliminate
that risk.

## What this means for the lab

- **Track methodology data point (ADR-054 / `lab-domains-map`).** The
  frozen/patched-activation instrument that validated on gpt2-small IOI
  (F-042/F-044) **transfers** to a 36-layer instruction-tuned model the lab
  trained: H3 ρ=0.960 shows the sufficiency/necessity guard behaves and the
  measurement is coherent at 4B. The answer it returns — diffuse, not localized —
  is the informative part.
- **Negative signal for the merge/graft track.** A future FT-graft or targeted
  ablation of the tool-call behavior does **not** get a compact layer target from
  this checkpoint; the effect is not concentrated. Head/neuron-level or
  feature-level attribution (out of EXP-074's scope) would be the next resolution
  to try before assuming graftability.
- **Tier (ADR-035): L1 / local.** Both subjects are local qwen3-4b checkpoints on
  the 3080 Ti; the cohort *is* L1, so there is no cross-tier deployability claim
  to guard. This is a mechanistic diagnostic, not a capability or deployability
  claim, and does not move an agent-deployability scoreboard cell (ADR-009); it
  advances `lab-interp` track maturity only.

## Caveats / trust

- **`trust_level: raw` (held).** Two of the four original blockers are now
  **RESOLVED** by the 2026-07-23 re-run; a single named blocker remains.
  - **RESOLVED — off the pre-reg's clean-outcome taxonomy.** The EXP reserved
    `validity_passed` for a PASS or a *clean diffuse NULL with H3 ∧ H4 both
    sound*. With H4 now PASSING, this is exactly that clean diffuse NULL
    (H1 diffuse, H3 sound, H4 sound), so it is now **on** the taxonomy.
  - **RESOLVED — H4 statistic contested.** The behavioral Δp gate (amendment
    item 2) was implemented (commit `0523b799`) and run: `dp_nontool = 1.5e-10`,
    `dp_pass = true`. "Tool-specific" is now certified; the raw `gap_nontool` is
    confirmed to be the scale artifact rather than a real broad-SFT effect.
  - **OPEN (the single named blocker) — H1/H2 basis: raw, unmatched cross-model
    logits (amendment item 1, NOT implemented).** The localization statistic
    (loc_frac) and component attribution (mlp_share) are still computed on raw
    cross-model logit differences without the per-model scale-matching the
    2026-07-14 amendment prescribed — the *same* artifact class this re-run just
    confirmed falsified the H4 raw gap. Because H1 "diffuse" is the finding's
    **core claim**, promoting it to `validity_passed` while its basis carries an
    unaudited instance of a just-confirmed artifact would be incoherent. This is
    a bounded risk, not an established error: loc_frac is a within-metric
    concentration *ratio* (a uniform per-model scale cancels), and the diffuse
    verdict reproduced across two full-grid runs (`da7e4caffbff` → `1e63eb22290c`,
    loc_frac 0.470 both times) — but a *depth-dependent* scale drift (the reason
    folded-LN matters) is not ruled out. Closing this is the gate to
    `validity_passed`; it is a **reliability-rung / basis** concern isolated to
    H1/H2, and does not touch the now-certified H4 or the H3 instrument guard.
  - **Residual — basis deviation + no fully independent review.** The run still
    loads the FT as merged **fp16 with `no_processing`** (unfolded residual
    basis), not the registered bf16/folded-LayerNorm TL path; the within-basis
    argument stands but has not had independent analysis review. The 2026-07-23
    run is a second full-grid **reproduction** of the diffuse verdict, but by the
    same author/instrument with a dirty capture tree (`git_dirty: true`) — it is
    a reproduction, not an independent re-analysis.
- **Contamination probe: N/A.** This is a mechanistic interp measurement
  (activation-patch localization over two fixed local checkpoints), not a
  capability eval over a suite that could overlap the training mix, so the ADR-004
  2026-06-17 contamination amendment (paired orig/perturbed n≥100) does not apply
  — matching the EXP's own §Method declaration. A *distinct* control is present:
  the 96 prompt templates are held out from `train_mix.jsonl` (memorization guard,
  not a benchmark-overlap guard).
- **Verifier stack: N/A (ADR-029/036/037/038).** The metric is a numeric causal
  effect graded by the pre-registered CI gates, not a Lean/Z3/SymPy/Hypothesis
  verdict, so no verifier-tier scoreboard mapping applies.
- **Scope.** qwen3-4b base vs the single merged **SFT** checkpoint only (not the
  DoRA arm of EXP-037 or the GRPO of EXP-049); resid/attn/mlp layer-level patching
  only (no head- or neuron-level attribution).

## Followups (none committed yet)

- **[DONE — 2026-07-23 re-run] Close H4 under the amended gate.** Re-read
  specificity via the behavioral tool-call-probability delta (|Δp| ≤ 1e-6);
  result `dp_nontool = 1.5e-10`, `dp_pass = true` → **H4 PASSES**, "not
  tool-specific" retracted. See §Correction & promotion history.
- **[GATE to `validity_passed`] Scale-match H1/H2 (amendment item 1).** Recompute
  loc_frac / mlp_share on per-model scale-matched cross-model logits (or verify
  the concentration ratio is invariant to the per-model scale), to remove the
  residual scale caveat on the core "diffuse" claim. This is now the **single
  named blocker** to promotion.
- **Head/neuron-level attribution** within the (diffuse) distribution, to test
  whether a finer resolution recovers any graftable structure the layer grid
  misses.
- **Basis-deviation confirmation.** Independently verify H1/H3 are stable under
  the registered bf16/folded-LN path (or accept the within-basis argument on
  review).
- **Method-transfer note for `lab-domains-map`:** record that the IOI
  instrument transfers to a 36-layer lab-fine-tuned model and returns a coherent
  (diffuse) answer.

## Correction & promotion history

- **2026-07-20 — original result (`da7e4caffbff`), trust `raw`.** Reported H1
  diffuse (loc_frac 0.470), H2 MLP-weighted, H3 stable, and **H4 FAIL → "not
  tool-specific"** on the raw-logit `gap_nontool`. Four blockers to
  `validity_passed`: off-taxonomy mix, contested H4 statistic, basis deviation,
  no independent re-run.
- **2026-07-14 amendment (pre-result).** Flagged the raw `gap_nontool` as
  confounded by a per-model ~1.4× logit-scale difference. Item 1: scale-match the
  H1/H2 cross-model logits. Item 2: move the *gated* H4 to a behavioral
  tool-call-probability delta (|Δp| ≤ 1e-6), keeping the raw gap as a reported
  continuity statistic only.
- **2026-07-23 — re-run (`1e63eb22290c`), amendment item 2 closed.** The Δp gate
  was implemented (commit `0523b799`) and the full pre-reg grid re-run (wall
  7979 s, disk-spill fix held, no OOM). Result: **H4 PASSES** (`dp_nontool =
  1.54e-10`, CI [1.33e-10, 1.76e-10] ≪ 1e-6, `gated_on = "dp"`, `dp_pass =
  true`). The **"not tool-specific" claim is RETRACTED**: the raw `gap_nontool`
  (CI hi 6.76, `gap_nontool_pass = false`) is now **confirmed a scale artifact** —
  a huge raw gap with a ~zero behavioral effect. H1 diffuse (loc_frac 0.470) and
  H3 stable (ρ 0.960) **reproduced**. Overall `FAIL` / `DIFFUSE-NULL` (fails on
  H1 only).
- **2026-07-23 — trust decision: HELD at `raw`.** The EXP's pre-registered
  `validity_passed` condition (clean diffuse NULL with H3 ∧ H4 sound) is now
  literally met and the named H4 blocker is closed, which *supports* promotion.
  Promotion is nonetheless **withheld** because the core "diffuse" (H1) claim
  still rests on raw, unmatched cross-model logits (amendment item 1 not
  implemented) — the exact artifact class this same re-run just confirmed
  falsified the H4 raw gap. Promoting the headline over an unaudited instance of
  a just-confirmed artifact would be incoherent, and two same-day trust reversals
  on sibling findings counsel caution. The blocker list is thereby reduced from
  four items to **one named blocker** (H1/H2 basis, a reliability-rung concern),
  whose closure is the next step to `validity_passed`.

## Relationship

- **EXP-037** — the FT recipe (FT-TOOLCALL-001 mix) that produced the merged SFT
  checkpoint diffed here.
- **EXP-064 / EXP-064b / EXP-069 → F-042 / F-044** — the IOI cluster that
  validated the activation-patching instrument on gpt2-small; F-066 is its first
  application to a deployment-relevant, lab-fine-tuned model.
- **ADR-054 §2 / ADR-009 § per-track bars** — a clean diffuse result advances the
  track; with H4 now certified this is the pre-reg's clean diffuse NULL and sits
  **one basis review (H1/H2 scale-match) short** of the `validity_passed` bar
  those tracks use (see Caveats).
