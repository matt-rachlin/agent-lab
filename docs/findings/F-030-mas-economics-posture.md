---
doc_id: f-030-mas-economics-posture
title: 'F-030: MAS economics posture — token-volume cost proxy works, per-stage cost ledger is the missing gate; lab cost at $3.26 / 7159 calls over the EXP-029/030 campaign sits 5× below ADR-026''s $20/day cap'
zone: lab
kind: finding
status: active
owner: m
created: '2026-06-17'
last_updated: '2026-06-18'
last_verified: '2026-06-18'
tags:
- lab
- finding
- mas
- economics
- cost
- adr-026
- adr-014
- hal
- f-026
- f-027
depends_on:
- kind: doc
  target: mas-survey-2026-06-17-index
- kind: doc
  target: plan-master-2026-06-17
- kind: doc
  target: adr-026-cost-gated-tier-authority-for-cloud-actors
- kind: doc
  target: adr-014-composition-multi-agent
- kind: doc
  target: f-026-exp-029-cloud-bakeoff-preliminary
- kind: doc
  target: f-027-exp-030-v1-pipeline-underperforms-verifier-overcorrection
- kind: code
  target: packages/lab-sweep/src/lab/analyze/queries.py
- kind: doc
  target: exp-029-cloud-model-bakeoff
- kind: doc
  target: exp-030-comp-composition-with-cloud-winners
- kind: doc
  target: adr-004-reliability-discipline
- kind: doc
  target: adr-008-result-trust-lifecycle
- kind: doc
  target: f-028-rag-integration-posture
- kind: code
  target: packages/lab-observability/src/lab/observability/cost.py
- kind: code
  target: packages/lab-sweep/src/lab/sweep/runner/persistence.py
importance: 2
---

# F-030: MAS economics posture — what F-026/F-027 actually measured + survey-anchored gaps

trust_level: raw

Date: 2026-06-17
Source: cross-cut of the 14-doc `docs/research/mas-survey-2026-06-17/`
(esp. `mas_economics_cost.md` + `when_not_mas.md`),
`packages/lab-sweep/src/lab/analyze/queries.py` (`cost_per_pass_by_model`),
and direct queries against `experiment_runs` + `actor_spend` for the
two completed cloud campaigns (BAKEOFF-TIER1-001, COMP-CLOUD-WINNERS-001).
No new experiment dispatched — this is a posture finding stitching the
cost evidence F-026/F-027 already produced.

## TL;DR

At the lab's current cloud tier (Ollama-Cloud Pro routed via LiteLLM
proxy, five `*-cloud` actors), the **token-volume proxy is the only
working cost signal**: `experiment_runs.cost_usd` is NULL on all
1561 + 256 cells of EXP-029 and EXP-030 v1, but `actor_spend` (pulled
via `lab analyze spend-pull`) shows $3.2602 in true LiteLLM spend over
7159 calls across the two-day campaign — well under ADR-026's $20/day
per-actor cap (highest day: $2.02). The HAL "$0.50/cell" headline gate
is met by ~100× margin; the Princeton "100× cost for 1% accuracy"
antipattern is not the failure mode the lab hit. The actual failure
mode in F-027 was a 92.2% **verifier over-correction** — composition
hurt the rubric score relative to single-agent, at functionally
identical token cost.

**Posture**: cost-cap enforcement is operationally broken at the
per-cell seam (cost_usd=0 in `experiment_runs`), but the spend ledger
seam works (`actor_spend` is populated via the proxy ledger pull).
The MAS-specific economics signals the 2026 survey calls
load-bearing — **cost-per-pass on the Pareto frontier**,
**per-stage cost attribution**, **adaptive routing by instance
difficulty** — are partially wired (`cost_per_pass_by_model` exists)
or absent (no per-stage cost; no router). Until per-cell cost
populates and per-stage cost attribution lands, the lab cannot
empirically test the "is MAS worth its token premium?" claim on its
own task suite.

## What the campaign actually cost

### Token-volume per cell (deterministic, from `experiment_runs`)

| campaign | n cells | avg tokens_in | avg tokens_out | avg latency_ms | sum_cost_usd |
|---|---:|---:|---:|---:|---|
| BAKEOFF-TIER1-001 (EXP-029) | 1561 | 5721 | 1790 | 29136 | **NULL** (all rows) |
| COMP-CLOUD-WINNERS-001 (EXP-030 v1) | 256 | 5423 | 901 | 50903 | **NULL** (all rows) |

