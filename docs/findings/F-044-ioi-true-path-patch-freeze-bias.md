---
doc_id: f-044-ioi-true-path-patch-freeze-bias
title: 'F-044: True edge-level path patching confirms the gpt2-small name-mover direct effect (+5.06, CI [4.78, 5.34]) and quantifies the EXP-064b frozen-backup approximation bias — the global freeze over-states the isolated direct effect by +0.55 logits (~10%, CI [0.47, 0.63]). Extends F-042; the original PASS gate (H1 ∧ H3) FAILED on H3 (control-selection lesson), then closed 2026-07-08 by a pre-registered off-circuit H3 re-run (amended gate PASS)'
zone: lab
kind: finding
status: active
owner: m
created: '2026-07-07'
last_updated: '2026-07-14'
last_verified: '2026-07-14'
trust_level: validity_passed
importance: 6
tags:
- lab
- finding
- interpretability
- mechanistic
- ioi
- gpt2
- path-patching
- edge-patching
- true-path-patch
- approximation-bias
- control-selection
- negative-name-mover
- adr-054
- adr-009
- adr-004
- adr-008
- exp-069
- exp-064b
- f-042
depends_on:
- kind: doc
  target: f-042-ioi-name-mover-causal-validation
- kind: doc
  target: exp-069-ioi-name-mover-true-path-patch
- kind: doc
  target: exp-064b-ioi-name-mover-path-patch
- kind: doc
  target: exp-064-ioi-name-mover-causal-repro
- kind: doc
  target: adr-054-interpretability-track-mechanistic-method
- kind: doc
  target: adr-004-reliability-discipline
- kind: doc
  target: adr-008-result-trust-lifecycle
- kind: doc
  target: adr-009-scoreboard-objective
- kind: doc
  target: lab-domains-map
- kind: code
  target: scripts/exp069_ioi_true_path_patch.py
- kind: code
  target: packages/lab-interp/src/lab/interp/hooks.py
- kind: artifact
  target: analysis/EXP-069/true-path-patch-result.json
- kind: artifact
  target: analysis/EXP-069/posthoc/
- kind: artifact
  target: analysis/EXP-069/h3-rerun-offcircuit/true-path-patch-result.json
---

## TL;DR

**True edge-level path patching** (Wang et al. 2022; Goldowsky-Dill et al.
2023) of the gpt2-small name movers {(9,9),(9,6),(10,0)} — isolate *only*
the name-mover→logits direct path, leave every other path clean, let the
network run naturally — measures a direct effect on the IO−S logit diff of
**+5.057 (95% bootstrap CI [4.78, 5.34])**. This confirms F-042's causal
name-mover claim on the more precise instrument (H1 PASS), ≫ the naive
zero-ablation +0.18 that self-repair masked. **The headline is
methodological (H2 CONFIRMED):** the cheap EXP-064b **frozen-backup
approximation over-states the isolated direct effect by +0.551 logits
(~10%; CI [0.47, 0.63], excludes 0)**, because the global "freeze all of
layers 9-11" removes *all* downstream adaptation, not just backup
self-repair, and so over-attributes to the direct edge. **Honest gate
status:** the pre-registered PASS gate was `H1 ∧ H3` and it **FAILED on H3**
— the pre-committed same-layer control {(9,4),(9,8),(10,9)} came in at
−0.102 (CI [−0.20, −0.003]), *not* null. Post-hoc diagnosis (EXPLORATORY,
below) shows this is a **control-selection** problem, not a failure of the
name-mover claim: off-circuit early-layer controls are at the LN null floor
(+0.017), and the same-layer controls carry a faint, structured,
negative-mover-adjacent signal dominated by (10,9). **The H3 gap was closed
2026-07-08** by a pre-registered off-circuit re-run (amended gate PASS — see
Update below), grounding the `raw → validity_passed` promotion. Extends
**F-042**.

## Pre-registration gate status (report plainly — do not spin)

EXP-069's committed PASS gate was **H1 ∧ H3**. **Overall verdict: FAIL**,
because **H3 failed**. This finding leads with H2 (pre-registered as
*reported, not gated*) and H1 (passed its own committed gate); the H3
failure is reported as an instructive control-selection lesson, and its
root-cause diagnosis is labeled EXPLORATORY / `raw` — it did **not** change
the pre-registered verdict.

