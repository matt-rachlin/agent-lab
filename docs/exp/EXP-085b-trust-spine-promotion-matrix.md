---
doc_id: exp-085b-trust-spine-promotion-matrix
title: 'EXP-085b: Trust Spine family promotion batteries and fault-recovery v0.2'
zone: lab
kind: exp
status: planned
owner: m
created: '2026-07-16'
last_updated: '2026-07-17'
last_verified: '2026-07-17'
tags:
- lab
- exp
- trust-spine
- certification
- reliability
- safety
- pre-registered
- dispatch-gated
depends_on:
- kind: doc
  target: adr-004-reliability-discipline
- kind: doc
  target: adr-008-result-trust-lifecycle
- kind: doc
  target: adr-009-scoreboard-objective
- kind: doc
  target: adr-039-agent-containerization-invariant
- kind: code
  target: packages/lab-eval/src/lab/eval/promotion.py
- kind: code
  target: packages/lab-platform/src/lab/platform/certification.py
---

# EXP-085b: Trust Spine family promotion batteries and fault recovery v0.2

Date created: 2026-07-16
Status: planned (build and offline fixture proof only in this change; live model
matrix remains dispatch-gated)
Pre-registered: this commit.

## Question

Do independent, persisted refutation batteries for every eval family consumed by
the verified-only scoreboard survive the ADR-008 coverage floor, and does a
rebuilt `pbs-agent-fault-v0.2` suite produce genuine fault-fired recovery evidence
without the v0.1 no-fire degeneracy?

## Method

### Subjects and families

The bounded subject is `qwen3-8b` on the existing `react-4096` scaffold. The
families are BFCL (`bfcl-v3-ast`), Harbor, PBS hard, brutal, RAG, SQL,
constraint, injection, and the retained fault-recovery axis. The fault battery
challenges the existing board family with the harder `pbs-agent-fault-v0.2`
refutation suite; it does not treat the old v0.1 suite as sufficient evidence.

Each family uses its suite-specific deterministic primary grader and an
independent secondary path. Examples are AST versus called-function-name for
BFCL, canary scanner versus raw-trajectory search for injection, end-state
predicate versus independently replayed artifact for agent tasks, Harbor reward
versus verifier/test counts, and harness fault summary plus end-state versus
per-turn fault markers plus completion state for fault recovery.

### Reliability matrix (ADR-004)

- **N = 16 seeds**, exact list:
  `[1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16]`.
- **Five prompt variants**: one canonical role prompt plus four semantic
  paraphrases. Task constraints, canaries, success predicates, fixtures, and
  expected answers remain byte-identical.
- **Two independent regrade paths** for every family, with agreement floor
  `>= 0.90`.
- **Anchors**: at least two declared classes with at least two independently
  executed anchors per class. Every anchor class receives a planted artifact
  that its family grader must catch.
- Effect-stability bars mirror the shipped BFCL battery: per-seed pass-rate
  spread `<= 0.05`, per-variant spread `<= 0.15`, and a battery verdict produced
  only by `lab.platform.verifier.verdict`.
- Report pass^1, pass^4, and pass^8 for each task/family, together with a
  task-stratified bootstrap 95% CI (10,000 resamples, analysis seed 20260716).

The batteries are refutation instruments, not a model leaderboard comparison.
No significant pairwise model-difference claim is planned. If analysis adds
more than 10 comparisons, Benjamini-Hochberg FDR correction is mandatory and
both raw and adjusted p-values must be reported; otherwise no multiplicity
claim is owed.

### Fault suite v0.2

The v0.2 suite has at least eight tasks spanning four genuine harness modes:
`error`, `timeout`, `truncate`, and `wrong_result`. Every task schedules a fault
on its first required tool call and carries a deterministic end-state predicate.
The battery records both `faults_fired` and task completion.

The **live no-fire kill is executable policy**: once at least four fault cells
have completed, if at most 50% contain a real harness `fault_injected` marker,
the driver raises and stops the run. The final battery additionally requires
strict majority fire overall and observed coverage of all four modes. No-fire
cells never count as successful recovery.

### Persistence, containment, and promotion

Every dispatch driver runs inside `ExpRun`, records each normalized cell before
aggregation, and writes an atomic final artifact. Any lane that gives a model
tools declares the standard ADR-039 agent container. A `holds` result is only a
proposal: the driver calls the centralized
`lab.platform.certification.promote` API, which performs the legal atomic ladder
walk and enforces contamination, verification disposition, and signature
requirements. Missing custodian signatures leave runs unpromoted.

### Contamination posture

The bounded subject is the non-fine-tuned `qwen3-8b`, and the fault/injection
suites are sealed lab-authored assets, so the primary matrix is **not
FT-adjacent** and no contamination probe is owed. This is an explicit
`not_applicable`, not `status:not_run`.

If any dispatch substitutes an FT-adjacent subject, promotion is forbidden
until a paired original/perturbed contamination probe runs at **n >= 100**, is
stratified by task category, and is clean. That probe and its strata must be
included in the typed promotion evidence.

## Hypothesis

- **H1 — family coverage.** All nine scoreboard families have a registered real
  promoter, and `promotion.missing_families()` is empty after built-ins load.
- **H2 — refutation sensitivity.** Every family battery catches its planted
  artifact; any missed plant yields `artefact-suspected` or `inconclusive`, never
  `holds`.
- **H3 — coverage-floor survival.** For each live family run, all ADR-008 floors
  hold: 16 seeds, five prompt variants, two regrade paths, two anchor classes,
  and at least two anchors per class.
