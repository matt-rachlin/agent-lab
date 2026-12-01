---
doc_id: adr-023-lab-bodies-vs-lab-systems
title: 'ADR-023: lab-bodies vs lab-systems — package boundary for compositions'
zone: lab
kind: adr
status: parked
owner: m
created: '2026-06-15'
last_updated: '2026-07-14'
last_verified: '2026-07-14'
tags:
- lab
- adr
- workspace-layout
- multi-agent
- composition
- proposed
- gated-on-exp-018
depends_on:
- kind: doc
  target: adr-022-lab-bodies-package
- kind: doc
  target: adr-014-composition-multi-agent
- kind: doc
  target: adr-017-workspace-package-boundaries
- kind: doc
  target: exp-018-comp-scout-synth-research
- kind: doc
  target: adr-016-lab-agent-platform
---

# ADR-023: lab-bodies vs lab-systems — package boundary for compositions

Status: parked (2026-07-08) — gating EXP-018 closed PARTIAL (F-025): H1 baseline arm untestable, so the Option-A trigger never fired; kill_date 2026-07-15 would auto-reject. Park supersedes auto-expiry; revisit only if the composition line is re-scoped.
kill_date removed 2026-07-14 — park stands; question reopens when a real composition needs a package home (EXP-018 was PARTIAL, F-025).
Date: 2026-06-15

## Context

ADR-022 (2026-06-14) split the lab's six single-agent bodies (scout, analyst, synthesizer, maintainer, comms, ops) into a `lab-bodies` package. ADR-014 (same week) established compositions as a first-class grain. The two ADRs are consistent today because no composition exists in code yet. When EXP-018 lands the first concrete composition (scout → synthesizer pipeline), the question becomes: **where does that composition live?**

Three options:

### Option A — keep `lab-bodies`, add `lab-systems` as a sibling

```
packages/
├── lab-bodies/    # singular agents: scout, analyst, synthesizer, ...
└── lab-systems/   # compositions: comp-scout-synth, ...
```

Each package keeps a clear semantic: bodies = atoms, systems = molecules. New names don't clash with anything existing. Imports are unambiguous: `from lab.bodies.scout import scout` vs `from lab.systems.scout_synth import pipeline`.

### Option B — fold compositions into `lab-bodies` (treat compositions as bodies that happen to be multi-agent)

```
packages/
└── lab-bodies/    # all bodies, singular or composed
    └── src/lab/bodies/
        ├── scout/
        ├── analyst/
        └── scout_synth/   # composition lives here
```

Reuses the existing package. Imports stay `from lab.bodies.scout_synth import ...`. But the semantic gets muddy: a "body" is no longer a single agent. ADR-016's body-kinds enumeration would need to grow.

### Option C — rename `lab-bodies` → `lab-agents` and add `lab-systems`

```
packages/
├── lab-agents/    # was lab-bodies; explicit singular naming
└── lab-systems/   # compositions
```

Cleanest semantically. Costs: a workspace-wide import rewrite (similar to the recent ADR-022 migration but in the opposite direction), plus retiring "body" as the lab's term-of-art for single-agent verticals. ADR-016's "body kinds" framework gets renamed.

## Decision

**Deferred — gated on EXP-018 result.**

The choice depends on what EXP-018 reveals:

- If EXP-018 CONFIRMS (composition is meaningfully better than single-agent, attribution works), the lab is going to ship multiple compositions. Option A or C — clear package boundary — is right. **Recommendation in this case: Option A.** No import-rewrite cost, no terminology retirement, clean semantic split. We accept "body" continuing to mean "single agent."

- If EXP-018 is PARTIAL (composition not better but harness works), the lab will likely run more composition experiments to find the shape that wins. Same decision path: **Option A**.

- If EXP-018 is REFUTED via H4 (attribution broken), compositions don't have a known-good harness yet. Defer this ADR until the harness lands and EXP-018b runs. The first composition might never ship as a package; it could live in `scripts/` or under `experiments/` until it's known good.

## Why Option A is the recommendation for non-REFUTED outcomes

- **Zero migration cost** for existing code (no body imports change).
- **Stable semantic split**: bodies = atoms, systems = molecules. Future readers don't have to learn "a body is sometimes singular and sometimes a composition."
- **ADR-016 stays correct**: it documented bodies as single-agent verticals. ADR-014 / ADR-023 establish systems as the next tier up; ADR-016 doesn't need to grow.
- **Naming honesty**: ADR-014 already uses the word "composition" for the concept; "system" matches everyday usage ("multi-agent system"). Keeps the vocabulary close to how the user talks about it.

## Why Option C is worse despite being cleaner

- The retirement of "body" as the term-of-art has real cost: ADR-016 + ADR-022 + the existing 6-module structure all use it. ADR-016 in particular has a multi-page body-kinds taxonomy.
- The workspace-wide import rewrite has a non-trivial coordination cost (the wave-2 architecture work that did exactly this for lab-core → lab-platform was 27-file rewrites).
- Option C buys clarity at the cost of churning a stable naming scheme that's working.

## Why Option B is rejected even if EXP-018 CONFIRMS

- Conflates singular and composed. The whole point of ADR-014 declaring compositions a *first-class grain alongside model and agent-config* is that compositions are a distinct level. Folding them into "bodies" hides that.
- Makes ADR-016's body-kinds taxonomy grow unnaturally. Bodies-as-kinds maps cleanly to single-agent role specialization; compositions don't fit the kinds enumeration.

## Decision criteria (machine-readable)

This ADR moves from `draft` to `accepted` when:

1. EXP-018 (or its retry EXP-018b) lands a verdict that's NOT REFUTED, AND
2. The first concrete composition needs a package home that survives the experiment's commit window.

Either of those triggers a follow-up commit:
- Changes this ADR's status to `accepted` with the EXP-018 SHA in the rationale
- Lands `packages/lab-systems/` with `lab-systems/src/lab/systems/scout_synth/` as the first member
- Updates `~/lab/CLAUDE.md` and `code/CLAUDE.md` to 11-package workspace

## Out of scope (until decision lands)

- Until decision lands, the first composition lives wherever EXP-018 puts it — likely as a script or a module in `lab-bodies/composition_smoke/` for now. That's fine for a single experiment; do not pre-emptively land `packages/lab-systems/` before this ADR moves to `accepted`.

## Related work

- ADR-016 (lab-agent platform) — body kinds taxonomy.
- ADR-017 (workspace partition) — the 10-package shape this would grow to 11.
- ADR-022 (lab-bodies package) — the most recent package split, the playbook for this one.
- ADR-014 (compositions) — what makes systems first-class.
- EXP-018 — the verdict that unblocks this ADR.

## Triage 2026-06-15

Kept at `proposed` during the first-pass ADR triage
(`docs/adr/_triage-2026-06-15.md`). The gating signal (EXP-018
verdict) is the right driver for this ADR's disposition, not a calendar
cadence. A `kill_date: 2026-07-15` was added to the frontmatter to give
EXP-018 a 30-day window to land a verdict; if no verdict by then, this
ADR auto-rejects and the question reopens after the experiment lands.
Status now reads `proposed` (rather than `draft`) to be honest about
the posture: the decision tree is fully written, the recommendation is
explicit (Option A unless EXP-018 is REFUTED), only the gating signal
is outstanding.
