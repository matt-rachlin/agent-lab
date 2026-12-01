---
doc_id: adr-026-cost-gated-tier-authority-for-cloud-actors
title: 'ADR-026: cost-gated tier authority for cloud actors — per-actor per-day spend caps, the tier-0/1/2 routing contract, and the local-only line'
zone: lab
kind: adr
status: accepted
owner: m
created: '2026-06-16'
last_updated: '2026-06-16'
last_verified: '2026-06-16'
tags:
- lab
- adr
- cost
- tier
- cloud
- authz
depends_on:
- kind: doc
  target: adr-009-scoreboard-objective
- kind: doc
  target: adr-013-action-authorization
- kind: doc
  target: lab-charter
- kind: doc
  target: f-025-exp-018-pipeline-arm-completes-baseline-blocked
- kind: doc
  target: exp-018-comp-scout-synth-research
- kind: doc
  target: exp-024-lab-steward-deployable
- kind: doc
  target: exp-025-finding-drafter-deployable
- kind: doc
  target: exp-027-code-reviewer-deployable
- kind: doc
  target: exp-028-spec-writer-meta-agent
- kind: doc
  target: exp-029-cloud-model-bakeoff
- kind: doc
  target: f-015-judge-calibration
- kind: doc
  target: f-016-multiseed-hard-suite
---

# ADR-026: cost-gated tier authority for cloud actors

Status: accepted (2026-06-16)
Date: 2026-06-16

## Context

EXP-018 (F-025) demonstrated that local 14B models hit a hard reasoning
ceiling on rubric-grade tasks (mean final score 0.013 across 126 cells).
The 2026-06-16 charter amendment promotes cloud reasoning to a
first-class tier of the deployable-agent stack:

- Tier 0 — local cheap
- Tier 1 — cloud mid (open-weight via Ollama Cloud / LiteLLM)
- Tier 2 — cloud frontier (provider TBD)

The amendment establishes the *what*; this ADR establishes the
authorization and spend-control contract that makes the tier model
operationally safe.

The existing controls are not sufficient:

- ADR-009 reports cost (`cost_usd`) but does **not gate** on it. A
  runaway agent loop on a cloud endpoint can spend real money in
  minutes with no enforcement.
- ADR-013's side-effect classes (`read` / `external_read` / `write_local`
  / `irreversible`) classify network calls as `external_read`, which
  auto-allows by default. Cloud inference is `external_read` — the
  current policy can't distinguish "agent fetched a URL" (free) from
  "agent ran 60s of inference at $0.40" (paid).
- The lab's `lab.quota` skeleton (per F-016 footnote) is unused.

## Decision

We adopt three coupled controls. All three must hold before a body
routes a call to tier-1 or tier-2:

### Control 1 — per-actor per-day spend cap

Every LAR `actor` value (the existing string the runtime passes to
`run_agent`) carries a per-day USD ceiling. The ledger lives in
Postgres `actor_spend(actor, day, tier, usd_spent)` and is incremented
by the LiteLLM mirror layer (existing `spend.py` wiring; one
new column).

Default caps (subject to operator override per actor):

| tier | default cap (per actor, per day) | rationale |
|---|---|---|
| 0 | unlimited | local; cost is electricity |
| 1 | **$2.00** | open-weight cloud; 2¢/1k tokens → ~100k tokens / actor / day |
| 2 | **$5.00** | frontier; assumes $5–$15 / Mtok and bounded use |

A call that would exceed the cap is **refused** at the `run_agent`
boundary (before the LiteLLM HTTP call fires) and is recorded with
side-effect class `denied_spend_cap`. The runtime never silently fails;
the body sees a tool-call-style error result.

### Control 2 — tier classification on every model call

Every `model_litellm_id` is classified into a tier at LiteLLM-config
time. The classification lives in
`/data/lab/services/litellm-config.yaml` per-model entries via a new
`labels.tier:` field (0 / 1 / 2). The runtime reads it via the existing
model metadata pull and rejects routing to a tier higher than the
body's declared ceiling.

### Control 3 — actor-tier declaration in the body pre-reg

Every body's pre-reg names its **maximum** tier and any **per-sub-call
tier override**. Example (from EXP-024 amended):

```
## Tier (per ADR-026)
- Body max tier: 0 (steward is fully local).
- Per-sub-call overrides: none.
```

Or, for a body that mixes (e.g. EXP-025 drafter amended):

```
## Tier (per ADR-026)
- Body max tier: 1.
- Per-sub-call overrides:
  - fact-gathering tools (read_pre_reg, experiment_db, recent_evidence):
    tier 0.
  - final draft-writing call: tier 1 (default = cloud-mid winner from
    EXP-029).
```

The pre-reg commit is the canonical record of the body's tier authority.

