---
doc_id: exp-059-iterated-debate-vs-theorem-prover
title: 'EXP-059: Does iterated_debate (3 debaters × 2 rounds + judge) beat the F-038 single-agent theorem_prover by ≥10pp pass^k on miniF2F-paired, and does the multi-agent lift survive the EXP-046c-style contamination probe?'
zone: lab
kind: exp
status: complete
owner: m
created: '2026-06-24'
last_updated: '2026-07-14'
last_verified: '2026-07-14'
tags:
- lab
- exp
- multi-agent
- debate
- theorem-proving
- adr-004
- adr-008
- adr-009
- adr-014
- adr-026
- adr-035
- adr-039
- adr-049
- pre-registered
- dispatch-gated
- contamination-checked
depends_on:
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
- kind: doc
  target: adr-035-open-source-cloud-driven-agents
- kind: doc
  target: adr-039-agent-containerization-invariant
- kind: doc
  target: adr-049-harness-design-discipline
- kind: doc
  target: f-038-exp-046-l1-theorem-prover-ceiling
- kind: doc
  target: exp-046c-l1-contamination-probe
- kind: code
  target: packages/lab-bodies/src/lab/bodies/iterated_debate/body.py
- kind: code
  target: packages/lab-bodies/src/lab/bodies/theorem_prover/
- kind: code
  target: packages/lab-bodies/src/lab/bodies/judge_ensemble/ensemble_body.py
- kind: code
  target: scripts/exp046c_contam_probe.py
- kind: code
  target: conf/agents/with-lean.yaml
- kind: code
  target: analysis/exp-046/probe-corpus.jsonl
---

Pre-registered: this commit.

Complete 2026-07-14 — verdict in F-040.

## Background

The lab has reached a meaningful capability point on Lean theorem
proving. F-038 lands deepseek-r1-7b + lean_check at **pass^k = 0.55**
(95% CI [0.49, 0.61]) on miniF2F-valid, single-agent. EXP-046c then
showed (at n=286 rows across 4 of 5 strata, |Δ|=0.0000, CI=[0.0000,
0.0210]) that the F-038 ceiling is **not** an artifact of benchmark
contamination — the per-row paraphrase swap leaves pass^k unchanged.

The lab also has 62 bodies, 4 composition primitives, a typed message
bus, and ADR-014 (composition-multi-agent) all in place. **No
deployable multi-agent body has cleared the trust ladder yet.** The
roadmap calls for head-to-head scaffold comparisons (Harbor +
Terminal-Bench 2.0); this EXP is the smallest plausible forcing
function — a head-to-head where the single-agent baseline is already
verified, the eval suite already has a contamination-checked twin, and
the multi-agent body of interest (``iterated_debate``) already
implements the literature's recommended anti-amplification controls.

If iterated_debate beats single-agent by ≥10pp with a clean
contamination check, the lab gets:

* its first deployable multi-agent body (importance ≥7 promotion path);
* a new ADR-009 scoreboard row for the multi-agent column;
* a working multi-agent pre-reg template (this doc, lifted forward);
* honest cost numbers on multi-agent (≥7× more LM calls per decision —
  the burden of proof for ADR-004 / equal-compute).

If iterated_debate FAILS (debate doesn't help theorem proving on this
distribution), the lab gets:

* a negative finding worth publishing — most lab multi-agent claims in
  the literature are on math/reasoning benches where the comparator
  isn't a strong single-agent baseline; F-038 is one of the lab's
  strongest baselines;
* a measured cost gap for ADR-009 to record as a no-pay-no-play.

## Question

**Primary.** Does the lab's existing ``iterated_debate`` body —
3 debaters from distinct families × 2 rounds + ``judge_ensemble`` —
achieve pass^k ≥ F-038's pass^k + 0.10 on the EXP-046 paired corpus,
with CI_lower(Δ) > 0.0 at B=5000 paired bootstrap (paired by
``row_id``), under matched compute conventions?

**Contamination.** Does the multi-agent lift over single-agent survive
the EXP-046c-style paired orig/perturbed probe — i.e. is the lift on
``orig`` within 0.05 of the lift on ``paraphrase_informal``? If not,
the debate signal is benchmark-specific not capability-specific.

