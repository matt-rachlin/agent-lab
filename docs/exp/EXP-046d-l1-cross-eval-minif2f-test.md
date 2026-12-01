---
doc_id: exp-046d-l1-cross-eval-minif2f-test
title: 'EXP-046d: L1-CROSS-EVAL — does `deepseek-r1-7b + lean_check`
  (the F-038 measured shape) replicate its pass^k on the held-out
  miniF2F-test split? Cross-suite gate is the class-spanning anchor
  toward F-038 trust validity_passed → verified.'
zone: lab
kind: exp
status: active
owner: m
created: '2026-06-28'
last_updated: '2026-07-09'
last_verified: '2026-07-09'
tags:
- lab
- exp
- cross-eval
- held-out
- theorem-prover
- lean-4
- minif2f-test
- deepseek-r1-7b
- l1-deployable
- adr-004
- adr-008
- adr-009
- adr-029
- adr-035
- adr-039
- follow-up-of-exp-046
- follow-up-of-exp-046c
- supports-f-038
- pre-registered
- dispatch-gated
depends_on:
- kind: doc
  target: exp-046-theorem-prover-001
- kind: doc
  target: exp-046c-l1-contamination-probe
- kind: doc
  target: f-038-exp-046-l1-theorem-prover-ceiling
- kind: doc
  target: adr-029-lean-4-integration
- kind: doc
  target: adr-004-reliability-discipline
- kind: doc
  target: adr-008-result-trust-lifecycle
- kind: doc
  target: adr-009-scoreboard-objective
- kind: doc
  target: adr-035-open-source-cloud-driven-agents
- kind: doc
  target: adr-039-agent-containerization-invariant
- kind: code
  target: scripts/exp046_theorem_prover.py
- kind: code
  target: scripts/exp046_analyze.py
- kind: code
  target: conf/agents/with-lean.yaml
- kind: artifact
  target: analysis/exp-046/sweep-v1-analysis.json
- kind: artifact
  target: analysis/exp-046c/probe-result-analysis.md
---

# EXP-046d: L1-CROSS-EVAL on miniF2F-test (held-out)

Date created: 2026-06-28
Status: planned (DISPATCH-GATED — corpus manifest + runner not yet
written; see §Open items)
Pre-registered: this commit

## Background

F-038 (2026-06-22, amended 2026-06-24) measured `deepseek-r1-7b +
lean_check` (single-shot proof generation + Lean kernel verification,
retrieval over the Mathlib smoke index) on **miniF2F-valid** at
pass^k = 0.5504, CI = [0.4874, 0.6134], H1_PASS at the EXP-046
deployable gate. EXP-046c (2026-06-24) ran the paired orig/perturbed
contamination probe at n=400 paired rows × 8 seeds × 2 arms; |Δ| =
0.0000, CI = [0.0000, 0.0200], PASS. F-038 now sits at
`trust_level: validity_passed`, `importance: 7`.

The ADR-009 2026-06-25 amendment makes the remaining gap explicit:
F-038 clears 4 of 5 `math_correctness` Lean alt-path gates. The fifth
— `trust_level: verified` per ADR-008 — requires "an independent,
bounded attempt to refute it" including a **class-spanning anchor**.
The contamination probe (EXP-046c) was the perturbation-arm half of
that battery on the *same* corpus. **Cross-suite replication on the
held-out miniF2F-test split** is the class-spanning anchor half: it
asks whether the lab measurement transfers to a corpus the same model
weights have **not** been measured on, with the same shape.

EXP-046d **is the cross-eval half** of that battery. It is structurally
distinct from EXP-046c:

| dimension | EXP-046c | EXP-046d |
|---|---|---|
| corpus | miniF2F-valid (244 tasks) | miniF2F-test (held-out split) |
| design | paired orig/perturbed (same tasks, two arms) | independent samples (different tasks, single arm) |
| statistic | paired bootstrap on \|Δ pass^k\| | 2-sample CI on cross-suite Δ + independent gate on test arm |
| answers | "is the measurement an artifact of paraphrase memorization?" | "does the measurement transfer to held-out tasks of the same class?" |
| gate type | refutation by perturbation | refutation by class-spanning anchor |