| hypothesis | committed as | result | CI | verdict |
|---|---|---|---|---|
| **H1** direct effect exists & large | PASS gate (`CI_lo>0 ∧ mean>1.0`) | **+5.057** | [4.78, 5.34] | **PASS** |
| **H2** approximation quality (headline) | reported, not gated (`freeze ≥ tpp`) | **gap +0.551** | [0.47, 0.63] | **CONFIRMED** |
| **H3** control null + head-specific | PASS gate (`CI brackets 0 ∧ specificity`) | ctrl **−0.102** | [−0.20, −0.003] | **FAIL** (control not null) |
| overall (`H1 ∧ H3`) | — | — | — | **FAIL** |

Head-specificity itself is intact: `Δ_nm − Δ_ctrl = +5.159, CI [4.89, 5.43]`
(the name-mover effect dwarfs the control by ~50×). H3 failed only on the
"control brackets 0" clause.

## Update 2026-07-08 — pre-registered off-circuit H3 re-run (promotion evidence)

The Follow-up "pre-register off-circuit controls + re-run H3" was executed. The
EXP-069 pre-reg was amended (dated section "Amendment 2026-07-08") to commit,
**before the run**, (a) the off-circuit control triple `{(0,3),(2,7),(4,1)}`
and (b) an amended H3 null criterion — **LayerNorm-floor equivalence** (whole
95% CI within ±0.10 logits), because under true path patching `ln_final`
rescaling gives *every* head an irreducible nonzero floor, so the original
"CI brackets 0" clause is mis-specified. The clean confirmatory re-run
(n=96, B=5000, seed 20260707, gpt2/CPU; deterministic — reproduces the F-044
post-hoc off-circuit number exactly):

| condition | Δ IO−S | CI | verdict |
|---|---|---|---|
| name movers — true path patch (H1) | **+5.057** | [4.78, 5.34] | H1 **PASS** |
| off-circuit control {(0,3),(2,7),(4,1)} (H3a) | **+0.017** | [0.005, 0.029] | within ±0.10 → **null (PASS)**; strict brackets-0 = False |
| head-specificity `Δ_nm − Δ_ctrl` (H3b) | +5.040 | CI_lo 4.75 | **PASS** |
| in-run frozen reproduction | +5.608 | [5.29, 5.93] | `abs_err 0.0000`, within CI |

**Amended gate `H1 ∧ H3` = PASS** (H3 PASS under the pre-registered LN-floor
equivalence criterion; the strict brackets-0 clause remains False because the
off-circuit control sits just above 0 at the LN floor). This meets F-044's
stated `raw → validity_passed` promotion condition — a clean H3 re-run with a
pre-committed off-circuit control clearing the specificity gate. **The ADR-008
curator promotion was executed on this evidence the same day — see
§ Promotion history for the full rationale, including the assessment of the
amended H3 null criterion.**

Artifact: `analysis/EXP-069/h3-rerun-offcircuit/true-path-patch-result.json`
(trace `analysis/EXP-069/h3-rerun-offcircuit/trace-b7ffd429b804.jsonl`),
ExpRun `b7ffd429b804`; pre-reg amendment
`docs/exp/EXP-069-ioi-name-mover-true-path-patch.md` §"Amendment 2026-07-08".

## Amendment 2026-07-14 — independent-session reproduction (both arms re-run, exact)

Both EXP-069 arms were re-run end-to-end in a fresh session on 2026-07-14
(new ExpRun ids, CPU-native), independent of the 07-07/07-08 originals.
gpt2-small on CPU is deterministic, so every headline number reproduced
**exactly** (no CI overlap to argue — the per-prompt Δ vectors are identical):

| quantity | 2026-07-14 re-run | vs original |
|---|---|---|
| H1 name-mover direct effect (true path patch) | **+5.057** [4.777, 5.343] — **PASS** | identical |
| H2 gap `frozen − true-path-patch` (headline) | **+0.551** [0.472, 0.634] — **CONFIRMED** | identical |
| H3 off-circuit control {(0,3),(2,7),(4,1)} | **+0.017** [0.005, 0.029], within ±0.10 → **null PASS** (strict brackets-0 = False) | identical |
| primary same-layer control {(9,4),(9,8),(10,9)} | **−0.102** [−0.203, −0.003] — **FAIL** (not null; motivates the off-circuit amendment) | identical |
| in-run frozen reproduction of EXP-064b | 5.6082, `abs_err 0.0000`, within CI [5.29, 5.93] | exact |
| amended overall gate `H1 ∧ H3` (off-circuit arm) | **PASS** | unchanged |

