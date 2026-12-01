---
doc_id: exp-042-episodic-reflexion-swe
title: 'EXP-042: Episodic memory + Reflexion long-horizon SWE — does
  episodic recall of prior failed-trajectory summaries lift pass@1 over
  plan_then_execute baseline on SWE-bench-Verified subset?'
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
- core-agent-capabilities
- memory
- episodic
- reflexion
- swe-bench
- adr-004
- pre-registered
- dispatch-gated
depends_on:
- kind: doc
  target: adr-004-reliability-discipline
- kind: doc
  target: plan-agent-build-domain-survey-2026-06-18
- kind: code
  target: packages/lab-bodies/src/lab/bodies/episodic/
- kind: code
  target: packages/lab-bodies/src/lab/bodies/voyager_skills/
- kind: code
  target: packages/lab-bodies/src/lab/bodies/plan_then_execute/
- kind: code
  target: conf/sweep/exp-042-episodic-reflexion-swe.yaml
- kind: doc
  target: adr-026-cost-gated-tier-authority-for-cloud-actors
- kind: doc
  target: exp-029-cloud-model-bakeoff
- kind: doc
  target: exp-041-agentless-vs-pte
- kind: doc
  target: f-025-exp-018-pipeline-arm-completes-baseline-blocked
- kind: doc
  target: f-018-tb2-gemma4-terminus2-1800s-not-viable
- kind: code
  target: packages/lab-bodies/src/lab/bodies/episodic
---

# EXP-042: Episodic memory + Reflexion long-horizon SWE

Date created: 2026-06-18
Status: planned (DISPATCH-GATED)
Pre-registered: this commit

## Question

Does adding **episodic recall of prior failed-trajectory summaries**
(via the Phase 1 `EpisodicBody` at commit `e7b2450`) wrapping
`plan_then_execute(coder, debugger, diff_reviewer)` lift **pass@1 by
≥5pp absolute** over the un-wrapped `plan_then_execute` baseline on a
held-out SWE-bench-Verified subset (n≥100 stratified by repo), at
**≤2× wall-clock and ≤1.5× tokens**, with N=8 seeds?

The agent-build plan tagged this as the **long-horizon memory** gate
for the core-agent-capabilities domain. Reflexion (Shinn et al. 2023)
+ episodic recall is the canonical "fail once, recall the summary on
the next attempt" pattern; this EXP probes whether the lab's
`EpisodicBody` shape (commit `e7b2450`) lifts a strong PTE composition
on a real SWE benchmark, or whether the lift evaporates once the
composition is already non-trivial.

## Setup

### Held fixed

- **Driver model**: a tier-1 cloud-winner from EXP-029 — pinned at
  dispatch and recorded in run metadata. Same driver inside every PTE
  stage and inside the episodic-wrapped variant; the comparison is
  the memory wrapper, not the driver.
- **Tools**: `{fs_grep, fs_read, fs_write, repo_map_query,
  propose_patch, run_test}` — declared per-task in the SWE-bench-
  Verified-subset manifest; both arms use the per-task tool list
  verbatim.
- **Sandbox**: gVisor per `lab.agent.gvisor` (same as
  swe-bench-mini-v0.1).
- **Rubric**: SWE-bench-Verified test-harness verdict (FAIL_TO_PASS +
  PASS_TO_PASS) — both arms scored by the same rubric. Patches are
  applied + tested by the upstream SWE-bench harness wrapped by the
  lab sweep dispatcher.

### Eval suite

**Suite name**: `swe-bench-verified-subset-v0.1` (held-out SWE-bench-
Verified subset; n ≥ 100 stratified by repo). The lab does NOT yet
have this suite landed — it's a dispatch dep listed below.

- Stratification: by upstream repo (e.g. astropy, django, flask, etc.)
  — ≥10 tasks per stratum where the corpus allows, capped at the
  smallest stratum's count for paired stratified analysis.