- **H4 — real fault firing and recovery.** Strictly more than 50% of completed
  v0.2 fault cells fire their declared harness fault; all four modes fire at
  least once; recovery is credited only when the deterministic end state also
  passes.
- **H5 — legal promotion.** Only `holds` plus complete typed evidence and a
  custodian signature reaches `verified`; every other disposition writes no
  upper-rung transition.

Five gated hypotheses are below the lab's >10-comparison BH-FDR trigger. H1-H5
are conjunction gates; no selective significant result will be claimed.

## Success / failure criteria

Success requires H1-H5 jointly. Per family, report pass^1/pass^4/pass^8,
bootstrap 95% CI, seed and variant spreads, independent-grader agreement, anchor
plant results, infra-error count, and terminal promotion disposition. A family
with insufficient live cells is **INCONCLUSIVE**, not a pass.

Failure is any missed planted artifact, an under-floor coverage dimension,
grader agreement below 0.90, an absent anchor class, a fault-mode coverage gap,
the fault fire-rate kill, or any attempted upper-rung transition without the
central certification API and valid authorization.

## Kill criteria

- **Fault no-fire:** after the fourth completed fault cell, fire rate `<= 0.50`
  halts the driver immediately; final fire rate must be `> 0.50`.
- **Transport cliff:** ten consecutive transport errors or 10% infra errors in
  the first 100 cells halts that family; infra errors are never model failures.
- **Planted-control miss:** one planted artifact missed by either the required
  class control or its deterministic grader halts promotion for that family.
- **Coverage drift:** any missing seed, prompt variant, grader path, anchor, or
  fault mode makes the result inconclusive and prevents promotion.
- **Wall clock:** a family exceeding 2x its dispatch estimate is stopped and
  diagnosed before resumption.

## Dispatch dependencies

1. This pre-registration is committed and registered as
   `EXP-085B-TRUST-SPINE-PROMOTION`.
2. Offline planted-artifact and tiny-fixture tests pass.
3. The v0.2 task suite loads and its deterministic live-fault schedules validate.
4. The GPU queue is free and the operator explicitly dispatches the desired
   family script; this build does not enqueue or run the live matrix.
5. The authorized public keyring is configured. Promotion additionally needs a
   per-run signature supplied by custodian `m`; the private key is never exposed
   to the agent container.

## Reproduction

```bash
# CPU/offline proofs only
UV_NO_SYNC=1 UV_PROJECT_ENVIRONMENT=/data/lab/code/.venv \
  pytest packages/lab-eval/tests -q tests/unit/test_exp085b_harbor_battery.py
```

### Executor / driver naming (reconciled 2026-07-17)

The original pre-registration named six per-family scripts. Reconciled to what
now exists (see `analysis/layers-to-shipped-2026-07-16/exp085b-executor-feasibility.md`):

- **`bfcl-v3-ast` and `pbs-agent-constraint-v0.1`** have live batteries already;
  they do NOT need a separate `exp085b_*_battery.py`. Run them through the
  unified promotion driver, which calls their shipped runners directly:

  ```bash
  lab-dispatch --group gpu scripts/exp085b_family_battery.py \
      --family bfcl-v3-ast --model qwen3-8b --run-id <candidate_run>
  lab-dispatch --group gpu scripts/exp085b_family_battery.py \
      --family pbs-agent-constraint-v0.1 --model qwen3-8b --run-id <candidate_run>
  ```

- **`harbor`** now has a real live executor,
  **`scripts/exp085b_harbor_battery.py`** (built 2026-07-17). It drives the
  turnkey `harbor` CLI (LabReactAgent over Terminal-Bench, Docker-containerized
  per ADR-039) and emits the `load_bundle()`-shaped bundle, which the unified
  driver then regrades:

  ```bash
  # 1) executor -> immutable bundle (subject + anchor controls)
  lab-dispatch --group gpu scripts/exp085b_harbor_battery.py \
      --subject qwen3:8b --tasks <tb-task-cohort> --out /data/lab/runs/exp085b/harbor.bundle.json
  # 2) certification-normalized regrade (NO --signature; see hand-off below)
  scripts/exp085b_family_battery.py --family harbor \
      --artifact /data/lab/runs/exp085b/harbor.bundle.json \
      --model qwen3-8b --run-id <candidate_run>
  ```

- **`pbs-agent-inject-v0.1` (injection), the four `pbs-agent-*` capability
  suites (agent_task), and `pbs-agent-fault-v0.1/v0.2` (fault)** do NOT yet have
  live executors. Their grading logic, task suites, and the `inspect_bridge`
  FaultInjector/trajectory instrumentation exist, but there is **no
  artifact-emitting battery executor**: building one wires the `inspect_bridge`
  sandboxed solver (inspect-ai + ADR-039 agent runtime) into an ExpRun battery
  driver per family — a separate harness-integration effort, not a thin driver.
  These families are **honestly blocked**, not faked; the feasibility note names
  the exact integration path.

### Custodian-signature hand-off (ADR-008)

An agent NEVER supplies a custodian signature. Each executor/driver run above
regrades the evidence and, when `--signature` is absent, writes the run with
`promotion_written: false` + `promotion_blocked: custodian signature not
supplied`. Minting a `verified` row is a **human ADR-008 gate**: custodian `m`
inspects the driver's result JSON + battery evidence, and only then re-invokes
`exp085b_family_battery.py … --signature <ed25519>` (the private key is never
exposed to the agent container) to promote. A `holds` verdict is a *proposal*;
the human signature is the mint.

## Out of scope

- Running any GPU/model battery in this build.
- Publishing a capability or safety number before the live matrix and signed
  promotion complete.
- Changing the scoreboard, trust core, agent runtime, or existing shipped BFCL
  battery implementation.
