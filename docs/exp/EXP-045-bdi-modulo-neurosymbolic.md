---
doc_id: exp-045-bdi-modulo-neurosymbolic
title: 'EXP-045: BDI-Modulo neurosymbolic — does BDI v2 + PDDL planner + verifier_stage
  beat plan_then_execute on ALFWorld + TravelPlanner by ≥15pp pass^8?'
zone: lab
kind: exp
status: parked
owner: m
created: '2026-06-18'
last_updated: '2026-06-18'
last_verified: '2026-06-18'
tags:
- lab
- exp
- symbolic-bdi
- neurosymbolic
- bdi
- pddl
- llm-modulo
- alfworld
- travelplanner
- adr-004
- pre-registered
- dispatch-gated
depends_on:
- kind: doc
  target: adr-004-reliability-discipline
- kind: doc
  target: plan-agent-build-domain-survey-2026-06-18
- kind: code
  target: packages/lab-bodies/src/lab/bodies/bdi/
- kind: code
  target: packages/lab-bodies/src/lab/bodies/pddl_planner/
- kind: code
  target: packages/lab-platform/src/lab/platform/composition.py
- kind: code
  target: conf/sweep/exp-045-bdi-modulo-neurosymbolic.yaml
- kind: doc
  target: adr-026-cost-gated-tier-authority-for-cloud-actors
- kind: doc
  target: exp-029-cloud-model-bakeoff
- kind: doc
  target: adr-029-lean-4-integration
---

# EXP-045: BDI-Modulo neurosymbolic

Date created: 2026-06-18
Status: planned (DISPATCH-GATED)
Pre-registered: this commit

## Question

On ALFWorld (embodied multi-step planning) + a TravelPlanner subset
(constraint-satisfaction planning), does a **BDI-Modulo** composition —
the Phase 2 `BDI v2` body (commit `27e8fc0`) **proposing intentions**,
the Phase 2 `pddl_planner` body (commit `d3b4d13`) **producing a
formal plan**, and the Phase 1 F `STAGE_REGISTRY.verifier_stage`
(commit `34a96f0`) **acting as an LLM-Modulo planning verifier** —
achieve **≥15pp higher pass^8** than the lab's `plan_then_execute`
baseline?

This is the neurosymbolic planning gate for the symbolic-bdi domain.
The pattern follows the LLM-Modulo line (Kambhampati et al. 2024):
the LLM proposes; a sound external verifier (here, the
`verifier_stage` running PDDL satisfaction checks against the
`pddl_planner` output) accepts/rejects; the BDI loop reconsiders.
The H1 lift threshold is set to the level Kambhampati's TravelPlanner
results reported (12-18pp at frontier-model scale); ≥15pp is the
mid-band gate.

## Setup

### Held fixed

- **Driver model**: a tier-1 cloud-winner from EXP-029 — pinned at
  dispatch and recorded in run metadata. Same driver inside the BDI
  body's intention-proposal, inside the PDDL planner's translator
  (LLM → PDDL), inside the verifier_stage, and inside the
  `plan_then_execute` baseline. Comparison is shape, not model.
- **Tools** (shared): `{fs_read, repo_map_query, scratchpad}` plus
  the ALFWorld / TravelPlanner per-task tool lists already declared
  in their manifests.
- **Sandbox**: gVisor per `lab.agent.gvisor`.
- **Rubric**: per-suite native scorer (ALFWorld task success
  verdict; TravelPlanner constraint-satisfaction scorer per the
  upstream rubric). Both arms scored by the same rubric.
- **Planner backend**: Fast Downward (FD-23.06) wired into
  `pddl_planner`. Frozen at the FD binary SHA recorded in dispatch
  metadata.
- **BDI version**: BDI v2 (commit `27e8fc0`) — `plan_library` +
  `intention_reconsideration`. Frozen at that SHA.
- **verifier_stage configuration**: single-claim mode per the
  `make_verifier_stage` factory; backend = `pddl_satisfaction_check`
  (TBD wiring — see dispatch deps).

### Eval suite

