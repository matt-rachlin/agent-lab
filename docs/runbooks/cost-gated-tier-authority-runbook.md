---
doc_id: runbook-cost-gated-tier-authority
title: 'Cost-gated tier authority: operator runbook for ADR-026'
zone: lab
kind: guide
status: active
owner: m
created: '2026-06-17'
last_updated: '2026-06-17'
last_verified: '2026-06-17'
tags:
- lab
- guide
- adr-026
- cost
- tier
- runbook
depends_on:
- kind: doc
  target: adr-026-cost-gated-tier-authority-for-cloud-actors
- kind: doc
  target: adr-013-action-authorization
---

# Cost-gated tier authority: operator runbook for ADR-026

This is the **operator** view of ADR-026 — the day-to-day decisions
about which actors run at what tier and what gates fire when. The
ADR is the contract; this runbook is the cookbook.

## The three controls in plain English

ADR-026 gates cloud actor usage with three mutually-reinforcing
controls:

1. **Per-actor allowlist (hard).** Only actors NOT in `PRIVATE_ACTORS`
   may route at tier ≥ 1. `steward`, anything starting with
   `private-`, `finance-`, or `personal-` is hard-coded local-only.
   The check is in `lab.platform.spend.is_private_actor()` —
   tampering with PRIVATE_ACTORS without a corresponding ADR
   amendment is a policy violation.
2. **Per-actor per-day spend cap (soft-with-fail-closed).** A row in
   `actor_spend_caps(actor, tier, cap_micros_per_day)` declares the
   maximum dollar value (in micros) that actor may spend at that
   tier per UTC day. A missing row falls back to the `*` default;
   missing `*` row = unlimited (the local tier-0 default). The
   gate fires fail-closed: a query failure raises and the cell
   does not run.
3. **Tier classification of the model.** `classify_tier()` returns
   0 for local Ollama models, 1 for Ollama Cloud, 2 for hosted
   frontier (Anthropic / OpenAI / Google). Cells inherit their
   tier from the model they invoke.

## What runs the gate, and when

The gate fires in two places:

- **Preflight** (`lab.sweep.preflight.check_tier_spend_authority`):
  before any cell dispatches. Raises `TierAuthorityError` if the
  sweep's actor cannot use the routed tier, OR if the per-day cap
  is already exhausted.
- **Per-cell record-spend** (`lab.sweep.runner.persistence._insert_run`,
  added 2026-06-17 wave 5): after a cell completes with
  `cost_usd > 0`, increments `actor_spend(actor, day, tier)`. The
  next cell's preflight will see the higher cumulative spend.

The pre-call check (`check_spend_authority`) inside
`lab.platform.spend` is the same logic exposed for non-sweep
callers — agents, ad-hoc scripts. Use it wherever a cloud LLM call
is about to fire from outside the sweep machinery.

## Day-to-day operator decisions

### Adding a new actor

```sql
-- Default: tier-0 unlimited (no row needed).
-- To allow tier-1 with a daily $5 cap (micros = USD × 1e6):
INSERT INTO actor_spend_caps (actor, tier, cap_micros_per_day)
VALUES ('my-new-actor', 1, 5000000)
ON CONFLICT (actor, tier) DO UPDATE
  SET cap_micros_per_day = EXCLUDED.cap_micros_per_day;
```

If the actor is **inherently private** (consumer-facing assistant,
financial automation, personal notes), prefix its name with
`private-` / `finance-` / `personal-`. PRIVATE_ACTORS routing is
hard-coded; no row can override.

### Raising a cap mid-day

Bump the row, no service restart needed. The next call re-reads.

```sql
UPDATE actor_spend_caps SET cap_micros_per_day = 20000000
WHERE actor = 'bakeoff-tier1' AND tier = 1;
```

### Reviewing today's spend

```sql
SELECT actor, tier, usd_spent_micros/1e6 AS usd_spent,
       call_count, last_call_at
  FROM actor_spend
 WHERE day = CURRENT_DATE
 ORDER BY usd_spent_micros DESC;
```

### Diagnosing a refused sweep

Symptom: `TierAuthorityError` on `lab sweep run`. Three causes,
in priority order:

1. **PRIVATE_ACTORS routing.** Read the error — it'll say
   `actor=foo is forbidden from tier-1`. Fix: pick a non-private
   actor, OR re-route the sweep to a local tier-0 model.
2. **Cap exhausted.** Error reads `today's spend is at or above
   the cap`. Fix: raise the cap (see above) if the spend is
   legitimate, OR wait until UTC midnight, OR investigate the
   spend (the `last_call_at` column tells you whether the rate is
   reasonable).
3. **Cap row missing AND `*` row missing.** Error reads the
   actor name + tier but cap_micros is null. Fix: insert the cap
   row.

## The "no cost data" failure mode

The 2026-06-17 D2 wire-up fires `record_spend` only when
`cost_usd > 0`. Many cell paths today leave `cost_usd=None`
(the runner comment says "filled in Phase 4 from LiteLLM spend
ledger"). Until the LiteLLM pull lands, **the spend ledger
underestimates real spend** for those cells.

Operational consequence: the gate does NOT catch cap exhaustion
for cells that don't populate `cost_usd`. The preflight check
still runs, but it reads the (incomplete) ledger.

Mitigation: use the **HAL cost-per-pass proxy column**
(`lab analyze report SLUG` → `cost_per_pass_by_model`) as a
secondary check. It uses `tokens_total` directly, so it's
ground-truth from the run row, not the ledger.

The fully-correct fix is a per-call hook into LiteLLM's
`/spend/logs` endpoint that mirrors back to `actor_spend`.
Tracked as D2-followup; not in this runbook's scope.

## What the lab has decided we won't gate

- **Token volume.** ADR-026 is about *dollar* spend. Tokens are a
  proxy for cost and a proxy for capability; cap them via the
  body's `max_tool_calls` and `max_tokens`, not via the cost gate.
- **Per-call dollar caps.** The gate is per-actor per-day, not
  per-call. A single $50 call would land if the actor's daily cap
  allowed it; bodies should set their own max_tokens for per-call
  safety.
- **Tier-0 ("local") spend.** Local Ollama models cost nothing in
  USD by definition (electricity is not modeled). Cap them via
  GPU lease (`lab.platform.model_pool.lease`) not via
  `actor_spend_caps`.

## Status as of 2026-06-17

- Preflight gate: live, exercising every sweep dispatch.
- Per-cell record_spend: just landed (D2 wave 5 wire-up).
- PRIVATE_ACTORS canonical list: `steward` + `private-*` +
  `finance-*` + `personal-*` (see `lab/platform/spend.py`).
- Cap rows in DB (as of writeup): bakeoff-tier1 at $20/day.
- Audit hook: `lab.observability.spend.audit` planned but not
  shipped.

Cross-reference: [[runbook-authority-union-trust-pattern]] for the
composition-tier rule (max-tier wins), which interacts with this
runbook when the composition includes a cloud-tier sub-agent.
