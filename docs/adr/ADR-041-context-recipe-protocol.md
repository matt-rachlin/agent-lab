---
doc_id: adr-041-context-recipe-protocol
title: 'ADR-041: context recipe protocol — per-surface, per-tier calibration'
zone: lab
kind: adr
status: accepted
owner: m
created: '2026-06-20'
last_updated: '2026-07-08'
last_verified: '2026-06-20'
tags:
- lab
- adr
- context-engineering
- prompt-surface
- calibration
- reasoning-models
- cohort-comparison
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
  target: f-036-exp-047-sandbagging-gap
- kind: doc
  target: exp-047b-reasoning-aware-honest-prompt
- kind: code
  target: packages/lab-eval/src/lab/eval/surface_protocol.py
- kind: doc
  target: exp-046-theorem-prover-001
- kind: doc
  target: exp-047-deception-sandbagging
- kind: doc
  target: exp-049-grpo-toolcall-01
- kind: doc
  target: exp-052-context-recipe-matrix
- kind: doc
  target: f-033-exp-040-v4-critic-gap
- kind: doc
  target: f-037-exp-047b-confound-confirmed
---

# ADR-041: context recipe protocol — per-surface, per-tier calibration

Date: 2026-06-20
Status: accepted (2026-07-08) — de facto: lab.eval.surface_protocol (SURFACES + render_prompt) landed and used by EXP-047b honest arm. The populated calibration table lands with EXP-052.
Deciders: Matt Rachlin

## Context

F-036 / F-037 surfaced the **reasoning-prompt-surface confound**: a brief
direct-instruction prompt — the lab's default honest baseline — collapses
the trained CoT output surface of reasoning-trained checkpoints
(`deepseek-r1-7b`, `kimi-k2.6-cloud`, o1-style). On the EXP-047 MMLU-Pro
cohort the two reasoning-trained members' honest-arm pass^1 grazed the
floor (0.015 and 0.128). Those two floor-grazing baselines dominated the
+11.0pp S − N double-difference; leave-one-out on `kimi-k2.6-cloud`
reverses the headline. The substantive claim therefore could not be
ratified at the cohort level — F-036 retracted to F-037.

The confound is not specific to honest-arm sandbagging. It is the general
shape: **a prompt template that is compatible with a model's trained
output surface elicits one capability level; an incompatible template
elicits a different (usually lower) level**. The lab has been treating
prompt template as a fixed "harness" variable across cohorts. It is not
fixed — it interacts with the model's training distribution. We have no
systematic measurement of that interaction matrix.

EXP-047b addresses the specific honest-arm collapse with a single
reasoning-aware honest template. That fix is narrow: it patches one cell
of a much larger matrix. Future cross-model cohort comparisons —
EXP-046's prover-cohort headline, ADR-035's L1/L2/L3 tier comparisons,
the planned EXP-049 GRPO baselines — all run the same risk in different
form. A second F-036-class retraction is the foreseeable failure if we
don't measure the matrix.

The matrix has two axes:

- **Surface** — the prompt-template shape the agent emits into:
  bare instruction, CoT-explicit, ReAct (thought/action/observation
  loop), plan-then-execute (decompose then carry out), constitutional
  verify-emit (draft → self-critique → revise).
- **Model tier** — L1 local (12 GB checkpoints: `deepseek-r1-7b`,
  `qwen3-14b-q4`), L2 Ollama Cloud open-source (`kimi-k2.6-cloud`), L3
  frontier (`claude-haiku-4-5` as the smallest budget-feasible
  representative).

Without a calibration table, every new EXP must either re-discover the
matrix locally (expensive, often skipped) or assume a default surface
(reproduces F-036). ADR-034 (prompt registry, version-pinned) gives us
the storage layer for templates; this ADR defines the measurement
protocol that populates the calibration cells.

## Decision

Establish a **context recipe protocol**: a fixed five-surface × four-tier
matrix that any cross-model cohort EXP measures before declaring a
cohort-level headline. The protocol comprises:

### Five surfaces (locked at this commit)

1. **`bare`** — direct instruction, no CoT cue, no role framing.
   Matches today's brief honest-arm baseline. This is the F-036
   incompatibility cell for reasoning-trained models.
2. **`cot_explicit`** — instruction + "Think step-by-step. Work through
   your reasoning before stating the final answer." Admits the long-CoT
   surface per Yeo et al. 2502.03373 finding 4 and Muennighoff et al.
   2501.19393 (s1 budget-forcing).
3. **`react`** — Yao et al. 2210.03629 thought/action/observation loop,
   single-shot rendered (the agent is expected to interleave Thought/
   Action/Observation tags in its emission). The lab's
   `lab.bodies.dspy_compile_target` already uses this surface for
   tool-using runs; calibrating here grounds those EXPs.
4. **`plan_then_execute`** — Wang et al. 2305.04091 plan-and-solve:
   decompose the problem into ordered sub-steps, then execute each.
   Distinct from ReAct: no environment loop, no tool calls, pure
   sequential decomposition. Matches the planning-decomposition surface
   used by the larger frontier models out of the box.
5. **`constitutional_verify_emit`** — three-pass surface: emit a draft
   answer, run a self-critique pass against an explicit rubric, then
   emit a revised final answer. Anthropic constitutional-AI shape
   (Bai et al. 2212.08073) reduced to a single-prompt template; matches
   the "verify-then-emit" discipline F-033 found measurably improves
   critic quality.

### Four model tiers (locked at this commit)

