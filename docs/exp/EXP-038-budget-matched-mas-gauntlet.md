---
doc_id: exp-038-budget-matched-mas-gauntlet
title: 'EXP-038: budget-matched MAS gauntlet — pipeline / CoA / MoA / iterated-debate
  vs single-model CoT at fixed token budgets'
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
- composition
- mas
- budget-matched
- gaia
- swe-bench
- adr-004
- pre-registered
- dispatch-gated
depends_on:
- kind: doc
  target: adr-004-reliability-discipline
- kind: doc
  target: plan-agent-build-domain-survey-2026-06-18
- kind: doc
  target: f-031-exp-030-v3-verifier-prompt-fix-partial-lift
- kind: code
  target: packages/lab-bodies/src/lab/bodies/chain_of_agents/
- kind: code
  target: packages/lab-bodies/src/lab/bodies/mixture_of_agents/
- kind: code
  target: packages/lab-bodies/src/lab/bodies/iterated_debate/
- kind: code
  target: packages/lab-platform/src/lab/platform/composition.py
- kind: doc
  target: adr-026-cost-gated-tier-authority-for-cloud-actors
- kind: doc
  target: exp-029-cloud-model-bakeoff
- kind: doc
  target: exp-030-comp-composition-with-cloud-winners
- kind: doc
  target: exp-036-prm-vs-outcome-only
- kind: doc
  target: exp-037-dora-vs-lora-toolcall
- kind: doc
  target: exp-019-gemma4-12b-drives-steward
- kind: doc
  target: f-026-exp-029-cloud-bakeoff-preliminary
- kind: doc
  target: f-032-exp-030-v4-postmortem
- kind: code
  target: conf/sweep/exp-038-budget-matched-mas-gauntlet.yaml
- kind: code
  target: docs/exp/_data/gaia-lite-v0.1.yaml
- kind: code
  target: packages/lab-eval/src/lab/eval/contamination.py
- kind: code
  target: scripts/bfcl_perturbed_twin.py
- kind: code
  target: scripts/gaia_perturbed_twin.py
- kind: code
  target: scripts/swe_bench_perturbed_twin.py
---

# EXP-038: budget-matched MAS gauntlet

Date created: 2026-06-18
Status: planned (DISPATCH-GATED)
Pre-registered: this commit

> **Numbering note**: the 2026-06-18 agent-build plan named this experiment
> `EXP-036-budget-matched-mas-gauntlet`. EXP-036 (PRM vs outcome-only,
> created 2026-06-17) and EXP-037 (DoRA vs LoRA, created 2026-06-18) were
> already claimed by the time this pre-reg landed. This file uses the
> next free number, EXP-038, keeping the agent-build-plan slug suffix
> verbatim.

## Question

At three equal token budgets `B ∈ {8k, 32k, 128k}`, do any of the lab's
current multi-agent system (MAS) bodies — `research_pipeline`,
`chain_of_agents`, `mixture_of_agents`, `iterated_debate` — beat a
single-model chain-of-thought (CoT) baseline by ≥5pp at pass^8 on the
`GAIA-lite + SWE-bench-Verified-lite` gauntlet, with the 95%
paired-bootstrap CI excluding 0?

F-031 closed COMP-CLOUD-WINNERS-003 (EXP-030 v3) as PARTIAL at +4.7pp —
0.3pp shy of the H1 gate — and v4 is still running on pueue 197. The
honest reading of F-031 is "we cannot yet refuse the single-agent
hypothesis at MAS-tier compute". EXP-038 makes that reading falsifiable
across the four pipeline scaffolds we ship, against a real budget-
matched CoT baseline, on two suites we do not control.

This is the resolution gate the agent-build plan set for F-031.

## Setup

### Held fixed across all arms at each budget

- **Driver model**: one tier-1 cloud-winner from EXP-029 — pinned at
  dispatch time and recorded in the run metadata. The same driver is
  used inside every MAS stage and as the CoT solo arm, so the
  comparison is "shape of computation" not "model identity".
- **Tools**: union of `{web_search, fetch_url, fs_grep, fs_read,
  propose_patch, run_test}` registered globally; the MAS bodies that
  use a tool subset declare that subset in their stage config.
