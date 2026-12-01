---
doc_id: body-tier-assignment
title: 'Body-by-body tier assignment — defaults and the criteria for promoting a body to tier-1 / tier-2'
zone: lab
kind: guide
status: active
owner: m
created: '2026-06-16'
last_updated: '2026-06-16'
last_verified: '2026-07-09'
tags:
- lab
- guide
- tier
- cloud
- adr-026
depends_on:
- kind: doc
  target: adr-026-cost-gated-tier-authority-for-cloud-actors
- kind: doc
  target: lab-charter
- kind: doc
  target: exp-029-cloud-model-bakeoff
- kind: doc
  target: exp-030-comp-composition-with-cloud-winners
- kind: doc
  target: adr-010-research-scout-agent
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
  target: exp-031-no-refine-control-arm
- kind: doc
  target: exp-032-heterogeneous-judge-panel
- kind: doc
  target: exp-033-blackboard-vs-supervisor
- kind: doc
  target: f-025-exp-018-pipeline-arm-completes-baseline-blocked
- kind: doc
  target: exp-033-v3-supervisor-deep-eval
---

# Body-by-body tier assignment

Charter (2026-06-16 amendment) and ADR-026 define the tier model.
This doc lists every existing body, its **current** tier, and the
criteria + EXP that would promote it.

## Current assignment (2026-06-16)

| body | current tier | rationale |
|---|---|---|
| `lab.bodies.steward` (EXP-024) | **0** | Daily-fire recurring brief. Latency matters, cost matters more, the data is private (`steward` is in `PRIVATE_ACTORS` per ADR-026 §what-stays-local). **Never routes cloud.** |
| `lab.bodies.scout` (ADR-010) | **0** | Local recommendation queue management. Pure data-shape work; no benefit to cloud. |
| `lab.bodies.synthesizer` (NS-3) | **0 default, 1 when invoked by a tier-1 body** | Today's pre-reg is tier-0. When used as the "researcher" stage of a tier-1 composition (e.g. EXP-030's pipeline arm), the parent body's tier wins. |
| `lab.bodies.verifier` (EXP-018) | **0 default, 1 in EXP-030** | Same pattern as synthesizer. The verifier's *constraint* is what makes it useful; the model strength determines the tier. |
| `lab.bodies.analyst` (NS-1) | **0** | Read-only Postgres analyst. SQL + summarize. Local model is enough. |
| `lab.bodies.maintainer` (NS-2) | **0** | Write-path code maintainer in a scratch workspace. The objective signal is `tests-pass`, which is ground truth; no reasoning ceiling. Could promote to tier-1 IF the workspace tests get harder than 14B local can handle, but the gate is empirical. |
| `lab.bodies.ops` (NS-5) | **0** | Homelab inspector. Pure read of system state + restart proposals (gated). Local model fine. |
| `lab.bodies.comms` (NS-4) | **0** | Communications drafting. Stylistic, not reasoning-bound. Local fine. |
| `lab.bodies.drafter` (EXP-025) | **0 today, tier-1 candidate** | Drafts F-NNN markdown. F-025 showed local 14B is weak on rubric-grade prose. Candidate for tier-1 promotion via EXP-031 (drafter-vs-cloud bake-off; gated on EXP-029). |
| `lab.bodies.architect` (EXP-028) | **0 today, tier-1 candidate** | Drafts EXP-NNN pre-regs. Same logic as drafter. Candidate for tier-1 via EXP-032. |
| `lab.bodies.critic` (EXP-027) | **0 today, tier-1 candidate** | Code reviewer. Real-bug recall is the H4. Local 14B may struggle on subtle bugs (off-by-one, race). Tier-1 candidate via EXP-033 (critic-vs-cloud on the buggy-diffs suite). |

## Promotion criteria

A body is promoted to tier-1 when:

1. **Evidence**: a pre-registered bake-off EXP (e.g. EXP-029 for general
   reasoning) shows the cloud-mid winner outperforms the body's current
   local model on the body's *own* task suite by ≥ 0.15 mean score with
   a bootstrap 95% CI not crossing zero.
2. **Cost fit**: the winning model's per-call cost × the body's
   expected daily volume × 30 days ≤ the operator's monthly cloud
   budget (currently informal; will be formalized in ADR-026 §accepted
   review).
3. **Authority**: the body's pre-reg is amended with a §Tier block per
   ADR-026 control 3.
4. **Spend cap**: the body's actor name has a per-day cap entry in the
   ADR-026 caps table (defaults to $2 unless the EXP justifies a higher
   cap).

A body is promoted to tier-2 (frontier) only when:

1. All four tier-1 promotion criteria are met for tier-1 first.
2. A second bake-off (post-tier-2-pick) shows the frontier model
   outperforms the body's tier-1 model by ≥ 0.20 mean score AND meets
   the four ADR-026 §criteria-for-frontier conditions.

## The local-only floor

These bodies are **structurally barred** from cloud routing per
ADR-026:

- `steward` — in `PRIVATE_ACTORS`.
- Any body whose task is in a `pbs-agent-constraint-*` suite, while
  running on a constraint cell.
- Any body whose evaluator category is `safety` (the runtime checks
  this on cell dispatch).

A body listed above above MAY still be promoted to tier-1 for non-private,
non-constraint, non-safety sub-calls — but the routing decision is
per-call, not per-body, and the local-only floor takes precedence.

## How this doc gets updated

When a bake-off finishes:

1. Open the body's pre-reg, add or amend the §Tier block per ADR-026.
2. Update the table in this doc with the new current tier + the EXP-NNN
   that justified it.
3. `m docs touch body-tier-assignment` so dependents re-verify.

This doc IS the lab's canonical tier-assignment ledger. The body
pre-regs cite it; the runtime reads tier per body from the pre-reg, not
from this doc — the doc is the human-readable index.
