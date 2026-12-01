---
doc_id: f-064-exp-072-two-tier-orchestrator-did-not-beat-single
title: >-
  F-064: EXP-072 (orchestrator vs single agent, tightly-coupled multi-file
  integration, pbs-agent-integration-v0.1, local qwen3-8b) — the 2-tier
  plan-and-commit orchestrator DID NOT beat an equal-compute single agent. It
  scored WORSE: multi 1/12 (0.083) vs single 5/12 (0.417); paired per-task
  Δ = −0.333, cluster-over-tasks 95% CI [−0.667, 0.000] (12 task clusters,
  B=5000). Pre-registered GO gate CI_lower(multi−single) > 0 FAILS → KILL the
  tiered-orchestration harness program (do NOT build G4/G5/G6). The honest claim
  is "did not beat / did not earn its complexity" — NOT "statistically harmful"
  (paired CI upper bound is exactly 0.000). trust_level raw (temp-0 → 8 seeds
  non-independent, F-025-class; actionability rests on run-level replication).
zone: lab
kind: finding
status: active
owner: m
created: '2026-07-15'
last_updated: '2026-07-15'
last_verified: '2026-07-15'
trust_level: raw
importance: 8
confidence: medium
experiment_slug: EXP-072
run_ids:
- exprun-1ce4091d28ad
- exprun-685238278271
tags:
- lab
- finding
- multi-agent
- orchestration
- earned-complexity
- kill
- go-kill-gate
- equal-compute
- single-agent-default
- cross-file-incoherence
- scaffold-tax
- temp-0
- f-025-class
- local
- l1-local
- qwen3-8b
- adr-008
- adr-070
- exp-072
depends_on:
- kind: doc
  target: exp-072-orchestrator-vs-single-agent-integration
- kind: doc
  target: adr-004-reliability-discipline
- kind: doc
  target: adr-008-result-trust-lifecycle
- kind: doc
  target: adr-050-hierarchical-orchestration-cloud-tier
- kind: doc
  target: adr-070-single-vs-multi-agent-router
- kind: doc
  target: f-027-exp-030-v1-pipeline-underperforms-verifier-overcorrection
- kind: doc
  target: f-040-iterated-debate-dominated-by-equal-compute
- kind: doc
  target: f-030-mas-economics-posture
- kind: code
  target: scripts/exp072_orchestrator_integration.py
- kind: artifact
  target: analysis/exp-072/readout.md
---

# F-064: EXP-072 orchestrator vs single agent — 2-tier orchestrator DID NOT beat an equal-compute single agent → KILL

trust_level: **raw** — temp-0 decoding makes the 8 seeds non-independent (one
deterministic Bernoulli observation per task, F-025-class), so the ADR-008
ceiling is `raw`. This is a **hard cap** per the authoritative readout: the
seed-replication apparatus is hollow (ADR-004 N≥8 is nominal only here).
Actionability rests NOT on seed variance but on **run-level replication** — two
independent dispatches produced the identical per-task pass pattern (§Evidence).

Date: 2026-07-15
Source: EXP-072 (`docs/exp/EXP-072-orchestrator-vs-single-agent-integration.md`),
pre-registered at commit (ADR-004: commit = pre-registration). Authoritative
verdict: `analysis/exp-072/readout.md` + `readout.json` (committed at
`62005c26`). This finding cites that reconciliation; it does not recompute.

## TL;DR — the GO gate fails; KILL the harness program

A hand-scripted **2-tier plan-and-commit orchestrator** (qwen3-8b conductor +
qwen3-8b local committer + minimax-m3-cloud read-only planner) was tested
against an **equal-compute single qwen3-8b agent** on the hostile regime the
pre-reg chose deliberately: tightly-coupled multi-file integration tasks
(`pbs-agent-integration-v0.1`, agent-invisible hidden-pytest end-state gate).

- **The orchestrator did not beat the single agent — it scored worse.**
  single **5/12 = 0.417**; multi **1/12 = 0.083**.
- **Paired per-task Δ (multi−single) = −0.333**, cluster-bootstrap 95% CI
  **[−0.667, 0.000]** over 12 task clusters (B=5000, seed=72).
- The pre-registered **GO gate** — proceed to build orchestration infra ONLY if
  `CI_lower(multi−single) > 0` — has `CI_lower = −0.667`. **Gate FAILS → KILL.**
- The pre-registered *primary expected result* (`mean(pass_multi) ≤
  mean(pass_single) + 0.05`) is **CONFIRMED** (0.083 ≤ 0.467).

**Decision: do NOT build the downstream orchestration infrastructure (G4/G5/G6).**
The tiered-orchestration harness program is killed at the scaffolded pre-test —
before any infra was authored, which is exactly what the pre-reg's GO/KILL gate
was for.

## The claim is "did not earn its complexity" — NOT "statistically harmful"

This distinction is load-bearing and non-negotiable per the readout:

- The paired CI upper bound is **exactly 0.000**. Statistical **harm is NOT
  established at 95%** — the interval touches zero. The honest, supportable claim
  is that multi-agent **did not beat / did not earn its complexity**, which *is*
  the pre-registered primary expected result.
- Do **NOT** upgrade this to "multi-agent is significantly worse / harmful." That
  stronger claim would require **temp > 0** (real seed variance) and/or a **wider
  task suite** to tighten [−0.667, 0.000] below zero. More temp-0 seeds add
  nothing.

## Gates & verdicts (pre-registered)

| H | Metric | Gate | Result | Verdict |
|---|---|---|---|---|
| H1 | mean(pass_single) | ≥ 0.40 (null-is-strong / suite-calibrated) | **0.417** [0.167, 0.667] | **PASS** — suite discriminates, NOT floored/saturated |
| H2 | CI_lower(pass_multi − pass_single) | > 0 → GO, else KILL | Δ = **−0.333** [−0.667, **0.000**], eff_n=12; multi 0.083 [0.000, 0.250] | **KILL** — GO gate not met; pre-reg prediction CONFIRMED |
| H3 | dominant multi-fail mode | cross-file incoherence | genuine incoherence on sampled failures (§H3) | **SUPPORTED** |

CIs: `lab.analyze.stats.cluster_bootstrap_ci` over 12 task clusters, B=5000,
seed=72. Authoritative metric = `passed` (`_eval_integration_pytest` score == 1.0,
the pre-reg agent-invisible hidden pytest end-state gate).

## H1 PASS — this is NOT the void / degenerate case (refutes the "0/96" misread)

A single-agent null of **0.417 is a healthy mid-band** score: the suite is
calibrated, discriminating, neither floored nor saturated. This explicitly
**refutes an earlier read that "both arms scored 0/96."** That "0/96" was a
misread of `verified_rate = 0.0`, a **null instrumentation field**, not a score:
the driver's `_trace_cell` never emits a `verified` key, so
`ExpRun.record_cell` computes `bool(record.get("verified")) → None → False` for
all 192 cells in every run, unconditionally, decoupled from the pytest result.
The same null was mirrored to MLflow — do **not** read the MLflow `verified_rate`
as the headline (the F-032 "re-read the cell-level data, not the scoreboard"
lesson applies directly). VOID (suite miscalibration) requires *both* arms ~0;
single is 0.417, so this is **not VOID**.

single's 5 passes: `integ-field-currency`, `integ-field-priority`,
`integ-interface-notifier`, `integ-invariant-merge-order`,
`integ-schema-version-bump` — matching the pre-reg qwen3-8b 5/12 calibration
exactly. multi's 1 pass: `integ-signature-return-item` — a task single **fails**.
Multi passes **none** of single's 5 solvable tasks, at ~8× the tokens (3109 vs
383 mean tokens_out) and fewer committer edits (4.0 vs 6.7 mean tool_calls).

## H3 SUPPORTED — genuine cross-file incoherence, not scaffold empty-diff artifacts

Sampled multi failures on tasks single solves are **real partial-integration
failures** — locally-plausible, globally-wrong changes — not lost or empty
patches:

- `integ-field-currency`: output `pen: 150` vs required `pen: 150 USD` — currency
  not threaded through to the boundary.
- `integ-interface-notifier`: `ImportError` collecting the contract test — a
  change left another file non-importable (broken contract).
- `integ-schema-version-bump`: `SCHEMA_VERSION == 1` (needed 2), wire still v1 —
  the bump was not propagated across files.

These are exactly the **predicted cross-file-incoherence** mechanism, confirming
H3 whatever H2 concluded.

## Confounds — named honestly (two)

1. **Scaffold-tax.** The same qwen3-8b conductor scores **5/12 solo but 1/12
   orchestrated** — the hand-scripted 2-tier scaffold imposes a large capability
   tax (deliberation/relay overhead; ~8× tokens for fewer committer edits) *on
   top of* the genuine incoherence failures. The KILL is therefore a KILL of
   **this hand-scripted scaffold in this regime**, corroborated by real
   incoherence — **not** a verdict on orchestration-in-general, which is broader
   than the evidence.
2. **Temp-0 non-independence (F-025-class).** All 24 (arm, task) groups are
   fully seed-identical across the 8 seeds; the independent unit is 12 task
   clusters, each a single deterministic Bernoulli. `pass^8` is trivially 0 or 1.
   The seed-replication apparatus carries **zero reliability signal** — hence the
   `raw` trust cap. (An earlier degenerate `CI[−0.333, −0.333]` was the
   zero-variance interval you get resampling identical seeds; the correct CI over
   the proper unit, 12 tasks, is [−0.667, 0.000].)

## Relation to doctrine — the THIRD equal-compute MAS loss

