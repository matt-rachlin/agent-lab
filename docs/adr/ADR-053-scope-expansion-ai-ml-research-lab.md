---
doc_id: adr-053-scope-expansion-ai-ml-research-lab
title: 'ADR-053: Scope expansion — from agent factory to AI/ML research lab (method invariant)'
zone: lab
kind: adr
status: accepted
owner: m
created: '2026-07-04'
last_updated: '2026-07-04'
last_verified: '2026-07-09'
tags:
- lab
- adr
- charter
- scope
- direction
- research-tracks
- nygard
depends_on:
- kind: doc
  target: lab-charter
- kind: doc
  target: lab-domains-map
- kind: doc
  target: adr-004-reliability-discipline
- kind: doc
  target: adr-008-result-trust-lifecycle
- kind: doc
  target: adr-009-scoreboard-objective
- kind: doc
  target: adr-035-open-source-cloud-driven-agents
- kind: code
  target: packages/lab-interp/README.md
---

# ADR-053: Scope expansion — from agent factory to AI/ML research lab

Date: 2026-07-04
Status: accepted (2026-07-04) — framing chosen by the owner 2026-07-04
("broaden the object, keep the method"); charter amendment
(§ Implementation, step 1) landed the same day.

## Status

Accepted (2026-07-04). This ADR records a charter-level widening of the lab's object
of study. It supersedes the implicit scope boundary asserted by
`lab-charter` ("the unit of success is a deployable local agent") and
`lab-domains-map` (five agent-only pillars + "deliberately out of scope"
list). Those documents are amended by this decision's Implementation
steps, not by this ADR directly.

## Context

The lab's mission to date has been narrow and deliberate: build
**deployable local agents**, and answer the one organizing question —
*"can you trust a local agent, and how would you know?"* Everything in
`lab-domains-map` is agent-shaped: the five pillars (Capability /
Reliability / Safety / Meta-eval / Training / Architecture), every suite,
every body in `lab.bodies.*`.

Two facts make the narrowness increasingly artificial:

1. **The lab's real asset is its method, not its object.** The
   pre-registration discipline (ADR-004: N≥8 + pass^k + bootstrap CIs),
   the trust ladder (ADR-008), the objective scoreboard (ADR-009), the
   `ExpRun` persistence invariant, the contamination probe, and the
   4-rung maturity ladder are *domain-general in form*. Nothing about
   "pre-register a claim, run it across a field at N seeds, gate the
   finding on verified evidence" is specific to agents. The rigor is the
   product; agents are one application of it.
2. **The boundary has already been crossed in practice.** `lab-interp`
   exists (TransformerLens activation-cache hooks + probe scaffolding
   over local forward passes) — this is neural-network-internals work,
   not agent work, and its ADR ("forthcoming ADR-028") was never written.
   The reading queue (`papers/`) already spans ~170 papers across 21
   domains, far broader than agents. The eval side simply has not caught
   up to where the lab's attention already is.

The owner wants to widen the domain to cover the full AI/ML landscape —
neural-network architectures, ML algorithms, training/optimization
methods, interpretability, theory. The design risk is not capability
(the machinery generalizes cheaply) but **focus**: a wholesale "do all
of ML" declaration dissolves the eval-first discipline that makes the lab
distinctive, and invites sprawl into many half-built domains — exactly
what the `lab-domains-map` "no new domain until two climb a rung" rule
was written to prevent.

## Decision

**Broaden the object of study; hold the method invariant.** The lab
becomes an **AI/ML research lab** whose deliverable is *rigorous,
reproducible empirical findings about AI/ML systems*, of which
**deployable local agents remain the flagship track** — not the whole
mission.

### 1. The invariant (does NOT change)

The epistemic apparatus is the load-bearing spine and is preserved
verbatim across all tracks:

- **Pre-registration** (ADR-004) — every track's sweeps pre-register.
- **Trust ladder** (ADR-008) — `result_trust` gates every finding.
- **Scoreboard as objective gate** (ADR-009) — generalized per track
  (§ 4), not removed.
