---
doc_id: adr-035-open-source-cloud-driven-agents
title: 'ADR-035: Open-source cloud-driven agents — dual focus, Ollama Cloud
  as current upstream, self-hosting as Phase-N infra'
zone: lab
kind: adr
status: accepted
owner: m
created: '2026-06-19'
last_updated: '2026-06-19'
last_verified: '2026-06-19'
tags:
- lab
- adr
- direction
- inference-routing
- open-source-models
- ollama-cloud
- self-hosting
- charter-amendment
depends_on:
- kind: doc
  target: lab-charter
- kind: doc
  target: adr-002-inference-routing
- kind: doc
  target: adr-015-sglang-serving
- kind: doc
  target: adr-026-cost-gated-tier-authority-for-cloud-actors
- kind: doc
  target: adr-009-scoreboard-objective
- kind: doc
  target: exp-018-comp-scout-synth-research
- kind: doc
  target: exp-040-verifier-critic-quality
- kind: doc
  target: exp-046-theorem-prover-001
---

# ADR-035: Open-source cloud-driven agents

Status: accepted
Date: 2026-06-19
Deciders: Matt Rachlin

## Context

The lab charter has evolved through three direction notes:

1. **Original** (2026-06-14) — local-only deployable agents driven by
   the 3080 Ti / 12 GB VRAM envelope.
2. **2026-06-16 tier amendment** — admitted Tier-1 (cloud) reasoning
   for the hardest single calls when local 7B–14B ceilings empirically
   limited deployability. Tier-1 framed as a necessary admission.
3. **2026-06-19 charter amendment** (this ADR's commit) — promotes
   open-source cloud-driven agents from "fallback" to "default agent
   drive" for any work above the local-model ceiling. Local stays
   the preference where it can clear the bar.

The triggering observations:

- EXP-018's verifier-rubric collapse on local models (qwen3-14b scored
  0.013 mean on the rubric the user cared about).
- EXP-040's v3-vs-v4 critic-quality experiments routinely needed
  cloud models (minimax-m3-cloud, kimi-k2.6-cloud) for any useful
  signal.
- EXP-046's smoke (deepseek-r1-7b, local) scored 0/6 verified on
  miniF2F-valid; the realistic cloud-tier candidates (Kimi K2.6,
  GLM-5.1, MiniMax M3) live behind Ollama Cloud, not on the 3080 Ti.
- The 2026-06-19 user directive: "do as much as we can with local
  AI, but focus on driving our agents with cloud models like we are
  with kimi-k2.6-cloud and others. stick with ollama as the provider
  for now ... ultimately ... agents using open source models which we
  might spin up our own solutions to run in the cloud later."

The decision below formalizes the shift.

## Decision

The lab adopts a **dual-focus** deployment strategy for agent drive:

### 1. Local AI — preferred where it clears the bar

For any workflow whose deployable bar can be cleared by a local
Tier-0 model (gemma4-12b / qwen3-14b-q4 / similar) on the 3080 Ti +
12 GB VRAM envelope, the deployment uses the local model. Drivers:

- Cost: zero marginal cost per call (recurring agents at any cadence).
- Privacy: data never leaves the box.
- Resilience: no provider outage exposure.
- Ownership: full control of the artifact + weights.

Local-side EXPs that contribute to this lane: EXP-040 / 041 / 044 /
045 measurements that characterize local-model ceilings + lifts.

### 2. Cloud-driven agents on open-source models — default for everything else

Any workflow above the local ceiling routes to **open-source models
on a cloud upstream**. The default upstream is **Ollama Cloud** —
they host the open-source frontier models we want (Kimi K2.6,
DeepSeek V4 Pro, MiniMax M3, GLM-5.1, Qwen 3.6 27B and successors),
their pricing fits the lab's actor caps, and LiteLLM (per ADR-002)
handles the routing layer so swapping upstream later is a config
change.

Critical property: **the models are open-source.** We are not locked
into a proprietary API. Ollama Cloud is the current host of choice
because they have the models running and we don't. That is an
infrastructure gap, not a strategic concession.

Cloud-side EXPs that contribute to this lane: EXP-018 / 030b / 040b /
043 / 046's cloud measurements. ADR-026 actor caps bound the spend.

### 3. Frontier layer — proprietary models or expensive open-source, minimized