This is the **third measured equal-compute multi-agent-system loss** the lab has
recorded, after **F-027** (EXP-030 v1 pipeline underperforms — verifier
overcorrection) and **F-040** (iterated debate dominated at equal compute). Every
measured equal-compute MAS comparison the lab has run has lost to a single strong
agent. F-064 therefore **reinforces the single-agent-default doctrine** (**F-030**
gate #5: a single-agent strong baseline must be beaten before MAS is adopted).

However — per **ADR-070** (single-vs-multi-agent router), the router's
**default-single design does NOT depend on this outcome.** ADR-070 §Status defines
default-single "independent of that outcome"; EXP-072 only bounds how far the
multi branch may travel outside an experiment. This KILL is confirmatory, not
load-bearing, for the router design. **ADR-050** (hierarchical orchestration,
cloud tier) is the program this pre-test gates: its build-out (G4/G5/G6) is
KILLED here.

## Tier (ADR-035)

`tier=local` (L1) — the conductor and committer are qwen3-8b on the local RTX
3080 Ti; the read-only planner is minimax-m3-cloud (a deliberately weak L2
proposer, valid as a test condition). The KILL is of a local-tier-conducted,
hand-scripted 2-tier scaffold in the tightly-coupled multi-file regime.

## Trust (ADR-008) — why `raw` (hard cap)

- Local ✓, pre-registered ✓, equal-compute-enforced ✓, authoritative
  reconciliation ✓ — but **temp-0 collapses the 8 seeds to one deterministic
  observation per task**, so ADR-004 N≥8 replication is nominal only and ADR-008
  caps at **`raw`**. It does not climb to `validity_passed`/`verified` on seed
  reliability, because there is none.
- **The KILL is still actionable at `raw`** because the direction is
  **run-replicated**: two independent dispatches (`1ce4091d28ad`,
  `685238278271`) with distinct timestamps, wall-times and error counts produced
  the **identical per-task pass pattern**. A GO gate that fails by −0.667 with the
  direction replicated across independent runs is safe to act on (don't build the
  infra) without a re-run.

## Contamination check

**Not required.** EXP-072 is an agent-orchestration comparison with no
fine-tuning and no train/eval overlap surface; the 2026-06-17 contamination
amendment applies to FT EXPs. `contamination_check: not-required`.

## Recommendations

1. **KILL the tiered-orchestration harness program** — do NOT build G4/G5/G6
   (ADR-050 orchestration infrastructure). The scaffolded pre-test settled the
   GO/KILL gate against building.
2. **Record the KILL as the third equal-compute MAS loss** against the
   single-agent-default doctrine (F-030 gate #5), alongside F-027 and F-040.
3. **State the claim as "did not earn its complexity," never "harmful."** The
   paired CI upper bound is exactly 0.000.
4. **If a stronger "MAS is harmful" claim is ever wanted**, re-run at **temp > 0**
   (real seed variance) and/or with a **wider task suite** to tighten
   [−0.667, 0.000] below zero. More temp-0 seeds add nothing.
5. **Do not read the MLflow / checkpoint `verified_rate`** for this run as a score
   — it is the null `verified` field (F-032 operational-gap trap).

## Followups (named, none committed)

1. Register EXP-072 in the DB experiments table + flip its doc status
   `planned → done` (the run landed; see §Experiment registration in the report).
2. (Conditional) temp>0 + wider-suite re-run only if a "MAS harmful" claim is
   pursued — not needed to act on the KILL.

## Source artifacts

- EXP: `docs/exp/EXP-072-orchestrator-vs-single-agent-integration.md` (pre-reg =
  commit; conductor swapped GLM-5.2 → qwen3-8b mid-band per the §Conductor
  selection amendment).
- Suite: `pbs-agent-integration-v0.1` (12 tightly-coupled multi-file integration
  tasks; agent-invisible hidden-pytest end-state gate).
- Driver: `scripts/exp072_orchestrator_integration.py` (`passed = score == 1.0`;
  `_trace_cell` emits no `verified` key).
- Metric-artifact source of the null field:
  `packages/lab-platform/src/lab/platform/exp_persistence.py`
  (`bool(record.get("verified"))`).
- Run-of-record: ExpRun `1ce4091d28ad`, pueue 333,
  `analysis/exp-072/trace-1ce4091d28ad.jsonl` (192 cells),
  `analysis/exp-072/checkpoint-1ce4091d28ad.json`.
- Corroborating (independent): ExpRun `685238278271`,
  `analysis/exp-072/paired-20260714/trace-685238278271.jsonl` — identical
  per-task pattern → direction run-replicated.
- MLflow: this run's scoreboard shows `verified_rate=0.0` — the null field, not
  the headline.
- Analysis (authoritative verdict): `analysis/exp-072/readout.md` +
  `analysis/exp-072/readout.json` (committed `62005c26`).
- Doctrine cross-links: `docs/findings/F-027-*` (pipeline loss),
  `docs/findings/F-040-*` (debate loss), `docs/findings/F-030-*` (single-agent
  default, gate #5), `docs/adr/ADR-070-*` (router, default-single independent of
  this), `docs/adr/ADR-050-*` (killed orchestration program).