**New artifacts (2026-07-14 re-run):**
- primary arm — ExpRun `86c535837219`,
  `analysis/EXP-069/true-path-patch-result.json`
  (trace `analysis/EXP-069/trace-86c535837219.jsonl`)
- off-circuit H3 arm — ExpRun `a27f04ae751e`,
  `analysis/EXP-069/h3-rerun-offcircuit/true-path-patch-result.json`
  (trace `analysis/EXP-069/h3-rerun-offcircuit/trace-a27f04ae751e.jsonl`)

This is a second independent execution reproducing the finding
prompt-for-prompt — corroborating end-to-end harness integrity. It is
**reproduction evidence, not a promotion trigger**: gpt2/CPU determinism
means the re-run carried no refutation risk, so `trust_level` is unchanged
(`validity_passed`; any further promotion remains the ADR-008 curator's
call). No headline, gate, or interpretation changes; the 07-08 numbers and
verdicts all stand.

## Evidence

| condition | intervention | Δ IO−S | CI | source |
|---|---|---|---|---|
| clean logit diff | none (H0: model does IOI) | +3.763 | [3.51, 4.02] | in-run |
| **name movers — true path patch** | isolate direct edge only, net runs naturally | **+5.057** | [4.78, 5.34] | H1 |
| name movers — frozen backup | freeze `blocks.{9,10,11}.attn.hook_z`, ablate (EXP-064b method) | +5.608 | [5.29, 5.93] | H2 baseline |
| name movers — naive zero-ablation | zero the heads, no freeze | +0.18 | [−0.01, +0.37] | EXP-064 (F-042) |
| **H2 gap** = frozen − true-path-patch | paired per-prompt | **+0.551** | [0.47, 0.63] | H2 headline |
| pre-committed control {(9,4),(9,8),(10,9)} | direct-edge path patch | −0.102 | [−0.20, −0.003] | H3 (FAIL) |

- All **n=96 IOI prompts**, gpt2-small on CPU (deterministic — variance is
  the prompt set, ADR-054 §6), **B=5000 paired bootstrap**, seed 20260707.
- **Reproduction check — EXACT.** The driver recomputed EXP-064b's
  frozen-backup condition in-run on the identical n=96 prompts: mean
  **5.6082** vs 064b target **5.6082**, `abs_err = 0.0000`, within CI
  [5.29, 5.93] (`within_ci: true`). This validates the harness/prompt-set
  import end-to-end, so the paired H1↔frozen comparison is trustworthy.
- MLflow run `f310204c94a742fbb265280229a0abd3` (experiment 111) /
  ExpRun `eb452c96235b`; result artifact
  `analysis/EXP-069/true-path-patch-result.json`.

## Background

F-042 established (via EXP-064b) that the gpt2-small name movers causally
carry the IOI IO−S logit difference, with a **frozen-backup direct effect of
+5.61**, versus a naive zero-ablation of +0.18 (backups self-repair — the
Hydra effect). F-042 explicitly flagged in its Scope section that *"the
freeze is an approximation of full path patching."* EXP-069 pre-registered
the test of that approximation: implement **true edge-level path patching**
(the canonical IOI method) and measure (a) whether the direct effect
survives the precise instrument, and (b) in which direction, and by how
much, the cheap freeze biases the estimate.

The mechanistic difference: EXP-064b **freezes all of layers 9-11** to their
clean values (killing *every* downstream adaptation, backup or not) before
ablating; EXP-069 patches **only the single name-mover→logits edge** and
lets the rest of the network — including backups reacting to the *clean*
name-mover output — run naturally.

## Interpretation