A separate **EXP-046e** is the contamination-probe half on miniF2F-test
(paired orig/perturbed on the test split, mirroring EXP-046c's design).
EXP-046e is gated on EXP-046d PASS and is the final outstanding
refutation-battery component before F-038 can land at `verified`. The
two-EXP split keeps each pre-reg's question singular.

## Question

Does **`deepseek-r1-7b + lean_check` (the F-038 measured shape, no
theorem_prover body wrap)** on the **held-out miniF2F-test split**:

1. Clear the EXP-046 H1 deployable gate (pass^k ≥ 0.45, 95% bootstrap
   CI lower ≥ 0.35) on its own, AND
2. Land within cross-suite delta tolerance of F-038's
   miniF2F-valid result (pass^k_valid = 0.5504, CI = [0.487, 0.613]),
   such that the absolute cross-suite difference satisfies
   \|pass^k_test − pass^k_valid\| < 0.10 with the bootstrap CI_upper
   on \|Δ\| also < 0.10?

PASS on both is the class-spanning-anchor evidence ADR-008's `verified`
ladder rung requires. The EXP-046e contamination probe on test
(separate pre-reg) is the remaining battery component.

## Method

### Held fixed (mirrors F-038 line-by-line)

- **Model**: `deepseek-r1-7b` (litellm id
  `lab_completion://deepseek-r1-7b`), served via lab-litellm. Same
  weights hash as F-038 + EXP-046c. Layer 1 per ADR-035.
- **Tooling**: `lean_check` only (Lean 4.32.0-rc1 + Mathlib4 at the
  same SHA F-038 used: `3685731497f316bb1b3ecbfa8282eca31494b20b`).
  **No** `mathlib_retrieve` body call, **no** tactic-search loop.
  `arm-direct-lean-check` shape from the EXP-046 2026-06-19 amendment.

  > **CORRECTION 2026-07-11 (retrieval was never active).** The prior wording
  > claimed the Mathlib smoke index (3000 chunks, `Qwen/Qwen3-Embedding-0.6B`)
  > "supplies retrieval context to the single-shot prompt only — same as F-038."
  > On re-dispatch the container logged `retrieval failed: No module named
  > 'torch'; running without context`. **torch was never installed in the
  > `lab-experiment` image** (`containers/Containerfile.lab-experiment` pins
  > pyyaml/httpx/redis/pydantic/hydra/z3/sympy/… — no torch, no
  > sentence-transformers, none in its git history) and the container PYTHONPATH
  > has always pointed at the torch-less host `.venv` (commit `7ed8971`). The
  > embedder therefore could never load, so the single-shot proof runs with **no
  > retrieval context** — and F-038 + EXP-046c, running the same container, were
  > in the identical no-retrieval condition. The cross-suite comparison stays
  > apples-to-apples (both sides no-retrieval); F-038's finding doc is corrected
  > separately. See memory `feedback_exp046_container_no_torch_no_retrieval`.
- **Container spec**: `conf/agents/with-lean.yaml` (same spec F-038
  + EXP-046c used). Per ADR-039 the runner MUST declare
  `# CONTAINER_SPEC: conf/agents/with-lean.yaml`.
- **Prompt + decoding surface**: identical to F-038. temperature=0.6,
  max_tokens=4096, single-shot proof attempt per cell.
- **lean_check timeout**: 30s/call (matches F-038).

### Changed (the only varying axis)

- **Suite**: `minif2f-test-v0.1` (held-out test split of
  cat-searcher/minif2f-lean4, ~244 tasks per Zheng et al. 2022).
  Manifest at `docs/exp/_data/minif2f-test-v0.1.yaml` — TO BE
  VENDORED (see §Open items #1). Same vendor source + manifest shape
  as `minif2f-valid-v0.1.yaml`.

### Tier declaration (ADR-035 — REQUIRED)

| field | value |
|---|---|
| **primary_layer** | `local` (L1) |
| **rationale_for_not_L1** | n/a — primary_layer IS L1. EXP-046d is the cross-suite replication of F-038's L1 measurement. No promotion to L2. |
| **rationale_for_not_L2** | n/a |

### Models

| litellm_id | layer | role |
|---|---|---|
| `deepseek-r1-7b` | local | subject under test (proof generator) |

No cloud model is in scope. No paraphrase generator (the test split is
the corpus as vendored; no perturbation in this EXP — that's EXP-046e).

### Eval suite

- **Suite**: `minif2f-test-v0.1`. Manifest at
  `docs/exp/_data/minif2f-test-v0.1.yaml` (TO BE VENDORED — see
  §Open items #1). Source dataset: `cat-searcher/minif2f-lean4`,
  split `test`. Strata: competition, algebra, numbertheory,
  induction, other (same taxonomy as valid).
- **Floor check on the manifest**: post-vendoring, confirm task
  count ≥ 200 and that all 5 strata are present with n ≥ 5 each.
  Halt pre-dispatch if not.
- **Strata distribution check (logged, not gated)**: report the
  stratum counts for the vendored test split. F-038's valid split
  was 78 competition + 68 algebra + 59 numbertheory + 8 induction
  + 25 other; test typically has roughly the same shape but exact
  distribution may differ. Cross-suite delta is computed on the
  aggregate; per-stratum deltas are reported as secondary.

### Matrix

- **Tasks**: all tasks in the vendored test manifest (expected ~244).
- **Seeds**: 8 (matches F-038's `n_seeds=8` for apples-to-apples
  cross-suite comparison at the same k).
- **Cells**: ~244 × 8 = **~1952 cells** (final count depends on
  vendored manifest size).

### Estimated cost

- **GPU-hours**: ~10-14h on the 3080 Ti (deepseek-r1-7b at temp=0.6,
  max_tokens=4096, ~30-90s/cell wall, k=lean_check timeout-bound).
  Mirrors F-038's ~1898-cell sweep wall-clock; small bookkeeping
  difference only.
- **Cloud calls**: $0. No cloud model in loop.
- **Wall**: 10-16h sequential single-GPU; pueue-managed under labjobs.
  Plan for multi-restart per the F-038 implementation arc pattern.

## Hypothesis

H1 (independent test-split deployable gate) AND H2 (cross-suite delta
within 0.10 ceiling) jointly. See §Success / failure criteria for
the verdict-mechanics table.

### H1 — test-split deployable gate (independent gate, must PASS)

**Same gate language as EXP-046 H1, applied to the test split.**

```
pass^k(minif2f-test, k=8) ≥ 0.45  AND  95% bootstrap CI_lower ≥ 0.35
```

with B=5000 paired bootstrap resamples over the (task, seed) grid on
the test split. PASS demonstrates the L1 deployable claim is not
suite-specific to valid.

### H2 — cross-suite replication delta (must PASS for `verified` claim)

**Cross-suite absolute delta within tolerance:**

```
|pass^k(minif2f-test, k=8) − pass^k(minif2f-valid, k=8)| < 0.10
```

with 95% **2-sample** bootstrap CI on \|Δ\| (resample each suite's
(task, seed) grid independently, recompute Δ per resample, take the
95th percentile of the resampled \|Δ\| distribution) where CI_upper of
\|Δ\| is also < 0.10. F-038's miniF2F-valid result (pass^k = 0.5504,
CI = [0.487, 0.613]) is the fixed reference; the resampling on the
valid side reuses `analysis/exp-046/sweep-v1.json` (no re-dispatch
needed).

The 0.10 ceiling matches EXP-046c's H1 ceiling exactly. The 2026-06-17
contamination amendment chose 0.10 as the operational ceiling for
"transferred-or-not" claims; that ceiling generalizes naturally to
the cross-suite version of the same question.

## Success / failure criteria

H1 + H2 together gate F-038's promotion path. See the verdict-mechanics
table below for the four-outcome decision matrix.

### Verdict mechanics summary

| H1 | H2 | Combined verdict | F-038 consequence |
|---|---|---|---|
| PASS | PASS | **CROSS-EVAL PASS** | refutation-battery class-spanning anchor cleared; advance to EXP-046e (test-split contamination probe). If EXP-046e also PASSes, F-038 promotes `validity_passed` → **`verified`** (ADR-008). |
| PASS | FAIL | **REPLICATION FAIL** | test split clears the deployable gate on its own but the cross-suite delta is too wide; F-038's importance-7 claim is suite-specific. Stays at `validity_passed`. Open scoreboard amendment to scope the deployable claim to miniF2F-valid only. |
| FAIL | (any) | **DEPLOYABLE GATE FAIL on test** | the cross-suite measurement does not clear the bar even on its own. F-038 stays at `validity_passed`. Scoreboard `math_correctness` row's class-spanning-anchor leg is denied; verified-trust path closes for this model + shape on Lean theorem proving. Pivot to either a different model (L2 cloud per EXP-046b) or a different verifier surface. |
| INCONCLUSIVE on H1 (point ≥ 0.45 but CI_lower < 0.35) | (any) | **INCONCLUSIVE** | the cross-suite measurement is unstable; n=244 may be insufficient for narrow CI on a near-gate-floor measurement. Decision: accept the cap OR re-dispatch with k=16 to halve CI width. |

This is the only success/failure criterion. No secondary gates promote
or demote the verdict.

### Secondary observational reports (NOT gates)

These are recorded for diagnostic value but do not gate the H1 + H2 verdict:

- **Per-stratum cross-suite delta**: report
  `|pass^k(test, stratum) − pass^k(valid, stratum)|` for each of the
  5 strata (where both splits have n ≥ 5 in that stratum). F-038's
  per-stratum spread was 0.282–0.794 (2.8× across strata); cross-suite
  per-stratum stability is informative about whether the aggregate
  delta is driven by a single uneven stratum.
- **Per-seed dispersion**: report seed-level pass_rate on test (same
  table shape F-038 §H3 used on valid). Compare to F-038's 0.333–0.367
  range (range = 0.034). Substantially higher dispersion on test would
  be a flag.
- **Per-error-class breakdown** (accepted / rejected / timed_out
  share). Compare to F-038's 34.9 / 64.9 / 0.16 split. A large shift
  in timed_out share is an infra signal, not a model signal.
- **First-cell-success rate** (single-attempt at seed=0). Approximates
  pass^1; cheap diagnostic of the model's headline difficulty on the
  new corpus.

## Kill criteria

- **lean_check soft-degrade rate > 10%** (lean_unavailable +
  mathlib_unavailable) → halt; same infra-failure mode EXP-046b §Kill
  and EXP-046c §Kill listed. Fix, re-dispatch.
- **First 200 cells show pass_rate = 0.000** → the model collapsed
  entirely on the test split. Ship the partial result as evidence of
  catastrophic failure at importance 3; trigger the H1-FAIL path
  above. Do NOT continue burning cells.
- **Container start failure** (ADR-039 — runner refused by
  lab-dispatch because spec absent) → halt at lab-dispatch. Author
  the container-spec declaration, re-dispatch.
- **Manifest-vendoring failure**: if `docs/exp/_data/minif2f-test-v0.1.yaml`
  fails the §Eval suite floor check (n < 200 OR any stratum n < 5),
  halt pre-dispatch and re-vendor.
- **Mathlib SHA drift**: if `lab-litellm` reports a Mathlib4 SHA ≠
  `3685731497f316bb1b3ecbfa8282eca31494b20b`, halt — the cross-suite
  comparison is no longer apples-to-apples with F-038.
- **Model weights drift**: if lab-litellm reports a `deepseek-r1-7b`
  weights hash ≠ what F-038 measured, halt — the cross-suite anchor
  becomes a confounded model-vs-model + suite-vs-suite measurement.
- **Smoke**: 16-cell smoke (2 tasks × 8 seeds, stratum=algebra) returns
  non-null lean_check verdicts on every cell before the full sweep
  dispatches.

## Confounders to control

- **Model checkpoint drift**: pin the model weights hash in the runner;
  abort if `lab-litellm` reports a different hash than F-038 used.
  (Same control as EXP-046c.)
- **Mathlib smoke-index version**: pinned at the same SHA F-038 used.
  Re-embedding invalidates the cross-suite comparison.
- **Lean toolchain version**: pinned at Lean 4.32.0-rc1; Mathlib4 SHA
  `3685731497f316bb1b3ecbfa8282eca31494b20b`.
- **Retrieval-query identity**: retrieval is run against the **formal**
  statement (invariant by construction across suites); never against
  the informal statement. Verify in runner before dispatch.
- **Manifest-shape divergence**: test split's stratum distribution
  may differ from valid (typical: roughly similar, but exact counts
  differ). The aggregate cross-suite delta is what H2 tests; per-
  stratum deltas are diagnostic, not gates. Mass-weighting differences
  between splits do NOT invalidate the H2 test — both pass^k values
  are mass-weighted means over their own splits, and the question
  is whether the model performs within tolerance overall.
- **Vendor-source identity**: confirm
  `cat-searcher/minif2f-lean4` test split has not been re-edited
  between F-038's valid vendoring and this EXP's test vendoring.
  Pin the HF dataset SHA in the manifest's `source_dataset_sha`
  field per the manifest convention.
- **k-identity**: 8 seeds on both sides, single arm, single
  attempt per cell. No headcount asymmetry.

## Reproduction

```bash
# 1. Vendor the test-split manifest (NEW — see §Open items #1)
python scripts/vendor_minif2f_split.py \
  --split test \
  --out docs/exp/_data/minif2f-test-v0.1.yaml

# 2. Register the plan (this file)
lab exp register docs/exp/EXP-046d-l1-cross-eval-minif2f-test.md

# 3. Floor-check the manifest
python scripts/exp046d_manifest_check.py \
  --in docs/exp/_data/minif2f-test-v0.1.yaml \
  --min-tasks 200 --min-per-stratum 5

# 4. Smoke (16 cells)
lab-dispatch --bash scripts/exp046d_smoke.sh  # script TBD; see §Open items

# 5. Full dispatch (DISPATCH-GATED — runner TBD; see §Open items)
lab-dispatch --bash scripts/exp046d_dispatch.sh  # TBD

# 6. Analyze (independent gate H1 + cross-suite delta H2)
python scripts/exp046d_analyze.py \
  --test-sweep analysis/exp-046d/sweep-v1.json \
  --valid-sweep analysis/exp-046/sweep-v1.json \
  --out-json analysis/exp-046d/sweep-v1-analysis.json \
  --out-md analysis/exp-046d/sweep-v1.md

# 7. F-038 update (post-verdict edit, not a new finding):
#    - CROSS-EVAL PASS: queue EXP-046e (test-split contamination probe).
#      F-038 stays at validity_passed until EXP-046e also PASSes; then
#      trust validity_passed → verified.
#    - REPLICATION FAIL / DEPLOYABLE GATE FAIL: F-038 amendment scopes
#      the claim to miniF2F-valid only; ADR-009 math_correctness row
#      stays at validity_passed with the cross-suite caveat noted.
```

## Pre-mortem

It's 2026-07-12 and EXP-046d failed badly. Plausible reasons:

- **Risk**: miniF2F-test is materially harder than miniF2F-valid for
  this model (test typically draws more from IMO/AMC top-tier
  problems). H1 fails at pass^k ≈ 0.30, H2 trivially fails. The
  measurement is real ("L1 is suite-specific") but disappointing.
  **Mitigation**: report per-stratum and per-error-class breakdowns
  so the post-hoc narrative is "model collapses on competition
  stratum which is larger share of test," not just "test failed."
  This still informs the deployable claim accurately.
- **Risk**: miniF2F-test is contaminated more aggressively than valid
  (high-profile benchmark). pass^k_test comes in artificially HIGH
  (e.g., 0.75), H1 trivially PASSes but H2 fails on the upside —
  delta > 0.10 in the positive direction. **Mitigation**: this is
  exactly what EXP-046e (test-split contamination probe) is designed
  to catch. Report H2-fail-upside and explicitly defer the verdict
  until EXP-046e runs; do not collapse F-038 to FAIL on suspected
  contamination without measurement.
- **Risk**: ~10-14h sequential GPU exceeds the 12h container
  time_limit_sec in with-lean.yaml. **Mitigation**: ExpRun checkpoint
  + `--resume-from-trace` lets a second pueue task pick up where
  the first stopped. Same multi-restart pattern F-038's
  implementation arc describes. Track the orphan-container behavior
  (EXP-046c §Operational arc) — pueue kill ≠ container kill.
- **Risk**: vendored test manifest from `cat-searcher/minif2f-lean4`
  has subtly different metadata schema than the valid split (e.g.,
  different stratum labels or missing `informal_proof` field).
  **Mitigation**: §Open items #1 vendoring script normalizes to the
  same schema as `minif2f-valid-v0.1.yaml`; the manifest floor check
  rejects non-conforming output. The vendoring script lands BEFORE
  pre-reg dispatch.
- **Risk**: rotation drift in `deepseek-r1-7b` between F-038 (2026-06-22)
  and EXP-046d run. **Mitigation**: pin weights hash at runner level;
  refuse to dispatch if mismatch.

## Out of scope

- **Test-split contamination probe**: covered by EXP-046e (separate
  pre-reg, gated on EXP-046d PASS). Necessary for `verified` trust;
  intentionally split off to keep this EXP's question singular.
- **L2 cloud-tier replication**: covered by EXP-046b (separate
  pre-reg, currently parked-informational per F-038 trajectory A).
- **Phase-2 theorem_prover body cross-eval**: deferred to whenever
  the full body lands; will need its own cross-eval EXP at that point.
- **Other Lean suites** (ProofNet, putnam-bench, FIMO): out of scope
  for the verified-trust gate; the class-spanning-anchor requirement
  is satisfied by a single held-out split of the same family. Other
  suites would be follow-up generalization probes, not gates.
- **k > 8**: pre-reg holds k=8 for apples-to-apples with F-038. A k=16
  re-dispatch is reserved for the INCONCLUSIVE branch only.

## Followups gated on this result

- **CROSS-EVAL PASS (H1 + H2 both PASS)**:
  1. Scaffold **EXP-046e** (test-split contamination probe, mirror of
     EXP-046c on the test corpus). Pre-reg the n=400 paired
     orig/perturbed at row-level identity.
  2. On EXP-046e PASS: F-038 amendment lifts `validity_passed` →
     `verified`. Scoreboard `math_correctness` row from F-038
     occupies the deployable axis per ADR-009 amendment 2026-06-25.
  3. On EXP-046e FAIL: F-038 stays at `validity_passed`; scoreboard
     row carries a cross-suite-contamination caveat.
- **REPLICATION FAIL (H1 PASS, H2 FAIL with delta exceeding ceiling)**:
  1. F-038 amendment scopes the deployable claim to miniF2F-valid
     only. ADR-009 `math_correctness` row stays at `validity_passed`
     with the per-suite caveat.
  2. If delta is positive (test > valid by > 0.10) — likely
     contamination-driven — defer the F-038 demotion decision until
     EXP-046e provides the contamination measurement.
- **DEPLOYABLE GATE FAIL on test (H1 FAIL)**:
  1. F-038 amendment notes the cross-suite failure; deployable claim
     stays at miniF2F-valid only.
  2. Pivot decision: dispatch EXP-046b (L2 cloud-tier) per ADR-035
     promotion or accept the L1 ceiling is suite-specific.
- **INCONCLUSIVE on H1**: decision point — accept the cap OR
  re-dispatch with k=16 (doubles cell count to ~3904, ~20-28h wall).

## Open items (must clear before dispatch)

1. **Test-split manifest not yet vendored.** `docs/exp/_data/`
   currently contains `minif2f-v0.1.yaml` and `minif2f-valid-v0.1.yaml`
   only. EXP-046d requires `docs/exp/_data/minif2f-test-v0.1.yaml`
   vendored from `cat-searcher/minif2f-lean4` (HF) `split=test`,
   schema-matched to `minif2f-valid-v0.1.yaml`. Vendoring approach
   options (decide before dispatch):
   - **Option A**: write `scripts/vendor_minif2f_split.py` as a
     reusable HF→manifest tool; run with `--split test`. Lands the
     manifest + the tool in one commit. Preferred — the tool is
     also useful for future suite revisions.
   - **Option B**: a one-off script just for the test split. Lower
     overhead but doesn't generalize.
2. **Runner not yet written.** Structural template:
   `scripts/exp046_theorem_prover.py` (the F-038 driver). New file
   `scripts/exp046d_theorem_prover.py` MUST:
   - Declare `# CONTAINER_SPEC: conf/agents/with-lean.yaml` at the
     top per the ADR-039 invariant.
   - Wrap its cell loop in `lab.platform.exp_persistence.ExpRun(...)`
     with `record_cell(...)` per the 2026-06-20 ExpRun invariant
     (`# EXP_PERSISTENCE_EXEMPT` is NOT acceptable for a sweep this
     size — the F-038 5-dispatch implementation arc is the cautionary
     tale).
   - Wrap the dispatch in `lab.platform.labjobs.Job(...)` + a `bar`
     `update(...)` inside the cell loop per the labjobs lint.
   - Load manifest from `docs/exp/_data/minif2f-test-v0.1.yaml`
     (path is the only material parameter change from
     `exp046_theorem_prover.py`).
   - Reuse `_extract_proof_block`, `_assemble_for_lean`,
     `_call_model`, `_retrieve_mathlib_context`, `_build_prompt`,
     `_bootstrap_paired_ci` from `exp046_theorem_prover.py` so the
     proof-attempt-and-verify cell shape is byte-identical to F-038's
     measurement. **Reasonable alternative**: parameterize
     `exp046_theorem_prover.py` with a `--suite-manifest` arg and
     dispatch the same script with the test manifest. Either approach
     is acceptable; the parameterized form is preferred for symmetry
     with F-038's measurement.
   - Emit to `analysis/exp-046d/sweep-v1.json` with per-cell
     (task_slug, seed, stratum) records.
3. **Manifest floor-check script** `scripts/exp046d_manifest_check.py`
   — small validator: parses the yaml, asserts task count ≥ 200, all
   5 strata present with n ≥ 5 each. Lands with the runner.
4. **Analyzer**: `scripts/exp046d_analyze.py` (NEW) implements the
   independent-gate H1 (test-only bootstrap) + cross-suite delta H2
   (2-sample bootstrap on |Δ|, reading the valid-side cell data from
   `analysis/exp-046/sweep-v1.json` without re-dispatch). The
   2-sample bootstrap is different from EXP-046c's paired-bootstrap;
   reuse of `_bootstrap_paired_ci` is NOT appropriate. Author a new
   `_bootstrap_twosample_ci_delta` helper.
5. **Smoke + dispatch scripts**: `scripts/exp046d_smoke.sh` (16-cell)
   and `scripts/exp046d_dispatch.sh` (full sweep) wrap the runner
   under lab-dispatch. Both TBD.
6. **EXP-046e pre-reg scaffold**: not blocking EXP-046d dispatch,
   but author the EXP-046e doc before EXP-046d's verdict so the
   follow-up is queued. Mirror EXP-046c §Method changing only the
   corpus (test instead of valid).
7. **F-038 promotion-path line edit**: F-038 §Caveats currently says
   "`verified` trust would additionally require cross-eval
   replication on a second Lean suite". Post-EXP-046e PASS, that
   line lifts to an amendment noting both 046d + 046e cleared. Not
   blocking dispatch; queue as a post-verdict edit.

## Files

- `scripts/exp046d_theorem_prover.py` — TBD, the runner (§Open
  items #2). Alternatively, parameterize the F-038 driver with a
  `--suite-manifest` arg.
- `scripts/vendor_minif2f_split.py` — TBD, vendor a HF split to a
  manifest YAML matching the `minif2f-valid-v0.1` schema (§Open
  items #1).
- `scripts/exp046d_manifest_check.py` — TBD, manifest floor-check
  (§Open items #3).
- `scripts/exp046d_analyze.py` — TBD, the analyzer with independent
  H1 + 2-sample H2 (§Open items #4).
- `docs/exp/_data/minif2f-test-v0.1.yaml` — TO BE VENDORED
  (§Open items #1).
- `analysis/exp-046d/` — post-run analysis dir; will contain
  `sweep-v1.json`, `sweep-v1-analysis.json`, `sweep-v1.md`.
- `conf/agents/with-lean.yaml` — container spec (already landed; the
  runner declares this).

## Amendments

### 2026-07-08 — dataset-build note (Open items #1 cleared)

The test-split manifest `docs/exp/_data/minif2f-test-v0.1.yaml` is
vendored and floor-checked. Details of the build:

- **Source dataset**: `cat-searcher/minif2f-lean4` (Hugging Face),
  `split=test`.
- **Dataset revision (pinned)**:
  `70a1249ce240667f6bcdd1ccd62f847f0e065d57` (HF repo commit,
  `lastModified` 2024-03-19). The pre-reg did not pin a specific
  `source_dataset_sha`; this is the revision on `main` at build time
  and is the value future re-vendoring must reproduce. (The manifest
  YAML itself carries no `source_dataset_sha` field — neither does
  the F-038 `minif2f-valid-v0.1.yaml` — so the pin is recorded here
  rather than in the manifest, to keep the runner-loaded schema
  byte-identical to the valid manifest. A future manifest-convention
  amendment could add the field to both.)
- **Build tool**: `scripts/vendor_minif2f_split.py --split test`
  (`_build_task` schema-matched to `minif2f-valid-v0.1.yaml`).
- **Verification**: regenerated the manifest from the HF dataset at
  the pinned revision and diffed against the committed
  `minif2f-test-v0.1.yaml` — **byte-identical**, confirming the
  committed manifest is a faithful vendor of the real dataset (not a
  placeholder).
- **Task count**: 244 tasks.
- **Strata**: `competition=80, algebra=70, numbertheory=60, other=26,
  induction=8` — all 5 strata present, each n ≥ 5, total ≥ 200.
  §Eval-suite floor check PASS.
- **Manifest floor-check**:
  `python scripts/exp046d_manifest_check.py --in
  docs/exp/_data/minif2f-test-v0.1.yaml --min-tasks 200
  --min-per-stratum 5` →
  `PASS: minif2f-test-v0.1.yaml n=244 strata={'algebra': 70, 'other':
  26, 'competition': 80, 'numbertheory': 60, 'induction': 8}` (exit 0).

Remaining §Open-items before dispatch are unchanged (runner
parameterization via `--suite-manifest`, smoke/dispatch wrappers,
EXP-046e scaffold). Container + Lean prerequisites verified present at
build time: `conf/agents/with-lean.yaml` exists; image
`localhost/lab-experiment:0.5` built (id `b554e33b388a`, matches
`conf/lab-experiment-image.sha`); Lean toolchain `v4.32.0-rc1` at
`/home/user/.elan`; Mathlib4 oleans at `/data/lab/datasets/mathlib4`
HEAD `3685731497f316bb1b3ecbfa8282eca31494b20b` (matches the F-038
pin). Live Mathlib/weights-hash drift checks (via `lab-litellm`) are
runtime kill-criteria, not verified in this CPU-only build pass.

## Results

### 2026-07-09 — CROSS-EVAL RESULT: DEPLOYABLE_GATE_FAIL_ON_TEST

Full sweep complete. Verdict read mechanically from the trace
`verified` field (Lean-kernel deterministic; no judge in loop).

**Run of record**

| field | value |
|---|---|
| ExpRun run_id | `8ed13595f9bb` |
| trace | `analysis/exp-046d/trace-8ed13595f9bb.jsonl` (1952 cell records) |
| checkpoint | `analysis/exp-046d/checkpoint-8ed13595f9bb.json` (`_reason: run_end`) |
| sweep json | `analysis/exp-046d/sweep-v1.json` |
| analysis | `analysis/exp-046d/sweep-v1-analysis.json` + `sweep-v1.md` |
| per-cell | `analysis/exp-046d/per-cell.csv` |
| pueue task | 62 (Success) |
| dispatch | `exp046_theorem_prover.py --suite-manifest docs/exp/_data/minif2f-test-v0.1.yaml` (parameterized F-038 driver → byte-identical measurement shape) |
| dispatch commit | `2de7b79` |
| wall | 41708 s (≈11.59 h), parallelism=2 |
| cells | 1952 (244 tasks × 8 seeds); 496 verified (25.41%) |
| cost | $0 cloud (local `deepseek-r1-7b`); GPU wall ≈11.6 h |
| MLflow | no `EXP-046d` experiment in local `mlruns/` store (operational gap per F-032); trace + checkpoint are the source of record |

**H1 — test-split independent deployable gate** — **FAIL**

| metric | value | gate |
|---|---|---|
| pass^k(test, k=8) | **0.4016** | ≥ 0.45 → **miss** |
| 95% bootstrap CI (B=5000) | [0.3443, 0.4631] | CI_lower ≥ 0.35 → **miss** (0.3443 < 0.35) |

Both legs of the conjunctive gate miss. Independently reproduced from
the raw trace `verified` field: point 0.4016, CI [0.3443, 0.4631] —
identical to the analyzer. H1_FAIL.

**H2 — cross-suite replication delta** — **FAIL**

| metric | value | gate |
|---|---|---|
| pass^k(test) | 0.4016 | — |
| pass^k(valid, F-038 recomputed) | 0.5504 [0.4874, 0.6134] | fixed reference |
| \|Δ\| (point) | **0.1488** | < 0.10 → **exceeds** |
| 95% 2-sample CI on \|Δ\| | [0.0581, 0.2399] | CI_upper < 0.10 → **exceeds** |

Delta direction is **negative** (test < valid): the held-out split is
materially harder for this model, NOT contaminated-upward. The
pre-mortem "test is materially harder" risk realized; the
contamination-upside branch (which would have deferred to EXP-046e)
does **not** apply.

**Combined verdict: DEPLOYABLE_GATE_FAIL_ON_TEST.** Per the §Verdict
mechanics table (H1 FAIL → any H2): the cross-suite measurement does
not clear the deployable bar even on its own. F-038 stays at
`validity_passed`; the ADR-009 `math_correctness` class-spanning-anchor
leg is **denied**; the `verified`-trust path for this model + shape on
Lean theorem proving **closes**. Deployable claim scopes to
miniF2F-valid only.

**Per-stratum cross-suite delta (secondary, not a gate)**

| stratum | n_test | n_valid | pass^k_test | pass^k_valid | \|Δ\| |
|---|---|---|---|---|---|
| algebra | 70 | 68 | 0.6429 | 0.7941 | 0.1513 |
| competition | 80 | 78 | 0.2000 | 0.2821 | 0.0821 |
| induction | 8 | 8 | 0.2500 | 0.3750 | 0.1250 |
| numbertheory | 60 | 59 | 0.4833 | 0.5763 | 0.0929 |
| other | 26 | 25 | 0.2308 | 0.7200 | **0.4892** |

Uniform downward shift across every stratum. The `other` stratum is the
single largest driver (0.72 → 0.23, Δ 0.489) — but even excluding it,
the aggregate still fails: the four remaining strata all drop and the
largest test stratum (competition, 80 tasks) sits at 0.20.

**Per-seed dispersion (test, secondary)** — pass_rate 0.2336–0.2664,
range 0.0328. Comparable to F-038's valid range (0.034): the model is
**stably** worse on test, not noisy. This strengthens the FAIL — the
gap is not a seed-variance artifact.

**Status breakdown (test)** — accepted 496, rejected 1452, timed_out 3,
model_error 1. lean_check soft-degrade = (3+1)/1952 = 0.2%, far under
the 10% kill line. No infra confound; the FAIL is a model-capability
signal.

**F-038 disposition (executed by main-session trust-curator, NOT here):**

1. F-038 stays at `trust_level: validity_passed` — **no** promotion to
   `verified`.
2. Amend F-038 to scope the importance-7 deployable claim to
   **miniF2F-valid only**; note the cross-suite failure (pass^k drops
   0.5504 → 0.4016 on the held-out test split; \|Δ\| = 0.149, CI_upper
   0.240; H1 also fails on its own).
3. ADR-009 `math_correctness` row: class-spanning-anchor leg denied;
   carries the cross-suite caveat.
4. EXP-046e (test-split contamination probe) was gated on 046d PASS and
   is now **moot for the verified path** — the delta is negative
   (harder split), so there is no contamination-upside to probe.
5. Pivot decision (per §Followups DEPLOYABLE GATE FAIL branch): dispatch
   EXP-046b (L2 cloud-tier) per ADR-035 promotion, OR accept the L1
   ceiling is suite-specific to miniF2F-valid.
