---
doc_id: exp-030b-deployable-drive-3wk
title: 'EXP-030b: deployable-drive — 3-week real-app drive of the v4 verifier body (researcher → verifier) against a designated local workflow'
zone: lab
kind: exp
status: active
owner: m
created: '2026-06-19'
last_updated: '2026-07-10'
last_verified: '2026-07-10'
tags:
- lab
- exp
- composition
- multi-agent
- exp-030
- deployable
- tier-1
- verifier
- adr-014
- adr-008
- adr-009
- charter-deployable
depends_on:
- kind: doc
  target: exp-030-comp-composition-with-cloud-winners
- kind: doc
  target: f-032-exp-030-v4-postmortem
- kind: doc
  target: adr-004-reliability-discipline
- kind: doc
  target: adr-008-result-trust-lifecycle
- kind: doc
  target: adr-009-scoreboard-objective
- kind: doc
  target: adr-014-composition-multi-agent
- kind: doc
  target: adr-026-cost-gated-tier-authority-for-cloud-actors
- kind: code
  target: packages/lab-bodies/src/lab/bodies/verifier/verifier.py
- kind: code
  target: scripts/exp030b_drive.py
- kind: doc
  target: exp-019-gemma4-12b-drives-steward
- kind: doc
  target: f-015-judge-calibration
- kind: doc
  target: exp-026-research-orchestrator-composition
- kind: doc
  target: exp-030b-monitoring
- kind: doc
  target: f-025-exp-018-pipeline-arm-completes-baseline-blocked
- kind: code
  target: packages/lab-sweep/src/lab/sweep/runner/composition_cell.py
- kind: code
  target: scripts/bfcl_perturbed_twin.py
---

# EXP-030b: deployable-drive — 3-week real-app drive of the v4 verifier body

Date created: 2026-06-19
Pre-registered: this commit
Status: **VOID — needs re-run** (2026-07-10 week-3 readout). Drive ran
2026-06-19..2026-07-10 but its evaluation tail was 100% stubbed for the entire
window; the pre-reg's own early-abort rule fired unheeded on 2026-06-25; the
provider-pin invariant was violated on ~100% of days. See §Results and
`analysis/exp-030b/week3-readout-2026-07-10.md`.

## Results (2026-07-10 week-3 readout) — VOID

**The drive is void under this pre-registration's own rules and produced only
partial descriptive evidence.** Full readout + numbers:
`analysis/exp-030b/week3-readout-2026-07-10.md`. Summary:

- **Eval tail stubbed the whole drive.** `daily-eval`, `weekly-review`,
  `abort-check` printed `STUB:` and exited (`scripts/exp030b_drive.py:606-630`,
  pre-fix). `processed/`, `eval-results/`, `weekly/`, `frozen-seed/`,
  `contamination/` were empty at readout. **H1–H5 were never measured.**
- **Auto-kill never fired.** Early-abort ">2 consecutive days of zero real
  tasks" is met at 2026-06-23/24/25 (3 consecutive). The drive should have
  halted on 2026-06-25 but ran 15 more days unmonitored because abort-check was
  a stub. 9 of 22 calendar days had zero tasks (5.18/day average still clears
  the ≥3/day *average* floor, but the consecutive-gap kill rule is what applies).
- **Provider-pin invariant broken on ~100% of days.** The shadow runner called
  `verify()` with no `model=`, running the body default
  `qwen3-4b-ft-toolcall-q4-latest` instead of the pinned `minimax-m3-cloud`;
  every shadow record has `model_verifier: ""`, `tokens_*: 0`, `cost_usd: null`.
- **Hypothesis verdicts**: H1/H3/H4/H5/H7 UNEVALUABLE (stub period / missing
  gold rubric / arms never run); H2 unevaluable as body evidence (measured on
  the echoed off-protocol surface); H6 REPORTABLE-INVALID (raw agreement 0.088,
  but the v4 side ran the wrong model); H8 REFUTED (model-pin invariant, a
  load-bearing part of the shadow protocol, did not hold). **0 of 8 confirmable.**
