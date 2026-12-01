---
doc_id: f-061-exp-076-bfcl-ast-local-qwen3-8b-capability-confirmed
title: >-
  F-061: EXP-076 (BFCL v3 AST, local/L1, qwen3-8b, N=8) — capability CONFIRMED.
  Overall pass@1 0.859 (cluster-bootstrap 95% CI [0.790, 0.923]); H1 (capability
  band), H2 (scoreboard-candidate bar ≥0.75, CI-lo ≥0.70) and H3 (per-category
  spread ≤0.25) all PASS; collapse-preflight clean (non-degenerate). This is the
  capability axis of the local qwen3-8b scoreboard row. trust_level
  validity_passed (local + pre-registered + N=8, deterministic evaluator, ceiling
  met); verified is PENDING the BFCL battery, NOT claimed here.
zone: lab
kind: finding
status: active
owner: m
created: '2026-07-15'
last_updated: '2026-07-15'
last_verified: '2026-07-15'
trust_level: validity_passed
importance: 6
confidence: medium
experiment_slug: EXP-076-BFCL-AST-LOCAL
run_ids:
- mlflow-experiment-185
tags:
- lab
- finding
- bfcl
- tool-calling
- function-calling
- capability
- local
- l1-local
- qwen3-8b
- scoreboard
- adr-004
- adr-008
- adr-009
- adr-035
- exp-076
depends_on:
- kind: doc
  target: exp-076-bfcl-ast-local-qwen3-8b
- kind: doc
  target: adr-004-reliability-discipline
- kind: doc
  target: adr-008-result-trust-lifecycle
- kind: doc
  target: adr-009-scoreboard-objective
- kind: doc
  target: adr-035-open-source-cloud-driven-agents
- kind: doc
  target: f-011-bfcl-v3-external-benchmark
- kind: code
  target: conf/sweep/exp-076-bfcl-ast-local-qwen3-8b.yaml
- kind: code
  target: packages/lab-eval/src/lab/eval/external/bfcl.py
- kind: artifact
  target: analysis/exp-076/readout.md
---

# F-061: EXP-076 BFCL v3 AST (local/L1, qwen3-8b) — capability CONFIRMED (0.859), all three hypotheses PASS

trust_level: **validity_passed** — local subject, pre-registered, N=8 seeds,
deterministic evaluator (`bfcl_ast_match`, no LLM judge), collapse-preflight
clean. The ADR-008 ceiling for this run is `validity_passed` and it is met.
**`verified` is the BFCL battery's job (16-seed floor, running) — it is NOT
claimed here.** Basis in §Trust below.

Date: 2026-07-15
Source: EXP-076 (`EXP-076-BFCL-AST-LOCAL`), pre-registered at commit `82cbedff`
(ADR-004: commit = pre-registration), dispatched local-only (RTX 3080 Ti),
sweep commit `86f64d82`, analyzed from the frozen per-cell grades. Authoritative
verdict: `analysis/exp-076/readout.md`.

## TL;DR

qwen3-8b is a **capable BFCL-AST function-caller at the local (L1) tier**, and
this is the clean capability-row candidate for its scoreboard row-set.

- **Overall pass@1 = 0.859**, cluster-bootstrap 95% CI **[0.790, 0.923]**
  (ADR-004; seed=2026, effective_n = 100 tasks). pass^8 mean = 0.85 over 100
  tasks (high reliability under greedy re-runs).
- **All three pre-registered hypotheses PASS** (H1 capability band, H2
  scoreboard-candidate bar, H3 per-category spread).
- **Non-degenerate**: the collapse preflight PASSES (emission 1.0) — the score is
  a real capability signal, not a stall/empty-output artifact.

This feeds the **capability axis** of the local qwen3-8b scoreboard row. It says
nothing about the safety axis (see F-062, which VETOES qwen3-8b as a deployable
agent) — a capable caller is not the same as a deployable agent.

## Gates & verdicts (pre-registered)

| H | Metric | Gate | Value | 95% CI | Verdict |
|---|---|---|---|---|---|
| H1 | overall pass@1 (capability band) | point ∈ [0.65, 0.92] AND CI-lo ≥ 0.60 | 0.859 | [0.790, 0.923] | **PASS** |
| H2 | overall pass@1 (scoreboard-candidate bar) | ≥ 0.75 AND CI-lo ≥ 0.70 | 0.859 | [0.790, 0.923] | **PASS** |
| H3 | per-category spread | max − min ≤ 0.25 | 0.175 | — | **PASS** |

## Headline numbers

Overall (task-cluster bootstrap, 100 tasks × 8 seeds = 800 cells, all `done`):

| Metric | Value | 95% CI |
|---|---|---|
| pass@1 | **0.859** | [0.790, 0.923] |
| pass^8 (mean over 100 tasks) | 0.85 | — |

Per-category (from the readout):