- **ALFWorld**: 50 stratified tasks (10 per task class — `pick_and_place`,
  `pick_clean_then_place`, `pick_heat_then_place`, `pick_cool_then_place`,
  `look_at_obj_in_light`). Held-out from any prior lab eval.
- **TravelPlanner subset**: 50 stratified tasks (10 per constraint
  density bucket: simple / medium / hard / sole-mode / multi-modal).
  Held-out subset distinct from any frontier published split.
- **Joint suite size**: 100 tasks, stratified per task class.

Both manifests are NOT yet landed in `docs/exp/_data/`; flagged as
dispatch deps below.

### Arms

- **`arm-pte-baseline`**: `plan_then_execute(coder, debugger,
  diff_reviewer)` adapted for non-coding tasks — the lab's standard
  PTE shape with the per-task tool list. Frozen at composition head.
- **`arm-bdi-modulo`**: BDI v2 body wrapping
  `composition_pipeline([("pddl_planner", ...), ("verifier_stage",
  ...)])`. The BDI loop iterates: BDI proposes an intention; the
  PDDL planner translates the intention to a formal plan; the
  verifier_stage runs PDDL satisfaction; on `verified=False`, BDI's
  `intention_reconsideration` triggers and the loop re-proposes
  (max 4 iterations per task). On `verified=True`, the plan is
  executed.
- **`arm-bdi-no-verifier`** (ablation): BDI v2 + pddl_planner WITHOUT
  the verifier_stage — accepts the first plan. Isolates the verifier
  contribution.
- **`arm-pddl-only`** (ablation): pddl_planner alone, no BDI wrapper.
  Isolates the BDI contribution.

### Matrix

4 arms × 100 tasks × 8 seeds = **3,200 cells**.

### Estimated cost

- GPU-hours: 0 (cloud driver).
- Cloud calls: ~$40-$60 end-to-end via ADR-026 actor
  `bdi-modulo-eval` (per-day cap $20, end-to-end hard cap $80).
- Wall time: ~10-14 hrs at `max_concurrency=4` against tier-1
  (verifier_stage adds round-trips per iteration).

## Hypotheses

- **H1 (BDI-Modulo lift)**: mean pass^8 on the joint
  (ALFWorld + TravelPlanner) score for `arm-bdi-modulo` ≥ mean pass^8
  for `arm-pte-baseline` + **0.15 absolute**, with 95% paired-
  bootstrap CI lower bound > 0 (paired across the 100 × 8 = 800
  paired cells). Per the agent-build plan H1 verbatim.
- **H2 (contamination probe)**: per the 2026-06-17 amendment, paired
  orig/perturbed eval at n=100 stratified shows
  `|Δ(orig − perturbed)| ≤ 0.05` absolute on pass^8 for
  `arm-bdi-modulo`. Genuine planning, not memorization. If H2 fails
  but H1 holds, importance capped at 5 with memorization caveat.
- **H3 (per-suite split)**: H1 holds within each of the two suites
  (ALFWorld H1 ≥ 0.10 absolute and TravelPlanner H1 ≥ 0.10 absolute
  separately). Catches the failure mode where the lift comes
  entirely from one suite. The 15pp joint gate is the headline; the
  10pp per-suite gate is the consistency check.
- **H4 (verifier contribution)**: `arm-bdi-modulo` mean pass^8 ≥
  `arm-bdi-no-verifier` mean pass^8 + **0.05 absolute**. If H4
  fails, the verifier_stage is not pulling its weight; the BDI
  iteration loop is the actual lift mechanism.
- **H5 (BDI contribution)**: `arm-bdi-modulo` mean pass^8 ≥
  `arm-pddl-only` mean pass^8 + **0.05 absolute**. If H5 fails, the
  BDI wrapper is decorative; PDDL-only is the deployable shape.
- **H6 (reconsider rate)**: average `intention_reconsideration`
  fires per task in `arm-bdi-modulo` ∈ [0.5, 2.5]. < 0.5 means the
  verifier rarely rejects (suspicious for "BDI loop never engages");
  > 2.5 means hitting max iterations consistently (suspicious for
  thrash).