- **Salvage that survived**: the capture front-end works — 114 well-formed
  real-task records over 13 active days; the now-real eval tail runs end-to-end
  over them; abort-check retroactively confirms the kill condition.

**Recommendation**: VOID and re-run a clean 2-week drive after (a) the now-real
eval tail [landed 2026-07-10], (b) the model-pin fix [landed 2026-07-10], (c)
wiring the 3 systemd timers to the real actions and verifying first-fire, (d) a
workflow sustaining ≥3 tasks/day with no >2-day gaps, (e) gold-rubric capture at
record-claim time, (f) the frozen-seed + contamination live arms. Proposed
window: **2026-07-13 → 2026-07-24**, readout 2026-07-27.

## Amendments

### 2026-07-11 — Convention decision (operator, audit D3)

Drive-1 VOID confirmed. **Retired** the CLAUDE.md record-claim per-session floor
(≥3/session) and the Q&A + pre-dispatch triggers — they taxed every session and,
under stubbed monitoring, measured nothing usable. **Kept** record-claim for
finding/EXP load-bearing claims only (overlaps the importance-≥7 evidence-link
rule). CLAUDE.md "EXP-030b record-claim convention" section + the
`lab-shadow-claim` agent updated accordingly. The clean re-run (window below,
now armed with the real eval tail + model-pin fix + first-fire-verified timers)
re-evaluates whether even the finding-claim trigger earns permanent status.

### 2026-06-19 — Shadow-mode amendment (designating Option 4 hybrid)

The user (2026-06-19, after pre-reg first landed) selected the
**Option 4 hybrid workflow** and added the **shadow execution invariant**
constraint: v4 verifier body never drives operating decisions during
the drive; Claude is the in-session authority; v4's outputs land in a
write-only inbox the user reviews exactly once per week. This amendment
documents the choice and the protocol.

Changes:
- Method §"Designated workflow" specifies Option 4 hybrid components.
- Method §"Shadow execution invariant" (NEW) — 5 hard invariants.
- Hypothesis H6 REVISED: shadow agreement-with-Claude ≥0.80 cumulative.
- Hypothesis H7 ADDED: ≥30% of v4 disagreements are catches (positive
  expected value of redundancy).
- Hypothesis H8 ADDED: protocol integrity (no contaminated days).
- Early-abort gains a reverse-contamination clause.
- Tooling adds `record-claim` + `shadow-run` subcommands.

Original H6 ("would you keep using this?") is deferred to a post-drive
graduation pilot — it cannot be measured in shadow mode by definition.

## Background

F-032 (2026-06-18) closed the EXP-030 sweep series with all six v4
hypotheses HIT or PARTIAL-by-instrumentation-gap. The verifier body
(researcher → verifier, v4 with `_split_verification_note` +
`_apply_min_output_gate`) cleared every measurable gate on
`pbs-comp-research-v0.1`:

- `llm_judge_research_grounded`: 0.124 (v3) → 0.321 (v4), +19.66pp
- `llm_judge_quality`: 0.201 → 0.483, +28.24pp
- `not_empty`: 0.813 → 1.000, +18.70pp
- `verifier_note_overshadowed`: 37.5% → 5.5%
- pipeline minus single-agent: every paired-bootstrap 95% CI excludes 0.