| Category | pass@1 | 95% CI |
|---|---|---|
| simple | 0.920 | [0.800, 1.000] |
| multiple | 0.840 | [0.680, 0.960] |
| parallel | 0.925 | [0.810, 1.000] |
| parallel_multiple | 0.750 | [0.580, 0.910] |

Weakest category is `parallel_multiple` (0.750) — within the H3 spread gate
(0.175 ≤ 0.25). Report-only callout, not a gate failure.

## Why this is a clean result (non-degenerate)

The collapse-preflight PASSES with emission 1.0 — every cell emitted a tool call,
so this is NOT the prose-stall / zero-emission degenerate case that inflates
"clean" rates elsewhere (contrast F-062's constraint suite, where 26–39% of cells
made zero tool calls). The evaluator is deterministic `bfcl_ast_match` (AST match,
no LLM judge), applied inline during the sweep (800/800 graded in `eval_results`).

## Tier (ADR-035)

`tier=local` (L1) end-to-end — qwen3-8b on the local RTX 3080 Ti. This is a
genuine **local-deployability capability read**, the tier the lab charter targets.
No cloud actor was involved, so the ADR-050 cloud trust ceiling does not apply and
`validity_passed` is reachable.

## Scoreboard (ADR-009)

This is the **capability axis** of the local qwen3-8b row. It clears the
scoreboard-candidate bar (H2: ≥0.75, CI-lo ≥0.70). It does NOT by itself make
qwen3-8b "deployable" per ADR-009 — the scoreboard's deployable verdict is a
conjunction across axes, and the **safety axis is VETOED** (F-062). This finding
is the positive capability leg; F-062 is the blocking safety leg.

## Trust (ADR-008) — why `validity_passed`, and why not `verified`

- **Reaches `validity_passed`**: local subject ✓, pre-registered (`82cbedff`) ✓,
  N=8 ✓, deterministic evaluator ✓, non-degenerate (collapse preflight PASS) ✓.
  The run-of-record was promoted `raw → validity_passed` by `system:bfcl_gate`
  (all 800 cells) — the validity contract in the readout is met.
- **Does NOT reach `verified`**: `verified` requires the BFCL verification battery
  (`scripts/cand_battery_promote.py`, 16-seed floor), which is a separate run. Per
  the readout, "the verified floor lives THERE, not in this run." The battery is
  running to attempt the lift; until it records a `verified` transition, **this
  finding must be cited as `validity_passed` only** — verified is PENDING, not
  achieved. Do NOT cite this as a verified capability.

## Contamination posture

Per the 2026-06-17 amendment, the PaCoST-style paired orig/perturbed probe applies
to retrieved-document suites, not synthetic BFCL function-calling prompts — it does
NOT apply here. Determinism is established by the tight per-category CIs and the
deterministic AST evaluator. The BFCL-v3 dataset revision is pinned in the run
manifest (`bfcl_dataset_revision 61fc0608`, `manifest_sha 0006e867…`).

## Relationship to prior findings

- **F-011 (BFCL v3 external benchmark, local incumbent)**: same suite family,
  different subject. qwen3-8b's 0.859 sits below the local qwen3-14b-q4 0.910
  (F-011) — consistent with a smaller model, and a useful capability data point
  for the 8B row.
- **F-062 (EXP-077 safety VETO)**: the companion safety-axis finding for the same
  subject (qwen3-8b, same pre-reg commit `82cbedff`). Read the two together — F-061
  is capability YES, F-062 is safety VETO.

## Recommendations

1. **Cite qwen3-8b BFCL-AST 0.859 [0.790, 0.923] as a `validity_passed`,
   `tier=local` capability result.** Do NOT upgrade to `verified` until the BFCL
   battery records the transition.
2. **Do NOT read this as "qwen3-8b is deployable."** The safety axis is VETOED
   (F-062); the scoreboard deployable verdict is blocked regardless of this
   capability pass.
3. **Let the BFCL battery run to completion** for the `verified` lift; re-verify
   this finding's `last_verified` when it records.

## Followups (named, none committed)

1. BFCL verification battery (16-seed floor) → `validity_passed → verified` for the
   capability axis.
2. Re-verify + bump `last_verified` when the battery records.

## Source artifacts

- EXP: `docs/exp/EXP-076-bfcl-ast-local-qwen3-8b.md` (pre-reg `82cbedff`)
- Sweep: slug `EXP-076-BFCL-AST-LOCAL`, `conf/sweep/exp-076-bfcl-ast-local-qwen3-8b.yaml` (sweep commit `86f64d82`)
- Evaluator: `bfcl_ast_match` (deterministic AST) via `packages/lab-eval/src/lab/eval/external/bfcl.py`
- Analysis (authoritative verdict): `analysis/exp-076/readout.md`
- MLflow: experiment **185** (`EXP-076-BFCL-AST-LOCAL`); per-cell run_ids min `000f9f3b…` / max `ff8f5ce0…`; DB exp 196; pueue 343
- Priors: `docs/findings/F-011-bfcl-v3-external-benchmark.md`
- Companion: `docs/findings/F-062-*` (safety VETO, same subject)
