---
doc_id: f-023-brutal-n8-ft-confirms-h2
title: 'F-023: qwen3-4b-ft-toolcall BRUTAL N=8 confirms H2 (+16.7pp absolute, both arms far below tier floor)'
zone: lab
kind: finding
status: active
owner: m
created: '2026-06-16'
last_updated: '2026-06-16'
last_verified: '2026-06-16'
tags:
- lab
- finding
- brutal
- ft-toolcall
- qwen3
- exp-013
- below-tier
depends_on:
- kind: doc
  target: exp-013-r2-brutal-n8
- kind: doc
  target: adr-004-reliability-discipline
- kind: doc
  target: adr-009-scoreboard-objective
- kind: doc
  target: adr-008-result-trust-lifecycle
- kind: doc
  target: adr-021-pre-reg-vs-scoreboard-verdicts
- kind: doc
  target: exp-013-r3-hard-n8
- kind: doc
  target: exp-018-comp-scout-synth-research
- kind: doc
  target: exp-024-lab-steward-deployable
- kind: doc
  target: exp-013
importance: 4
---

# F-023: BRUTAL N=8 confirms H2 — but neither arm is tier-deployable

trust_level: raw

Date: 2026-06-16
Source: FT-EVAL-BRUTAL-001-N8 (pre-registered EXP-013-R2)

## TL;DR

EXP-013-R2's H2 ("ft >= base + 8.3pp on pbs-agent-brutal-v0.1") **confirms** at N=8 with margin. But both arms are **far below** ADR-009's tier-0 measured floor — the FT model is *better*, not *good*.

| model | n | done | error | pass_rate (MLflow score) | avg_latency_ms | tokens_out_mean |
|---|---|---|---|---|---|---|
| qwen3-4b (base) | 192 | 187 | 5 | **4.7%** | 27,707 | 2,986 |
| qwen3-4b-ft-toolcall-q4-latest | 192 | 192 | 0 | **21.4%** | 35,617 | 4,437 |
| **Δ (ft − base)** | — | +5 | −5 | **+16.7pp** | +28.5% | +48.6% |

H2 floor was +8.3pp. Measured +16.7pp. **Confirmed.**

Tier-0 deployable floor (ADR-009) is **pass_rate ≥ 0.75** on the brutal suite. The FT model at 21.4% is roughly **3.5× below tier**. The base model at 4.7% is **16× below tier**.

## What this means

- **For pre-reg**: H2 confirms; the FT recipe robustly improves brutal-suite performance beyond the pre-registered floor. The hypothesis lives.
- **For deployability**: the brutal suite is intentionally adversarial (clean held-out, no training contamination), so this is the cleanest signal of "real generalization." A 21% pass rate is real progress over 5% but not deployable on its own — brutal is one of the hardest axes the lab measures.
- **Reliability vs capability**: FT runs are slower (+28.5% latency) and more verbose (+49% tokens_out). The capability lift comes with a real cost; whether that cost is worth it depends on the deployment domain.
- **For follow-on**: the gap from 21% to 75% deployable on brutal is the **defining challenge** for the lab's local-agent program. Closing it likely needs more than a recipe tweak — model-scale bump, augmented training mix, or a composition (where one body specializes in the brutal task class).

## Pre-registered hypothesis (EXP-013-R2)

- **H2 (confirmed)**: `ft ≥ base + 0.083` on `pbs-agent-brutal-v0.1` pass_rate. **Measured Δ = 0.167**.
- **N**: 8 seeds × 24 tasks × 2 models = 384 cells (ADR-004 N≥8 floor met; 5 base-arm errors don't affect the pass-rate denominator materially given N=384).

## Trust caveats per ADR-008

- **`raw`** is the operative trust level. No `eval_results` rows landed for this run; pass rates come from the MLflow `score` metric mirror (which is acceptable for agent-path scoring per the analyze report's note).
- Per ADR-008 `raw` cannot ground a scoreboard claim. F-023 is a **pre-reg-confirmed** finding, NOT a scoreboard-deployable claim.
- Per ADR-021 H2 confirming does NOT automatically promote the FT model on brutal; tier-deployment needs the +50pp gap closed.

## Source artifacts

- MLflow experiment: `FT-EVAL-BRUTAL-001-N8` (384 runs, status=done, completed 2026-06-16T02:27:02-04)
- `lab analyze report FT-EVAL-BRUTAL-001-N8`
- pueue task: 172 (production run; 305/305 cells executed, 5 errors)

## Followups

- **Trust lift to `verified`**: run the EXP-013-R2 verified-lift gate per ADR-008 so F-023 can move from `raw` to `verified`. Cheap; just needs a verifier pass.
- **Author EXP** for the brutal capability gap. Candidate: model-scale ablation (qwen3-7b / qwen3-14b on the same recipe) — measures whether scale closes the gap or whether the gap is recipe-bound.
- **Compositional approach**: if EXP-018 (researcher → verifier) lands cleanly, consider an EXP-024-style "specialist composition" for brutal — one body focuses on the brutal task class, another verifies.
