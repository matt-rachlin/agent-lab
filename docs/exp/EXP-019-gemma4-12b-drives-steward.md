---
doc_id: exp-019-gemma4-12b-drives-steward
title: 'EXP-019: gemma4-12b drives steward — first real-app deployability evidence'
zone: lab
kind: exp
status: planned
owner: m
created: '2026-06-15'
last_updated: '2026-06-15'
last_verified: '2026-06-15'
tags:
- lab
- exp
- deployability
- gemma4-12b
- steward
- real-app-drive
- adr-009
- adr-004
- adr-016
depends_on:
- kind: doc
  target: lab-charter
- kind: doc
  target: adr-009-scoreboard-objective
- kind: doc
  target: adr-004-reliability-discipline
- kind: doc
  target: adr-016-lab-agent-platform
- kind: doc
  target: adr-021-pre-reg-vs-scoreboard-verdicts
- kind: doc
  target: f-021-gemma4-12b-scoreboard-deployable-zero-tolerance
- kind: doc
  target: exp-016
- kind: doc
  target: exp-018-comp-scout-synth-research
- kind: code
  target: packages/lab-observability/src/lab/observability/gpu_exporter.py
- kind: code
  target: packages/lab-platform/src/lab/platform/agent_runtime.py
---

# EXP-019: gemma4-12b drives steward — first real-app deployability evidence

Date created: 2026-06-15
Pre-registered: this commit
Status: planned

## Background

F-021 was demoted by the 2026-06-15 audit because the
`scoreboard-deployable` verdict outruns its evidence: there is no real-app
drive behind it. The charter (`docs/charter.md`) defines "deployable" as
**drives a real workflow at least as well as the cloud agent it replaces** —
a tier-1 scoreboard pass is necessary but not sufficient. The audit's
remediation (R-A8-02 / Fix 2 of A8-strategic) is to land an EXP-019-class
real-app drive before any successor finding to F-021 may claim the
`deployable` label.

EXP-019 is the integration evidence for that bar. The target application is
**steward** (at `/data/lab/steward/`) — currently driven by a cloud agent on
at least one `trust.yaml`-mediated workflow. EXP-019 measures whether a
locally-served gemma4-12b, plugged in via the lab agent platform (ADR-016),
can drive the same workflow end-to-end, with cost/latency/VRAM within budget
and seed-level reliability per ADR-004.

This experiment does NOT broaden the deployability claim across all apps. It
establishes the *first* real-app drive datapoint and the harness pattern for
future EXP-NNN integrations against other applications.

## Hypotheses

Four hypotheses; all four must confirm for a successor finding to F-021 to
claim `deployable`. H1 is the necessary precondition (the agent runs at all);
H2 is the parity bar from the charter; H3 / H4 are the budget bounds.

- **H1 (end-to-end drive)**: gemma4-12b, served via the lab's local stack
  (llama-swap → litellm proxy → ADR-016 lab agent platform), can drive
  `steward` through **one** real workflow end-to-end. Pass criterion: at
  least one seed completes the full workflow with all declared end-state
  predicates met.
- **H2 (parity)**: Completion rate over **N ≥ 8 seeds** is at least
  **cloud-baseline minus 10pp**. Bootstrap 95% CI per ADR-004; the lower
  bound of the local arm's CI must lie above (`cloud_completion_rate − 0.10`).
- **H3 (latency)**: Median per-workflow wall-clock latency ≤
  **cloud-baseline × 3**. (Cloud is fast because it's cloud; 3× headroom is
  the budget we're willing to spend for locality, cost, and privacy.)
- **H4 (VRAM)**: Peak VRAM during the workflow ≤ **12 GB** (the 3080 Ti's
  capacity). Recorded via `lab.observability.gpu_exporter`. No silent CPU
  spill.

## Pre-registration

This commit IS the pre-registration. The hypothesis thresholds, the workflow
choice (see Run plan), the seed count, the judge / verifier, and the cloud
baseline source are all frozen at this SHA. Subsequent edits that loosen any
threshold must be a new EXP-019b file.

## Run plan

### Target workflow

The leading candidate is a `steward` `trust.yaml`-mediated workflow that is
currently invoked by a cloud agent — cross-confirm the exact workflow choice
with the steward owner before launch. ADR-016 (lab-agent-platform) and the
EXP-016 constraint-gate experiments are the wiring precedents.

Concrete criteria for workflow selection (in order):

1. The cloud agent's role is **agentic** (multi-turn tool use, plan-execute),
   not single-shot generation.
2. The workflow has **declarable end-state predicates** (files / DB rows /
   side-effects we can check).
3. The cloud baseline has been measured at N ≥ 8 cloud seeds in the last
   30 days, or we run it as part of EXP-019.
4. The workflow's per-invocation token budget fits a 12 GB local arm
   without context-window thrashing.

Frozen at this commit: the workflow choice will be appended in a follow-up
edit before launch, but the *criteria* above are pre-registered now.

### Inputs and expected outputs

- **Inputs**: the workflow's natural input set (whatever `steward` receives
  from its caller in production). Frozen per-seed via seeded sampling so the
  local and cloud arms see the *same* inputs in the same order.