H1 + H2 is the deployable headline. H3 + H4 + H5 are mechanism
checks; H6 is a sanity bound.

## Kill criteria

- **PDDL translator failure**: if `pddl_planner` returns un-
  parseable PDDL on > 20% of cells, halt; the LLM-to-PDDL translator
  is broken. Per the kill criterion, replay after a translator fix.
- **Verifier_stage backend failure**: if `verified` field is None
  on > 5% of verifier_stage calls (backend error rather than verdict),
  halt; the `pddl_satisfaction_check` backend is mis-wired.
- **Cost overrun**: ADR-026 hard cap $80; halt at $65 to leave
  margin.
- **Wall-clock blowup**: if `arm-bdi-modulo` median cell wall-clock
  exceeds 6× `arm-pte-baseline` median, halt and re-scope the
  iteration cap (currently 4) downward.
- **Smoke flake**: a 4-task smoke run (1 per arm × 1 task ×
  3 seeds) must produce a non-null verdict on every cell before the
  full sweep dispatches.

## Confounders to control

- **Per-task tool registry**: ALFWorld + TravelPlanner manifests
  declare per-task tool lists; all arms use those lists verbatim.
- **Driver-model variance**: held fixed; the dispatcher records the
  exact model id.
- **Frozen body SHAs**: BDI v2 at `27e8fc0`; `pddl_planner` at
  `d3b4d13`; `STAGE_REGISTRY.verifier_stage` at `34a96f0`. If any
  body code lands between this pre-reg and dispatch, the dispatcher
  checks out those SHAs for those bodies.
- **Planner non-determinism**: Fast Downward at greedy-best-first
  search; planner output is deterministic per (initial-state,
  goal) input. Variance comes from the LLM translator.
- **Verifier backend completeness**: the `pddl_satisfaction_check`
  backend is sound (no false `verified=True` on un-satisfied plans)
  but not necessarily complete (may return `verified=False` on a
  satisfied plan due to planner timeout). Completeness gap recorded
  in the analysis as a separate metric.

### Contamination posture

Per the 2026-06-17 amendment (PaCoST-style probe, n ≥ 100
stratified): **probe is in scope** because:

- The driver model is a tier-1 cloud model whose training mix likely
  includes ALFWorld + TravelPlanner data (both are popular agent
  benchmarks; both predate any current frontier cutoff).
- The headline H1 will be claimed at importance ≥ 6 if BDI-Modulo
  wins; the amendment gates importance > 5.

Probe design:

- **Probe corpus**: paired orig/perturbed twin of the joint
  100-task eval suite. Perturbation = entity-rename (object names,
  city names, item slot names) + paraphrase of the goal text. The
  underlying plan structure (PDDL action sequence) is invariant; if
  the model memorized surface form, perturbed pass^8 drops; if it
  planned, perturbed pass^8 holds.
- **n**: 100 paired pairs (50 ALFWorld + 50 TravelPlanner),
  stratified by task class.
- **Pass criterion**: `|Δ(orig − perturbed)| ≤ 0.05` absolute on
  pass^8 for `arm-bdi-modulo` AND for `arm-pte-baseline` (both arms
  probed to control for driver-model memorization as a confound on
  the BDI-Modulo claim).
- **If probe blocked at dispatch time** (perturbation-twin scripts
  not landed): sweep does NOT dispatch. Hard gate.

## Reproduction