- **`ExpRun` persistence + incremental trace + MLflow run** — every
  sweep driver, every track.
- **Maturity ladder** (built → validated → benchmarked → finding) and
  **contamination discipline** — every track.
- Findings with importance ≥7 require ≥1 evidence link; importance ≥5 FT
  findings require a contamination-check criterion.

If a proposed piece of work cannot be expressed through this apparatus,
it is tinkering, not a lab track — and belongs in `~/code/` or a
scratch dir, not under the lab's finding/EXP namespace.

### 2. The variable (does change)

The **object** grows from "agents" to a set of **research tracks**. The
initial track set:

- **Agents** (flagship) — the current five pillars, unchanged in content.
- **Architectures & neural networks** — attention variants, SSMs/hybrids,
  MoE, small-model design; measured via reproduction + ablation.
- **ML algorithms** — classical + modern learning algorithms, optimizers,
  training dynamics; measured via reproduction + controlled comparison.
- **Training & optimization** — SFT/RFT/RL pipelines (already rung-3 under
  the agent pillar; promoted to a first-class track).
- **Interpretability & science of DL** — `lab-interp` is the beachhead;
  measured via causal validation of mechanistic claims.
- **Theory** — analytic/empirical claims about learning, generalization,
  scaling; measured via the reproduction bar or a formal-artifact bar.

Track set is open: adding a track is itself a per-track maturity decision
(§ 5), not a charter rewrite.

### 3. Agent-specific invariants stay agent-scoped

Several standing invariants are *about agents* and must not be
over-applied to non-agent tracks:

- **ADR-039 (agents MUST be containerized)** governs *code that gives a
  model access to tools* (`run_agent`, `shell_exec`, `python_eval`,
  `fs_write`). A training run, an interpretability probe, or an
  architecture reproduction is **not** an agent-with-tools and does
  **not** require a `CONTAINER_SPEC`. Containerization for those is a
  reproducibility/safety choice, not the ADR-039 invariant. This boundary
  is stated explicitly to prevent "every torch script needs a container
  spec" confusion.
- **"Deployable"** (charter § Unit of success, ADR-009 top axis) is an
  agent success predicate. Non-agent tracks do not produce "deployable
  agents"; they produce validated findings under their own success bar
  (§ 4).

The `ExpRun` invariant and the lab-dispatch/pre-commit lint gates are
domain-general and **do** apply to every track's sweep drivers.

### 4. Success becomes per-track (generalizes ADR-009)

"Deployable" stops being the lab's single top-level success metric and
becomes the **Agents** track's success bar. Each track declares its own
"done/good" predicate, gated by the same trust ladder:

| track | success bar |
|---|---|
| Agents | deployable (EXP-019-class real-app drive; unchanged) |
| Architectures / NN | reproduction within CI of published + ≥1 ablation isolating the mechanism |
| ML algorithms | beats declared baseline at N≥8 seeds with non-overlapping bootstrap CI |
| Training & optimization | eval→train→eval delta positive at N seeds, contamination-checked |
| Interpretability | mechanistic claim **causally validated** (intervention changes behavior as predicted) |
| Theory | prediction reproduced empirically, or formal artifact machine-checked |

ADR-009 is amended (not replaced) to host this table; the agent
scoreboard remains its flagship instance.

### 5. Per-track maturity gate replaces the global "no new domain" rule

`lab-domains-map`'s global rule ("no new domain until two existing
domains climb a rung") was a focus mechanism for a single-mission lab.
Under multiple tracks it becomes: **within a track, no new domain until
two existing domains in that track climb a rung; a new *track* opens only
with a beachhead domain already at rung ≥2 (validated end-to-end).** This
keeps the anti-sprawl pressure per track while allowing the lab to hold
several tracks at once.