1. **The name-mover direct effect is real and large under the precise
   instrument (H1).** +5.057 [4.78, 5.34] recovers ~134% of the +3.76 clean
   logit diff (a full reversal of the model's preference), an order of
   magnitude beyond the naive +0.18. The F-042 causal claim survives true
   path patching independent of any global freeze.

2. **The frozen-backup shortcut over-states the isolated direct effect by
   ~10% (H2 — the deliverable).** The signed gap `frozen − true-path-patch =
   +0.551 [0.47, 0.63]` excludes 0 in the pre-committed direction.
   Mechanistic reading: freezing all of layers 9-11 removes not just backup
   self-repair but *every* downstream adaptation — including later-layer
   heads/MLPs that, when free, partially offset the loss of the name movers.
   True path patching lets that offsetting run, so it measures a smaller
   (truer) direct effect. **Method recommendation:** the cheap "freeze all
   downstream" shortcut is a **directionally-biased-but-modest (~10% high)**
   stand-in for true path patching — good enough for order-of-magnitude
   screening, but true edge-level patching is preferred when a ~10% bias
   would change a conclusion.

3. **The specificity claim survives; the specific pre-committed control did
   not (H3).** `Δ_nm − Δ_ctrl = +5.159 [4.89, 5.43]` — the name-mover effect
   is ~50× the control, so the *head-specificity* half of H3 is clean. H3
   failed only because the pre-committed control was not null (−0.102, CI
   excludes 0). That is a control-*selection* problem (see below), not
   evidence against the name-mover claim.

## Post-hoc diagnosis of the H3 failure — EXPLORATORY (`raw`; does NOT change the pre-reg verdict)

The pre-committed control {(9,4),(9,8),(10,9)} sits in **layers 9-10** — the
same layers as the name movers, dense with backup and *negative* name
movers — inherited from EXP-064b. EXP-064 (the earlier ancestor) instead
used **early-layer** controls {(0,3),(2,7),(4,1)} (layers 0/2/4,
off-circuit). Post-hoc runs (n=96, B=5000, in `analysis/EXP-069/posthoc/`):

| control | Δ IO−S | CI | reading |
|---|---|---|---|
| early-layer {(0,3),(2,7),(4,1)} | **+0.017** | [0.005, 0.029] | at the LN-rescaling null floor (~6× smaller, opposite sign to same-layer) |
| (10,9) | **−0.081** | [−0.107, −0.056] | drives the same-layer control |
| (9,4) | −0.030 | [−0.045, −0.015] | secondary |
| (9,8) | +0.010 | [−0.082, 0.100] | clean null |

The three same-layer heads are **near-additive** (−0.081 − 0.030 + 0.010 ≈
−0.101 ≈ the pre-committed −0.102). Interpretation: the same-layer "controls"
carry a **real, structured, faint IOI signal**. The sign is **negative** —
patching them out *raises* IO−S, i.e. they faintly favor the **S** token —
which is **negative-name-mover-adjacent** (the canonical negative movers
10.7 / 11.10 live in these layers). This ties into F-042's
Hydra/name-mover-cluster theme on the **inhibition** side. Honest caveat: a
sliver (~+0.017 scale) is the LN floor; the real signal is the excess above
it, **dominated by (10,9)**. This diagnosis is EXPLORATORY — post-hoc control
runs, not pre-registered — so it is cited at `raw`.

## What this means for the lab

- **Methodological contribution to the interp track (ADR-054 / ADR-009
  per-track).** EXP-069 quantifies the bias of the frozen-backup estimator
  (+0.55 logits, ~10% high) — a reusable input for future interp method
  choice. It does not move an agent-deployability scoreboard cell; it
  advances `lab-interp` track maturity (`lab-domains-map`).
- **Control-selection lesson.** "Matched non-circuit" controls must be
  *off-circuit* — same-layer heads in a circuit-dense region can carry
  faint structured signal and blow a null gate. Pre-commit off-circuit
  controls for future specificity tests.
- **Refinement of F-042, not a new headline capability.** The name-mover
  causal claim is confirmed on the precise instrument; the new content is
  the approximation-quality number and the control-selection caveat.

## Caveats / trust

- **`trust_level: validity_passed` (promoted 2026-07-08; was `raw`).**
  The finding was held at `raw` at first write because EXP-069's *overall*
  pre-registered PASS gate (`H1 ∧ H3`) FAILED on H3 — even though H1 and H2
  each individually cleared their own pre-registered criteria (clean
  non-overlapping CIs) and the in-run EXP-064b reproduction was **exact**
  (`abs_err 0.0`). The stated promotion path — a clean H3 re-run with the
  pre-committed off-circuit controls `{(0,3),(2,7),(4,1)}` — was executed
  2026-07-08 (see the Update section above): H1 ∧ H3 PASS under the amended
  (LN-floor equivalence) null criterion, exact frozen reproduction. The
  curator assessment of that amended criterion (legitimate refinement vs
  goalpost move) is recorded in § Promotion history. `verified` remains
  further out: the ADR-008 verifier battery is not yet defined for
  interpretability EXPs (track-specific verifier is future work, as F-042
  notes).
- The **H3 specificity claim is now pre-registered** (converted from post-hoc
  by the 2026-07-08 re-run with pre-committed off-circuit controls). Honest
  caveat retained: gpt2/CPU is deterministic and the off-circuit control's
  value was already known from the post-hoc diagnosis, so the re-run carried
  no refutation risk — its pre-registration value is committing the control
  choice and the null criterion in writing, plus the paired in-run
  reproduction gates; it is a formalization, not new information.
- **Contamination check N/A**: mechanistic analysis of gpt2-small's fixed
  pretrained weights, not a fine-tuning / eval-overlap claim, so the
  ADR-004 2026-06-17 contamination amendment does not apply — same rationale
  F-042 records.
- **Tier (ADR-035): `local` (L1)** — gpt2-small on CPU, a fixed reference
  model; a mechanistic reproduction/refinement, not a capability sweep.
- **Scope**: gpt2-small + IOI only; the edge patch touches the
  attention direct path, not MLPs on the direct/indirect paths (a
  full MLP-inclusive path patch is a later rung, per F-042 Scope).

## Follow-ups

- ~~**Pre-register off-circuit controls and re-run H3**~~ — **DONE 2026-07-08**
  ({(0,3),(2,7),(4,1)} committed in EXP-069 §"Amendment 2026-07-08"; re-run
  ExpRun `b7ffd429b804` passed the amended gate; specificity claim converted
  from post-hoc to pre-registered; grounds the `raw → validity_passed`
  promotion).
- **Micro-EXP on (10,9)/(9,4) negative-mover adjacency** — characterize the
  faint negative (S-favoring) signal in the same-layer heads; it may be a
  small addition to F-042's negative-mover / inhibition picture.
- **Same harness on a deployment-relevant model** (F-042 Scope rung) — the
  true-path-patch instrument is now validated on the reference model; the
  next rung is a model where the answer is unknown.

## Source artifacts

- EXP-069 pre-reg: `docs/exp/EXP-069-ioi-name-mover-true-path-patch.md`
- Driver: `scripts/exp069_ioi_true_path_patch.py`;
  primitives `packages/lab-interp/src/lab/interp/hooks.py`
- Result: `analysis/EXP-069/true-path-patch-result.json`
  (trace `analysis/EXP-069/trace-eb452c96235b.jsonl`)
- H3 off-circuit re-run (2026-07-08):
  `analysis/EXP-069/h3-rerun-offcircuit/true-path-patch-result.json`
  (trace `analysis/EXP-069/h3-rerun-offcircuit/trace-b7ffd429b804.jsonl`,
  ExpRun `b7ffd429b804`)
- Post-hoc controls: `analysis/EXP-069/posthoc/`
  ({early-controls, head-9-4, head-9-8, head-10-9})
- MLflow run `f310204c94a742fbb265280229a0abd3` (experiment 111) /
  ExpRun `eb452c96235b`
- Extends: `docs/findings/F-042-ioi-name-mover-causal-validation.md`

## Promotion history
- 2026-07-08: raw -> validity_passed (by Matt Rachlin)

### 2026-07-08 promotion note (curator rationale)

**Evidence.** EXP-069 §"Amendment 2026-07-08" (off-circuit control triple
`{(0,3),(2,7),(4,1)}` + amended H3 null criterion, saved before the run) +
ExpRun `b7ffd429b804`
(`analysis/EXP-069/h3-rerun-offcircuit/true-path-patch-result.json`, n=96,
B=5000, seed 20260707): H1 +5.057 [4.777, 5.343] PASS; H3a off-circuit
control +0.017 [0.005, 0.029], whole CI within ±0.10 → null PASS (strict
brackets-0 = False, recorded); H3b specificity +5.040, CI_lo 4.751 PASS;
in-run frozen reproduction exact (5.608, `abs_err 0.0000`, within EXP-064b
CI); H2 gap +0.551 unchanged. Amended overall gate `H1 ∧ H3` = PASS — F-044's
stated promotion condition met.

**Judgment call — amended H3 null gate (pre-registered refinement vs post-hoc
goalpost move).** The H3 null clause was amended from "CI brackets 0" to
LN-floor TOST equivalence (whole CI within δ=±0.10) in a dated EXP-069
amendment saved before the confirmatory run. Curator assessment:
**legitimate gate refinement — promotion proceeds.** Reasons:

1. *The original clause was mis-specified for the instrument.* Under true
   edge-level path patching without frozen LayerNorm, removing any head's
   direct residual write perturbs `ln_final`'s rescaling, so **every** head
   — including a genuinely off-circuit one — carries an irreducible nonzero
   direct effect (F-044's own post-hoc table already labeled
   [0.005, 0.029] "at the LN null floor"). A brackets-0 null is unachievable
   *in principle*; keeping it would fail any control for a harness reason,
   not a model reason. Repairing that is exactly what the ADR-008
   `validity_passed` rung is about ("the measurement is of the model, not
   the harness").
2. *The amended gate discriminates.* δ=0.10 is set on the clean-diff scale
   (≈2.6% of +3.76), independent of any control's measured value, and the
   original same-layer control's CI [−0.20, −0.003] does **not** pass it —
   the amendment would not have rescued the original H3 FAIL. Both verdicts
   (strict + equivalence) are recorded in the result JSON.
3. *The honest weakness, stated rather than hidden:* gpt2/CPU is
   deterministic and the off-circuit number was already known from the
   post-hoc diagnosis, so the amendment was written with the outcome known
   and the re-run carried zero refutation risk (any δ > 0.03 would pass;
   the exact reproduction proves the run added no new information). At
   promotion time the amendment existed in the working tree, not yet in a
   commit, so commit-as-pre-registration completes only when this promotion
   and the amendment land together. **Why this does not block:** ADR-008
   explicitly caps non-pre-registered / exploratory results **at**
   `validity_passed` — the very rung being claimed. Even under the harshest
   reading (treat the amended H3 as exploratory-confirmed rather than
   risk-bearing pre-registration), the rung is admissible; the reading would
   bite only at `reliability_confirmed` and above, which are not claimed.
4. *ADR-054 §2 causal-validation bar is met on the amended arm:* a targeted
   intervention moves behavior as predicted (+5.057, CI excludes 0),
   head-specific vs an off-circuit control by ~300× — the same bar F-042
   cleared at `validity_passed`.

**Interp-path validity caveat (D1).** No wired eval-validity gate exists for
the interp path (Stage-0 D1 was delivered for the agent + composition paths
only, 2026-07-08); `validity_passed` here rests on manual clause-by-clause
satisfaction, which the deterministic mechanical computation supports:
*request fidelity* (full per-prompt trace with params persisted, ExpRun
trace); *preconditions fail-loud* (clean-diff sanity floor 3.763 within the
EXP-064 declared range; in-run frozen reproduction gate `abs_err 0.0000`);
*baseline sanity* (both anchors within declared ranges); *telemetry
integrity* (both null-criterion verdicts recorded, no relabeling);
*construct-validity note* (metric = direct-path causal contribution to the
IOI IO−S logit diff on gpt2-small, not a general capability claim).
*Emission/correctness decomposition* and *judge integrity* are N/A (no
generation/decode step, no LLM judge — grading is numeric CI gates);
*contamination check* N/A (fixed pretrained weights, not FT);
*template/tokenizer round-trip* is covered in substance by the exact
frozen-mean reproduction on the identical prompt-set import.

**Scoreboard (ADR-009): NO change.** Interp-track methodological result; does
not move an agent-deployability cell or any deployable tier (per EXP-069
§Scoreboard contribution and this finding's "What this means for the lab").
Tier of evidence (ADR-035): L1 local — no cross-tier citation issue.
