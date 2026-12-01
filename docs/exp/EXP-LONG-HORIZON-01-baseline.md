---
doc_id: exp-long-horizon-01-baseline
title: 'EXP-LONG-HORIZON-01: pbs-long-horizon-v0.1 exploratory baseline (qwen3-14b-q4,
  4 tasks, max_turns=30, single-seed kill-test)'
zone: lab
kind: exp
status: parked
owner: m
created: '2026-06-17'
last_updated: '2026-07-08'
last_verified: '2026-06-17'
tags:
- lab
- exp
- long-horizon
- exploratory
- pre-reg
depends_on:
- kind: doc
  target: lab-charter
- kind: doc
  target: long-horizon-agents-2026-06-17
- kind: doc
  target: adr-004-reliability-discipline
- kind: doc
  target: adr-030-episodic-memory-store
---

# EXP-LONG-HORIZON-01: long-horizon baseline (exploratory)

Date created: 2026-06-17
Status: parked
Pre-registered: this commit
Parent docs:
[long-horizon framing](../research/long-horizon-agents-2026-06-17.md);
[charter](../charter.md);
[ADR-004 reliability discipline](../adr/ADR-004-reliability-discipline.md)

## Pre-ADR-004 carve-out (named explicitly)

This is an **exploratory** experiment under ADR-004. It runs at **N=1
seed** as a kill-test on a brand-new suite. Any quantitative claim that
would gate a downstream decision needs an **N≥8 re-run** with bootstrap
CIs before grounding a finding above importance 5. The carve-out is named
here in the spirit of the audit-2026-06-15 trust-lifecycle: single-seed
results from this run can be cited only as "exploratory; N=1".

## Question

The lab has no shipped evidence that any of our local models can sustain
a coherent ≥30-turn agent loop on lab-shaped tasks (codebase forensics,
bug forensics, finding reproduction, multi-step state tracking). Can
`qwen3-14b-q4` (reasoning-off) attempt these tasks at all, given the
existing harness (no scratchpad tool, no episodic memory — just raw
`max_turns=30`, `tool_budget=40`)?

This is the **kill-test**: if no model finishes any task in this v0.1
shape, we know the bottleneck is harness state (not horizon length per
se) and the next investment is the scratchpad contract from ADR-030
(proposed), not more tasks.

## Hypotheses

- **H1 (life signal):** pass@1 ≥ 0.20 on the 4-task suite for
  `qwen3-14b-q4` reasoning-off (i.e., at least 1 of 4 tasks scored by the
  llm_judge as passing). Rationale: 0.20 ≈ "the model finished at least
  one task end-to-end"; below this we are not yet in long-horizon
  territory.
- **H2 (turn budget headroom):** tool calls per task ≤ 30 in ≥ 95% of
  cells (i.e., at most 1 cell hits the 40-call ceiling). If models are
  hitting the ceiling, the bottleneck is search/planning loops, not
  horizon.
- **H3 (non-empty completion):** every cell that does not error out
  returns a non-empty answer string (≥ 50 chars). This catches "model
  trained itself into silence at turn 28" failures — a known long-horizon
  failure mode.

## Kill criterion

**0 / 4** in the first batch (no task passes the llm_judge). On a kill,
do NOT iterate the suite — instead, write a 1-paragraph finding noting
that v0.1 of long-horizon could not even attempt these tasks at
max_turns=30, and pivot to landing ADR-030's scratchpad contract before
revisiting.

## Design

| Knob | Value | Note |
|---|---|---|
| Suite | `pbs-long-horizon-v0.1` (4 tasks) | this commit |
| Model | `qwen3-14b-q4` reasoning-off | lab tier-0 default |
| Seeds | **N=1** (exploratory carve-out) | flagged under ADR-004 |
| max_turns | 30 | suite-pinned |
| tool_budget | 40 | suite-pinned |
| Scaffold | react | runtime default |
| Scratchpad | **NONE in v1** | runtime has no scratchpad tool yet; tasks include `scratchpad_read` / `scratchpad_append` in their tool list so the runtime will surface "unknown tool" failures, which is the diagnostic signal we want |
| Judge | local llm_judge per rubric | reuses the existing judge wiring |

## Why include `scratchpad_*` tools in the suite when they're not implemented

The suite YAML lists `scratchpad_read` / `scratchpad_append` in every
task's tool block, but the runtime does not yet register either tool. We
deliberately want the first dispatch to **fail loudly on missing tools**,
because:

1. It produces the cleanest possible motivation for ADR-030 (a real,
   reproducible KeyError, not a hypothetical).
2. It establishes the "no-scratchpad baseline" against which the post-
   ADR-030 re-run will be compared. If H1 passes despite no scratchpad,
   ADR-030's urgency drops. If H1 fails because the model can't keep
   state, ADR-030 lands immediately.
3. It is consistent with archetype B's stack trace (which is *itself* the
   KeyError on `scratchpad.read`).

## Dispatch — GATED

Do not `lab sweep dispatch` this suite until:

- [ ] ADR-030 is `proposed` (slot reserved in this PR, doc to follow).
- [ ] A sweep YAML at `conf/sweep/long-horizon-baseline.yaml` is committed
      pointing at this suite + `qwen3-14b-q4`. (Not in this commit; see
      the next PR.)
- [ ] The runtime either (a) registers `scratchpad_*` as no-op stubs that
      return `"NOT IMPLEMENTED"`, or (b) the suite is amended to remove
      the tools before dispatch. Decision lives in the dispatch PR.
- [ ] User authorizes dispatch explicitly (CLAUDE.md autonomous mode does
      not authorize sweep dispatch by default).

## What this experiment does NOT establish

- It does not measure ADR-030's design quality (the contract isn't
  implemented yet).
- It does not compare local vs cloud at long horizon (we run local-only
  on the kill-test).
- It does not measure pass^k or any reliability metric — N=1 by design.
- It cannot ground a finding above importance 5 (ADR-004 floor).

## What success looks like

If H1 passes (≥1/4) at N=1, we know the local stack can at least attempt
≥30-turn loops. The next move is then ADR-030 + an N≥8 re-run; the
finding from *that* run is what can ground a public claim.

If H1 fails (0/4) — the kill — the lesson is "horizon alone isn't the
unlock; state is." That is itself a useful finding (and a quicker route
to the right next investment) than running an N=8 sweep on a dead-end
harness.

## Amendments

- 2026-06-17 — created.

Status flip 2026-07-08: parked - dispatch-gated since 2026-06-17, never run.