- **Expected outputs / side-effects**: declared as end-state predicates
  (`file_content_equality`, `db_query_match`, `composite all_of` — the same
  vocabulary lab-agent uses elsewhere).

### Arms

- **Arm A — local**: gemma4-12b served via llama-swap, routed through
  litellm proxy (port 4000), driving steward via the ADR-016 lab agent
  platform. Single model slot; ToolPool is the union of steward's declared
  tool surface for this workflow.
- **Arm B — cloud baseline**: whichever cloud model currently drives this
  workflow in production for steward (Claude Sonnet 4.x at time of writing).
  Same inputs, same tool surface, same end-state predicates, same seeds.

### Seeds and N

- N ≥ 8 seeds per ADR-004.
- Identical seed list across arms.
- max_concurrency 1 (one model resident at a time; serialize cleanly).

### Metrics

Per seed × arm:

- `completed` (bool) — all end-state predicates passed.
- `wall_clock_ms` — start to last side-effect.
- `vram_peak_mb` — from `gpu_exporter` polled at 1 Hz.
- `tokens_in`, `tokens_out`, `usd_cost` (cloud arm only).
- Trajectory JSONL → MinIO + Harbor/ATIF for trajectory audit.

### Cloud-baseline freeze

The cloud baseline numbers used by H2 are captured at the start of the
EXP-019 run from the same workflow definition; we do not paper-quote
historical numbers. If the cloud arm changes (model upgrade, prompt change)
between baseline capture and our run, we re-baseline.

## Acceptance

- **CONFIRMED**: H1 ∧ H2 ∧ H3 ∧ H4. Write F-NNN (the F-021 successor)
  claiming `deployable` with EXP-019 as its evidence link.
- **PARTIAL (parity miss, near)**: H1 ∧ H3 ∧ H4 hold but H2 fails by ≤ 5pp.
  Useful: the gap is bounded. Finding documents it; no `deployable` claim.
  Consider FT / better prompting before a re-run.
- **PARTIAL (budget bust)**: H1 ∧ H2 hold but H3 or H4 fails. The model
  is capable but the budget needs work (quantization, serving change,
  workflow decomposition). Finding documents the budget violation.
- **REFUTED (H1)**: end-to-end drive fails. The local stack can't drive
  this workflow at all yet. Write a postmortem instead of a finding;
  re-evaluate whether the harness / tool wiring / model choice is the
  bottleneck.

H1 ∧ H2 ∧ H3 ∧ H4 ⟹ F-021's successor finding can claim `deployable`.
Anything else, the `deployable` label stays unclaimed.

## Kill criteria

- **H1 dry-run fails on first 2 seeds**: stop, debug the wiring before
  burning the remaining seeds. The first 2 seeds are a smoke test.
- **VRAM exceeds 12 GB on any seed**: stop, retry under tighter slot
  config — the 3080 Ti cannot quietly swap to CPU mid-workflow.
- **Wall-clock > 6× cloud baseline on first 3 seeds**: kill; H3 is
  already a foregone conclusion at 3×.
- **Steward integration error rate (not model error — harness error)
  > 25% on first 8 seeds**: kill, fix the wiring, re-pre-register.

## Kill date

**2026-07-15.** If the four hypotheses are not met by that date, write a
postmortem at `docs/postmortems/EXP-019-deployable-bar-not-met.md` that
re-evaluates whether the bar is achievable on this hardware with this model
class, and what the next experiment would look like (smaller model + FT?
larger model with aggressive quantization? different target app?).

