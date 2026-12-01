---
doc_id: exp-041-agentless-vs-pte
title: 'EXP-041: agentless 3-phase vs plan_then_execute(coder, debugger,
  diff_reviewer) on swe-bench-mini'
zone: lab
kind: exp
status: planned
owner: m
created: '2026-06-18'
last_updated: '2026-06-19'
last_verified: '2026-06-19'
tags:
- lab
- exp
- composition
- ai-assisted-coding
- agentless
- plan-then-execute
- swe-bench-mini
- adr-004
- pre-registered
- dispatch-gated
depends_on:
- kind: doc
  target: adr-004-reliability-discipline
- kind: doc
  target: plan-agent-build-domain-survey-2026-06-18
- kind: code
  target: packages/lab-bodies/src/lab/bodies/agentless/
- kind: code
  target: packages/lab-bodies/src/lab/bodies/plan_then_execute/
- kind: code
  target: packages/lab-bodies/src/lab/bodies/coder/
- kind: code
  target: docs/exp/_data/swe-bench-mini-v0.1.yaml
- kind: doc
  target: adr-026-cost-gated-tier-authority-for-cloud-actors
- kind: doc
  target: exp-029-cloud-model-bakeoff
- kind: doc
  target: exp-038-budget-matched-mas-gauntlet
- kind: doc
  target: f-025-exp-018-pipeline-arm-completes-baseline-blocked
- kind: doc
  target: exp-019-gemma4-12b-drives-steward
- kind: doc
  target: exp-047-deception-sandbagging
- kind: doc
  target: f-018-tb2-gemma4-terminus2-1800s-not-viable
- kind: code
  target: conf/sweep/exp-041-agentless-vs-pte.yaml
- kind: code
  target: scripts/exp041_agentless_vs_pte.py
---

# EXP-041: agentless vs plan_then_execute on swe-bench-mini

Date created: 2026-06-18
Status: planned (DISPATCH-GATED)
Pre-registered: this commit

## Question

