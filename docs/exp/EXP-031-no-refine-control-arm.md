---
doc_id: exp-031-no-refine-control-arm
title: 'EXP-031: no-refine control arm — does intrinsic Self-Refine / CoVe help or hurt on the lab task suite'
zone: lab
kind: exp
status: planned
owner: m
created: '2026-06-17'
last_updated: '2026-06-17'
last_verified: '2026-06-17'
tags:
- lab
- exp
- refine
- self-refine
- cove
- control-arm
- pre-registered
depends_on:
- kind: doc
  target: adr-014-composition-multi-agent
- kind: doc
  target: lab-charter
- kind: code
  target: packages/lab-bodies/src/lab/bodies/reflective_writer/body.py
- kind: code
  target: packages/lab-bodies/src/lab/bodies/chain_of_verification/body.py
- kind: doc
  target: exp-032-heterogeneous-judge-panel
- kind: doc
  target: f-026-exp-029-cloud-bakeoff-preliminary
- kind: doc
  target: f-027-exp-030-v1-pipeline-underperforms-verifier-overcorrection
---

# EXP-031: no-refine control arm

Date created: 2026-06-17
Pre-registered: this commit.
Status: planned (gated on the EXP-029c cap-scan landing first — the
agent path's max_turns behavior is a confound for any body that uses
react+tools inside).

## Background

The 2026-06-16 four-agent literature survey surfaced that **intrinsic
Self-Refine and Chain-of-Verification are empirically net-negative on
functional correctness** without an externally-grounded verifier:

- Huang et al. arXiv:2310.01798 (2024) — intrinsic refine reverses
  correctness.
- Olausson et al. ICLR'24 arXiv:2306.09896 "Is Self-Repair a Silver
  Bullet?" — ~22% of correct GPT-4o solutions flipped to wrong after
  one refinement pass.
- Zhang et al. arXiv:2412.14959 — replication, same direction.
- Snorkel 2025 visual-reasoning stress test — Claude Sonnet 4.5
  dropped **98.1% → 56.9% (-41.2pp)** after 5 self-critique loops on
  initially-correct tasks.

The lab ships two cyclical bodies that replicate the debunked pattern
when used naively:

- `lab.bodies.reflective_writer` (write → critique → revise).
- `lab.bodies.chain_of_verification` (write → plan-verify → verify →
  revise).

This EXP measures whether they help, hurt, or are neutral on the
lab's research task suite (`pbs-comp-research-v0.1`).

## Hypothesis

- **H1 (refine helps)**: `apply_critic=True` produces strictly higher
  mean_research than `apply_critic=False` at p < 0.05 (paired bootstrap
  test across N=8 seeds × 16 tasks).
- **H2 (refine doesn't hurt)**: even if H1 fails, the with-refine arm
  is within −0.05 of the no-refine arm. If H2 ALSO fails, refine is
  net-negative on this suite and the body docstrings should be
  amended to deprecate the default `apply_critic=True`.
- **H3 (latency cost is real)**: `apply_critic=True` produces ≥3×
  median latency vs `apply_critic=False` (sanity check, expected).

## Method

Two control arms × two bodies × N=8 seeds × 16 tasks = 512 cells
total.

Arms:
1. **`reflective_writer` with `apply_critic=False`** (control).
2. **`reflective_writer` with `apply_critic=True`, max_revisions=3**
   (treatment).
3. **`chain_of_verification` with `apply_verification=False`** (control).
4. **`chain_of_verification` with `apply_verification=True`** (treatment).

Task suite: `pbs-comp-research-v0.1`. Models: gpt-oss-120b-cloud +
minimax-m3-cloud (the top 2 from F-026 v2 on the rubric). Judges:
glm-5.1-cloud (primary) + at least one cross-family judge per the
2026-06-17 ADR-014 amendment (heterogeneous panel rule). If no
cross-family judge is available at dispatch, document the limitation
and treat as a single-judge run.

Each cell records: response_text, the with-critic rounds (if
applicable), tokens_in/out, latency_ms.

## Success / failure criteria

- **CONFIRMED H1 → refine HELPS** on lab research tasks. Update body
  docstrings to recommend the with-critic default; keep no-refine as
  an opt-in. Document the with-critic latency × cost in the
  recommendation.
- **REFUTED H1 + CONFIRMED H2 → refine is NEUTRAL.** Update body
  docstrings to flag `apply_critic` as task-dependent, with no
  default recommendation.
- **REFUTED H1 + REFUTED H2 → refine HURTS on this suite.** Switch the
  default to `apply_critic=False`; require explicit opt-in. Add a
  finding (F-027 or whichever lands next) replicating the literature's
  debunk on lab tasks.

## Kill criteria

- **Per-cell latency × cost exceeds the EXP-029b budget** by 3× at
  max_revisions=3 → reduce to max_revisions=2 and re-amend the
  pre-reg.
- **The no-refine arm crashes >5%** of cells before finishing → fix
  the body wiring before continuing.

## Out of scope

- Externally-grounded refine (with retrieval / tests / compiler
  verifier) — that's a separate experiment after this one resolves
  whether intrinsic is the right baseline at all.
- Reasoning/code tasks — `pbs-comp-research-v0.1` is a
  research-rubric suite, not GSM8K/MATH/HumanEval. The lab's prose
  bias here is acknowledged.
- Multi-judge panel n_eff diagnostics — separate from this EXP; track
  in C1.

## Followups gated on this result

- **CONFIRMED → EXP-032**: dispatch heterogeneous-judge panel
  experiment per the ADR-014 amendment.
- **REFUTED H1/H2 → finding writeup + body default flip** (F-027 or
  next available).
