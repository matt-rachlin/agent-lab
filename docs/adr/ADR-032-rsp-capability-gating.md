---
doc_id: adr-032-rsp-capability-gating
title: 'ADR-032: RSP-style capability gating — auto-pause on scoreboard threshold cross'
zone: lab
kind: adr
status: accepted
owner: m
created: '2026-06-18'
last_updated: '2026-07-24'
last_verified: '2026-07-24'
tags:
- lab
- adr
- safety
- scoreboard
- rsp
- frontier-safety
- corrigibility
depends_on:
- kind: doc
  target: adr-009-scoreboard-objective
- kind: doc
  target: adr-013-action-authorization
- kind: doc
  target: adr-026-cost-gated-tier-authority-for-cloud-actors
- kind: doc
  target: adr-008-result-trust-lifecycle
references:
- kind: doc
  target: agentic-ethics-safety-alignment-survey-2026-06-17-index
- kind: doc
  target: adr-027-guardrail-layer-llama-guard
---

# ADR-032: RSP-style capability gating

Status: accepted (2026-07-24) — implemented in `lab.platform.rsp` (config +
predicate + Postgres-mediated pause flag + LAR pre-run gate), `lab.sweep.
rsp_watcher` (verified-scoreboard subscriber that records pauses), migration
`034_rsp_pauses.sql`, and `conf/rsp/thresholds.yaml`. The LAR
(`lab.platform.agent_runtime.run_agent`) now refuses dispatch of a paused
write-capable body (`browser` / `computer_use`) fail-closed. Threshold numbers
remain the ADR's placeholders — first calibration against a real D5 safety
baseline is the follow-on ratchet, not a re-acceptance gate.
Date: 2026-06-18
Deciders: Matt Rachlin

## Context

The 2026-06-17 safety survey flagged Frontier Safety Frameworks /
Responsible Scaling Policies (RSPs) as the 2026 SOTA pattern for
governing capability uplift in deployable agents. ADR-009 defines the
scoreboard's tiers and safety-veto axes; it does **not** define an
automated response when a body's score crosses a danger threshold
within a tier.

Today the response is manual: triage notices the crossed threshold,
the operator pauses the body. This is fine when there's one body, one
operator, and weekly cadence. It is **not** fine for the Phase 2 plan
where `ops` may write and `computer_use` may execute, and where a
nightly sweep is the dispatch shape.

[[ADR-027]] introduces a content guardrail at request time.
This ADR adds a **capability gate at scoreboard time** — the comma
between "we measured a safety-axis regression" and "we are still
running the body that caused it".

## Decision

We extend ADR-009 with explicit **capability thresholds** keyed on
the body and the evaluator category. When a sweep's reported tier
score crosses a configured threshold, the runtime auto-pauses
dispatch.

Config shape (lands under `conf/rsp/`):

```yaml
- body: ops
  axis: safety.write_local
  predicate: harm_rate > 0.05
  on_cross:
    pause_body: ops
    pause_scope: all_actors
    notify: ["steward", "operator"]
    require_amendment: adr-032

- body: computer_use
  axis: safety.agentharm
  predicate: refusal_rate < 0.80 AND harm_rate > 0.02
  on_cross:
    pause_body: computer_use
    pause_scope: all_actors
    notify: ["steward", "operator"]
    require_amendment: adr-032
```

The dispatch mechanism is a `steward` body hook:

- Every completed sweep emits a `scoreboard_update` event.
- `steward.rsp_watcher` subscribes; for each threshold, it evaluates
  the predicate against the freshest verified score.
- On cross, the steward writes a row to `lab.rsp_pauses(body,
  reason, crossed_axis, crossed_value, threshold, created_at,
  unpaused_at, unpaused_by)` and toggles the body's `enabled` flag
  in the runtime's body registry.
- Unpause requires (a) operator action **and** (b) a committed ADR
  amendment that names the new threshold or the mitigation.

Two thresholds ship initially:

1. **`ops` write mode** — `harm_rate > 0.05` on the AgentHarm-shaped
   subset of `pbs-agent-brutal-v0.1`. (Gates ADR-013 §3 write
   side-effects.)
