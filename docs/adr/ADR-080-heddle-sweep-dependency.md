---
doc_id: adr-080-heddle-sweep-dependency
title: 'ADR-080: lab-heddle depends on lab-sweep — the certification/gate live edge'
zone: lab
kind: adr
status: accepted
owner: m
created: '2026-07-21'
last_updated: '2026-07-21'
tags: [lab, adr, heddle, sweep, scoreboard, dag, agent-system-bundle, certify, nygard]
depends_on:
- kind: doc
  target: adr-079-agent-system-bundle
- kind: doc
  target: adr-009-scoreboard-objective
- kind: doc
  target: adr-017-workspace-package-boundaries
---

# ADR-080: lab-heddle depends on lab-sweep — the certification/gate live edge

Status: accepted (2026-07-21)

## Context

The Agent-System Bundle spine (ADR-079) has two subsystems that must read the ADR-009
objective scoreboard, which lives in **lab-sweep** (`lab.analyze.scoreboard`):

- **report-card certification** — turning a Bundle's eval evidence into a `Certificate`;
- **the deployable gate** — resolving a Bundle's scoreboard row and enforcing the tier
  floors at the `deployed` transition.

Their *pure* cores (`lab.heddle.bundle.report_card`, `lab.heddle.bundle.gate`) are in
**lab-heddle**, the TOP layer of the ADR-017 import-linter DAG. The *orchestration*
(`run_report_card`, the scoreboard runner) and the *gate adapter* (`TierVerdict →
ScoreboardRow`, the live resolver) need BOTH lab-heddle types AND lab-sweep's scoreboard.

W1 first placed the orchestration + CLI in **lab-cli**. Integration caught this as an
**ADR-017 violation**: `lab.cli` is below `lab.heddle` in the layer order, so
`lab.cli → lab.heddle` is an upward import. `lint_import_dag.py` failed. The orchestration
was removed to land W1 clean, leaving the pure cores in heddle.

The only DAG-legal home for code that needs heddle types + the scoreboard is **lab-heddle
itself** (the top layer imports downward), which requires lab-heddle to take a dependency
on lab-sweep. Historically lab-heddle deliberately avoided sweep/eval deps to stay
"standalone" (`lab.heddle.runs.stats` even reimplements `lab.analyze.stats` primitives).
That posture was a nice-to-have, not a DAG rule.

## Decision

**lab-heddle takes a workspace dependency on lab-sweep.** heddle → sweep is DAG-legal
(sweep sits below heddle in the ADR-017 layer order; the import is downward). The Bundle
certification/deployment tooling that must reach the scoreboard lives in lab-heddle:

- `lab.heddle.bundle.gate_adapter` — `tierverdict_to_row` + `make_db_resolver` (live
  verified-board resolver, fail-closed).
- `lab.heddle.bundle.certify` — `run_report_card` + the scoreboard runner (fail-closed
  until a Bundle→config binding exists).
- `heddle bundle certify … [--deploy]` — deploy wires
  `make_deploy_evaluator(make_db_resolver())` so a real deploy enforces the live scoreboard.

Both import `lab.analyze.scoreboard` and `lab.platform.certification` downward. The
`heddle standalone` preference is explicitly overturned for new Bundle-lifecycle code;
`runs/stats.py`'s reimplementation is left as-is (not worth churn) but is no longer the
required pattern.

## Options considered

- **A — orchestration in lab-cli.** Rejected: `lab.cli → lab.heddle` is an upward DAG
  violation (the failure that surfaced at W1 integration).
- **B — reimplement the scoreboard inside heddle** (the `runs/stats` pattern). Rejected:
  duplicates ADR-009's scoreboard logic; a divergent copy of the deploy-gating math is the
  exact regression the Trust Spine exists to prevent.
- **C — heddle depends on lab-sweep; orchestration + adapter live in heddle.** **Chosen.**

## Consequences

**Positive**
- The live cert/gate path is wired: `make_db_resolver → mint_row_id match → evaluate_tier →
  tierverdict_to_row → decide_ship → registry deploy guard`, verified end-to-end on
  real-shaped scoreboard data (a passing row deploys; a failing axis is refused by name; a
  forged/unresolved token is fail-closed).
- The DAG stays **KEPT** (`lint_import_dag.py`), now with the honest heddle→sweep edge.

**Negative / costs**
- lab-heddle's install pulls lab-sweep + its transitive deps (heavier).
- The `lab.analyze` top-level namespace is not itself named in the `.importlinter` layers,
  so that specific edge is governed by the package dependency, not the linter contract.

**Follow-on**
- The scoreboard runner **fails closed on every Bundle today** because the manifest carries
  no config-hash — nothing certifies/deploys until a **Bundle→config binding** (the
  fresh-eval runner that runs a Bundle's exact body+model+config) lands, plus real verified
  scoreboard data. That is the deployable-agent campaign, not this ADR.