The cost column is the per-cell ground truth and it's empty — every
runner cell records token counts but the proxy callback that fills
`cost_usd` is broken at the runner seam. F-026 v2 documented this gap
as "the spend tracking pipeline at the proxy → ledger seam is broken"
and F-027 H3 + H5 both verdict-met "VACUOUSLY" on the same gap.

### Spend ledger — what the proxy actually saw

`lab analyze spend-pull bakeoff-tier1 --since 2026-06-17T02:00:00Z`
upserted into `actor_spend`:

| actor | day | tier | usd | call_count |
|---|---|---:|---:|---:|
| bakeoff-tier1 | 2026-06-17 | 1 | $1.2424 | 2737 |
| bakeoff-tier1 | 2026-06-16 | 1 | $2.0178 | 4422 |

**Total tier-1 spend over the two-day EXP-029 + EXP-030 v1 campaign:
$3.2602 across 7159 calls.** Highest single-day actor spend: $2.02
(2026-06-16) — well under ADR-026's $20/day per-actor cap (~10% of
the cap fired). Per F-026 v3 cap-scan amendment, per-cell rate at
256 cap-scan cells = **$0.005/cell** (50× under the H3c $0.25 target,
~100× under the HAL canonical $0.50/cell).

The spend ledger seam **works** (the proxy → `actor_spend` upsert
fires when called manually); the per-cell `experiment_runs.cost_usd`
seam **doesn't** (callback never wires the proxy response into the
runner's persistence path). The two seams are independent.

## Per-stage cost — the MAS-specific gap

The 2026 MAS survey's `mas_economics_cost.md` names "cost
decomposition: where the tokens go" as the central MAS-specific
analysis: per-agent count k, per-turn depth t, per-context-accumulation
quadratic. The lab's two-stage pipeline (researcher → verifier) gives
the simplest possible test of that decomposition: how do tokens divide
between the two stages, and how does that division change with cell
outcome?

**The lab cannot answer that question today.** `experiment_runs` is
keyed at the cell level, not the stage level. F-027's per-config table
gives end-to-end token totals (pipeline n=126: mean tokens_in 5423,
tokens_out 901; single-agent n=128: comparable totals from the F-027
audit table), but there's no per-stage cost row. The cost attribution
that `composition_attribution` does for **errors** (verifier 118 /
both 8 / researcher 2) has no economic counterpart.

The MAS economics finding the survey would have us write — "at what
point does the verifier earn its token cost?" — is unanswerable
without:

1. A per-stage `tokens_in` / `tokens_out` column or sidecar.
2. A `cost_per_stage_per_pass` analyze query (analogue to the
   existing `cost_per_pass_by_model`).
3. Pricing rows in `litellm-config.yaml` for the five `*-cloud`
   models so end-to-end `cost_usd` actually populates.

Items 1 + 2 are pure-code work; item 3 was landed for EXP-029 v2
(commit 85a5b94 per F-026 v2) but didn't propagate to the runner's
cost-recording path — which is the broken seam.

## What F-026 + F-027 told us about MAS economics

### Cost-per-pass at functional zero

F-027's headline: pipeline arm scored **0.0%** vs single-agent
**5.5%** on `llm_judge_research_grounded`. The cost-per-pass
denominator is sum_passed; for the pipeline arm it is **zero**. The
`cost_per_pass_by_model` query (`packages/lab-sweep/src/lab/analyze/queries.py:80`)
handles the zero-denominator case (`GREATEST(SUM(...), 1)`), so the
query returns `cost_total_usd / 1` — which is well-defined but
operationally a divide-by-the-sentinel. The two-stage pipeline at
this rubric is **literally infinite cost-per-pass**; it has no
economically defensible position on the cost-accuracy Pareto frontier.

### MAS premium = 0× (because cost_usd = 0)

The survey's central worry — paying 10-100× more tokens for 1-3%
accuracy gains — is invisible from the in-tree data: token totals
**are** ~the same on both arms (single-agent does its own multi-turn
react loop), and `cost_usd` is zero on both. The HAL Princeton
"$20-50/task vs <$1 single-agent" gap doesn't apply because:

- The five `*-cloud` actors are priced at ~$0.20/M in + $0.80/M out
  (proxy rates), so a 5-6k input / 1-2k output cell is **$0.002-0.005**,
  not $20-50.