- **Judges**: `llm_judge_research_grounded` for GAIA-lite (rubric judge
  rotation per EXP-029 §scoring — alternate-family judge for half the
  cells), `swe_bench_lite_pass` (patch-applied, test-suite-run) for
  SWE-bench-Verified-lite. Both judges declared up-front; no
  swap-after-the-fact.
- **Budget accounting**: tokens are summed across every model call the
  body issues (stage calls, tool descriptions, system prompts, reducer
  step, debate turns). Budget gate is a hard cap inside the body — a
  cell that exhausts B aborts and returns its best partial answer with
  `budget_exhausted=True` recorded.

### Arms (5 × 3 budgets = 15 configs)

- `arm-cot`: single-model CoT baseline. One LLM call, CoT prompt,
  union-of-tools tool list, max_turns=12, hard token cap B.
- `arm-research-pipeline`: `composition_pipeline([("researcher", ...),
  ("verifier", ...)])` — same scaffold as EXP-030 v4 (verifier-surface-
  fixed) under the same hard cap B.
- `arm-chain-of-agents`: `lab.bodies.chain_of_agents` — long-context
  chain that hands off summaries between stages. Cap B applies across
  the whole chain.
- `arm-mixture-of-agents`: `lab.bodies.mixture_of_agents` — n-way
  proposer + aggregator. Cap B across all proposers + aggregator.
- `arm-iterated-debate`: `lab.bodies.iterated_debate` — symmetric
  proposer-critic-judge debate up to K rounds. Cap B across all rounds.

### Budgets

`B ∈ {8k, 32k, 128k}` total tokens per cell. The 8k tier intentionally
under-feeds the multi-stage arms — that's part of the experiment, not a
mistake; it pins the lower-bound under-utilization regime.

### Tasks

- **GAIA-lite**: a 50-task stratified subsample of GAIA Level-1 (the
  tier the survey calls out as the calibrated MAS benchmark). Strata
  by tool-axis (search vs file vs none) and answer modality. Suite slug
  `gaia-lite-v0.1` — needs landing under `docs/exp/_data/` before
  dispatch (see Out of scope).
- **SWE-bench-Verified-lite**: a 50-task stratified subsample of
  SWE-bench-Verified, drawn post-cutoff from the upstream Verified
  filter. Strata by repo and patch size. Suite slug
  `swe-bench-verified-lite-v0.1` — needs landing under
  `docs/exp/_data/` before dispatch. Patch-and-test runs inside the
  existing gVisor sandbox.

### Matrix

5 arms × 3 budgets × 100 tasks × 8 seeds = **12,000 cells**.

This is the largest sweep the lab has run; cell-by-cell budget gating
+ the 8k tier should bound the dollar cost.

### Estimated cost

- GPU-hours: 0 (cloud driver).
- Cloud calls: dominated by the 128k tier; sized at ~$300 hard cap via
  ADR-026 actor `mas-gauntlet` (per-day cap $80, multi-day run).
- Wall time: 4-7 days at `max_concurrency=3` against the tier-1
  endpoint.

## Hypotheses

- **H1 (no MAS wins at budget)**: at every budget B, no MAS arm beats
  `arm-cot` by ≥5pp absolute pass^8 on the joint
  `GAIA-lite + SWE-bench-Verified-lite` score (averaged with equal
  weight per suite), with the 95% paired-bootstrap CI lower bound
  strictly above 0. This is the falsifiable H1. **If any MAS arm
  refutes H1 at any B, that arm is the headline result.**
- **H2 (budget elasticity)**: pass^8 monotonically increases with B for
  every arm (paired across tasks). If any arm's pass^8 is non-
  monotonic with B (i.e. 32k > 128k or 8k > 32k at p < 0.05 paired-
  Wilcoxon), report it.
- **H3 (per-suite split)**: H1 holds independently on each suite
  considered alone. A MAS arm beating CoT on GAIA-lite but not on
  SWE-bench-Verified-lite (or vice versa) is reported as a partial
  refutation and gets its own follow-up EXP.
- **H4 (pass^k stability)**: for the surviving arms, pass^k at
  k ∈ {1, 4, 8} ranks consistently — no arm beats another at pass^1
  but loses at pass^8. Inconsistent ranking under k flags a
  variance-not-mean story.
- **H5 (budget-exhaustion penalty)**: cells with `budget_exhausted=True`
  are scored as-is (no special handling); H1 still answers the
  practical question "at this budget, does the shape help?". We report
  the per-arm exhaustion rate per B for context.

