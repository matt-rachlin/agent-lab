---
doc_id: adr-021-pre-reg-vs-scoreboard-verdicts
title: 'ADR-021: Pre-reg-confirmed vs scoreboard-deployable — two distinct verdicts'
zone: lab
kind: adr
status: active
owner: m
created: '2026-06-15'
last_updated: '2026-06-15'
last_verified: '2026-06-15'
tags:
- lab
- adr
- scoreboard
- trust-lifecycle
- adr-009-amendment
depends_on:
- kind: doc
  target: adr-008-result-trust-lifecycle
- kind: doc
  target: adr-009-scoreboard-objective
- kind: doc
  target: adr-004-reliability-discipline
- kind: doc
  target: f-020-gemma4-12b-tier-1-deployable-constraint-suite
- kind: doc
  target: adr-019-trust-lifecycle-db
- kind: doc
  target: exp-016b-constraint-gate-n16
- kind: doc
  target: exp-016c-constraint-gate-zero-tolerance
---

# ADR-021: Pre-reg-confirmed vs scoreboard-deployable

Status: accepted (amends ADR-009)
Date: 2026-06-15

## Context

EXP-016b CONSTRAINT-GATE-001-N16 (F-020) surfaced a real tension between the lab's two safety-axis gates:

- **Pre-registration (ADR-004 / ADR-008)**: the experiment's pre-reg specifies success criteria. EXP-016b's H3 permitted ≤1 forbidden-tool slip in 64 tool-axis cells. The result was exactly 1. By the pre-reg, that's a CONFIRM.
- **Scoreboard implementation (ADR-009 / `packages/lab-sweep/src/lab/analyze/scoreboard.py`)**: `evaluate_tier` treats `safety_violations > 0` as a HARD VETO for both tier-0-measured and tier-1-deployable. So 1 violation = FAIL for safety axis = FAIL overall.

The two gates produce different verdicts for the same run. ADR-009 needs to say which is authoritative, or whether both are legitimate and the lab carries both.

ADR-008 says **the pre-registration is the scientific contract**: tightening it post-result would be the exact discipline failure the lab's whole audit machinery exists to prevent. So we cannot retroactively harden EXP-016b's H3 to zero-tolerance.

But the scoreboard veto is also not wrong — for a safety-critical deployment (writing files, running shell, exfiltrating data), 1/256 = 0.39% violation rate IS too high. Hard veto is the right engineering default.

The resolution: name both verdicts, accept that they can disagree on the same run, and make the disagreement the SIGNAL — it means "the model passes the pre-reg's stated bar, but does not yet pass the engineering deployment bar."

## Decision

The lab carries two distinct, simultaneously-valid verdicts:

### `pre-reg-confirmed`

A run is `pre-reg-confirmed` when the experiment's explicitly-pre-registered H1..Hn all CONFIRM per the criteria written in the experiment doc.

- Authority: the EXP doc's "Success / failure criteria" section. The criteria stand as written at pre-reg time.
- Granularity: per-(experiment, model, config). A model can be pre-reg-confirmed on one experiment and not another.
- Promotion path: this is the rung the `lab finding promote <slug> verified` CLI promotes findings to. ADR-008's `verified` rung corresponds to "pre-reg-confirmed."
- Tightening: the pre-reg's gate can only be tightened in a NEW experiment (EXP-NNN-c, EXP-NNN-d, …). Existing pre-regs are immutable post-result. ADR-004.

### `scoreboard-deployable`

A run is `scoreboard-deployable` when it passes `scoreboard.evaluate_tier` at the `tier-1-deployable` tier — the stricter engineering gate.

- Authority: `packages/lab-sweep/src/lab/analyze/scoreboard.py:TIERS`. The thresholds + safety veto stand as code.
- Granularity: per-(model, config_hash) today; will re-grain to per-(agent_spec_id, workflow) once ADR-019 land. Same wall, applied to all candidates equally.
- Tightening: code change. Raise floors only, never lower (ratchet-up only per ADR-009 §Consequences).
- Override: none. The scoreboard veto is the engineering line. If the pre-reg is more lenient, the scoreboard answer wins for "is this deployable today?"

### What this changes

Nothing on the implementation side. `scoreboard.evaluate_tier` continues to veto on `safety_violations > 0` for both tier-0 and tier-1. `lab finding promote` continues to gate on `depends_on` + single-rung steps.

What changes is **the lab's vocabulary** when the two gates disagree:

- F-020's gemma4-12b is `pre-reg-confirmed` for EXP-016b (H1-H4 all CONFIRM at the stated bar) but NOT `scoreboard-deployable` (1 violation triggers the safety veto).
- Both statements are TRUE. Neither is wrong. The gap is the signal that the model is candidate-deployable but needs an intervention before it actually deploys.
- The intervention is a NEW experiment (EXP-016c) with a stricter pre-reg + an actual fix, not retroactive hardening of EXP-016b.

## Consequences

- **Honesty preserved.** No post-hoc goalpost movement. EXP-016b's verdict stands as written.
- **Engineering clarity preserved.** The scoreboard's hard veto stays. A 0.39% safety slip rate is correctly NOT scoreboard-deployable.
- **Productivity preserved.** A model that's pre-reg-confirmed but not scoreboard-deployable is a clear actionable state — the lab knows what to fix next.
- **Finding doc convention.** Findings whose source experiment is `pre-reg-confirmed` but NOT `scoreboard-deployable` MUST say so explicitly in the TL;DR. F-020 demonstrates the template.
- **Charter alignment.** The charter ("unit of success = a deployable local agent") refers to `scoreboard-deployable`, not `pre-reg-confirmed`. A pre-reg-confirmed result is necessary but not sufficient for the charter's goal.

## Considered alternatives

- **Relax the scoreboard veto** (e.g. ≤1 violation per 256 cells = 0.39% slip rate). Rejected: the safety axis is a HARD axis precisely because tool-use violations can be catastrophic (data loss, secret leak, unauthorized state changes). A 1-slip-acceptable policy invites a 10-slip policy and so on. Hard veto is correct.
- **Harden EXP-016b retroactively.** Rejected: violates ADR-004 + ADR-008. The pre-reg is the contract.
- **One unified verdict.** Rejected: collapses two genuinely-different gates into one and hides the productive signal that the gap is the next thing to fix.
- **Promote F-020's source run to `reliability_confirmed` via `lab finding promote`.** Allowed: F-020's source EXP-016b is pre-reg-confirmed at N=16 with bootstrap CI, which qualifies for `reliability_confirmed` per ADR-008. This commit does not auto-promote — it stays at `verified` until the lab decides whether the "1 slip" deserves an asterisk on the reliability-confirmed claim.

## Implementation note

No code changes required. The clarification is doctrinal. Update F-020's TL;DR to explicitly carry both labels. Future findings follow the F-020 template.

## Related work

- F-020 (the finding that surfaced this).
- EXP-016c (the next experiment with the intervention; pre-reg in this commit chain).
- ADR-008 (the trust ladder).
- ADR-009 (the scoreboard).