- Both arms use the same tool inventory (per F-027), so the
  per-stage token decomposition would be the discriminating signal,
  and it's not in the table.

The lab's economic regime is **two orders of magnitude below the
public HAL data** — at $0.005/cell × 256 cells = $1.28 for an entire
sweep, the "cost of a bad MAS choice" is operationally insignificant
relative to wall-clock cost. That changes if the lab scales to N=8+
seeds × N=16+ tasks × N=5+ models × N=4+ caps × N=4+ arms = ~10k+
cells per campaign at ~$50, but it's not the binding constraint
today.

### Token-volume IS the cost signal that worked

F-026 v3 (cap-scan amendment) confirmed H3c — per-cell cost ≤
$0.25 — using **proxy rates × token volume**, not the `cost_usd`
column:

> H3c — per-cell cost ≤ $0.25 even at cap60 — **CONFIRMED**.
> `lab analyze spend-pull bakeoff-tier1` pulled the LiteLLM ledger
> and upserted into `actor_spend`: today $1.2424 USD over 2737
> calls; yesterday $2.0178 over 4422 calls. At 256 cap-scan cells
> today, **$0.005 per cell** — fifty× below H3c's $0.25 target.

The token-volume proxy is the only working cost signal at the lab's
current scale.

## What the MAS survey adds — gates the lab doesn't enforce

From `docs/research/mas-survey-2026-06-17/mas_economics_cost.md` +
`when_not_mas.md`, mapped to in-tree status:

| survey signal | in-tree status | gate |
|---|---|---|
| **Cost-per-pass curve** (HAL canonical) | partial — `cost_per_pass_by_model` query exists; needs non-zero `cost_usd` to be meaningful | gated on the runner-side cost seam |
| **Pareto-frontier dominance check** before adopting MAS | absent — no Pareto plot in `lab analyze` | candidate analyze CLI |
| **Cost decomposition across k (agents) × t (turns) × context** | absent — no per-stage cost; per-turn cost only via cap-scan campaigns like F-026 v3 | gated on per-stage token recording |
| **Adaptive orchestration / cost-aware routing** (AdaptiveMAS / EcoAssistant / FrugalGPT cascade) | absent — `lab.bodies.router` exists as a stub; no calibrated confidence signal feeding it | candidate F-NNN |
| **Single-agent strong baseline before MAS** | partial — F-027 ran the baseline; lost to the pipeline only by 92.2% verifier over-correction, but that IS the single-agent-wins outcome the survey predicts | the survey's heuristic is vindicated; lab needs to default to single-agent until MAS evidence beats it |
| **N≥8 seeds + bootstrap CI** (ADR-004) for any MAS claim | present in pre-reg discipline | ADR-004 is the standing gate |
| **Anthropic's 15× tokens / ~90% lift threshold** for research breadth-first tasks | not measured — the lab's research-fanout / mixture_of_agents bodies exist but have no campaign | candidate EXP-NNN |
| **MAST failure taxonomy attribution** (Cemri et al.) | present — `composition_attribution` table; F-027 cleanly attributed 92.2% to verifier | this IS the lab's contribution; F-027 demonstrates it works |
| **Cognition "Don't Build Multi-Agents" share-full-context heuristic** | absent — no "single-threaded with compression" body shape | candidate body |
| **Inter-agent prompt injection defense** | absent — survey-identified gap; master plan §5 row 6 names the runbook | gated on a first attack surface |
| **Bound t ≤ 3 and k ≤ 3 empirically** | partial — F-026 v3 cap-scan ran t ∈ {8, 16, 30, 60}, not the t ≤ 3 zone; needed for the survey's "saturation by t=3" check | follow-up cap-scan |

## What this means

- **The lab's economic regime is two orders of magnitude below
  public HAL numbers.** At ~$3/day total tier-1 spend the
  "MAS-is-expensive" pressure point isn't binding yet. That changes
  if (a) scoreboard EXPs grow to ~10k cells per campaign, (b) the
  lab adopts a more expensive cloud tier (e.g. Anthropic's API for
  judge ensembles), or (c) campaigns iterate weekly.
- **The cost gate that IS broken is enforcement, not budget.**
  `experiment_runs.cost_usd` being zero means ADR-026's per-cell cap
  cannot fire at the runner — the spend ledger pull is the workaround
  but it runs out-of-band. A real-time cap requires the runner-side
  cost callback, which has been the open gap since F-026 v1.
