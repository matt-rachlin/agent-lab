---
doc_id: adr-017-workspace-package-boundaries
title: 'ADR-017: Workspace partition and package boundaries'
zone: lab
kind: adr
status: active
owner: m
created: '2026-06-14'
last_updated: '2026-06-14'
last_verified: '2026-06-14'
tags: [lab, adr, architecture, packages, workspace]
depends_on:
- kind: doc
  target: adr-016-lab-agent-platform
- kind: doc
  target: adr-022-lab-bodies-package
---
# ADR-017: Workspace partition and package boundaries

Status: accepted
Date: 2026-06-14
Deciders: Matt Rachlin

## Context

Wave-1 architecture review (2026-06-14) identified that the 8-package uv workspace
has grown organically and lacks a written dependency contract. The proposed
`lab-platform` split in ADR-016 §6 adds a ninth member but has no canonical home
in the dependency order. Without a written boundary spec, reviewers cannot tell
whether a new import is a clean dependency or a cycle, and new packages land
without a principled test for whether they belong.

Current workspace members (as of P3.A2 / ADR-022): `lab-core`, `lab-platform`,
`lab-bodies`, `lab-rag`, `lab-agent`, `lab-eval`, `lab-inspect`, `lab-sweep`,
`lab-observability`, `lab-cli`.

## Decision

### Package dependency order (strict DAG, no cycles)

```
lab-core
  └── lab-rag
  └── lab-agent
  └── lab-observability
        └── lab-eval
              └── lab-inspect
              └── lab-sweep
                    └── lab-cli
```

`lab-core` has zero internal deps. Every other package may import from packages
strictly below it in this order. No upward imports are permitted.

`lab-platform` (ADR-016 §6, P3.A1) slots between `lab-agent` and `lab-eval`:
it may import `lab-core`, `lab-rag`, `lab-agent`; it may not import `lab-eval`,
`lab-inspect`, `lab-sweep`, or `lab-cli`.

`lab-bodies` (ADR-022, P3.A2) slots between `lab-platform` and `lab-eval`:
it may import `lab-core`, `lab-platform`, `lab-observability`, `lab-agent`;
it may not import `lab-eval`, `lab-inspect`, `lab-sweep`, or `lab-cli`.
See ADR-022 for the full boundary spec.

### Namespace contract

All public symbols live under `lab.<package>.<module>` where `<package>` matches
the uv member name minus the `lab-` prefix (e.g. `lab.core`, `lab.rag`,
`lab.agent`). Private helpers go under `lab.<package>._<module>`. Cross-package
imports MUST use the public namespace; never import from `_`-prefixed modules
across package boundaries.

### Test for adding or merging packages

Before adding a new package: confirm (a) it has a single coherent responsibility
that doesn't fit any existing member; (b) its dependency set is a strict subset
of existing members below its intended slot; (c) it introduces no new cycle.
Before merging packages: confirm the merged result stays under 500 LOC per module
and the combined responsibility is still coherent.

### Enforcement

`pre-commit` runs `uv run python -c "import lab.<pkg>"` for each member. A failing
import that previously passed is a CI break. `ruff` is configured to flag
`lab.<higher>` imports from `lab.<lower>` via `banned-module-level-imports`
in `pyproject.toml` (future: once the DAG above is ratified and encoded).

## Consequences

- Easier: cross-package changes are self-documenting; ADR-016's `lab-platform`
  slot is unambiguous; cycle detection becomes mechanical.
- Harder: enforcing the DAG order in ruff requires maintaining a per-package
  `banned-module-level-imports` list; must be updated when packages are added.
- Risks: existing code may already have soft violations that only show at import
  time, not at lint time. An audit pass is needed before CI enforcement.

## Considered alternatives

- **No explicit DAG** — current state; accumulates invisible cycles.
- **Single monolith `lab` package** — simpler but collapses eval, sweep, and core
  concerns into one package, which ADR-016 explicitly rejects for the platform split.
- **src-layout flat namespace** — investigated; the `lab.<pkg>` two-level namespace
  is already in use and matches the `uv workspace` member names cleanly.

## Amendment 2026-07-11 (audit A1) — known deferred upward-imports + namespace deviations

The state-of-the-lab audit measured the live import graph and found the module-level
DAG holds, but **four function-level deferred imports** cross the "no upward imports"
rule and **two namespace symbols** live outside their nominal member. Recorded here as
**accepted-with-rationale** (they avoid import-time cycles and are contained), not silent
drift; the ruff enforcement contemplated above must whitelist these or they get refactored:

Deferred upward imports (all inside a function body, so no import-time cycle):
- `lab.core.experiment` / `lab.core.finding` → `lab.observability.mlflow_mirror`
  (core writes its MLflow mirror lazily; core→observability is upward).
- `lab.platform.reflexion` → `lab.bodies.verifier_battery` (reflexion pulls the body-level
  verifier battery as a reflexion evaluator).
- `lab.agent.tools.stats_consult` → `lab.bodies` (agent tool consults a body).
- `lab.bodies.drafter.tools` → `lab.analyze.report` (drafter renders via the analyze report).

Namespace deviations (symbol lives outside its nominal package):
- `lab.tasks` lives in **lab-eval**; `lab.analyze` lives in **lab-sweep**;
  `lab.inspect_bridge` is lab-inspect's namespace. Documented so future readers don't
  file them as errors.

Disposition: acceptable for now (deferred = no cycle); if/when the DAG is ruff-enforced,
either add these to the waiver list or invert the dependency (e.g. move `mlflow_mirror`'s
core-facing surface behind a core-level protocol).
