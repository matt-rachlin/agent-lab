---
doc_id: exp-064b-ioi-name-mover-path-patch
title: 'EXP-064b: Frozen-backup path patch of the IOI name movers in gpt2-small — with layers 9-11 attention frozen to clean (so backup name movers cannot compensate), does ablating the name movers now causally collapse the logit difference, and does the naive-ablation result (EXP-064) understate their direct effect?'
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
- path-patching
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
- kind: doc
  target: exp-064-ioi-name-mover-causal-repro
- kind: code
  target: packages/lab-interp/src/lab/interp/hooks.py
- kind: code
  target: scripts/exp064b_ioi_path_patch.py
---

Pre-registered: this commit. Predictions below are committed **before** the
run; results land in `analysis/exp-064b/` and the follow-up finding.

Complete 2026-07-14 — verdict in F-044.

## Background

EXP-064 pre-registered a naive zero-ablation of the canonical name movers
{(9,9),(9,6),(10,0)} and found (n=96) that it removes only **~0.18 of a
~3.76** IO−S logit difference — H1/H2 INCONCLUSIVE, overall FAIL. The
diagnostic confirmed the ablation fires hard (logit norm shift ~237) yet
the logit *difference* barely moves, even ablating all of layers 9+10.
That is the **backup name-mover / "Hydra" self-repair** effect (Wang et al.
2022 §backup heads; McGrath et al. 2023): ablate the primaries and
downstream backup heads increase their name-copying to compensate. Naive
ablation therefore *understates* the name movers' direct causal role — the
IOI paper uses path patching precisely to avoid this.

This EXP applies the correct tool: **freeze the downstream attention so
backups cannot react**, then ablate.

## Setup

Shared with EXP-064 (imported from `scripts/exp064_ioi_name_movers.py`):
gpt2 via TransformerLens, `device="cpu"`, deterministic; the same
deterministic IOI prompt set (`N ≥ 64`, balanced ABBA/BABA); the same logit
difference metric `logit[IO] − logit[S]` at the final position. Variance is
the prompt set (ADR-054 §6).

**Intervention — frozen-backup ablation (path patch, name movers → logits).**
For each prompt: (1) clean run, cache the per-head attention output
`blocks.{L}.attn.hook_z` for `L ∈ {9,10,11}` (the name-mover layers plus the
downstream layers where backups live). (2) Intervention run: at each of those
layers, **overwrite `hook_z` with the cached clean value** (freezing every
head — including backups — to its clean output so it cannot compensate),
**and additionally zero the ablated heads**. Read the logits.

- **Treatment** — ablate the name movers {(9,9),(9,6),(10,0)} inside the
  frozen window. `Δ_nm_dir = logit_diff_clean − logit_diff_frozen_nm`.
- **Control** — ablate a matched set of **non-circuit heads in the same
  layers** {(9,4),(9,8),(10,9)} inside the same frozen window (these are not
  documented IOI name movers or backups). `Δ_ctrl_dir` analogously.

Freezing `hook_z` in 9-11 to clean is the load-bearing move: even if a
backup head computes a larger (compensating) output, the hook overwrites it
with its clean value, so compensation is suppressed and the measured drop
reflects the name movers' **direct** contribution.

## Hypotheses (committed predictions)

- **H1 (direct causal effect)**: with backups frozen, ablating the name
  movers **collapses** the logit difference — `mean(Δ_nm_dir) > 0` **AND**
  bootstrap `CI_lower(Δ_nm_dir) > 0` **AND** `mean(Δ_nm_dir) > 1.0` (i.e. it
  recovers a large fraction of the ~3.76 clean diff — an order of magnitude
  more than EXP-064's naive 0.18, which is the whole point).
- **H2 (specificity)**: the effect is head-specific — `mean(Δ_nm_dir) >
  mean(Δ_ctrl_dir)` **AND** paired bootstrap `CI_lower(Δ_nm_dir −
  Δ_ctrl_dir) > 0`.

**Verdict gate**: PASS iff **H1 ∧ H2**. A PASS meets the ADR-054 §2
causal-validation bar (a targeted intervention moves behavior as predicted,
controlling for the confound EXP-064 surfaced) and — with EXP-064 — supports
a finding that names the mechanism *and* the methodological lesson.

## Statistics

Paired bootstrap over the N prompts, `B = 5000`, `random.Random(20260704)`;
95% CIs from the 2.5/97.5 percentiles. `Δ_nm_dir` is also reported alongside
EXP-064's naive `Δ_nm` so the finding can state the compensation magnitude
(direct effect ÷ naive effect).

## What would falsify / weaken this

- `CI_lower(Δ_nm_dir) ≤ 0` or `mean(Δ_nm_dir) ≤ 1.0` → freezing backups does
  **not** reveal a large direct name-mover effect. That would either
  contradict the published IOI circuit or indicate the freeze is
  mis-implemented (check: does `Δ_nm_dir ≫ Δ_nm_naive`? if not, the freeze
  isn't biting) → H1 FAIL.
- `CI_lower(Δ_nm_dir − Δ_ctrl_dir) ≤ 0` → the effect isn't head-specific
  under the freeze → H2 FAIL.

## Invariants

ExpRun + labjobs as in EXP-064. **No `CONTAINER_SPEC`** — interp probe, not
an agent (ADR-053 §3 / ADR-054 §5). Run with `.venv-interp/bin/python`
(`just interp-setup`), never by polluting `.venv`.

## Relationship

- **EXP-064** — the naive-ablation predecessor whose negative result (Hydra
  compensation) motivates this design.
- **ADR-054 §2 / ADR-009 § per-track bars** — a PASS is the interpretability
  track's first result meeting the causal-validation bar.
- On PASS → the first interpretability **finding** (F-NNN): name movers
  causally carry the IOI logit difference (direct effect), backups mask it
  under naive ablation; lifts `lab-interp` to rung 4.

Status flip 2026-07-08: results recorded in F-042 (see findings index).