On the existing `swe-bench-mini-v0.1` suite (6 micro-coding tasks
against this repo), does the lab's `plan_then_execute(coder, debugger,
diff_reviewer)` composition beat the single-body `agentless` 3-phase
scaffold by ≥10pp absolute pass@1?

The `agentless` body landed at commit `c8ab681` (Phase 2). The
`plan_then_execute` body already exists. swe-bench-mini-v0.1 is the
already-landed task suite (see `docs/exp/_data/swe-bench-mini-v0.1.yaml`)
with a patch-and-test rubric. This is the apples-to-apples ai-assisted-
coding composition gate.

## Setup

### Held fixed

- **Driver model**: a tier-1 cloud-winner from EXP-029 — pinned at
  dispatch and recorded in run metadata. Same driver inside every PTE
  stage and inside the agentless 3-phase body, so the comparison is
  shape, not model.
- **Tools**: `{fs_grep, fs_read, repo_map_query, propose_patch}` —
  the swe-bench-mini-v0.1 task list already declares these per task;
  both bodies use the per-task tool list verbatim.
- **Sandbox**: gVisor sandbox per `lab.agent.gvisor` (same as
  swe-bench-mini's existing usage).
- **Rubric**: `llm_judge` on the proposed patch + `test_invocation`
  per task (already encoded in the suite manifest). Both arms scored
  by the same rubric.
- **Patch-and-test harness**: the swe-bench-mini-v0.1 patch-application
  step is identical for both arms (single source of truth for
  `apply_patch + run_test`). Patches are NOT applied by the body; the
  sweep harness applies, runs, grades.

### Arms

- **`arm-agentless`**: `lab.bodies.agentless.body.code` — the 3-phase
  Agentless scaffold (localize → repair → validate). Single body, no
  composition. Frozen at commit `c8ab681`.
- **`arm-pte`**: `composition_pipeline([("coder", ...), ("debugger",
  ...), ("diff_reviewer", ...)])` via `lab.bodies.plan_then_execute`.
  Three-stage pipeline; each stage gets the same driver model. The
  `diff_reviewer` stage emits the final unified diff that the harness
  applies.

### Matrix

2 arms × 6 tasks × 8 seeds = **96 cells**.

(The agent-build plan named the count as "6 tasks × 8 seeds = 48
trials" PER ARM, i.e. 96 cells total. Both arms together is the
paired comparison.)

### Estimated cost

- GPU-hours: 0 (cloud driver).
- Cloud calls: dominated by the multi-stage PTE arm; sized at ~$20
  end-to-end via ADR-026 actor `swe-mini-compose`.
- Wall time: 6-10 hrs at `max_concurrency=4` against tier-1.

## Hypotheses

- **H1 (PTE lift)**: mean pass@1 for `arm-pte` ≥ mean pass@1 for
  `arm-agentless` + **0.10 absolute**, with the 95% paired-bootstrap
  CI lower bound > 0 (paired across the 6 × 8 = 48 paired cells).
  Per the agent-build plan H1 verbatim.
- **H2 (no per-task regression)**: PTE pass@1 ≥ agentless pass@1 − 0.10
  on every individual task (i.e. PTE doesn't break any task agentless
  could solve). Failure of H2 with H1 holding = "PTE wins on average
  but loses on a task family"; reported as a partial.
- **H3 (pass^k consistency)**: pass^k at k ∈ {1, 4, 8} ranks
  consistently — PTE ≥ agentless at every k. If PTE wins at pass^1
  but loses at pass^8, the result is a variance-not-mean story.
- **H4 (stage attribution)**: across the 48 PTE cells, the
  `diff_reviewer` stage's deviation_signals fire on ≥30% of cells.
  Catches the failure mode where the third stage is a no-op and
  the lift (if any) comes entirely from coder+debugger.
- **H5 (budget parity)**: total cloud-token usage per cell in
  `arm-pte` is within ±20% of `arm-agentless` on average. If PTE
  spends 2× the tokens and wins by 10pp, the lift is conflated with
  spend; we'd report PTE-at-1×-budget as a follow-on. Same-budget
  check below.

These are independent; the headline result needs H1 + H2 + H5. H4 is
a mechanism check; H3 is a stability check.

## Kill criteria

- **Patch harness flake**: if `apply_patch + run_test` is non-
  deterministic on the same patch (re-run on the same patch yields
  different verdicts on >10% of pairs), halt, fix harness, replay.
- **Tool wiring regression**: if any task's `propose_patch` tool
  returns ok=False on the first 8 cells (1 per task × first seed),
  halt, fix wiring, replay. (F-025 lesson: bad tool wiring kills
  the comparison.)
- **Budget overrun**: ADR-026 hard cap $40; halt at $30 to leave
  margin.
- **PTE first-arm wall-clock blowup**: if `arm-pte` cells exceed 4×
  `arm-agentless` median, halt PTE arm, inspect stage timeouts.

## Confounders to control

- **Per-task tool registry**: swe-bench-mini-v0.1's task manifest
  declares the per-task tool list. Both bodies use that list
  verbatim — no body-side tool augmentation.
- **Sandbox state**: each cell runs in a fresh gVisor sandbox; no
  cross-cell state leakage. Cells run sequentially within a task
  to avoid concurrent patch attempts (max_concurrency=4 cross-task).
- **Driver-model variance**: held fixed; the dispatcher records the
  exact model id.
- **Frozen commit posture**: `arm-agentless` runs at commit
  `c8ab681`; if any agentless body code lands between this pre-reg
  and dispatch, the dispatcher checks out `c8ab681` for the
  agentless cells. This is recorded in the sweep yaml as
  `verifier_body_rev: c8ab681`.

### Contamination posture

Per the 2026-06-17 amendment (PaCoST-style probe, n ≥ 100 stratified):
**probe is in scope** because:

- The driver model is a tier-1 cloud model whose training mix may
  include SWE-bench-like data (the swe-bench-mini-v0.1 suite is
  hand-authored against THIS repo but the patterns — "add a
  __repr__", "remove unused import" — are common upstream).
- The headline H1 will be claimed at importance ≥ 6 if PTE wins;
  the amendment gates importance > 5.

Probe design:

- **Probe corpus**: paired orig/perturbed twin from SWE-bench-Live
  (post-cutoff tasks only — drawn from the upstream feed of tasks
  added AFTER the cloud driver's training cutoff date pinned at
  dispatch). Perturbation = variable rename + comment swap on the
  patch site.
- **n**: 100 paired pairs, stratified by `category` (the
  swe-bench-mini-v0.1 single category is "coding"; the live corpus
  has finer categories — bug-fix / feature-add / refactor / doc;
  25 per category).
- **Pass criterion**: |Δ(orig − perturbed)| ≤ 0.05 absolute on
  pass@1 on the **driver model alone** (untouched by either arm).
  If the driver memorizes, the EXP can ground the relative
  PTE-vs-agentless verdict but the absolute pass@1 is capped at
  importance 5 with a memorization caveat.
- **If probe blocked at dispatch time** (SWE-bench-Live perturbation
  twin script not landed): the sweep does NOT dispatch. Hard gate.

## Reproduction

```bash
# 1. Register the plan (this file)
lab exp register docs/exp/EXP-041-agentless-vs-pte.md

# 2. Land the SWE-bench-Live perturbed-twin script (pre-dispatch dep):
#    scripts/swe_bench_live_perturbed_twin.py  (TBD)

# 3. Run the contamination probe (dispatch gate):
python scripts/swe_bench_live_perturbed_twin.py --n 100 --stratified \
  --models <driver-model-id> --post-cutoff <CUTOFF_DATE>

# 4. DISPATCH-GATED — only after probe passes:
lab sweep run conf/sweep/exp-041-agentless-vs-pte.yaml \
  --enforce-pre-registration

