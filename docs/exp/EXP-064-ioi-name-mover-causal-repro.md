---
doc_id: exp-064-ioi-name-mover-causal-repro
title: 'EXP-064: Causal reproduction of the IOI name-mover mechanism in gpt2-small — does ablating the name-mover heads collapse the indirect-object logit difference, and is the effect head-specific vs a matched random-head control?'
zone: lab
kind: exp
status: complete
owner: m
created: '2026-07-04'
last_updated: '2026-07-14'
last_verified: '2026-07-14'
tags:
- lab
- exp
- interpretability
- mechanistic
- ioi
- gpt2
- causal-validation
- adr-004
- adr-008
- adr-009
- adr-054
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
- kind: code
  target: packages/lab-interp/src/lab/interp/hooks.py
- kind: code
  target: scripts/exp064_ioi_name_movers.py
---

Pre-registered: this commit. Predictions below are committed **before**
any run; results land in `analysis/exp-064/` and a follow-up finding.

Complete 2026-07-14 — verdict in F-042.

## Background

This is the **first interpretability-track EXP** (ADR-054), and it is a
**reproduction, not a discovery** — deliberately. Its job is to prove the
lab's pipeline (pre-reg → intervention → bootstrap CI → trust ladder →
finding) recovers a *known* mechanism on a reference model, so that a
different verdict would indict our apparatus, not the science. Value
comes later, when the same harness is pointed at deployment-relevant
models where the answer is unknown.

The target is the **IOI (Indirect Object Identification) circuit** in
gpt2-small (Wang et al. 2022, "Interpretability in the Wild"). On prompts
like *"When Mary and John went to the store, John gave a drink to ___"*
the model predicts the non-repeated name (**Mary**). A small set of
**name-mover heads** — canonically **9.9, 9.6, 10.0** — is documented to
carry the "copy the indirect object to the final position" function.

The M3 live smoke already showed that *some* ablation moves *some* logits;
that is plumbing, not a mechanistic claim. This EXP makes the claim
specific and falsifiable: **these named heads perform this function, and
removing them removes exactly this behavior — while a matched control
does not.**

## Setup

- **Model**: `gpt2` (gpt2-small, 124M) via TransformerLens `from_pretrained`,
  `device="cpu"` (deterministic, ~0 GPU, fits trivially). No sampling — a
  single greedy forward per condition, so the measurement is deterministic.
- **Metric**: **logit difference** `logit[IO] − logit[S]` at the final
  position (both names are pre-filtered to be single gpt2 tokens). Positive
  ⇒ correct IOI behavior.
- **Dataset**: `N ≥ 64` IOI prompts generated deterministically
  (`random.Random(20260704)`) from a fixed pool of single-token names,
  places, and objects, balanced across the ABBA/BABA template orders. The
  prompt set is the unit of variance (see § Statistics) — interp
  measurement here is RNG-free, so the ADR-004 "N seeds" discipline is
  satisfied by **N prompt samples**, not random seeds. This is stated
  explicitly per ADR-054 §6.
- **Interventions** (via `lab.interp.hooks`, zero-ablation of per-head
  output `blocks.{L}.attn.hook_z`):
  - **Treatment — name movers**: heads `{(9,9), (9,6), (10,0)}`.
  - **Control — matched random heads**: `{(0,3), (2,7), (4,1)}` — same
    count (3), fixed, chosen from layers/heads with **no documented IOI
    role**. Committed here so the control cannot be reselected post hoc.
- **Conditions per prompt**: clean, name-mover-ablated, control-ablated →
  three logit differences.

## Hypotheses (committed predictions)

Let `Δ_nm = logit_diff_clean − logit_diff_nm_ablated` (the drop caused by
ablating name movers) and `Δ_ctrl` the analogous drop for the control set.

- **H0 (precondition)**: the model does IOI — mean `logit_diff_clean > 0`.
  (If this fails, the model isn't doing the task and the EXP is void.)
- **H1 (primary — causal effect)**: ablating the name movers **collapses**
  the logit difference. `mean(Δ_nm) > 0` **AND** the 95% bootstrap
  `CI_lower(Δ_nm) > 0`. Expected magnitude (commentary, not a gate): the
  mean logit diff falls from roughly `+2…+4` toward `≈0` or negative.
- **H2 (specificity — the load-bearing claim)**: the effect is
  head-specific, not generic damage. `mean(Δ_nm) > mean(Δ_ctrl)` **AND**
  the 95% bootstrap `CI_lower(Δ_nm − Δ_ctrl) > 0` (paired by prompt).
  Expected commentary: `Δ_ctrl` is small (`< 0.5`).

**Verdict gate**: the EXP **PASSES** (and thus meets the ADR-054 §2
causal-validation bar for this claim) iff **H0 ∧ H1 ∧ H2** all hold. H1
alone (without H2) is *not* sufficient — that would be indistinguishable
from the M3 "ablation perturbs" smoke.

## Statistics

Paired bootstrap over the N prompts, `B = 5000`, `random.Random(20260704)`.
CIs are the 2.5/97.5 percentiles of the bootstrap distribution of the
relevant mean (`Δ_nm`, and the paired difference `Δ_nm − Δ_ctrl`). Reported
per ADR-004; the finding is gated at ADR-008 `verified` before it may cite.

## What would falsify / weaken this

- `CI_lower(Δ_nm) ≤ 0` → ablating name movers does **not** reliably hurt
  IOI (our harness or head set is wrong, or gpt2's circuit differs from the
  literature) → H1 FAIL.
- `CI_lower(Δ_nm − Δ_ctrl) ≤ 0` → the effect is **not** head-specific
  (control ablation hurts as much) → H2 FAIL; the claim reduces to generic
  perturbation.
- `mean(logit_diff_clean) ≤ 0` → the model isn't doing IOI on our prompts
  (dataset/tokenization bug) → H0 void.

## Invariants

- **ExpRun** (ADR-004 / lab invariant): the driver wraps its per-prompt
  loop in `lab.platform.exp_persistence.ExpRun` with `record_cell` per
  prompt (incremental trace + checkpoint + MLflow run).
- **labjobs**: `Job` + `bar.update` in the loop for TUI visibility.
- **No `CONTAINER_SPEC`** (ADR-053 §3 / ADR-054 §5): an interpretability
  probe is **not** an agent given tool access — it loads a model and
  reads/patches activations. The ADR-039 containerization invariant does
  not apply; the lab-dispatch agent gate does not trigger (the driver
  imports `lab.interp.*`, not `lab.agent.tools.*`).

## Relationship

- **ADR-054 §2** — this EXP is the first instance meeting (or testing) the
  causal-validation bar; §6 — its pre-registration shape.
- **ADR-009 § per-track success bars** — the interpretability bar
  ("mechanistic claim causally validated") is what H2's gate operationalizes.
- On PASS → **F-NNN** (first interpretability finding) lifts `lab-interp`
  to rung 4 and validates the ADR-053 scope expansion empirically.

Status flip 2026-07-08: results recorded in F-042 (see findings index).