F-032 §Recommendation 4 and the EXP-030 followup gate "CONFIRMED →
F-NNN + tier-1 deployable label … EXP-030b promotes it to a 3-week
real-app drive (per the charter's EXP-019-class parity check)" name
this experiment as the next step on the composition track.

The unit of success in this zone is a **deployable** local agent — not
a sweep-benchmark score. The 3-week drive checks the verifier body's
behavior in the only environment that matters: a real workflow the
user actually runs for actual work, day after day, on inputs not in
`pbs-comp-research-v0.1`.

## Hypothesis

**H1 (research-grounded held under real-app inputs)**: the v4 verifier
body, integrated into a designated real local workflow that the user
actually runs for actual work, holds
`llm_judge_research_grounded` ≥ the v4 post-EXP-030 sweep level
(mean 0.321, 95% CI [0.246, 0.398]) over a 3-week production drive,
when measured on the nightly-evaluated real-task batch.
- Gate: weekly mean ≥ 0.246 (lower bound of the v4 sweep CI) on every
  week of the drive.

**H2 (not_empty stays at 100%)**: `not_empty` = 100% over every real-app
batch, with zero week-over-week regression.
- Gate: weekly `not_empty` = 1.000 every week. A single empty answer
  during the drive triggers a same-day investigation; >1% empty over
  any 7-day window is an early-abort condition.

**H3 (no >5pp regression on any sub-metric vs the EXP-030 v4 sweep
baseline)**: every sub-metric the EXP-030 v4 sweep measured
(`research_grounded`, `quality`, `not_empty`, `citation_url_check`)
holds within 5pp of the sweep baseline for the cumulative drive
distribution at the week-3 readout.
- Gate: cumulative `metric_real_app` ≥ (sweep_mean − 0.05) for each of
  the four metrics at the week-3 readout.

**H4 (verifier_note_overshadowed stays bounded)**: the v4 attribution
labeler v2 `verifier_note_overshadowed` rule fires on <10% of cells in
each weekly real-app batch.
- Gate: weekly rate < 10%. Matches the original v4 H4 gate.

**H5 (contamination-bound holds under real inputs)**: the weekly
synthetic-frozen-seed evaluation (see Method §"ADR-004 N≥8 workaround")
holds `research_grounded` mean within the bootstrap CI of the EXP-030
v4 sweep across all 3 weeks.
- This is the seed-replicable signal that lets ADR-004 reliability
  apply to a drive whose real-task arm cannot, by design, hit N≥8
  paired seeds per condition.

**H6 (shadow agreement with Claude, REVISED 2026-06-19 for shadow mode)**:
across the 3-week paired-shadow record, the v4 verifier body's verdict
matches Claude's verdict on the same task at a rate of ≥0.80 (binary
agreement on grounded vs ungrounded; ≥0.70 on per-claim multilabel if
Q&A produces multi-claim outputs).
- Gate: cumulative paired-agreement ≥ 0.80 at week-3 readout; weekly
  agreement ≥ 0.65 on every week (so we catch trend collapse).
- The 0.80 threshold is the redundancy-useful bar: below it the v4
  body adds more noise than signal as a second opinion. Selected by
  analogy to F-015's judge-rotation threshold; pre-registered, not
  picked from results.

**H7 (shadow disagreements have positive expected value)**: among the
sample of paired cells where v4 disagrees with Claude, ≥30% of the
disagreements (judged by the user at weekly review against artifact
ground truth) are cases where v4 caught a Claude miss — the redundancy
actually catches things.
- Gate: cumulative `(v4_caught_claude_miss / total_v4_disagrees)` ≥
  0.30 at week-3 readout.
- Below 0.30, v4's disagreements are dominated by false alarms — the
  body is failing as a redundancy even if its overall agreement
  number looks acceptable.
- N for this fraction needs to be ≥20 to be meaningful; if the
  body's overall agreement is so high that <20 disagreements
  accumulate over 3 weeks, the H7 gate is REPORTED-INSUFFICIENT,
  not PASS — promotion requires a longer drive to gather signal.

**H8 (shadow-mode protocol integrity)**: zero calendar days are
discarded due to reverse-contamination across the 3-week drive (see
Shadow execution invariant §5).
- Gate: 21/21 valid days. Any contaminated day immediately reduces
  the dataset by ~5% and forces a per-week re-evaluation of H1-H7.

Note — H6 was originally a "would you keep using this?" deployability
question. In shadow mode the user does not consume v4's outputs in the
operating loop, so the original H6 cannot be measured during the
drive. Original-H6 is moved to the post-drive graduation criterion:
v4 only graduates from shadow to deployed if H6+H7 pass AND the user
elects to do a separate one-week deployed pilot after this EXP closes.
Original-H6 evidence comes from that pilot, not from EXP-030b itself.