`lab-interp` is at **rung 1** today — built (`hooks.py` + `probes.py` +
the `mech-interp-hooks` runbook + unit tests), but the tests are fully
mocked (`MagicMock`/`monkeypatch`), with **no live-model run, no EXP, no
finding**. By the rule above the Interpretability track is therefore
**provisionally chartered, not yet open**. Implementation step 5 — the
first live-model activation-cache probe run end-to-end through the gates
— is precisely what lifts `lab-interp` to rung 2 and *opens* the track.
No second interpretability domain starts until then. This is the
intended shape: the expansion is proven by landing one track through the
existing machinery, not by declaring several at once.

## Consequences

### Easier
- The lab can pursue non-agent research the owner already reads about,
  without a second apparatus or a second zone.
- `lab-interp` gets a real home, an ADR, and the finding machinery.
- Cross-pollination: interpretability/training findings feed agent bodies
  directly (shared package graph, shared MLflow, shared trust ladder).

### Harder
- More surface to keep at rung ≥3; the per-track gate must be enforced or
  the lab sprawls. Discipline cost is real.
- `domains.md`, the charter, and ADR-009 all need coherent amendment in
  one pass or the docs contradict each other during the transition.
- "What counts as a lab track vs. tinkering" needs the § 1 test applied
  honestly; the temptation is to relabel play as research.

### Risks
- **Focus dilution** — the central risk. Mitigation: § 5 per-track gate +
  the § 1 "must express through the apparatus" test + capping open tracks
  (recommend ≤3 active beyond Agents until each reaches a finding).
- **Hardware ceiling** — 12 GB VRAM governs the new tracks exactly as it
  governed agents: small-scale reproductions, distillation, interp on
  small models, and classical ML fit; frontier pretraining does not. New
  tracks inherit the tier logic; they do not get a hardware exemption.
- **Doc-graph churn** — many `depends_on` edges repoint; run
  `m docs touch` + `m docs scan` after the cascade (lab-doc-graph agent).

## Considered alternatives

- **Full pivot to a general ML lab** (agents demoted to one track among
  equals, deploy-centric scoreboard relaxed as the top goal). Rejected:
  discards the strongest, most-validated track's success definition and
  weakens the spine for reach the lab cannot yet staff. The owner chose
  against this 2026-07-04.
- **Keep the agent lab; stand up a separate sibling zone/repo for broad
  ML.** Rejected: rebuilds the method apparatus twice, loses
  cross-pollination, and contradicts the fact that interp already lives
  inside `code/`. The owner chose against this 2026-07-04.

## Implementation

Ordered cascade; each step references this ADR. Steps 1–4 are one
coherent doc pass (do together to avoid contradictory intermediate
states); step 5 is the proof-of-generalization.

1. **Charter amendment** — rewrite Mission + Unit of success; add a
   research-tracks section (Agents = flagship). Flips this ADR to
   `accepted`.
2. **ADR-009 amendment** — host the § 4 per-track success table; keep the
   agent scoreboard as its flagship instance.
3. **`domains.md` restructure** — two-level super-pillar tree (Agents +
   the new tracks); replace the global "no new domain" rule with § 5;
   revisit "deliberately out of scope".
4. **Roadmap-2026-07** — seed 1–2 beachhead tracks concretely
   (Interpretability first; a second track optional).
5. **Land `lab-interp` as the demonstration** — write the long-overdue
   interp ADR (new number, not the vacated "ADR-028" reference), give
   `lab-interp` a `domains.md` row, and run one pre-registered probe
   end-to-end through the existing gates. This is the evidence that the
   apparatus generalizes; until it lands, the expansion is asserted, not
   shown.

## Cross-reference

- `lab-charter` — amended by step 1.
- `lab-domains-map` — amended by step 3.
- ADR-004 (pre-registration), ADR-008 (trust lifecycle), ADR-009
  (scoreboard) — the invariant method, generalized not replaced.
- ADR-035 — precedent: a prior charter-level direction amendment
  (local-only → open-source cloud) recorded as an ADR.
- ADR-039 — the agent-containerization invariant whose scope § 3 bounds.
- `packages/lab-interp/README.md` — the beachhead; its ADR is step 5.