## Out of scope

- Multi-app generalization. EXP-019 establishes the first datapoint, not
  the population claim.
- Fine-tuning. EXP-019 measures the off-the-shelf gemma4-12b. FT is a
  follow-up (EXP-019b) only if H2 fails near.
- Composition (multi-agent shape). EXP-018 covers composition primitives;
  EXP-019 deliberately uses the simplest single-agent path so the
  deployability signal isn't confounded by composition novelty.
- Cost as a gated axis beyond the headline `usd_cost` field. ADR-009
  amendment work is separate.

## Open notes

- **Target workflow choice**: the steward `trust.yaml`-mediated flow is
  the leading candidate per ADR-016 / EXP-016 integration. Cross-confirm
  with steward's owner before launch; the workflow choice gets appended
  here in a follow-up edit before the sweep config lands.
- **Harbor/ATIF wiring**: trajectory logging needs to be live before
  EXP-019 launches. If Harbor is mid-migration on the day, fall back to
  raw JSONL into MinIO and backfill ATIF parsing.
- **Cloud baseline cost ceiling**: the cloud arm is paid; cap total
  cloud spend at $20 across all seeds for this experiment, abort the
  cloud arm if exceeded and re-evaluate.

## Files

- `conf/sweep/EXP-019-gemma4-steward.yaml` — sweep config (planned).
- `packages/lab-platform/src/lab/platform/agent_runtime.py` — ADR-016 wiring under test.
- `packages/lab-observability/src/lab/observability/gpu_exporter.py` — H4 measurement.
- (External) `/data/lab/steward/` — the application being driven.
- `scripts/exp019_parity_steward.py` — the dispatch-ready driver (added 2026-07-10).
- `tests/unit/scripts/test_exp019_parity_steward.py` — scoring/gating unit tests.

## Dispatch

**2026-07-10 — dispatch-ready (status stays `planned` until the run happens).**

Driver `scripts/exp019_parity_steward.py` implements the pre-registered design.
Concrete choices made where the pre-reg left an operator-resolvable ambiguity
(literal reading taken, experiment NOT redesigned; full rationale in the driver
docstring):

- **Target workflow** = the steward read-only morning brief (`steward.report()`,
  the EXP-024 body) — the only steward workflow that exists in the harness;
  agentic (8-tool loop) with a declarable end-state predicate.
- **Completion predicate** = the frozen `steward-morning-checklist-v0.1` gold:
  a checklist judge scores each of the 9 items present/absent; a seed completes
  iff coverage ≥ the gold threshold (0.90 ⇒ all 9 present).
- **Cloud baseline** (`--cloud-model`) defaults to `deepseek-v4-pro-cloud`. The
  pre-reg names "Claude Sonnet 4.x", but (a) no Claude route exists in the lab
  LiteLLM proxy and (b) `steward` is a PRIVATE_ACTOR that never routes cloud in
  production, so there is no incumbent cloud model — the routable literal
  reading is the strongest available cloud agent. Override `--cloud-model` if a
  Claude route is added before launch. The cloud arm runs under the non-private
  actor `exp019-cloud-baseline` so the pre-registered cloud measurement can
  route; $20 spend cap honored.
- **Judge** (`--judge-model`) = `glm-5.2-cloud` (distinct family from the cloud
  arm → no self-grading).
- **Statistics**: H2 uses the i.i.d. `bootstrap_ci` (seeds are the independent
  unit over a single workflow — not `cluster_bootstrap_ci`, which is for
  correlated seed×task cells).

Preflight (`--preflight`, no model calls) is green: pre-reg doc present, gold
loads (n=9, threshold 0.90), all three model routes present in the proxy,
container spec present, cloud-arm spend authority OK. Note: the tier-1 ledger
cap for the cloud actor is the `*` default ($2/day); steward briefs are cheap
(~$0.5 for 8 cloud seeds estimated) so this suffices, but raise
`actor_spend_caps` for `exp019-cloud-baseline` if the cloud arm needs the full
$20.

Dispatch command (GPU held by EXP-071 at time of writing — run after it frees):

```
~/scripts/lab-dispatch --group gpu scripts/exp019_parity_steward.py \
  --seeds 8 --local-model gemma4-12b --cloud-model deepseek-v4-pro-cloud \
  --judge-model glm-5.2-cloud --max-cloud-usd 20.0
```