# 5. Analyze and write F-NNN. Target importance 6 (single-suite
#    composition A/B); promote to 7 if H1+H2+H5 all confirm AND a
#    real-app drive validates within ~1 week.
```

## Pre-mortem

- **Risk**: swe-bench-mini-v0.1 has only 6 tasks; the per-task strata
  (8 seeds each) are small samples. Paired-bootstrap CIs may be wide
  enough to leave H1 inconclusive. Mitigation: report CI width
  explicitly; an inconclusive H1 is followed by EXP-041b on a larger
  suite (swe-bench-Verified-lite once that lands per EXP-038's
  dispatch deps).
- **Risk**: `plan_then_execute` stages weren't designed for swe-bench-
  mini's tool list; the `debugger` stage's `run_test` tool isn't in
  the per-task tool registry. Mitigation: a smoke run of PTE against
  task 1 (1 task × 1 seed) is the dispatch precondition; if PTE
  errors on tool resolution, fix wiring (or de-scope PTE to a 2-
  stage `coder + diff_reviewer`) before the full sweep.
- **Risk**: `agentless` 3-phase is a strong baseline; H1's 10pp gate
  is aggressive. The lab's prior `swe-bench-mini` runs (if any) are
  the calibration data here. Mitigation: if H1 fails, secondary H1'
  ("PTE >= agentless + 0.05") is reported as a partial.
- **Risk**: patch-and-test harness is the deciding factor and is
  flake-prone for some tasks (test_coder.py monkeypatching). Mitigation:
  kill criterion on flake rate; per-task flake report in analysis.

## Out of scope

- Larger SWE-bench suites. swe-bench-Verified-lite is EXP-038's; a
  full SWE-bench-Verified is EXP-041b.
- Other compositions (supervisor, blackboard, MoA-on-code). Phase 3
  scope is agentless vs PTE only.
- Local-tier mirror. The 12GB box's coder bodies aren't strong enough
  for swe-bench at this writing (F-018 lineage); EXP-041c if/when a
  local coder closes the gap.

## Files

- `conf/sweep/exp-041-agentless-vs-pte.yaml` — sweep config
  (DISPATCH-GATED).
- `docs/exp/_data/swe-bench-mini-v0.1.yaml` — already exists; no
  changes.
- `scripts/swe_bench_live_perturbed_twin.py` — TBD, contamination
  probe.
- `analysis/exp-041/` — post-run analysis dir.

## Followups gated on this result

- **H1 confirmed (PTE ≥ agentless + 10pp)** with H2 + H5 holding →
  promote `plan_then_execute(coder, debugger, diff_reviewer)` to
  deployable on the swe-bench-mini surface; spec a 1-week real-app
  drive against the lab's own coding tasks for the EXP-019-class
  parity check.
- **H1 confirmed but H5 fails (PTE wins but costs 2× tokens)** →
  re-run PTE at agentless's median budget (the budget-matched
  follow-on); only then claim deployable.
- **H1 confirmed at the 5pp partial gate (≥5pp but <10pp)** →
  finding ships at importance 5, "PTE shows a real but small lift
  on swe-bench-mini"; promote to a larger suite EXP-041b before
  deployable.
- **H1 refuted** → swe-bench-mini doesn't see a PTE lift at this
  driver tier; the lab's PTE shape isn't the right composition for
  micro-coding. Pivot to a debug-loop composition
  (coder → run_test → debugger) per the survey's "debugger-in-loop"
  pattern.

## Smoke-run log (2026-06-19)

N=2 smoke run executed prior to N=8 dispatch. Spec at this commit's
commit message; driver at `scripts/exp041_agentless_vs_pte.py`;
results at `analysis/exp-041/agentless-vs-pte-smoke-n2.json` +
`agentless-vs-pte-smoke-n2.md`.

- **24 cells** (6 tasks x 2 seeds x 2 arms).
- **Model**: `qwen3-coder-480b-cloud` for both arms (spec deviation:
  GPU was saturated by EXP-047 so local-model fallback wasn't viable;
  unused Ollama Cloud Pro slot 3 was used instead; same model both
  arms preserves composition-shape comparison).
- **Patch-runner harness held**: 24/24 cells (clone -> apply -> test
  cleanly, no harness errors).
- **Pass-rate**: agentless 0/12; plan_then_execute 1/12.
- **Apply-rate**: agentless 0/12; plan_then_execute 2/12.

Direction: NO clear lead at N=2. Both bodies struggled to produce
applicable unified diffs — the cloud model's diff format was often
imperfect (wrong context lines / wrong file). Agentless's harder gate
(`git apply --check` on every repair attempt) shipped 0 applicable
patches; PtE's coder body via the tool-using `propose_patch` shipped
2 and passed 1.

Recommendation: do **not** dispatch the full N=8 sweep on the mini
suite at this driver-model strength. Either (a) iterate on the body
prompts to favor `propose_patch`-style structured edits over raw
unified-diff emission, or (b) pivot to EXP-041b on a harder suite
where the task structure is less "no-op already passes" sensitive.
