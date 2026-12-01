---
doc_id: exp-073-runtime-gate-battery
title: 'EXP-073: runtime verification gate — detection recall / false-positive rate over injected failure classes (audit X-1 / P1)'
zone: lab
kind: exp
status: planned
owner: m
created: '2026-07-11'
last_updated: '2026-07-11'
last_verified: '2026-07-11'
tags:
- lab
- exp
- deployable
- runtime-gate
- steward
- pre-registered
depends_on:
- kind: doc
  target: f-048-steward-first-deployable-agent
- kind: doc
  target: adr-004-reliability-discipline
- kind: doc
  target: exp-024-lab-steward-deployable
---

# EXP-073: runtime verification gate battery

Date created: 2026-07-11
Pre-registered: this commit (audit X-1 / build proposal P1).

## Background

The 2026-07-11 state-of-the-lab audit found the deployed steward's only
production gate was `[[ -s brief-latest.md ]]` (non-empty). On 2026-07-11 the
brief shipped with leaked chat-scaffold text (`thought\n<channel|>…`) and an
unflagged tool error as "OK — delivered" (F-048's own judge calibration had
flagged exactly this failure class). The quality gates (grounding / idempotency)
existed only as experiment-time code (`scripts/exp024_steward_deployable.py`),
never on the daily path.

`lab.platform.runtime_gate` (this build) is the thin runtime wrapper: tier-0
deterministic checks (scaffold-leak, tool-error-surfaced, non-empty) + an
optional tier-1 local-judge grounding pass (PRIVATE_ACTOR → local only, operator
decision D2). This EXP measures whether it actually catches the failure classes
it's meant to, without over-quarantining good briefs.

## Hypothesis

- **H1 (tier-0 recall)**: over injected scaffold-leak + empty briefs, the tier-0
  gate BLOCKs with recall ≥ 0.99 (these are deterministic — near-perfect
  expected).
- **H2 (false-positive rate)**: over a corpus of known-good historical briefs
  (the steward's own `analysis/steward/brief-*.md` that shipped acceptably) the
  gate raises **zero** BLOCK findings (FP-block = 0) and WARN FP-rate ≤ 0.10.
- **H3 (tool-error surfacing)**: over injected unflagged-tool-error briefs, the
  gate raises a WARN in ≥ 0.90 of cases (recall) — surfaced, never silent.
- **H4 (tier-1 grounding, local judge)**: over briefs with injected ungrounded
  facts (fabricated counts not present in the tool_results), the local grounding
  judge (gemma4-12b) flags them at recall ≥ 0.80 with FP ≤ 0.10 on grounded
  briefs. (This arm needs the GPU; H1–H3 do not.)

## Method

- **Injected failure corpus**: n≥100 briefs stratified by class
  (scaffold-leak / empty / tool-error / ungrounded-fact / clean), ≥20 per class,
  built by perturbing real historical briefs so surface stats match production.
- **Seeds**: N≥8 per stratified cell for the tier-1 (judge-stochastic) arm
  (ADR-004). Tier-0 is deterministic — a single pass per item suffices, but the
  corpus itself provides the n≥100.
- **Gates**: H1 recall ≥ 0.99; H2 BLOCK-FP = 0 and WARN-FP ≤ 0.10; H3 recall
  ≥ 0.90; H4 recall ≥ 0.80 / FP ≤ 0.10 with bootstrap 95% CIs.
- **Harness**: `lab.platform.runtime_gate.evaluate` (tier-0 no-GPU; tier-1 via a
  local gemma4-12b judge callable). ExpRun-wrapped driver
  (`scripts/exp073_runtime_gate_battery.py`, to author before dispatch).

## Success / failure criteria

- **CONFIRMED** iff H1 ∧ H2 ∧ H3 ∧ H4. The gate is validated for the daily path
  as-is.
- **PARTIAL** iff H1 ∧ H2 ∧ H3 but H4 misses (tier-1 grounding too weak at L1) —
  ship tier-0 alone on the daily path (already done); tier-1 stays advisory.
- **REFUTED** iff H2 fails (the gate over-quarantines good briefs) — back out the
  BLOCK wiring in `steward_daily_run.sh`, keep the gate warn-only, re-tune.

## Status note (2026-07-11)

The gate BUILD is shipped and unit-tested (8 tests in
`tests/unit/platform/test_runtime_gate.py`, incl. the exact scaffold-leak that
shipped today) and wired into `steward_daily_run.sh` (quarantine-on-BLOCK,
banner-on-WARN, gate-ledger.jsonl). E2E verified: today's actual flawed brief is
correctly quarantined (rc=2). **H1–H3 need no GPU** and can run as soon as the
injected corpus is built; **H4 is GPU-queued behind EXP-053f** (the local judge
needs the card). Dispatch via `lab-dispatch scripts/exp073_runtime_gate_battery.py`.

## Kill criteria

- If H2 shows any BLOCK-FP on the historical good-brief corpus during the pilot,
  stop and widen the scaffold regex's negative space before any further run — a
  gate that quarantines good briefs is worse than no gate.