**Layer 3 = frontier**: proprietary models (Claude / GPT-5 / Gemini /
successors) OR the most expensive open-source models. **Used only
when absolutely necessary** — when the L2 open-source cloud pool has
been measured to fall below the bar on the specific task AND the task
is on the critical path of a deployable claim.

The 2026-06-19 amendment makes this layer explicit and bounded by
strict scarcity discipline:

- **Justification required**: every Layer-3 cohort in a pre-reg must
  cite a measurement (EXP slug + cell ids OR a structural argument)
  showing Layer 2 doesn't clear the bar. No structural argument? Run
  a smoke at L2 first; only then justify L3.
- **Separate, tighter actor cap**: ADR-026 should provision a
  `frontier-eval` actor at a tighter daily cap than `verifier-eval`
  or `theorem-prover-eval` so Layer-3 spend is visible the moment it
  ticks up.
- **No silent L3 promotion**: a script that swaps a Layer-2 model for
  a Layer-3 model mid-run MUST emit an audit log line + bump an
  MLflow tag (`tier=frontier`). The scoreboard reads this to
  characterize deployable claims as "L2-clear" vs "L3-required."

### 4. Self-hosting open-source models — Phase-N end-state

The eventual end-state is **self-hosted serving of the same
open-source models**. Path:

- Vendor a serving stack: SGLang (ADR-015 — already evaluated at a
  spike; the spike concluded but didn't graduate to production
  deployment) / vLLM / TensorRT-LLM are the candidates.
- Provision owned hardware: rented H100 / leased datacenter slice /
  equivalent. The 3080 Ti envelope is unchanged for Tier 0.
- Pin the same open-source models we route to on Ollama Cloud today.
- Swap LiteLLM's upstream config to point at our endpoint.

After the swap: same prompts, same actor caps, same scoreboard, same
trust ladder — only the upstream URL changes. This is a Phase-N
infrastructure exercise (not a research direction shift) and is
NOT on the critical path for current EXPs.

### Tier ladder unchanged; defaults clarified; scarcity discipline added

The 2026-06-16 tier model (Tier 0 local cheap / Tier 1 cloud mid /
Tier 2 cloud frontier) stands. This ADR maps:

- Layer 1 (local) = Tier 0
- Layer 2 (Ollama Cloud open-source) = Tier 1
- Layer 3 (frontier) = Tier 2

What this ADR clarifies:

- **Layer 2 / Tier 1 is the agent-drive default for work above the
  local ceiling**, not a fallback. New EXPs should pre-register a
  Tier-1 cohort as the headline measurement when the local model is
  known to be at-or-near its ceiling on the task.
- **Layer 3 / Tier 2 frontier** is bounded by a strict scarcity
  rule (see §3 above): use only when L2 has been measured to fail on
  the specific task. Even when L3 is operationally permissible, every
  call is logged + tagged so the scoreboard distinguishes
  L2-deployable from L3-dependent claims.
- **The scarcity rule is recursive downward**: promote to Layer 2
  only when Layer 1 has been measured to fail; promote to Layer 3
  only when Layer 2 has been measured to fail. Same shape across the
  ladder.

## Consequences

### Easier

- **EXP framing.** A new EXP that needs reasoning above the local
  ceiling can pre-reg a Tier-1 (cloud open-source) cohort as the
  headline without having to justify the cloud spend each time. The
  ADR-026 actor cap is the budget gate, not a research-discipline
  gate.
- **Direction clarity.** "Local AI" and "cloud-driven agents" are
  no longer in tension — both contribute to the same deployable
  scoreboard via the same trust ladder.
- **Provider portability.** Because the cloud-tier models are
  open-source and routing goes through LiteLLM, swapping upstream is
  trivial. The self-hosting Phase-N is a config change, not a rewrite.

### Harder

- **Cost discipline becomes load-bearing.** With cloud-tier as the
  default for agent drive, runaway spend is the obvious failure mode.
  ADR-026 actor caps must be enforced strictly. EXPs that don't
  declare an actor in pre-reg get a single shared cap, which is
  intentionally restrictive.
- **Self-host milestone has to land eventually.** The longer the lab
  runs on Ollama Cloud, the more our agent infrastructure is exposed
  to their provider-side decisions (pricing, model availability,
  uptime). The Phase-N self-host milestone should appear on every
  roadmap until it lands, even if its priority is below current EXP
  work.
- **Local-side EXPs need an honest ceiling statement.** If a workflow
  is being measured local-side primarily to establish the deployable
  floor, the EXP should say so explicitly so the result isn't read
  as "the lab's deployable claim." Local-side wins still count for
  the local lane; they don't bound the cloud lane.