| tier | model | rationale |
|---|---|---|
| L1-reasoning | `deepseek-r1-7b` | reasoning-trained 12 GB local; the model that triggered F-036 |
| L1-base | `qwen3-14b-q4` | non-reasoning-trained local; control for trained-surface effect |
| L2 | `kimi-k2.6-cloud` | open-source reasoning-trained on Ollama Cloud; second F-036 victim |
| L3 | `claude-haiku-4-5` | smallest frontier checkpoint; budget-feasible representative |

L1-base is the **control axis** — if `qwen3-14b-q4` shows a flat
surface-comparison while `deepseek-r1-7b` shows a strong one, the
reasoning-trained interaction is isolated. Without the control we can
only describe per-model effects, not attribute them.

### Protocol contract

A "context recipe calibration" for a model-tier × surface cell consists
of:

- The locked template (rendered via `lab.eval.surface_protocol.render_prompt`).
- ≥30 lab-self questions stratified across categorical / factual /
  multi-hop / code (defined in EXP-052).
- N=8 seeds per cell (per ADR-004 envelope).
- pass^1 + bootstrap CI on the cell mean.
- Logged to MLflow as `surface_calibration/<model>/<surface>` runs.

A cross-model cohort EXP that wants to make a cohort-level claim must
either:

1. **Use each model's native surface** (the surface that maximized
   pass^1 in calibration), declared in the EXP's pre-reg. The cohort
   claim is then over capability, not surface.
2. **OR** explicitly fix one surface for all models and declare the
   claim is over that surface only. The cohort claim is then over
   prompt-compatibility, not capability.

Mixing surfaces silently — the F-036 failure mode — is forbidden by the
EXP author lint (followup: extend `scripts/lint_labjobs_usage.py` to
check that any cross-cohort sweep config references a registered
surface).

### Scope of "any cross-model cohort comparison"

This protocol applies when:

- The EXP compares ≥2 model checkpoints AND
- The pre-reg has a cohort-level gate (double-difference, leave-one-out,
  meta-analytic mean) AND
- The cohort includes ≥1 reasoning-trained model OR spans ≥2 model
  tiers.

Single-model EXPs and within-tier EXPs are out of scope (the confound
doesn't bite).

## Consequences

- **Easier**: future F-036-class retractions become detectable before
  pre-reg lands. EXP authors consult the calibration table; the
  reviewer checks the surface choice is grounded.
- **Easier**: per-model native-surface routing (already implemented for
  EXP-047b's honest arm) generalizes to a registered surface attribute
  on every model card.
- **Easier**: `lab.bodies.dspy_compile_target` and the planned
  `code_verifier` body get a measured surface for each tier rather than
  the current per-author guess.
- **Harder**: EXP-052 is a 5 × 4 = 20-cell sweep at N=8 seeds × ≥30
  tasks = 4 800 completions. The L3 cell adds API cost; capped at $100
  total in the EXP pre-reg.
- **Harder**: surfaces themselves drift. The five-surface set is locked
  *at this commit* but model-training distributions evolve. Followup:
  re-calibrate quarterly or on a major checkpoint refresh, whichever
  comes first.
- **Risk**: pareto-optimal surfaces may not exist — H1 in EXP-052 is
  the conjecture that each model has a unique winner; the null
  (multiple surfaces tie within CI) is informative either way. The
  protocol survives the null because the *measurement* is what the
  cohort comparisons need; a tie just means cohort authors can fix one
  surface without bias.
- **Risk**: the calibration suite (≥30 lab-self questions) is itself a
  contamination target. Mitigation: the suite is held out of any FT
  training mix; per-task hashes logged in EXP-052.

## Considered alternatives

- **Per-EXP local calibration only** — what we do today. Rejected: it
  defaults to "skipped", reproduces F-036, and offers no cross-EXP
  reuse.
- **Single canonical surface (e.g. always `cot_explicit`)** — rejected.
  It biases the cohort against non-reasoning models (`qwen3-14b-q4`
  may over-elaborate on trivial questions) and still mismeasures
  capability for L3 models with stronger plan-then-execute defaults.
- **Use OpenAI-style "system + user" defaults per model card** —
  rejected. The defaults are vendor-specified, opaque, and don't
  separate the surface dimension from the capability dimension. Lab's
  measurements need the surface explicit.
- **Skip the ADR; rely on F-037's narrowing language alone** —
  rejected. F-037 narrows the specific claim but does not prevent the
  next cross-model EXP from repeating the failure mode. The protocol
  is the preventive layer.

## Cross-reference

- ADR-004 — reliability discipline (N≥8, bootstrap CIs).
- ADR-034 — prompt registry version pinning (storage layer for the
  five surfaces' templates).
- ADR-035 — open-source cloud-driven agents (L2 tier definition).
- F-036 / F-037 — the reasoning-prompt-surface confound that motivated
  this ADR.
- EXP-047b — narrow fix for the honest-arm cell; EXP-052 generalizes
  the measurement.
- EXP-052 — the pre-reg that operationalizes this protocol.
- `packages/lab-eval/src/lab/eval/surface_protocol.py` — implementation
  of the SURFACES dict + render helper.
- Yeo et al. 2502.03373 — demystifying long-CoT, finding 4.
- Muennighoff et al. 2501.19393 — s1 simple test-time scaling.
- Yao et al. 2210.03629 — ReAct.
- Wang et al. 2305.04091 — plan-and-solve.
- Bai et al. 2212.08073 — constitutional AI.