- **F-027's verifier over-correction is the lab's "MAS is wrong
  shape" finding**, not "MAS is too expensive." The two-stage shape
  was harmful (-5.5pp on judge_research, -28.1pp on judge_quality)
  at functionally identical token cost. That's a coordination
  failure (MAST FC2: inter-agent misalignment, 36.9% of all MAS
  failures per Cemri et al.) — exactly what the survey predicts and
  what `composition_attribution` was built to capture.
- **The survey's canonical "do this before adopting MAS" checklist
  maps onto open lab gaps**: single-agent baseline (✅ ran), Pareto
  dominance check (❌), N≥8 seeds + bootstrap CI (✅ pre-reg policy),
  per-instance adaptive routing (❌ no calibrated confidence signal
  on any body), per-stage cost decomposition (❌). 3 of 5 gates
  are wired; the missing two are the next-quarter work.

## Trust caveats per ADR-008

- `trust_level: raw`. This finding is a synthesis across the
  survey + two prior `raw` findings (F-026, F-027) + DB queries.
  No new measurement.
- The token totals are deterministic. The `actor_spend` numbers
  come from the LiteLLM proxy ledger, pulled into the lab DB —
  trustworthy at the call-count + dollar level, but the per-actor
  breakdown for the two campaigns relies on the actor label
  passing through the proxy correctly (the EXP-030 v1 sweep used
  the same `bakeoff-tier1` actor, so the $2.02 + $1.24 totals
  conflate the two campaigns — not separable as billed).
- The "$0.005/cell" rate is a F-026 v3 amendment claim, not
  reverified here.
- This finding cannot be cited as a deployable-cost result. It
  documents the cost-instrumentation posture and names the gates.

## Source artifacts

- Survey: `docs/research/mas-survey-2026-06-17/`, especially
  `mas_economics_cost.md` and `when_not_mas.md`.
- Cost-per-pass query: `packages/lab-sweep/src/lab/analyze/queries.py:80`
  (`cost_per_pass_by_model`).
- Token + null-cost evidence: `experiment_runs` queries on
  BAKEOFF-TIER1-001 (n=1561) and COMP-CLOUD-WINNERS-001 (n=256).
- Spend ledger: `actor_spend` table, rows for `bakeoff-tier1` on
  2026-06-16 + 2026-06-17.
- Prior findings: F-026 (EXP-029 v3 cap-scan + H3c confirmation),
  F-027 (EXP-030 v1 verifier over-correction + 92.2% attribution
  share).
- ADR-026: cost-gated tier authority for cloud actors ($20/day cap).
- Master plan: `docs/plans/master-2026-06-17.md` §5 (MAS) +
  §0 (ADR-026 constraint).

## Followups

- **Wire `experiment_runs.cost_usd` at the runner seam.** This is
  the single biggest cost-instrumentation gap (F-026 v1 → F-027 H3
  → F-030 confirms it). Until it lands, every MAS economics claim
  routes through the out-of-band spend pull.
- **Per-stage token recording.** Either a new `stage_token_usage`
  table or a sidecar column on `composition_attribution`. Unblocks
  the survey's central question: "where do the tokens go?"
- **`lab analyze pareto`** — Pareto-frontier check across models +
  scaffolds in one query. Survey-canonical view; not in tree.
- **F-030 v2 after the cost seam lands.** Re-run this analysis with
  real per-cell `cost_usd` and re-grade the gates.
- **EXP-NNN: adaptive routing pilot.** Take the existing
  `lab.bodies.router` stub, give it a calibrated-confidence input,
  and measure the FrugalGPT-style cascade savings on
  `pbs-comp-research-v0.1`. Survey calls this the only MAS pattern
  with consistent positive cost-accuracy slope.
- **Cap-scan in the t ≤ 3 zone.** F-026 v3 ran t ∈ {8, 16, 30, 60};
  the survey's saturation-by-t=3 claim needs a t ∈ {1, 2, 3, 4}
  sweep to test.
- **EXP-NNN: research-fanout / mixture_of_agents campaign.** Test
  Anthropic's 15×-tokens / ~90%-lift claim on the lab's breadth-first
  research suite. Survey calls this the cleanest "MAS pays" regime.

## Amendment 2026-06-18 — cost_usd NULL gap closed

The "per-cell `experiment_runs.cost_usd` seam doesn't work" finding
from the TL;DR + "Token-volume per cell" + "Followups" sections above
landed today as part of the Phase 0 work on the 2026-06-18 agent-build
plan.