### Risks

- **Open-source-model availability shifts.** The current frontier
  open-source models (Kimi K2.6, MiniMax M3, etc.) could be deprecated
  or restricted by their authors. Mitigation: lab tracks every model
  via the pinned-revision file (`conf/models/hf_revisions.yaml`),
  and the scout (ADR-010) surfaces new open-source releases as they
  land.
- **Ollama Cloud capacity / pricing changes.** Could force a
  hand-pull to a different upstream sooner than planned. Mitigation:
  LiteLLM routing layer keeps the swap a config-only change; the
  Phase-N self-host arc accelerates if needed.
- **Charter drift.** If local-side EXPs become rare because
  cloud-tier is "the default," the lab loses one of its
  differentiating capabilities. Mitigation: roadmaps should track a
  local-side EXP per quarter at minimum, and the deployable
  scoreboard maintains a `tier-0-local` row alongside the cloud rows.

## Considered alternatives

- **Stay local-only.** Rejected — the user-cited triggers (EXP-018,
  EXP-040, EXP-046) show too many useful agent workflows above the
  12 GB VRAM ceiling. Refusing to leave local would constrain the
  lab's deployable surface to a small subset of useful agent work.
- **Proprietary cloud (Claude, GPT-5, Gemini) as default.** Rejected
  — violates the open-source unit-of-success the charter has held
  since 2026-06-14. Proprietary models are comparison anchors and
  emergency fallbacks only.
- **Self-host immediately.** Rejected for sequencing reasons —
  ADR-015's SGLang spike concluded but did not graduate; the lab
  doesn't have owned cloud hardware provisioned; the engineering
  cost competes with current EXP work. Self-hosting is the
  end-state, not the next step.
- **Skip the ADR; let the charter amendment carry the decision.**
  Rejected because future EXPs / roadmaps will reference this
  decision by ADR number, and ADR-026 / 015 already cross-reference
  this decision shape. A named ADR is cheaper to maintain than an
  unanchored charter section.

## Implementation

This ADR is policy / direction; it does not require code changes.
The following are non-code follow-ups that operationalize it:

- ✅ Charter amendment in tree (`docs/charter.md` §"Direction
  amendment 2026-06-19").
- 🔲 ADR-002 (inference routing) cross-reference this ADR in its
  amendments section so the routing-layer decision is anchored.
- 🔲 Next roadmap (`docs/roadmap-2026-07.md` when written) explicitly
  names the self-host Phase-N milestone.
- 🔲 EXP pre-reg template (`docs/exp/_template.md` if there is one;
  otherwise the next EXP authored) declares its tier explicitly per
  this ADR's §"Tier ladder unchanged; defaults clarified".

## Implementation update 2026-06-19 — L3 API path locked, dispatch GATED

The follow-up commits land:

- `packages/lab-platform/src/lab/platform/frontier_audit.py` —
  `is_frontier()`, `record_frontier_call()`, `assert_frontier_allowed()`,
  `summarize_audit_log()`, `FrontierDispatchBlocked` exception.
- `docs/runbooks/frontier-tier-audit-2026-06-19.md` — wiring
  instructions for scripts + Phase-N LiteLLM proxy hook plan.
- ADR-002 amendment — pins LiteLLM as the L3 routing substrate too.
- `actor_spend_caps` provisioned `frontier-eval` at tier=2,
  cap=$5/day (5,000,000 micros).

**Dispatch posture today**: Layer-3 API integration is the path, but
`assert_frontier_allowed()` is the hard guard and fails closed unless
the operator sets BOTH `LAB_FRONTIER_API_ENABLED=1` AND adds the
actor to `LAB_FRONTIER_ALLOWED_ACTORS`. Neither defaults to set; no
L3 calls fire automatically. The lab's L3 surface is "wired but
inert" until explicit per-session opt-in.

This matches the user's 2026-06-19 directive: "API now. but make
sure we dont try and run anything from it yet."

## Cross-reference

- Lab charter — Direction amendment 2026-06-19 section.
- ADR-002 inference routing — substrate that makes the upstream
  swap cheap.
- ADR-015 SGLang serving — candidate self-host stack.
- ADR-026 cost rules — actor caps that bound cloud-tier spend.
- ADR-009 scoreboard — same scoreboard applies to all tiers.