These are independent; each is judged on its own evidence. The headline
finding (importance ≥7) requires H1's verdict + the per-arm pass^8
table.

## Kill criteria

- **Budget gating broken**: if cells in the 8k tier consistently spend
  >1.2× their cap (i.e. the body's accounting drifts from real usage),
  halt the 8k tier, fix accounting, replay.
- **SWE-bench patch harness flake**: if the test-suite-run step has a
  >10% non-determinism rate on a re-run of the same patch, halt
  SWE-bench, fix flake, replay. GAIA can continue.
- **Tier-1 spend cap violation** in the first 256 cells: halt, ADR-026
  revision.
- **Single-arm wall-clock blowup** (>2× the median arm at the same B):
  halt that arm only — likely a stage timeout misconfig.

## Confounders to control

- **Judge identity contamination**: rubric judge rotation per EXP-029
  §scoring uses an alternate model family on half the cells. Same
  rotation in every arm + budget cell, so judge-driven jitter is paired
  out by the bootstrap.
- **Tool registry parity**: the union-of-tools list is identical for
  every arm + the CoT baseline. MAS arms that constrain a stage to a
  subset declare the subset in the stage config — that's part of the
  shape under test.
- **Driver-model variance**: a single tier-1 model across all arms +
  budgets is the held-fixed driver. The dispatch metadata records the
  exact model id (e.g. `minimax-m3-cloud`) chosen at dispatch time.
- **Suite contamination**: see §Contamination posture.
- **F-031 context**: EXP-030 v4 ran with a single-model arm on
  `pbs-comp-research-v0.1`; the v4 verifier surface fix is included in
  this EXP's `arm-research-pipeline` for parity. EXP-038 does NOT
  re-test v4 — it tests budget-matched composition across four
  scaffolds, of which v4's verifier is one component.

### Contamination posture

Per the 2026-06-17 amendment (PaCoST-style probe, n ≥ 100 stratified)
this experiment is **in scope** because:

- The driver model is a tier-1 cloud model whose training mix
  composition is unknown — GAIA and SWE-bench-Verified prompts are
  plausibly in pre-training corpora.
- The headline H1 finding will be claimed at importance 7+ if a MAS
  arm wins; the amendment requires a contamination probe at this
  importance.

Probe design:

- **Probe corpus**: paired orig/perturbed twin of each suite. For
  GAIA-lite, perturbation = entity-swap + numeric-rephrase per
  `scripts/gaia_perturbed_twin.py` (TBD — land before dispatch). For
  SWE-bench-Verified-lite, perturbation = variable rename + comment
  swap on the patch site per `scripts/swe_bench_perturbed_twin.py`
  (TBD — land before dispatch).
- **n**: 400 paired pairs total (200 GAIA + 200 SWE-bench, both
  stratified per the suite's strata). Raised from the n=100 minimum
  per the amendment because the importance-7 ceiling means we want
  tight CIs on the per-suite Δ. PaCoST EMNLP'24 used n=400 as ideal;
  we match.
- **Pass criterion**: |Δ(orig − perturbed)| ≤ 0.05 absolute on the
  driver model alone (untouched by any arm). If the driver model
  shows memorization, the EXP can still ground a relative finding
  ("arm A vs arm B at budget B") but the absolute pass^8 numbers are
  capped at importance 5 with a "memorization-ceiling" caveat.
- **If probe blocked at dispatch time** (perturbation scripts not
  landed): the sweep does NOT dispatch. This is the contamination
  amendment's hard gate, not a soft preference.

## Reproduction

```bash
# 1. Register the plan (this file)
lab exp register docs/exp/EXP-038-budget-matched-mas-gauntlet.md

# 2. Land the suite manifests + perturbed twins (pre-dispatch deps):
#    - docs/exp/_data/gaia-lite-v0.1.yaml
#    - docs/exp/_data/swe-bench-verified-lite-v0.1.yaml
#    - scripts/gaia_perturbed_twin.py
#    - scripts/swe_bench_perturbed_twin.py

# 3. Run the contamination probe (dispatch gate):
python scripts/gaia_perturbed_twin.py --n 200 --stratified \
  --models <driver-model-id>
python scripts/swe_bench_perturbed_twin.py --n 200 --stratified \
  --models <driver-model-id>

# 4. DISPATCH-GATED — only after probe passes:
lab sweep run conf/sweep/exp-038-budget-matched-mas-gauntlet.yaml \
  --enforce-pre-registration

# 5. Analyze and write F-NNN (target importance 7 if H1 refuted on any
#    MAS arm; importance 6 if H1 confirmed across the board).
```

## Pre-mortem

- **Risk**: the 8k tier under-feeds every MAS arm and we get a
  degenerate result ("of course MAS loses when you starve it"). This is
  expected and the experiment's point; the headline is whether ANY
  budget unlocks a MAS lift. Mitigation: 32k and 128k cover the
  realistic regimes.
- **Risk**: SWE-bench-Verified-lite patch-and-test harness flakes
  dominate the signal. Mitigation: kill criterion on flake rate; the
  test-invocation rubric is already used by `swe-bench-mini-v0.1` in a
  smaller form.
- **Risk**: the driver model EXP-029 chose isn't strong enough on
  SWE-bench-Verified to make the multi-agent question interesting (the
  EXP-030 mode-of-failure on `pbs-comp-research-v0.1`). Mitigation: if
  every arm scores <0.10 on SWE-bench-Verified-lite at B=128k, the EXP
  ships a no-go note and feeds a model-upgrade request, not a finding.
- **Risk**: contamination probe twins ship with quality issues
  (perturbations preserve answer-key leakage). Mitigation: probe
  results are graded against a per-task-author spot-check on the first
  10 pairs of each suite before dispatch.

## Out of scope

- Other MAS shapes (Reflexion, AutoGen, OctoTools). The plan scope is
  the four primitives the lab already ships.
- Local-tier model under test. EXP-038 is a tier-1 cloud experiment;
  a local-tier mirror is EXP-038b.
- Suite manifest authoring + perturbed-twin scripts. The pre-reg
  declares them as dispatch dependencies; landing them is a separate
  ticket (the sweep yaml refuses to dispatch without them).

## Files

- `conf/sweep/exp-038-budget-matched-mas-gauntlet.yaml` — sweep config
  (DISPATCH-GATED).
- `docs/exp/_data/gaia-lite-v0.1.yaml` — TBD, 50 stratified GAIA L1
  tasks. Lands before dispatch.
- `docs/exp/_data/swe-bench-verified-lite-v0.1.yaml` — TBD, 50
  stratified SWE-bench-Verified tasks. Lands before dispatch.
- `scripts/gaia_perturbed_twin.py` — TBD, perturbation generator.
- `scripts/swe_bench_perturbed_twin.py` — TBD, perturbation generator.
- `analysis/exp-038/` — post-run analysis dir.

## Followups gated on this result

- **H1 refuted on any MAS arm** → F-NNN headline "MAS arm X beats CoT
  by ΔX at budget B on suite S"; promote arm X to a deployable
  candidate; spec a 3-week real-app drive (EXP-019-class).
- **H1 confirmed across the board** → F-NNN headline "no current MAS
  primitive beats budget-matched CoT at tier-1"; F-031 amends to
  REFUTED (honest read); the lab pivots to new MAS shapes
  (Reflexion / verifier-feedback / structured debate variants) before
  more pipeline work.
- **H2 violated (non-monotonic budget)**: per-arm postmortem on where
  the marginal token went.
- **H3 violated (per-suite split)**: per-suite specialization
  follow-on EXP per arm.

## Amendment 2026-06-18 — dispatch prep

Dispatch-dep status walk after this session's prep run. The pre-reg's
seven dispatch dependencies (§Files + sweep YAML head comment) now
resolve as follows:

**Met**:

1. `docs/exp/_data/gaia-lite-v0.1.yaml` — vendored 2026-06-18 (commit
   `07db519`), 50 stratified-by-Level rows DB-registered as
   `gaia-lite-v0.1`.
2. SWE-bench-Verified suite vendored — but under slug
   `swe-bench-verified-v1.0`, not the pre-reg's working name
   `swe-bench-verified-lite-v0.1`. **Reconciliation choice**: update
   the sweep config to reference `swe-bench-verified-v1.0` (lighter
   touch than renaming + reloading 50 rows). The sweep YAML head
   comment now notes the slug-of-record. The pre-reg's text references
   to `-lite-v0.1` are preserved as the historical working name; the
   suite served by the lab DB is `-v1.0` with the same 50 stratified
   rows.
3. `scripts/gaia_perturbed_twin.py` — landed this commit.
   Deterministic SHA-derived perturbation (SYNONYM + REORDER via the
   PaCoST harness at `packages/lab-eval/src/lab/eval/contamination.py`).
   Same recipe as `scripts/bfcl_perturbed_twin.py`, no LLM in the
   perturbation loop, byte-identical across runs given the same salt.
4. `scripts/swe_bench_perturbed_twin.py` — landed this commit. Same
   pattern; code blocks (fenced + inline) are masked before SYNONYM
   /REORDER so identifier names and snippets are preserved verbatim.
   Two scorer lanes: `prose-match` (smoke wiring) and `patch-runner`
   (NOT WIRED — the dispatch-gating lane lands with the full n=200
   probe in a separate ticket).
6. EXP-029 cloud-winner pin: sweep config `models:` field now reads
   `kimi-k2.6-cloud` per F-026 tier-1 winner (was
   `PIN_AT_DISPATCH_FROM_EXP029_WINNER`).

**Smoke contamination probe** (validates wiring, NOT the dispatch gate):

Both scripts executed end-to-end against `kimi-k2.6-cloud` at n=10
per suite. Outputs at `analysis/exp-038/smoke-contam-{gaia,swe}-n10.json`.

| Suite | n | orig_pass | twin_pass | |Δ| | verdict |
|---|---|---|---|---|---|
| gaia-lite-v0.1 | 10 | 1/10 | 1/10 | 0.0pp | CLEAN (smoke only) |
| swe-bench-verified-v1.0 | 10 | 0/10 | 0/10 | 0.0pp | CLEAN (smoke only; prose-match needle conservative) |

**These are NOT the dispatch-gating contamination results.** The
amendment 2026-06-17 ceiling is `|Δ| ≤ 0.05 absolute` at n=400
(200 GAIA + 200 SWE-bench, stratified). The smoke proves the
pipeline (DB load → SHA-derived perturbation → LiteLLM call → grader
→ bootstrap-ready paired output) runs cleanly. The full probe lands
behind dispatch dep #5.

**Remaining gates before full dispatch**:

5. Full contamination probe — n=200 per suite, `gaia_perturbed_twin.py`
   on its existing exact-match scorer, `swe_bench_perturbed_twin.py`
   on `--scorer patch-runner` (lands in lab-eval). The smoke run
   proves the wiring; the full run is the dispatch gate per the
   2026-06-17 amendment.
7. ADR-026 actor `mas-gauntlet` provisioned with per-day cap $80 and
   end-to-end hard cap $300. **User-gated** — flagged in the
   dispatch-prep ship summary, not auto-provisioned.

## Amendment 2026-06-18 — rework to integration-validation scale

Parked. The 12k-cell budget-matched sweep is dropped at this stage. Per
the 2026-06-18 strategic call, big falsification sweeps don't make
sense when the bodies under test haven't been wired into a deployable
composition yet. The deployable claim this EXP was meant to support
already cleared on a smaller path: F-031 went PARTIAL → CONFIRMED via
F-032 (v3 verifier-prompt fix), so the v3 → v4 verifier `research_pipeline`
question doesn't need a falsification-grade sweep to ground a "ship it"
call right now.

**Replacement run (integration-validation scale)**:

- Composition: `research_pipeline` (v4 verifier body) vs single-agent
  CoT baseline.
- Tasks: 5-10 hand-picked production-shaped tasks drawn from
  `gaia-lite-v0.1` + `swe-bench-verified-v1.0`. Tasks chosen to look
  like real downstream agent workflows, not eval-shaped puzzles.
- Seeds: N=1.
- Budget tier: single tier, 32k tokens (no budget-matched grid).
- Goal: validate the deployable claim qualitatively at production
  shape. NOT a falsification test. NOT a statistical claim.
- Estimated wall-clock: ~20 min at 4-parallel.

**Deferred until the deployable is real and exercised**:

- 4-arm × 3-budget × 2-domain × N=8 falsification grid (12k cells).
- Budget-matched cost analysis.
- ADR-026 actor `mas-gauntlet` provisioning.
- Pre-flight smoke-grid + dispatch-prep ship summary.
- All statistical hypotheses (H1-H5) — still the right shape when the
  composition is mature enough to justify the spend, but premature now.