- Held-out: tasks not in any prior lab agent eval (no overlap with
  swe-bench-mini-v0.1's 6 tasks, no overlap with any EXP-041 cell).
- Split is by upstream task id; same task slug ⇒ same arm sees it
  per seed.

### Arms

- **`arm-pte-baseline`**: `composition_pipeline([("coder", ...),
  ("debugger", ...), ("diff_reviewer", ...)])` via
  `lab.bodies.plan_then_execute`. Frozen at the head of the
  composition (same body as EXP-041's `arm-pte`). No memory wrapper.
- **`arm-pte-episodic`**: `EpisodicBody(inner=plan_then_execute(...))`
  per the Phase 1 episodic body at commit `e7b2450`. Episodic recall
  is populated **online during the run** — the first seed's failures
  populate the episodic store the second seed reads from. Across-seed
  ordering is deterministic per the dispatch seed schedule.
- **`arm-pte-episodic-voyager`** (optional 3rd arm — exploratory):
  `EpisodicBody(VoyagerSkillsBody(inner=plan_then_execute(...)))`
  per the Phase 2 `voyager_skills` body at commit `5c179d6`. Adds
  procedural skill memory on top of episodic. If episodic alone hits
  H1, this arm answers "does adding voyager-style learned skills
  layer further lift?".

### Episodic memory protocol

- **Memory store**: per-arm, per-EXP, per-repo. Scope by repo so a
  failure on astropy/foo doesn't pollute django/bar. The store is
  ephemeral to the EXP (wiped at start), so the EXP measures online
  learning within the run, not cross-EXP transfer.
- **Write-on**: every failed trajectory (test fails OR judge marks
  failure). The summary is generated by the same driver model via the
  episodic body's `summarize_trajectory` hook. Summary length ≤1024
  tokens. Recorded with trajectory id + repo id + failure mode.
- **Read-on**: at task start, the episodic body retrieves up to k=5
  most-similar prior summaries (BM25 over task description), prepends
  to the system prompt. Pinned k=5 (sensitivity sweep is EXP-042b).
- **Seed-ordering**: seeds run sequentially within a (arm, repo)
  bucket so the episodic store is causally consistent. Across-bucket
  parallelism allowed.

### Matrix

- 3 arms (baseline, episodic, episodic+voyager) × n_tasks (≥100) × 8
  seeds. Headline reports H1 on (arm-pte-episodic vs arm-pte-baseline)
  pair only; the 3rd arm grounds H6.
- With n=100 tasks: 3 × 100 × 8 = **2400 cells** (full matrix).
  Allowable to drop arm-pte-episodic-voyager if cost gates fire; H1
  + H2 + H3 do not depend on the 3rd arm.

### Estimated cost

- GPU-hours: 0 (cloud driver).
- Cloud calls: dominated by SWE-bench's longer trajectories; sized at
  **~$60-$120 end-to-end** at ADR-026 actor `swe-verified-memory`.
- Wall time: 12-24 hrs at `max_concurrency=4` against tier-1 (limited
  by per-bucket seed serialization for episodic causality).

## Hypotheses

- **H1 (episodic lift)**: mean pass@1 for `arm-pte-episodic` ≥ mean
  pass@1 for `arm-pte-baseline` + **0.05 absolute**, with 95%
  paired-bootstrap CI lower bound > 0 (paired across (task × seed)
  cells). Per the agent-build plan H1 verbatim.
- **H2 (wall-clock budget)**: median per-cell wall-clock for
  `arm-pte-episodic` ≤ **2× median** for `arm-pte-baseline`. Captures
  whether episodic recall pays for itself at runtime cost.
- **H3 (token budget)**: median per-cell cloud tokens for
  `arm-pte-episodic` ≤ **1.5× median** for `arm-pte-baseline`. Same
  spirit at spend.
- **H4 (across-seed monotonicity)**: pass@1 for `arm-pte-episodic`
  at seed s+1 ≥ pass@1 at seed s − 0.02 within each repo bucket. The
  episodic store is supposed to *help* later seeds; if seed-2 is
  worse than seed-1, the recall is mis-shaped (irrelevant summaries
  retrieved). Catches the noise-in-noise-out failure mode.
- **H5 (per-repo stability)**: H1 holds (Δ ≥ 0.0, not necessarily ≥
  0.05) in ≥75% of repo strata. The EXP can't claim a global lift if
  it's driven by 1 repo dominating the average.
- **H6 (voyager-stack additivity, exploratory)**: mean pass@1 for
  `arm-pte-episodic-voyager` ≥ `arm-pte-episodic` + 0.02 absolute.
  Probes whether the procedural-skills layer adds anything **beyond**
  episodic recall alone. Exploratory; refutation doesn't sink the
  EXP.
- **H7 (deployable threshold)**: H1 + H2 + H3 + H4 + H5 all confirm.

H7 is the deployable gate. The episodic body ships only on H7.

## Kill criteria

- **SWE-bench harness flake**: if test-harness verdicts are non-
  deterministic on the same patch (>10% disagreement on re-run), halt,
  fix harness, replay.
- **Tool wiring regression** (F-025 lesson): if any task's
  `propose_patch` returns ok=False on the first seed across all 3
  arms, halt, fix wiring, replay.
- **Episodic store corruption**: if the episodic store's summaries
  contain leaked test contents (the summary echoes test input data
  the next seed should solve from scratch), halt; this is a
  contamination bug in the body, not a memory benefit.
- **Cost overrun**: ADR-026 hard cap $150 (`swe-verified-memory`),
  per-day cap $75; halt at $120 to leave margin.
- **Cell wall-clock blowup**: if any episodic-arm cell exceeds 6×
  baseline median, halt that arm's cells in that bucket; the recall
  is in a pathological retrieval state.

## Confounders to control

- **Memory-state across seeds**: the episodic store is wiped at EXP
  start; seeds run sequentially within (arm, repo); the dispatcher
  records the exact seed sequence so the run is replayable.
- **Recency bias**: BM25 retrieval has no recency boost (k=5 most-
  similar by score, not by time); recency-boosted retrieval is
  EXP-042b.
- **Driver-model variance**: pinned; dispatcher records exact model
  id.
- **Per-task tool registry**: SWE-bench-Verified-subset manifest
  declares per-task tools verbatim; both bodies use that list. The
  episodic body's added system-prompt block does NOT add tools.
- **Frozen body commits**: `arm-pte-episodic` runs at `EpisodicBody`
  commit `e7b2450`; `arm-pte-episodic-voyager` adds commit `5c179d6`
  for `VoyagerSkillsBody`. Dispatcher checks out these commits and
  records SHAs.

### Contamination posture

Per the 2026-06-17 amendment (PaCoST-style probe, n ≥ 100 stratified):
**probe is in scope** because:

- The driver model is a tier-1 cloud model whose training mix likely
  includes the upstream OSS repos SWE-bench-Verified is drawn from.
- The headline H1 will be claimed at importance ≥ 6 if episodic
  lifts; the amendment gates importance > 5.

Probe design:

- **Probe corpus**: paired orig/perturbed twin from **SWE-bench-Live**
  post-cutoff tasks (matches EXP-041's contamination corpus — same
  `scripts/swe_bench_live_perturbed_twin.py`). The same probe binary
  is reused; this EXP's probe-run is on the subset of SWE-bench-Live
  not already used by EXP-041.
- **n**: 100 paired pairs, stratified by `category` (bug-fix /
  feature-add / refactor / doc; 25 per category).
- **Pass criterion**: |Δ(orig − perturbed)| ≤ 0.05 absolute on
  pass@1 on the **driver model alone** (no memory wrapper). If the
  driver memorizes, the EXP can still ground the episodic-vs-baseline
  relative verdict but absolute pass@1 is capped at importance 5.
- **If probe blocked at dispatch time** (SWE-bench-Live twin script
  not landed — same dep as EXP-041): sweep does NOT dispatch. Hard
  gate.

## Reproduction

```bash
# 1. Register the plan (this file)
lab exp register docs/exp/EXP-042-episodic-reflexion-swe.md

# 2. Land the SWE-bench-Verified-subset suite manifest:
#    docs/exp/_data/swe-bench-verified-subset-v0.1.yaml (TBD)
#    Includes per-task tool list, repo stratum tags, n >= 100.

# 3. Land the SWE-bench-Live perturbed-twin script (shared with
#    EXP-041 — should already be landed by then):
#    scripts/swe_bench_live_perturbed_twin.py

# 4. Run the contamination probe (dispatch gate):
python scripts/swe_bench_live_perturbed_twin.py --n 100 --stratified \
  --models <driver-model-id> --post-cutoff <CUTOFF_DATE>

# 5. DISPATCH-GATED — only after probe passes AND the body commits
#    e7b2450 (episodic) and 5c179d6 (voyager) are pinned:
lab sweep run conf/sweep/exp-042-episodic-reflexion-swe.yaml \
  --enforce-pre-registration

# 6. Analyze and write F-NNN. Importance 6 if H7 confirms (deployable
#    episodic wrapper on PTE); importance 5 if partial.
```

## Pre-mortem

- **Risk**: the episodic store's BM25 retrieval is too shallow for
  long-trajectory summaries; the wrong summary gets prepended and
  hurts. Mitigation: H4 (monotonicity) is the in-EXP guard; failure
  triggers EXP-042b with semantic embedding retrieval.
- **Risk**: SWE-bench-Verified subset is too repo-skewed; H5 fails
  because 1 dominant repo carries the average. Mitigation: stratified
  sampling caps each repo's contribution + the per-repo report.
- **Risk**: episodic body's summarize step doubles per-cell wall-clock;
  H2 fails. Mitigation: summarization runs in parallel with the next
  cell's start (summarize lags by one cell); the body's hook is
  designed to be async (commit `e7b2450` deps).
- **Risk**: causal seed-ordering (sequential within bucket) makes the
  wall-clock crawl; the EXP takes 24+ hrs and bumps ADR-026 caps.
  Mitigation: parallelism is per-(arm, repo) bucket — many buckets
  parallel; only same-bucket seeds are serial.
- **Risk**: SWE-bench-Verified's harness has known flake patterns
  (test_imports, network-flaky tests). Mitigation: kill criterion on
  flake rate; per-task flake report in analysis.

## Out of scope

- Other memory architectures (Voyager skills-library alone, MemGPT-
  style hierarchical memory, structured fact-store). EXP-042b/c/d.
- Local-tier mirror; 12GB box's coder bodies aren't strong enough
  for SWE-bench-Verified (F-018 lineage). EXP-042-local pending a
  local coder closing the gap.
- Cross-EXP memory transfer (the store persists between EXPs). Scope
  here is online learning within a single EXP run.

## Files

- `conf/sweep/exp-042-episodic-reflexion-swe.yaml` — sweep config
  (DISPATCH-GATED).
- `docs/exp/_data/swe-bench-verified-subset-v0.1.yaml` — TBD, the
  ≥100-task subset manifest.
- `scripts/swe_bench_live_perturbed_twin.py` — shared with EXP-041
  (contamination probe).
- `analysis/exp-042/` — post-run analysis dir (per-arm pass@1, wall-
  clock + token CDFs, per-repo report, monotonicity plot,
  episodic-store-hit-rate stats).

## Followups gated on this result

- **H7 confirmed** → episodic wrapper promoted to deployable on
  `plan_then_execute(...)` for the coder pipeline; 1-week real-app
  drive against the lab's own SWE tasks validates before the
  deployable label ships.
- **H1 confirmed but H2/H3 fails (lift at 3× cost)** → episodic
  recall is a quality win but a budget loss; re-run at budget-matched
  EXP-042b with shorter summaries or k=3.
- **H1 confirmed but H4 fails (no monotonicity)** → the BM25
  retrieval is mis-shaped; pivot to semantic retrieval in EXP-042b.
- **H1 confirmed but H5 fails (1 repo dominates)** → finding ships
  at importance 5 with the per-repo caveat.
- **H1 refuted** → episodic recall doesn't lift PTE on SWE-bench-
  Verified at this driver tier; either the PTE composition already
  internalizes the failure-summary signal, or the recall surface
  is wrong. Pivot to skills-library-only (Voyager) in EXP-042c.
- **H6 confirmed** (exploratory voyager-stack lift) → schedule a
  voyager-only ablation EXP-042d to attribute.

## Un-met dispatch dependencies

1. `docs/exp/_data/swe-bench-verified-subset-v0.1.yaml` — ≥100-task
   suite manifest not yet landed.
2. `scripts/swe_bench_live_perturbed_twin.py` — shared contamination
   probe with EXP-041; not yet landed.
3. SWE-bench-Verified upstream harness wrapper landed inside
   `lab.eval` (patch-apply + test-run, FAIL_TO_PASS scoring) — may
   already be partially landed but the subset-runner is not.
4. `EpisodicBody` at commit `e7b2450` confirmed importable from
   `packages/lab-bodies/src/lab/bodies/episodic/`.
5. `VoyagerSkillsBody` at commit `5c179d6` confirmed importable
   (optional, gates the 3rd arm only).
6. ADR-026 actor `swe-verified-memory` provisioned (per-day cap $75,
   end-to-end hard cap $150).
7. Driver-model post-cutoff date pinned at dispatch (drives the
   SWE-bench-Live filter).

## Amendment 2026-06-18 — rework to integration-validation scale

Parked. The 1600-cell sweep is dropped at this stage. Per the
2026-06-18 strategic call, big falsification sweeps don't make sense
when the bodies under test haven't been wired into a real composition
yet. `EpisodicBody` (commit `e7b2450`) shipped to `lab.bodies.episodic`
but has never been exercised inside a real composition — running an
N=8 cross-arm falsification before the integration is even known to
work is investing statistical effort into untested infrastructure.

**Replacement run (integration-validation scale)**:

- Composition: wire `EpisodicBody` around
  `plan_then_execute(coder, debugger, diff_reviewer)`. The episodic
  buffer wraps the multi-step PtE call, surfacing prior failed-
  trajectory summaries into the planner's context on retry.
- Tasks: 5 SWE-bench-Verified-50 tasks, hand-picked for variety
  (single-file fix, multi-file fix, test-only change, regression, doc-
  trailing fix).
- Seeds: N=1 → 5 cells. Optionally pair against a baseline PtE-without-
  episodic run on the same 5 tasks (5 more cells, 10 total).
- Goal: validate the end-to-end integration — episodic buffer writes,
  reads, and reaches the planner without breaking trajectory plumbing.
  Observe whether recall helps qualitatively on at least one task.
- Statistical claim: deferred. "Episodic helps" is not a claim this
  run can ground.

**Deferred until the integration is proven**:

- 4-arm × N=8 × 50-task falsification grid (1600 cells).
- SWE-bench-Live arm (driver-cutoff filter, contamination probe).
- Mathlib retrieval / cloud-driver provisioning under ADR-026
  `swe-verified-memory`.
- All statistical hypotheses (H1-H4).

## Amendment 2026-07-16 — CF-09 driver + YAML reconciliation, fixture vs full

The owner decision for CF-09 (Context Fabric layers-to-shipped) is **full
validation**, not the experimental-scope shortcut. Two things landed:

1. **`conf/sweep/exp-042-episodic-reflexion-swe.yaml` now agrees with this
   document.** The 1600-cell grid is banner-marked SUPERSEDED / parked and
   `dispatch_allowed: false`; the file's active proposal is an
   `integration_validation` block that mirrors the 2026-06-18 amendment (5
   hand-picked SWE-bench-Verified-50 tasks, N=1, EpisodicBody around
   plan_then_execute, statistical claim deferred, dispatch refused). Earlier
   the YAML still declared the old n≥100/N=8 matrix while this doc described
   the 5-task rework — that inconsistency is resolved.

2. **`scripts/exp042_episodic_validation.py` is the integration-validation
   driver.** It runs the recall→run→record cycle of `EpisodicBody` across a
   sequence of tasks against the **real** Postgres `episodic` table (migration
   014, pgvector present) and proves the plumbing the amendment says "has
   never run in a real composition": prior episodes written by earlier tasks
   are recalled into later tasks; exact-hash dedup fires; retire + age-eviction
   work; both the vector path (injected 1024-dim `embed_fn`) and the
   production-default **lexical** path are exercised.

**Fixture vs full — honest split.** The driver is **verified on a tiny
fixture** with a deterministic embedder and a *stub* inner body (the
model-backed part is what needs compute). The **full model-backed 5-task
integration run** — real `coder`/`debugger`/`diff_reviewer` bodies on the real
SWE-bench harness — is a **named PENDING item, compute-blocked** (the box's GPU
driver was down at authoring). This EXP remains **parked / experimental**; the
store and wrapper carry `EXPERIMENTAL = True` markers. Nothing here grounds an
"episodic helps" claim — that stays deferred to the unparked run.