### Cost seam — CLOSED

Closed by commit `c4133c2` ("feat(observability): per-call cost_usd +
OTel GenAI semconv + jobs-status mirror"). What landed:

- **Tier price table** at
  `packages/lab-observability/src/lab/observability/cost.py` —
  `MODEL_PRICES: Final[dict[str, ModelPrice]]` keyed by model name
  with input / output rates per million tokens, plus a fall-through
  prefix-match resolver for un-listed model strings.
- **Backfill** — 40,502 historical rows in `experiment_runs` got
  `cost_usd` populated at **$11.05 total**, excluding the in-flight
  `experiment_id=105` sweep. After backfill, **only 257 NULL `cost_usd`
  cells remain**, all on `experiment_id=105` — those will populate as
  the sweep cells complete through the new per-call logger.
- **Per-call logging wired into sweep persistence** —
  `_compute_cost_usd_if_missing(...)` is now called from
  `lab.sweep.runner.persistence._insert_run` at
  `packages/lab-sweep/src/lab/sweep/runner/persistence.py:60` so any
  cell whose ``CellResult`` arrives without a cost gets one derived
  from `tokens_in × in_rate + tokens_out × out_rate` before insert.
  Future cells get `cost_usd` populated automatically.
- **OTel GenAI semconv attributes streaming** — the Phoenix exporter
  now emits `gen_ai.cost.input` / `gen_ai.cost.output` /
  `gen_ai.cost.total` on each LLM span and mirrors the totals into the
  `jobs_status.Job` meta map so the `jobs-status` TUI surfaces spend
  per active job alongside token totals. This closes the
  "spend ledger seam works but per-cell seam doesn't" duality
  documented earlier in this finding — both seams are now wired.

### Pricing data — partial trust caveat

Six entries in `MODEL_PRICES` are flagged as
"best-guess mid-2026 estimate" placeholders and need vendor-site
verification before this finding can be cited for finance-grade
reporting. From the in-tree `TODO: pricing …` comments at
`packages/lab-observability/src/lab/observability/cost.py:72-84`:

- `gpt-oss-120b-cloud`
- `gpt-oss-20b-cloud`
- `glm-5.1-cloud`
- `minimax-m3-cloud`
- `qwen3-coder-480b-cloud`
- `qwen3-vl-235b-cloud`

The remaining rows in `MODEL_PRICES` are sourced from
published / proxy-confirmed rates. Findings that need exact spend
numbers (vs. order-of-magnitude posture) should re-derive costs
once the six entries are vendor-confirmed.

### Survey-anchored gates — updated tally

Of the five MAS-survey gates listed in the "What the MAS survey adds"
table above, the 2/5 unwired set at the time of authoring was
gate #2 (Pareto-frontier dominance check) and gate #3 (per-stage cost
decomposition).

- **Gate #1 — Cost-per-pass curve**: was "partial" (query existed,
  `cost_usd` was NULL). With the backfill + per-call logger, the
  `cost_per_pass_by_model` query now returns meaningful non-zero
  values for 99% of rows (only the 257 in-flight cells remain NULL).
  Effectively **WIRED**.
- **Gate #2 — Pareto-frontier dominance check**: still **OPEN**.
  `lab analyze pareto` CLI is not in tree. Highest-leverage near-term
  win per the triage doc.
- **Gate #3 — Cost decomposition across k × t × context**: still
  **OPEN**. Requires per-stage `tokens_in` / `tokens_out` recording
  in `composition_cell.py` plus an ADR-014 §5 amendment for the
  per-stage telemetry contract; user sign-off needed per the triage.
- Gates #4 (adaptive routing) and #5 (single-agent baseline)
  positions are unchanged from the original finding.

### Still open

Followups from the original finding still open after this amendment:

- `lab analyze pareto` CLI (gate #2 above; triage row G2).
- Per-stage cost decomposition (gate #3 above; triage row G3).
- Vendor-verified pricing for the six flagged `MODEL_PRICES` entries.
- F-030 v2 re-grade — now unblocked on the cost-seam axis; remaining
  blocker is per-stage decomposition (G3).
- EXP-NNN adaptive routing pilot.
- t ≤ 3 cap-scan.
- EXP-NNN research-fanout / mixture_of_agents campaign.

Triage table with effort / risk / value and concurrency notes lives
at `analysis/f-028-f-030-triage-2026-06-18.md`.