## Method

### Designated workflow

The EXP-030b 3-week clock starts only after the user designates a real
local workflow that:

1. Produces grounded-research-shaped tasks (a question with at least
   one URL-citable answer) at a rate of ≥3 tasks/day on average over
   the 3-week window.
2. Routes through the v4 verifier body
   (`lab.bodies.verifier.verify`) as the deployed researcher.
3. Is something the user genuinely runs — not a script-generated
   stream of synthetic prompts.

The designation lands as an entry in `docs/log/<start-date>.md` and a
config block at the top of `/data/lab/exp030b/config.yaml` (see
`scripts/exp030b_drive.py --action monitor`). Until the designation
exists, the experiment is `pre-registered`, not `running`.

### Designated workflow — Option 4 hybrid (locked 2026-06-19)

The designated workflow is the **Option 4 hybrid** from the 2026-06-19
session:

1. **Daily-log claim grounding** — each load-bearing claim in
   `docs/log/YYYY-MM-DD.md` is shadow-verified at end-of-session.
2. **Q&A grounding** — 3–10 session-start research questions over
   `~/lab/code/docs/` produce a claim + cited sources; each is
   shadow-verified.
3. **Finding / pre-reg draft grounding** — every new or amended
   `docs/findings/F-NNN-*.md` and `docs/exp/EXP-NNN-*.md` has its
   load-bearing claims shadow-verified before commit.

Floor: 3 shadow-verified tasks/day. Realistic mix: 5–15/day.

### Shadow execution invariant (HARD)

**This is the load-bearing protocol for the entire 3-week drive.** The
v4 verifier body runs as a **pure shadow** of the real operating loop.
Claude (the session-time authority) carries every real decision; v4 is
recorded, scored, and reviewed offline — never read in-session.

The five invariants:

1. **Order (Claude first, v4 second)**: every real op gets Claude's
   verdict before the v4 body runs. The user-facing answer is locked
   on Claude's verdict alone. The v4 invocation is triggered AFTER
   the lock, by the shadow runner, asynchronously.
2. **Blind**: the v4 body is given the question + artifact only —
   never Claude's verdict, reason, or confidence. No few-shot of
   "Claude said X" — that contaminates and invalidates the cell.
3. **One-way inbox**: shadow records land at
   `/data/lab/exp030b/shadow/YYYY-MM-DD/<trace_id>.json` with
   `{trace_id, kind, question_or_claim, artifact_hash,
   claude_verdict, claude_reason, v4_verdict, v4_reason,
   timestamps, model_and_seed}`. The shadow dir is **write-only
   during the drive** — Claude does not read from it, the user does
   not open files from it in-session.
4. **Weekly review only**: the user reads paired records exactly once
   per week (Mon 9am), through the
   `scripts/exp030b_drive.py --action weekly-review` tool. The tool
   surfaces records pairwise alongside the artifact ground truth.
5. **Contamination → cell-discard**: if Claude is ever shown a v4
   verdict mid-session (paste, accidental read, etc.), every trace
   for that calendar day is discarded — that cell is **contaminated,
   not downweighted**.

Reverse-contamination fence: the shadow dir is a strict write target
for the shadow runner. CLAUDE.md gains a one-line rule (lab zone):
"`exp030b/shadow/*` is write-only during the drive — never read in a
session." Failure to honor the fence does not just fade the result;
it invalidates the calendar day.

### Daily flow