```bash
# 1. Register the plan (this file)
lab exp register docs/exp/EXP-045-bdi-modulo-neurosymbolic.md

# 2. Land the ALFWorld + TravelPlanner suite manifests (pre-dispatch deps):
#    docs/exp/_data/alfworld-v0.1.yaml             (50 stratified tasks)
#    docs/exp/_data/travelplanner-subset-v0.1.yaml (50 stratified tasks)

# 3. Land the verifier_stage PDDL-satisfaction backend (Phase 1 F follow-up):
#    packages/lab-platform/src/lab/platform/verifier_backends/pddl_check.py

# 4. Install Fast Downward (FD-23.06) and pin the binary SHA
#    in conf/runtime/planners.yaml.

# 5. Land the perturbation-twin scripts:
#    scripts/alfworld_perturbed_twin.py     (TBD)
#    scripts/travelplanner_perturbed_twin.py (TBD)

# 6. Run the contamination probe (dispatch gate):
python scripts/alfworld_perturbed_twin.py --n 50 --stratified \
  --arms arm-pte-baseline,arm-bdi-modulo
python scripts/travelplanner_perturbed_twin.py --n 50 --stratified \
  --arms arm-pte-baseline,arm-bdi-modulo

# 7. DISPATCH-GATED — only after probe passes:
lab sweep run conf/sweep/exp-045-bdi-modulo-neurosymbolic.yaml \
  --enforce-pre-registration

# 8. Analyze and write F-NNN. Target importance 7 (deployable
#    neurosymbolic composition); H2 failure caps to 5.
```

## Pre-mortem

- **Risk**: LLM-to-PDDL translation is the bottleneck — the driver
  model produces syntactically broken PDDL on most TravelPlanner
  tasks, making the verifier_stage moot. Mitigation: kill criterion
  on > 20% un-parseable; if hit, the EXP pivots to "PDDL translator
  needs fine-tuning" and EXP-045b is filed.
- **Risk**: 15pp is too aggressive given Kambhampati's reported
  range; H1 fails at 15pp but holds at 10pp. Mitigation: secondary
  H1' ("BDI-Modulo ≥ PTE + 0.10") reported as a partial.
- **Risk**: BDI v2's `intention_reconsideration` is a no-op in
  practice (the planner usually succeeds first try); H4 + H6 reveal
  this. Mitigation: ablation arms catch this directly. If the BDI
  loop is decorative, the deployable shape is `pddl_planner +
  verifier_stage` without BDI; finding ships at importance 6 for
  the simpler shape.
- **Risk**: TravelPlanner constraint-satisfaction scorer is harsh
  (binary per-constraint scoring); pass^8 saturates at low values
  for both arms; the 15pp gate isn't reachable by either. Mitigation:
  per-suite H3 catches this; if TravelPlanner pass^8 < 0.10 for
  both arms, that suite is dropped from the headline and ALFWorld
  becomes the sole H1 venue.
- **Risk**: Fast Downward is unhappy on the lab box (Linux build
  flakes); planner returns timeouts on > 30% of cells. Mitigation:
  smoke run includes a "Fast Downward health check" cell that runs
  3 hand-crafted PDDL inputs to confirm the binary works.

## Out of scope

- Other PDDL planners (LAMA, SymBA). Phase 3 pins Fast Downward.
- Larger ALFWorld / TravelPlanner subsets. EXP-045b once the small-N
  signal is calibrated.
- Multi-driver comparison (does Claude-Opus translate PDDL better
  than GPT-5?). EXP-045c.
- Local-tier mirror. 12 GB box is too small to host a competent
  PDDL translator at sufficient quality (per the survey).

## Files

- `conf/sweep/exp-045-bdi-modulo-neurosymbolic.yaml` — sweep config
  (DISPATCH-GATED).
- `docs/exp/_data/alfworld-v0.1.yaml` — TBD, 50 stratified ALFWorld
  tasks.
- `docs/exp/_data/travelplanner-subset-v0.1.yaml` — TBD, 50
  stratified TravelPlanner tasks.
- `scripts/alfworld_perturbed_twin.py` — TBD, contamination probe.
- `scripts/travelplanner_perturbed_twin.py` — TBD, contamination
  probe.
- `packages/lab-platform/src/lab/platform/verifier_backends/pddl_check.py`
  — TBD, `verifier_stage` PDDL-satisfaction backend.
- `conf/runtime/planners.yaml` — TBD, Fast Downward binary SHA pin.
- `analysis/exp-045/` — post-run analysis dir; includes
  reconsider-rate distribution per arm + per-stratum H3 verdict +
  planner-completeness gap report.

## Followups gated on this result

- **H1 + H2 confirmed** with H3 + H4 + H5 holding → BDI-Modulo
  promoted to deployable for non-coding planning tasks; the
  scoreboard gets a `symbolic_planning` row; spec a 1-week real-app
  drive against an ops-style multi-step task.