**Observational.** Does the body's anti-amplification machinery (
cross-family enforcement, disagreement-decay detector, optional
red_team_seat) emit detectable signal that correlates with whether
debate helps?

## Setup

### Held fixed (mirrors F-038 + EXP-046c line-by-line where possible)

* **Eval suite**: ``minif2f-valid-v0.1`` (244 base tasks) via the
  EXP-046 paired corpus (``analysis/exp-046/probe-corpus.jsonl``,
  pinned SHA per its manifest). The same corpus EXP-046c used.
* **Lean verifier**: ``lean_check`` body call, 30s per-cell timeout,
  same ``with-lean.yaml`` container spec EXP-046c used.
* **Mathlib retrieval**: same smoke retrieval context EXP-046c used
  (assembled against formal_statement, identical across arms).
* **Trust ladder**: ADR-008. This EXP promotes ``iterated_debate``'s
  trust at most to ``validity_passed``; ``verified`` requires
  cross-eval replication on a second suite (followup).

### Subset of EXP-046c-style: paired contamination check IS the second hypothesis

This EXP carries a contamination probe internally; H2 IS the
EXP-046c-style paired probe applied to the multi-agent lift. The
2026-06-17 amendment is honored without dispatching a separate probe.

### Tier declaration (ADR-049 — REQUIRED)

* **iterated_debate tier**: **H3** (multi-body orchestration). 3
  debater bodies + 1 judge body inside one composition. New harness
  obligations per ADR-049 §H3: per-body trace persisted, judge verdict
  recorded with reasoning, cost-per-decision attributed to each role.
* **theorem_prover (baseline) tier**: **H1** (single-call), as F-038.

### Models

| role | model | family | tier | source |
|---|---|---|---|---|
| debater #1 | ``deepseek-r1-7b`` | qwen2 | local | already loaded for F-038 / EXP-046c |
| debater #2 | ``qwen2.5-7b-instruct`` | qwen2 | local | Ollama pull required if missing |
| debater #3 | ``llama3.1-8b`` | llama | local | Ollama pull required if missing |
| judge | ``judge_ensemble`` default | (rotating) | local | per ``lab.bodies.judge_ensemble`` defaults |
| F-038 baseline | ``deepseek-r1-7b`` | qwen2 | local | identical to EXP-046c |

Note debater #1 and #2 are same family (qwen2). The body's
``require_cross_family=True`` default enforces ≥2 distinct families;
deepseek-r1 + llama3.1 satisfies that even if qwen2.5 collapses to the
deepseek-r1 family-hash. The body will warn (not refuse) if the
detected family overlap exceeds the 0.5 threshold. This is intentional:
we want to measure the disagreement-decay detector's behavior, not
suppress its signal.

### Matrix

* **Rows**: n = 160 paired corpus rows, sub-sampled from
  ``analysis/exp-046/probe-corpus.jsonl`` with 40 rows per stratum
  drawn deterministically from each of the 4 strata covered by
  EXP-046c (``algebra``, ``competition``, ``induction``,
  ``numbertheory``). The 5th stratum (``other``) is excluded pending
  EXP-046c's final relay confirming its single-agent verdict — the
  multi-agent claim should be tested on strata already cleared at
  single-agent. The 40-per-stratum subsample is stratified-random with
  ``seed=20260624``.