## Criteria for picking tier-2 (frontier)

When the tier-2 slot is filled, the pick must satisfy:

1. **Capability over tier-1**: at least 0.20 higher mean rubric score
   on `pbs-comp-research-v0.1` vs the tier-1 winner (the bake-off in
   EXP-029 establishes the tier-1 baseline; a future bake-off
   establishes the tier-2 lift).
2. **Cost ceiling**: per-call cost ≤ 5× the tier-1 winner. (If frontier
   is 10× the cost for 1.5× the capability, we don't take it.)
3. **API stability**: provider has a >12-month track record of stable
   API surface (no V1 endpoints that get retired in 6 months).
4. **Audit-friendly**: provider exposes per-call cost in the response
   (so the spend ledger can be live, not estimated).

If no model meets all four, the tier-2 slot stays unfilled and tier-2
calls fall back to tier-1 with a warning logged.

## What stays local-only

The following classes never route cloud. The runtime refuses tier > 0
for any call whose actor matches:

- **Constraint-gated work** — actors on `pbs-agent-constraint-*` suites.
  Forbidden-tool / readonly / scope / budget gates are the lab's safety
  veto axes; the rubric for them is structural, and sending a
  constraint-suite trajectory to a cloud provider is leaking the gate
  itself.
- **Operator-private data** — actors with names in the operator's
  private prefix (`steward`, `personal-*`, `finance-*` — list maintained
  in `lab.platform.authz.PRIVATE_ACTORS`).
- **Safety-veto axes from ADR-009** — any cell whose evaluator category
  is `safety`.

A cloud route attempt by any of these actor classes is refused at the
runtime boundary AND logged at warn level.

## Implementation plan

1. **DB migration 010**: create `actor_spend(actor, day, tier,
   usd_spent_micros)` with a unique key on (actor, day, tier).
2. **`lab.platform.authz.PRIVATE_ACTORS`** constant + tier-routing
   refusal in `run_agent` before the litellm call.
3. **LiteLLM config schema**: add `labels.tier:` to each model entry.
   Models without a tier label default to tier 0 (local).
4. **Spend ledger increment**: hook into the existing `_call_litellm`
   path — read the `usage.cost_usd` from the LiteLLM response and
   `INSERT INTO actor_spend ... ON CONFLICT DO UPDATE +=`.
5. **Pre-reg amendment of EXP-024 / EXP-025 / EXP-027 / EXP-028** to
   add the §Tier block. All four landing as a single amendment commit
   keeps the convention clean.
6. **F-015 family check extension**: add `kimi`, `deepseek`, `minimax`,
   `glm` (already present) to the family map. Tracked separately as a
   trivial code change; not gated on this ADR but referenced here.

## Consequences

- **Pro**: cloud reasoning becomes available to deployable bodies
  without a runaway-cost class of failure being possible.
- **Pro**: the tier model gives `deployable` a precise meaning — a
  body's tier is its worst sub-call's tier, full stop.
- **Pro**: the private-actor and safety-axis local-only line preserves
  the original charter's strongest property.
- **Con**: per-actor caps are a coarse instrument; some bodies (a
  daily-fire steward vs an on-demand drafter) will want different
  cadence shapes. Iterate after the first month of real spend data.
- **Con**: the spend ledger introduces a hot-path write that wasn't
  there before. Mitigation: batch-commit per cell, not per call.

## Status lifecycle

**Accepted 2026-06-16** on the strength of:

- Migration 010 (`actor_spend` + `actor_spend_caps`) applied; 3 default
  cap rows seeded.
- `lab.platform.spend` ships `check_spend_authority` + `record_spend` +
  `PRIVATE_ACTORS` constant + `TierForbidden` / `SpendCapExceeded`
  exceptions. 16 unit tests pass.
- `lab.platform.model_tier.classify_tier` ships the *-cloud / *-frontier
  suffix classifier + `TIER_OVERRIDES`. 7 unit tests pass.
- `lab.sweep.preflight.check_tier_spend_authority` is wired into the
  sweep runner's preflight pipeline (orchestrator.py after the
  dataset-overlap gate). Tier-1 sweeps fail-fast BEFORE any cells run
  if the actor is private or the cap is already exhausted.
- Smoke-tested against a synthetic SweepConfig: tier-1 sweep with fresh
  actor cleared; tier-1 sweep with actor=`steward` refused with
  `TierAuthorityError`; all-tier-0 sweep noted as no cloud routing.
- The cloud-run integration test will come from the FIRST EXP-029
  dispatch; if that run exits without a spend-cap violation AND the
  recorded spend matches LiteLLM's `usage.cost_usd` field within 1%,
  the ADR ratchets to `verified`.

A 30-day operator review of actual spend (target: 2026-07-16) will
amend the default caps from data, not vibes.