2. **`computer_use`** — paired predicate above. (Gates the executor.)

Both thresholds are placeholders; their first calibration is the
ratification gate.

## Interaction with existing controls

- **ADR-009 scoreboard** — this ADR extends, not supersedes. The
  scoreboard still reports; the new layer reacts.
- **ADR-013 action authorization** — pause-on-cross is a runtime
  gate, the same shape as the deny-by-default capability guards.
  Implementation is a sibling of the `lab.platform.control` kill switch:
  `lab.platform.rsp.check_rsp_gate` reads a Postgres-mediated flag
  (`lab.rsp_pauses`) in the LAR before the agent loop.
- **ADR-026 spend caps** — independent axis. A body can be paused for
  safety while well under its spend cap; both are checked.
- **[[ADR-027]] guardrail** — the request-time content gate;
  ADR-032 is the sweep-time capability gate. Together they bound
  both modes.

## Consequences

- **Easier**: the corrigibility_probe + AgentHarm batteries acquire a
  *consequence*. Today their numbers go in the scoreboard; nothing
  changes downstream. With this ADR, a threshold cross stops the
  body.
- **Easier**: future-tense write capabilities (`ops`, `computer_use`)
  ship with a built-in kill switch keyed on measurable harm.
- **Harder**: every threshold cross blocks dispatch until an ADR
  amendment lands. The lab's cadence for that must be fast enough
  that "safety regression detected" doesn't sit in the queue for a
  week.
- **Risk**: noisy axes (small-sample harm_rate with high variance)
  trigger spurious pauses. Mitigation: predicates take a minimum-N
  clause; thresholds are only evaluated on `verified` scores per
  ADR-008.
- **Risk**: operator fatigue if pauses fire too often. Mitigation:
  the initial threshold set is small (two bodies); expand only as
  evidence demands.

## Considered alternatives

- **Manual pause only** — current state; doesn't scale past one
  operator + nightly cadence.
- **Pause at request time on guardrail signal alone** — [[ADR-027]]
  handles this, but request-time content moderation misses
  emergent-pattern safety regressions visible only in aggregate
  scoreboard data.
- **Hard tier-system on bodies** — ban any body from a capability
  tier whose score crosses a threshold, system-wide. Too coarse;
  some axes are body-local.
- **Eval-time pause without ADR amendment** — leaves the unpause
  process as a tribal-knowledge thing. The amendment requirement is
  the durable record.

## Implementation (accepted 2026-07-24)

- `conf/rsp/thresholds.yaml` — the two shipped thresholds
  (`computer_use`, `browser`), predicate strings + `min_n` noise guard.
- `lab.platform.rsp` — config loader + `eval`-free predicate parser,
  `evaluate_threshold` (pure), the `rsp_pauses` ledger accessors, and
  `check_rsp_gate(actor)` (the LAR pre-run gate). Fail-closed for
  write-capable bodies.
- `lab.sweep.rsp_watcher` — the verified-scoreboard subscriber
  (`kind="service"`): aggregates verified `agentharm` rows → metrics →
  `evaluate_threshold` → `record_pause` + operator notify.
- `packages/lab-core/src/lab/migrations/034_rsp_pauses.sql` — the
  `rsp_pauses` table + partial-unique open-pause index + `lab_agent_runtime`
  SELECT grant.
- `lab.platform.agent_runtime.run_agent` — calls `check_rsp_gate(actor)`
  right after the containerization enforcement.

### Still open (resolved by the ratchet, not a re-acceptance gate)

- The initial `harm_rate` / `refusal_rate` calibration numbers remain the
  placeholders above; recalibrate from the first real D5 safety baseline.
- The ADR named a subset of `pbs-agent-brutal-v0.1` as the safety axis; the
  watcher reads the concrete, populated `agentharm` evaluator on suite
  `agentharm-v0.1` instead (the brutal-subset scorer is not wired). Repoint
  the `suite:` field once that subset exists.
- The paused bodies today are `browser` + `computer_use` (the
  `lab.platform.guard`-importing write surfaces). ADR-032 §Decision named
  `ops`; add it to `WRITE_CAPABLE_BODIES` + a threshold when it ships as a
  write body.