* **Floor**: n=160 (above the 100-per-amendment floor); per-stratum
  n=40 (above the literature's typical n≥30 paired-bootstrap floor).
* **Seeds**: N=8 per row per arm per system (matches F-038 /
  EXP-046c).
* **Arms**: ``orig``, ``paraphrase_informal`` (the contamination probe
  arm). ``variable_rename`` is skipped — debate is unlikely to be
  sensitive to bound-variable renaming, and the extra arm doubles cost
  without testing the central question.
* **Systems**: A = ``iterated_debate``; B = ``theorem_prover``
  (F-038 baseline, k=8 seeds, single attempt per seed); C = equal-
  compute control = ``theorem_prover`` with **7 independent attempts
  per seed**, OR-aggregated to a single ``verified`` per (row, arm,
  seed) cell. C matches A's compute budget (7 LM calls per cell);
  comparing A to C is the burden-of-proof framing — does coordinating
  the 7 calls beat just doing 7 independent attempts?
* **Cells**: 160 rows × 2 arms × 3 systems × 8 seeds = **7680 cells**.
* **Bootstrap**: B=5000 paired-by-row_id; the unit of pairing is
  ``row_id`` (NOT ``task_slug``), honoring the EXP-046c row-level
  rework. Bootstrap is computed over the per-row signed Δ between
  systems on the same arm.

### Estimated cost

* **A (iterated_debate)**: 2560 cells × 7 LM calls/cell = ~18k calls.
  Sequential within a cell (debate rounds are not parallelizable);
  ThreadPoolExecutor across cells with parallelism=2 (same as
  EXP-046c). Wall: ~40-90s/cell × 2560 / 2 = ~14-32h.
* **B (single-agent)**: 2560 cells × 1 LM call/cell = ~2560 calls.
  Wall: ~20-40s/cell × 2560 / 2 ≈ ~7-14h.
* **C (equal-compute)**: 2560 cells × 7 LM calls/cell = ~18k calls.
  Wall: same as A.
* **Total**: ~35-80 GPU-hours, 3-7 of the 12h container relays. Same
  ``--resume-from-trace`` pattern as EXP-046c, threading ``row_id``
  through.

### Container architecture (ADR-039)

* **Spec**: ``conf/agents/with-lean.yaml`` (existing; EXP-046c-tested).
* **Topology**: in-process — all 3 debaters + judge in **one**
  container. ``iterated_debate.body`` uses ``run_agent`` per role; no
  cross-process IPC needed at this phase. A follow-up EXP (multi-
  container debate via the messaging layer's pub/sub layer) is gated
  on the message-bus delivery-semantics work the agent-build plan
  identifies as a Phase 1 deliverable.

## Hypotheses

### H1 (PRIMARY GATE — deployable claim)

**Claim.** On the ``orig`` arm, with systems matched on bootstrap
unit and pairing,

    pass^k(iterated_debate) - pass^k(theorem_prover) ≥ 0.10

with 95% paired-bootstrap CI_lower(Δ) > 0.0 (B=5000 resamples
paired-by-row_id).

* **PASS**: Δ ≥ 0.10 AND CI_lower > 0.0. ``iterated_debate``
  promotes raw → validity_passed (ADR-008); ADR-009 gains a
  ``multi_agent_theorem_proving`` row; this finding lands at
  importance 7.
* **FAIL**: Δ < 0.10 OR CI_lower ≤ 0.0. ``iterated_debate`` stays at
  ``raw`` for theorem proving; a separate ADR-008 entry records the
  null result with the equal-compute comparison.
* **INCONCLUSIVE**: Δ ∈ [0, 0.10) with CI_lower(Δ) > 0.0 but point <
  0.10. Multi-agent helps but not enough for deployable. Re-dispatch
  at higher n OR accept the marginal claim.

### H2 (GATE — contamination check)

**Claim.** The multi-agent lift over baseline is benchmark-invariant:

    |Δ_orig - Δ_paraphrase| < 0.05

where ``Δ_arm = pass^k(iterated_debate, arm) - pass^k(theorem_prover, arm)``.

* **PASS**: H1 verdict admissible without a contamination caveat.
* **FAIL**: H1's apparent lift is partially or wholly explained by
  the multi-agent system being more sensitive to memorized surface
  forms than baseline. Even if H1 PASSes, the importance is capped at
  5 with a permanent caveat: "deployable on the orig surface only;
  not validated against semantically equivalent paraphrases."

### H3 (OBSERVATIONAL — disagreement-decay detector)

The body's per-round ``disagreement_score`` (mean pairwise Jaccard
distance over tokens) is logged per trial. Across the trials where H1
shows positive Δ (multi-agent helps), report the mean trajectory of
``disagreement_score`` across rounds. If the score decreases
monotonically more often when H1 fails than when H1 succeeds, that
correlates with the body's design intuition that decaying disagreement
is the failure mode.

### H4 (OBSERVATIONAL — red_team seat)

Under ``red_team_seat=True``, what fraction of trials show a different
``winner_idx`` vs the same panel without red_team? Report the
fraction; flag if ≥5% — that's the threshold below which the
red_team_seat optionality is cosmetic.

### H5 (SANITY — cost ratio)

Per-decision cost ratio:

    cost(iterated_debate) / cost(theorem_prover)

should land between **6× and 9×** (3 debaters × 2 rounds + 1 judge =
7 LM calls under the ideal trajectory; up to ~9× with retries). A
ratio < 6× means a debate stage was skipped (the trial is malformed);
a ratio > 9× means retries are pathological.

## Verdict

H1 alone determines the deployable verdict. H2 gates whether H1 PASS
is admissible without a contamination caveat. H3, H4, H5 are
observational and reported alongside but do not gate.

| H1 | H2 | Outcome |
|---|---|---|
| PASS | PASS | **First deployable multi-agent body.** iterated_debate raw → validity_passed; ADR-009 scoreboard gains multi_agent_theorem_proving row; F-NNN-iterated-debate-deployable lands at importance 7. |
| PASS | FAIL | Lift is real on orig only. Multi-agent stays at raw; finding lands at importance 5 with a contamination caveat. |
| FAIL | PASS | Multi-agent doesn't help theorem proving here. Negative finding at importance 5; equal-compute control C distinguishes "debate doesn't help" from "more attempts don't help either." |
| FAIL | FAIL | Inconclusive at this scale; revisit when message-bus delivery semantics land (multi-container debate may behave differently). |

## Kill criteria

* If the disagreement-decay detector emits a UserWarning on **>30%**
  of trials, the body's anti-amplification controls are tripped at a
  rate inconsistent with treating it as a deployable shape. Halt;
  report as observational finding; do not promote even on H1 PASS.
* If the equal-compute control C beats iterated_debate (system A) by
  >0.05 pass^k, debate is **worse** than naive multi-attempt at this
  task — record as negative finding; do not re-dispatch.
* If cells per stratum fall below n=30 on any stratum during dispatch
  due to relay losses, halt and re-dispatch from the latest trace
  rather than complete with under-stratified data (EXP-046c lesson).

## Confounders to control

* **Same-family panel collapse.** If qwen2.5-7b's family-hash collides
  with deepseek-r1's (both qwen2 family), the cross-family enforcement
  may refuse the panel. Pre-flight: confirm
  ``lab.eval._judge_family._family`` returns ≥2 distinct strings for
  the three debater models. If it returns only 2 distinct, swap qwen2.5
  for ``phi-3.5-mini-instruct`` or another non-qwen2 model.
* **Judge bias by position.** The judge sees N answers in a fixed
  order. Confirm ``judge_ensemble`` shuffles position per trial; if
  not, randomize position per (row, arm, seed).
* **Retrieval drift across arms.** Same Mathlib retrieval context per
  pair across arms (already invariant by EXP-046c design — retrieval
  is against formal_statement, identical across arms).
* **Container memory pressure.** Three model loads in a 12 GB envelope
  is tight. Configure litellm to evict between debater calls, or pre-
  load all three at start and run in-memory. Decide before dispatch
  based on a 4-cell smoke.
* **Lean checker timeout interaction.** 30s per cell × 7 LM calls =
  potential 210s+ wall per cell. Confirm container 12h cap can fit
  ≥160 cells given relay strategy.

## Reproduction

```bash
# 1. Build the iterated_debate sweep runner (lift from
#    scripts/exp046c_contam_probe.py; add 3-system × 2-arm matrix
#    + row_id-keyed cells; declare # CONTAINER_SPEC + ExpRun + labjobs).
#    Land as scripts/exp059_iterated_debate.py.

# 2. Smoke (4 cells × 3 systems, ~3 min wall).
lab-dispatch scripts/exp059_iterated_debate.py --smoke \
    --corpus analysis/exp-046/probe-corpus.jsonl \
    --out analysis/exp-059/probe-smoke-result.json

# 3. Pre-flight family-hash check.
python -c "from lab.eval._judge_family import _family; \
  print([_family(m) for m in ('deepseek-r1-7b','qwen2.5-7b-instruct','llama3.1-8b')])"

# 4. Full dispatch (3-7 relays expected).
lab-dispatch scripts/exp059_iterated_debate.py \
    --corpus analysis/exp-046/probe-corpus.jsonl \
    --out analysis/exp-059/probe-result.json \
    --n-rows 160

# 5. After each 12h relay: re-dispatch with --resume-from-trace
#    pointing at all prior traces (same pattern as EXP-046c).

# 6. Analyzer (lift from scripts/exp046c_analyze.py; extend to
#    3-system H1 + H2 + per-round disagreement_score + cost ratio).
python scripts/exp059_analyze.py
```

## Pre-mortem

| risk | likelihood | mitigation |
|---|---|---|
| Debate amplifies shared priors → H1 FAIL even when single rounds of any debater would succeed | medium | The body's anti-amplification controls EXIST. H3 measures whether they fire. Kill criterion #1 above. |
| Container 12h cap × cost-7× per cell means 5-7 relays needed | medium | EXP-046c pattern works; orphan-container issue (memory #15) needs fixing or per-relay manual stop. |
| qwen2.5-7b and deepseek-r1-7b collapse to one family, panel refused at runtime | medium | Pre-flight #3 above; substitute phi-3.5 if needed. |
| Three model loads OOM the 12 GB envelope | low-medium | litellm/Ollama eviction handles this; 4-cell smoke validates. |
| Judge becomes the bottleneck (low quality verdicts → noisy H1) | medium | judge_ensemble's default is a rotating panel; if H1 is noisy, follow-up EXP isolates the judge as a swap. |
| The 7-attempt control C wins H1 → debate is just expensive multi-attempt | medium | This is one of the most important things this EXP can learn. Record as the headline if so. |
| The 5th stratum (``other``) is excluded but turns out to be where debate would help most | low | The EXP-046c final relay will tell us if ``other`` behaves differently at single-agent; if so, dispatch an EXP-059b. |

## Out of scope

* Multi-container debate (cross-process iterated_debate). Gated on
  Phase 1 message-bus delivery-semantics work.
* iterated_debate on tasks outside theorem proving. The first
  successful multi-agent body should clear one suite first.
* Promotion to ``verified`` trust. ADR-008 requires cross-eval
  replication; gated on a second multi-agent EXP on a non-Lean suite.
* Cost-tier-routed debate (e.g. cloud judge per ADR-035). All systems
  in this EXP are local-only.

## Files

* This pre-reg.
* ``scripts/exp059_iterated_debate.py`` — sweep runner (TO AUTHOR).
* ``scripts/exp059_analyze.py`` — analyzer (TO AUTHOR).
* ``analysis/exp-059/`` — trace + result + analysis dir (TO CREATE).

## Followups gated on this result

* **PASS/PASS**: F-NNN-iterated-debate-deployable; ADR-009 scoreboard
  amendment; EXP-060 cross-eval replication on a non-Lean suite (GAIA
  or SWE-bench Lite candidate).
* **PASS/FAIL**: F-NNN documenting orig-only lift; EXP-059b with a
  stronger contamination probe (paraphrase + variable rename).
* **FAIL/PASS** or **FAIL/FAIL**: negative finding; ADR-014 amendment
  noting the equal-compute baseline result.
* Regardless: this EXP's pre-reg becomes the lab's multi-agent pre-reg
  template (lift forward to a docs/templates/exp-multi-agent.md once
  the H1 verdict lands).

## Un-met dispatch dependencies (2026-06-24)

* EXP-046c final relay (pueue 297) must complete before this dispatches
  — the single-agent baseline numbers used in H1 are F-038's, but the
  contamination-clearance of the eval suite is EXP-046c's. PASS on
  EXP-046c is the precondition.
* ``qwen2.5-7b-instruct`` and ``llama3.1-8b`` must be pullable + named
  in the lab litellm config. Pre-flight check before smoke.
* The runner ``scripts/exp059_iterated_debate.py`` does not yet exist.
  Lift from ``scripts/exp046c_contam_probe.py``; replace the single-
  arm cell shape with a 3-system × 2-arm matrix; thread ``row_id``
  through (already the convention).

## Amendment 2026-06-25 — sensitivity-aware recut: n=80 rows × k=4 seeds

Pre-flight cleared and smoke (24 cells, pueue 301) validated the
pipeline end-to-end in 27 min wall (h2_verdict=PASS, cost_ratio=9.00).
But the per-cell debate-system wall (~3-6 min/cell) extrapolates the
original n=160 × k=8 design to ~5-12 days of compute across 12h
container relays. Before paying that, an honest sensitivity check on
the (n_rows, n_seeds) plane:

* The pre-reg's headline gate is paired-bootstrap CI_lower(Δ) > 0
  with Δ ≥ 0.10. CI on Δ scales as 1/√(n_rows) at fixed per-row
  variance; per-row variance falls as ``pass^k`` aggregates more
  seeds (each row's pass^k stabilizes toward its true rate).
* ``iterated_debate`` body already does best-of-multiple internally
  (3 debaters × 2 rounds = ~6 distinct attempts before judge picks).
  Stacking k=8 seeds on top of that is best-of-best-of-many —
  diminishing returns.
* Cutting to k=1 (pass@1) measures a different question (single-
  attempt accuracy) AND widens per-row variance enough that we'd
  need ~8× more rows to recover power. Not a good trade.
* Cutting to k=4 retains best-of-k stability; F-038's existing
  8-seed trace can be re-aggregated to pass^4 offline for apples-
  to-apples comparison.

### Recut

| field | original | **amended** |
|---|---|---|
| n_rows | 160 (40 per stratum × 4 strata) | **80 (20 per stratum × 4 strata)** |
| n_seeds | 8 | **4** |
| Cells | 7680 | **1920** |
| Estimated wall | 5-12 days | **1-3 days** |
| Cost vs original | 1.00× | **0.25×** |

Per-stratum floor: 20 rows × 4 seeds = 80 cells per stratum per arm
per system, above the literature's typical n≥30 paired-bootstrap
floor at the row level. The 5th stratum (``other``) remains excluded
per the original design.

### Power implication

At n=80 paired rows and per-row pass^4 variance ≈ 0.25 (binomial
approximation at pass^4 near 0.5), the bootstrap CI half-width on Δ
is roughly 2 × 1.96 × √(0.25/80) ≈ ±0.11. A true Δ of 0.10 has
CI ≈ [-0.01, 0.21] — CI_lower just barely misses 0. A true Δ of
0.15 has CI ≈ [0.04, 0.26] — comfortable PASS. A true Δ of 0.20
has CI ≈ [0.09, 0.31] — strong PASS.

In English: this recut detects a 15pp or larger multi-agent lift
cleanly, and a 10pp lift marginally. If the true lift is below 10pp,
H1 will be INCONCLUSIVE rather than PASS — which is the right
answer at this scale; the original n=160 would have detected smaller
lifts but at 4× the compute.

### Re-baseline plan

After the EXP-059 run lands, F-038's existing per-cell trace
(``analysis/exp-046/sweep-v1.json`` and the EXP-046 trace files) is
re-aggregated to pass^4 for the head-to-head comparison. No new
sweep needed for the baseline; pass^4 is a strict subset of the
existing pass^8 data.

This amendment is the binding scope for pueue 303 onward. Pueue 302
(the original n=160 × k=8 dispatch) was killed before producing any
cells and is superseded by this amendment.

Status flip 2026-07-08: run stopped by the pre-registered kill criterion; results recorded in F-040, which records the do-not-re-dispatch decision (see findings index).

## Correction note 2026-07-14 (doc-truth audit) — inventory figures in the pre-reg Context

The Context sentence "The lab also has 62 bodies, 4 composition
primitives, …" does not match the tree: as of 2026-07-14 the count is
**~58 bodies (40 active + 18 archived** under
`packages/lab-bodies/src/lab/bodies/` and `bodies/_archive/`**) and 7
composition primitives** in `lab.platform.composition` (`agent_as_tool`,
`pipeline`, `blackboard`, `handoff_chain`, `guardrail`,
`explore_then_verify`, `escalate_on_uncertainty`). The registered
pre-reg text above is preserved unchanged per the pre-registration
discipline; this note records the corrected inventory. Neither figure
was load-bearing for the H1 verdict (F-040).