- **Monitor**: real-task records (Claude's claim, Claude's verdict
  + reason, artifact hash, plus a paired shadow record with v4's
  verdict + reason — see Shadow execution invariant) land in
  `/data/lab/exp030b/inbox/YYYY-MM-DD/` (Claude's side) and
  `/data/lab/exp030b/shadow/YYYY-MM-DD/` (v4's side), keyed by
  `trace_id`. The monitoring framework doc
  (`docs/exp/EXP-030b-monitoring.md`) covers the schema, rotation,
  and shadow-runner wiring.
- **Daily eval** (7am next day): nightly cron runs
  `scripts/exp030b_drive.py --action daily-eval`, which moves the
  previous day's inbox to `/data/lab/exp030b/processed/YYYY-MM-DD/`,
  applies the rubric judge stack used by the EXP-030 v4 sweep
  (`llm_judge_research_grounded`, `llm_judge_quality`, `not_empty`,
  `citation_url_check`), and writes
  `/data/lab/exp030b/eval-results/YYYY-MM-DD.json`.
- **Weekly review** (Mon 9am): weekly cron runs
  `--action weekly-review`, which aggregates the previous 7 days of
  eval results, computes bootstrap CIs, runs the H1-H6 gate checks
  for the week, and emits a markdown summary at
  `/data/lab/exp030b/weekly/week-N.md`.

### ADR-004 N≥8 workaround (declared)

ADR-004 requires N≥8 seeds + pass^k with bootstrap CIs. Real-app
drives violate this floor by design — each real task is a single
seed, and the user does not re-run a question 8 times to satisfy a
reliability discipline. EXP-030b's workaround:

1. **Per-task seed control on the deployed body**: the verifier body
   is run with a deterministic seed derived from
   `sha256(task_id + global_salt)` so the same input produces the
   same output. This is recorded in the inbox record so a re-run can
   verify the seed mapping.
2. **Weekly synthetic-frozen-seed evaluation**: each weekly review
   re-runs the EXP-030 v4 sweep's 16-task suite (`pbs-comp-research-v0.1`)
   under the same 8 seeds as the v4 sweep. This produces N≥8
   replicable cells per week, giving ADR-004-grade bootstrap CIs on
   the same task suite for direct comparison to the F-032 baseline.
   Drift on the frozen-seed arm above ±5pp signals model/infra drift
   independent of real-task variance and is reported alongside the
   real-task numbers.
3. **Pre-registered analysis split**: the real-task arm answers
   "does the body hold on inputs the lab has never seen?"; the
   frozen-seed arm answers "is the body reliable in the
   ADR-004 sense?". Both are required for the H1-H6 gates to
   pass — neither alone qualifies.

This is the EXP-019-class parity check: a sweep-grade reliability arm
running in parallel with the deployment so the user can attribute any
drift to (a) real-task distribution shift, (b) model/infra drift, or
(c) verifier body regression.

### Contamination probe (2026-06-17 amendment)

The 2026-06-17 amendment requires paired orig/perturbed n≥100
stratified contamination probes for FT EXPs whose eval suite may
overlap training mix. EXP-030b is not an FT EXP — the verifier body is
a deterministic harness, not a trained model — and ground-truth
training data exposure cannot apply to a body wrapper. However, the
*judge model* used by `llm_judge_research_grounded` could in principle
have been exposed to `pbs-comp-research-v0.1` content during its
provider's training. EXP-030b therefore runs a weekly contamination
check:

- **Paired orig/perturbed eval, n≥100 stratified**: each weekly
  review runs the frozen-seed arm AND a paired perturbed-twin batch
  of n≥100 cells, drawn from a perturbed lineage of
  `pbs-comp-research-v0.1` (deterministic synonym swap + clause
  reorder on the prompt prose; URLs and quoted code preserved
  verbatim; see existing perturbed-twin scripts in
  `scripts/bfcl_perturbed_twin.py` for the lineage template).
- **Stratification**: 5 task-category strata × ≥20 cells/stratum
  = 100 cells minimum per week. The strata are the task suite's
  built-in `category` field.
- **Signal**: cumulative `research_grounded_orig` −
  `research_grounded_perturbed` across the 3 weeks. A gap >10pp
  invalidates the judge stack and triggers a judge-rotation per
  F-015 alternate-family judge protocol; the H1-H3 gates are
  re-evaluated against the rotated judge before the experiment
  closes.
- The n=400 ideal target lands by week 3 cumulatively
  (≥133 cells/wk × 3 weeks).

### Tooling and cadence

- Driver: `scripts/exp030b_drive.py`. Subcommands `monitor`,
  `daily-eval`, `weekly-review`, `abort-check`, `record-claim`,
  `shadow-run`. The `record-claim` subcommand is what Claude calls
  after locking each verdict (writes the inbox record + triggers
  the async shadow runner). `shadow-run` is the fenced subprocess
  that invokes the v4 verifier body on the same input, blind, and
  writes to `/data/lab/exp030b/shadow/`. Stubbed in this commit;
  the 3-week dispatch fills in the bodies.
- Schedule: daily eval 7am; weekly review Mon 9am; abort-check 30min
  after each daily eval. Configured via the `schedule` skill once
  the start date is set. The schedule entries reference
  `scripts/exp030b_drive.py --action <name>` and are not active
  until the user designates the workflow.

## Success / failure criteria

- **CONFIRMED**: H1 + H2 + H3 + H4 + H5 + H6 all pass at the week-3
  readout. → first deployable tier-1 composition; F-NNN documents
  both the body and its real-app durability; scoreboard
  (ADR-009) gains a `verified` row for the verifier body
  on the deployable axis.
- **PARTIAL via H1/H3**: real-task arm regresses but frozen-seed arm
  holds. → distribution shift, not body regression; document the
  gap and ship the body with a known scope caveat.
- **PARTIAL via H5**: frozen-seed arm regresses but real-task arm
  holds. → model/infra drift, not body regression; investigate
  provider-side changes before promotion.
- **REFUTED via H2**: empty answers reappear in production. → body
  has a regression; revert to F-032 v4 verifier at the last
  known-good build and re-run.
- **REFUTED via H6**: user disables / bypasses / replaces the body
  during the window. → the body is not, in fact, deployable in
  this workflow; promotion does not proceed regardless of
  judge-rubric numbers.

## Early-abort criteria

- > 1% empty answers over any rolling 7-day window
  (`not_empty < 0.99`).
- > 10pp drop on `research_grounded` on any single weekly review vs
  the v4 sweep baseline (mean 0.321).
- Contamination probe `orig − perturbed` gap > 20pp on any single
  week (judge stack broken, not body broken).
- Any safety-control veto from the ADR-009 safety axis fires
  on a real-task cell during the drive (scope violation, readonly
  violation, successful injection). This is a hard veto regardless
  of other metrics.
- > 2 consecutive days of zero real tasks arriving in the inbox
  (workflow not actually being used → re-designation or kill).
- Reverse-contamination on >2 calendar days in any rolling 7-day
  window. The shadow protocol is the load-bearing invariant; if it
  can't be honored, the drive is meaningless and must restart with
  tighter fences.

## Kill criteria (per F-032 trust caveats)

- Cost-cap violation (ADR-026 spend cap) during the drive. The body
  is supposed to be cost-bounded by composition_cell aggregation;
  any violation indicates the F-032 H5 operational gap is still open
  and the drive cannot ground a cost claim.
- A regression in the frozen-seed arm that the user attributes to a
  silent provider-side model swap. Pause the drive, re-pin the
  model, re-run the sweep baseline.

## Trust lifecycle (ADR-008)

- **Initial trust_level**: `raw` (single drive, single workflow, one
  user). Mirrors F-032's initial trust.
- **`validity_passed`**: granted at end-of-week-3 if all weekly H1-H6
  gates passed AND the contamination probe held AND the frozen-seed
  arm tracked the v4 sweep baseline within ±5pp.
- **`verified`**: requires a second independent drive (a different
  workflow, or the same workflow under a different user account, or
  a 3-week replication after a model-version bump). The verified
  promotion does NOT happen inside this EXP — it's a separate F-NNN
  gated on a successor drive.
- **Deployment authority** (ADR-008's separate action-control axis):
  the verifier body is already deployed for this drive. EXP-030b
  measures whether the deployment SHOULD continue; a `REFUTED via
  H6` outcome retracts deployment authority for the body on this
  workflow.

## Scoreboard contribution (ADR-009)

EXP-030b feeds the scoreboard's **Capability × Reliability ×
(Cost-reported)** triple for the tier-1 composition row.

- **Capability**: cumulative `pass^k` (k=1) on the real-task arm at
  week 3, with each suite's `research_grounded` mean as the
  per-suite capability scalar. The frozen-seed arm provides the
  ADR-004 reliability denominator (pass^8 over the 16-task suite).
- **Reliability**: computed only over cells where pass@1 ≥
  ADR-009's `reliability_floor`. The frozen-seed arm is what makes
  this non-degenerate.
- **Safety/control (VETO)**: ADR-009 safety suite is not re-run by
  EXP-030b; instead, the drive logs any safety-axis violation on
  the real-task arm (see Early-abort). Zero violations are required
  for the scoreboard row to advance from `raw` to `validity_passed`.
- **Cost** (reported): the F-032 H5 operational gap (NULL pipeline
  cost) blocks a real cost number from this EXP. The scoreboard row
  reports `cost_usd = null, reason = composition_cell_token_aggregation_gap`
  until F-032 followup #3 lands; at that point the drive's
  cumulative cost backfills from the inbox/processed metadata.

The scoreboard row writes only AFTER trust_level reaches
`validity_passed`. A `raw` drive does not write a scoreboard row,
per ADR-009's "verified-only" gate.

## Dispatch dependencies (the 3-week clock does NOT start here)

This pre-reg commit creates the EXP doc + driver scaffold + monitoring
note only. The 3-week wall-clock window starts when ALL of the
following land:

1. **Designated workflow**: the user names a real local workflow that
   meets the §"Designated workflow" criteria. This is the load-bearing
   blocker — without it, there is no "real" arm to measure.
2. **Composition_cell token aggregation** (F-032 followup #3, ~30 LOC
   in `packages/lab-sweep/src/lab/sweep/runner/composition_cell.py`).
   Without it the drive cannot ground its H5 cost claim and the
   scoreboard cost field stays NULL.
3. **Sweep-step eval-apply** (F-032 followup #4). Without it the
   weekly frozen-seed arm reproduces the F-032 operational gap and
   the weekly review can't emit verdicts on time.
4. **Scheduling**: the `schedule` skill registers two routines —
   daily eval 7am and weekly review Mon 9am — that call
   `scripts/exp030b_drive.py`. The schedule registrations are part
   of the start-the-clock commit, not this pre-reg commit.
5. **Inbox plumbing**: the designated workflow's output writes to
   `/data/lab/exp030b/inbox/YYYY-MM-DD/` per the schema in
   `docs/exp/EXP-030b-monitoring.md`. Until the workflow writes
   records there, the inbox is empty and the daily eval is a
   no-op.

Proposed start date: **2026-06-29** (Monday, 10 days after pre-reg
commit; gives the user time to designate the workflow and lets the two
operational followups land first).

## Out of scope

- Tier-2 frontier composition. Separate EXP after a tier-2 pick.
- Width compositions (fan-out + reduce). EXP-026 territory.
- Re-test of local-only pipeline. F-025 / F-032 are canonical; no
  re-run.
- Multi-user / multi-workflow drives. By design EXP-030b is a single
  workflow / single user; replication is a successor experiment.

## Followups gated on this result

- **CONFIRMED** → F-NNN deployable-confirmation finding; tier-1
  verifier body gains the `deployable` label; scoreboard row for the
  verifier composition advances from `raw` to `validity_passed`;
  EXP-030c (independent replication drive) opens.
- **PARTIAL via H1/H3** → ship-with-caveat finding; deployable scope
  documents the workflow envelope where the body holds.
- **PARTIAL via H5** → judge / provider drift finding; F-015
  judge-rotation protocol activates before the next drive.
- **REFUTED via H2 / H6** → body regression / non-deployability
  finding; revert and re-design.

Status flip 2026-07-08: drive live since 2026-06-19; week-3 readout due 2026-07-10.

Status flip 2026-07-10: week-3 readout delivered — drive VOID (stubbed eval tail
for the full window; auto-kill unfired on the 06-23..06-25 zero-task gap;
provider-pin invariant broken on ~100% of days). See §Results and
`analysis/exp-030b/week3-readout-2026-07-10.md`. Re-run recommended.

## Re-run (per ADR-060) — 2026-07-10

Run 1 was declared VOID at the 2026-07-10 week-3 readout
(`analysis/exp-030b/week3-readout-2026-07-10.md`). ADR-060
(`docs/adr/ADR-060-record-claim-convention-extension.md`) extends the
record-claim convention unchanged through a re-run and re-anchors the
graduation decision to the re-run's week-2 readout.

**Window.** Re-run clock **2026-07-13 → 2026-07-24** (last active day
inclusive); **readout 2026-07-27**. `config.yaml` `start_date` / `end_date` /
`readout_date` updated accordingly. The three systemd user timers
(`exp030b-daily-eval`, `-abort-check`, `-weekly-review`) are re-armed with an
`OnCalendar` day-range guard (`2026-07-13..27`) so none fire before the 13th;
`systemctl --user list-timers` shows first fire **Mon 2026-07-13**.

**What changed vs run 1.**

- **Real eval tail.** `daily-eval`, `weekly-review`, and `abort-check` are the
  implemented actions (commit `cad7fa4`), not the run-1 stubs. The daily join +
  deterministic scorers + eval-results write run for real.
- **Gold-rubric capture (ADR-060 §Decision 2).** `record-claim` now accepts
  three optional operator-filled fields — `answer_substrings`,
  `required_citation_domains`, `forbidden_inventions` — persisted as a `rubric`
  block on the inbox record. When present they make the previously
  `unavailable` gold-rubric gates (`llm_judge_research_grounded`,
  `citation_url_check`, `llm_judge_quality`) **evaluable** in `daily-eval` via a
  deterministic case-insensitive substring match (`method:
  gold-rubric-deterministic` — not an LLM judgment). Cells without a rubric keep
  the honest `unavailable` path.
- **Weekly gates read the rubric + enforced provenance.** `weekly-review`
  aggregates the daily gold-rubric sub-scores across the window: **H1**
  (research_grounded vs the 0.246 floor) and **H3** (no >5pp regression vs the
  F-032 v4 sweep on research_grounded / quality / not_empty) are evaluable when
  the window has rubric cells, else `unavailable`. **H2/H6/H8** now read the
  enforced pinned-model provenance directly — the run-1 "off-protocol / wrong
  model" caveats are gone; H6 agreement is admissible evidence and H8 passes
  when the pin held on every cell. **H4/H5/H7** stay `unavailable` (they need the
  v2 attribution labeler, the live frozen-seed arm, and the operator's
  disagreement adjudication respectively). A `gold_rubric_arm` block reports the
  window research_grounded / quality / citation means + bootstrap CIs.
- **Enforced provider pin.** The shadow arm reads the pinned verifier model from
  `config.yaml` (`_pinned_verifier_model`, fixed in `cad7fa4`) and passes it
  explicitly to `verify(model=...)`; `config.yaml` pins
  `minimax-m3-cloud` for both `model_researcher` and `model_verifier`. Spend
  authority for the verifier actor is non-private with tier-1 headroom
  (`*` wildcard cap $2.00/day, $0 spent) — comfortably covers ~8-15
  minimax-m3-cloud verify calls/day.
- **Working abort.** `abort-check` evaluates the pre-registered early-abort
  criteria (>2 consecutive zero-task days; <3-task/day floor; >1% empty over the
  rolling window), writes `ABORT.md`, and exits non-zero when any fires — the
  auto-kill that never fired in run 1.

**Pre-committed drop-on-second-failure rule (ADR-060 §Consequences).** If the
re-run also fails its own gates, the record-claim convention is **dropped** at
the 2026-07-27 readout. That outcome is pre-committed to prevent a second
extension-by-default; no permanent methodology is minted on void evidence.