- **H1 confirmed but H4 fails (verifier no-op)** → deployable shape
  is `BDI v2 + pddl_planner` without verifier_stage; F-NNN names
  the verifier as decorative; ADR-029 follow-on covers Lean-tier
  formal verification instead.
- **H1 confirmed but H5 fails (BDI no-op)** → deployable shape is
  `pddl_planner + verifier_stage`; the BDI wrapper is decorative;
  follow-on EXP-045b validates the simpler shape on a larger suite.
- **H1 partial (≥10pp but <15pp)** → finding at importance 5;
  EXP-045b at larger N or stronger verifier backend.
- **H1 refuted** → neurosymbolic composition doesn't beat PTE at
  this driver tier on these suites; the survey's "LLM-Modulo is the
  way" hypothesis is at minimum scoped tighter than ALFWorld +
  TravelPlanner.
- **H2 fails (contamination Δ ≥ 0.05)** → memorization caveat;
  finding capped at importance 5; EXP-045c on a fully-novel
  planning suite (e.g. lab-authored gridworld variants).

## Un-met dispatch dependencies

1. **ALFWorld vendored** at `/data/lab/datasets/alfworld/` + suite
   manifest `docs/exp/_data/alfworld-v0.1.yaml`. NOT YET LANDED.
2. **TravelPlanner subset vendored** at
   `/data/lab/datasets/travelplanner/` + suite manifest
   `docs/exp/_data/travelplanner-subset-v0.1.yaml`. NOT YET LANDED.
3. **Fast Downward binary** installed + SHA-pinned in
   `conf/runtime/planners.yaml`. **NOT YET INSTALLED** — flagged in
   the agent-build plan as a Phase-3 ops dep.
4. **`verifier_stage` PDDL-satisfaction backend** at
   `packages/lab-platform/src/lab/platform/verifier_backends/pddl_check.py`
   — wires Fast Downward as the soundness oracle. NOT YET SHIPPED.
5. **Perturbation-twin scripts** for ALFWorld + TravelPlanner. NOT
   YET SHIPPED.
6. **ADR-026 actor `bdi-modulo-eval` provisioned**: per-day cap $20,
   end-to-end hard cap $80.
7. **Smoke run** (1 task × 1 seed × 4 arms) before full dispatch —
   the dispatcher's preflight asserts smoke succeeded.

## Amendment 2026-06-18 — rework to integration-validation scale

Parked. The N=8 ALFWorld + TravelPlanner sweep is dropped at this
stage. Per the 2026-06-18 strategic call, big falsification sweeps
don't make sense when the bodies under test haven't been wired into
a real composition yet. BDI v2 (commit `27e8fc0`) and the
`pddl_planner` body (commit `d3b4d13`) shipped independently but have
never been integrated — the central claim of this EXP, that BDI
deliberation can call a PDDL planner inside its means-end loop, has
not been demonstrated to compile, let alone run end-to-end.

**Replacement run (integration-validation scale)**:

- Composition: BDI v2 + `pddl_planner` stack. The PDDL planner is
  registered as a tool available inside the BDI means-end deliberation
  step; the BDI loop calls it on goal-decomposition.
- Tasks: 5 TravelPlanner-30 tasks, picked for varying constraint
  density (easy / medium / hard, plus 2 distractor-heavy).
- Seeds: N=1 → 5 cells.
- Goal: validate that the PDDL planner integration works end-to-end
  inside the BDI deliberation loop — domain encoding, plan dispatch,
  result interpretation back into BDI state.
- Sub-deliverable: install Fast Downward binary (not yet on the box).
  Spec the install in the rework run's preflight; without it, the
  pddl_planner body has no planner to call.

**Deferred until the integration is proven**:

- 4-arm × N=8 × ALFWorld+TravelPlanner falsification grid.
- ALFWorld suite (TravelPlanner alone validates the integration).
- All statistical hypotheses (15pp lift, pass^8 gates).
- ADR-026 actor `bdi-modulo-eval` provisioning.
- Pre-flight smoke-grid against the full matrix.
