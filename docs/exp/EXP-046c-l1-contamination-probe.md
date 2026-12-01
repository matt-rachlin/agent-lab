---
doc_id: exp-046c-l1-contamination-probe
title: 'EXP-046c: L1-CONTAMINATION-PROBE — does `deepseek-r1-7b + lean_check`
  (the F-038 measured shape) hold its pass^k on perturbed miniF2F-valid twins
  within an absolute Δ < 0.10? Probe unlocks F-038 importance 5 → 7.'
zone: lab
kind: exp
status: complete
owner: m
created: '2026-06-22'
last_updated: '2026-07-10'
last_verified: '2026-06-22'
tags:
- lab
- exp
- contamination-probe
- theorem-prover
- lean-4
- minif2f
- deepseek-r1-7b
- l1-deployable
- adr-004
- adr-029
- adr-039
- adr-035
- follow-up-of-exp-046
- supports-f-038
- pre-registered
- dispatch-gated
depends_on:
- kind: doc
  target: exp-046-theorem-prover-001
- kind: doc
  target: f-038-exp-046-l1-theorem-prover-ceiling
- kind: doc
  target: adr-029-lean-4-integration
- kind: doc
  target: adr-004-reliability-discipline
- kind: doc
  target: adr-039-agent-containerization-invariant
- kind: doc
  target: adr-008-result-trust-lifecycle
- kind: doc
  target: adr-035-open-source-cloud-driven-agents
- kind: doc
  target: adr-009-scoreboard-objective
- kind: code
  target: scripts/minif2f_perturbed_twin.py
- kind: code
  target: scripts/exp046_theorem_prover.py
- kind: code
  target: scripts/exp046_analyze.py
- kind: code
  target: docs/exp/_data/minif2f-valid-v0.1.yaml
- kind: code
  target: conf/agents/with-lean.yaml
- kind: artifact
  target: analysis/exp-046/sweep-v1-analysis.json
---

# EXP-046c: L1-CONTAMINATION-PROBE

Date created: 2026-06-22
Status: complete
Pre-registered: this commit

## Background

F-038 (2026-06-22) reported **`deepseek-r1-7b + lean_check` (single-shot
proof generation + Lean kernel verification, retrieval over the Mathlib
smoke index) on miniF2F-valid** at pass^k = 0.5504, CI = [0.4874,
0.6134], H1_PASS at the EXP-046 deployable gate. The finding is capped
at **importance 5** by the 2026-06-17 contamination amendment: paired
orig/perturbed probe at n ≥ 100 stratified is required before any
EXP/Finding touching a possibly-contaminated eval suite can ground a
claim at importance ≥ 6. miniF2F-valid is famously contaminated in
frontier training mixes (and `deepseek-r1-7b`'s training mix
distribution is undisclosed — pretrain inclusion of miniF2F can be
neither confirmed nor refuted from outside).

EXP-046 declared H5 as the contamination probe on `arm-theorem-prover`
(the full Phase-2 body: `lean_check` + `mathlib_retrieve` + tactic-
search inner loop). The Phase-2 body was never built — F-038 measured
the simpler `arm-direct-lean-check` shape instead. Running EXP-046 H5
as-written would probe a different shape than F-038 measured.

**EXP-046c probes the exact F-038 shape.** It is the contamination
amendment owed for F-038 specifically. EXP-046 H5 remains the
contamination gate for the eventual full-body experiment, whenever
that lands.

## Question

Does **`deepseek-r1-7b + lean_check` (the F-038 measured shape, no
theorem_prover body wrap)** on a paired orig/perturbed twin of
miniF2F-valid show **|pass^k_orig − pass^k_perturbed| < 0.10 absolute**
at k=8, with 95% paired-bootstrap CI on the delta excluding magnitudes
larger than 0.10?

If yes: F-038 promotes raw → validity_passed (ADR-008), importance 5 →
7, contamination caveat lifts. If no: F-038 carries a memorization
caveat permanently; importance stays at 5.

## Method

### Held fixed (mirrors F-038 line-by-line)

- **Model**: `deepseek-r1-7b` (litellm id `lab_completion://deepseek-r1-7b`),
  served via lab-litellm. Layer 1 per ADR-035.
- **Tooling**: `lean_check` only (Lean 4.32.0-rc1 + Mathlib4 at
  the same SHA F-038 used: `3685731497f316bb1b3ecbfa8282eca31494b20b`).
  **No** `mathlib_retrieve` body call, **no** tactic-search loop. The
  Mathlib smoke index (3000 chunks at `~/db/kb/mathlib4-smoke`, embedder
  `Qwen/Qwen3-Embedding-0.6B`) is used to supply retrieval context to
  the single-shot prompt **only** — same as F-038. This is the
  `arm-direct-lean-check` shape from the EXP-046 2026-06-19 amendment.
- **Container spec**: `conf/agents/with-lean.yaml` (the same spec
  EXP-046's main sweep used). Per ADR-039 §invariant the runner MUST
  declare `# CONTAINER_SPEC: conf/agents/with-lean.yaml`.
- **Prompt + decoding surface**: identical to F-038. temperature=0.6,
  max_tokens=4096, single-shot proof attempt per cell.
- **lean_check timeout**: 30s/call (matches F-038's measured
  timed_out rate of 0.16%).

### Tier declaration (ADR-035 — REQUIRED)

| field | value |
|---|---|
| **primary_layer** | `local` (L1) |
| **rationale_for_not_L1** | n/a — primary_layer IS L1. EXP-046c is the contamination probe for the L1 measurement F-038 reported. No promotion. |
| **rationale_for_not_L2** | n/a |

### Models

| litellm_id | layer | role |
|---|---|---|
| `deepseek-r1-7b` | local | subject under test (proof generator) |
| `kimi-k2.6-cloud` | cloud | paraphrase generator for `paraphrase_informal` perturbation (offline corpus build only — NOT a runtime arm) |

The kimi paraphrase is an **offline corpus-build step** run by
`scripts/minif2f_perturbed_twin.py` and persisted to
`analysis/exp-046/probe-corpus.jsonl`. The probe runner reads that
file; kimi is not in the runtime loop.

### Eval suite

- **Suite**: `minif2f-valid-v0.1` (244 tasks, 5 strata; same as F-038).
  Manifest at `docs/exp/_data/minif2f-valid-v0.1.yaml`.
- **Corpus**: paired orig/perturbed JSONL emitted by
  `scripts/minif2f_perturbed_twin.py` to
  `analysis/exp-046/probe-corpus.jsonl`. Perturbations:
  `variable_rename` (Lean-side bound-variable rename; the proof must
  still close because Lean doesn't care about variable identity) +
  `paraphrase_informal` (LLM paraphrase of the natural-language
  statement; formal statement and proof unchanged).

### Matrix

- **Pairs**: n = 400 paired (orig, perturbed) **corpus rows** stratified
  by the miniF2F-valid manifest categories. Target strata distribution:
  competition=130, algebra=115, numbertheory=100, induction=15,
  other=40 (proportional to the 244-task base of 78/68/59/8/26
  scaled to 400, with the small "other" + "induction" strata padded
  via sampling with replacement of the underlying slug + a FRESH
  paraphrase per repeat, so each row is a distinct (slug,
  paraphrase-variant) pair).
- **Identity**: the unit of paired comparison is the **corpus row**,
  identified by `row_id = f"row{idx:04d}"` (zero-padded by corpus
  position), NOT by `task_slug`. The 2026-06-22 amendment makes this
  explicit because the corpus has 170 unique slugs padded to 400 rows;
  a slug-keyed aggregator would collapse paraphrase variants and
  effectively reduce n from 400 to 170. Runner + analyzer both key
  off `row_id`; legacy traces lacking `row_id` are rejected by the
  resume path. See the 2026-06-22 daily log for the audit that surfaced
  this.
- **Floor**: n ≥ 100 stratified per the 2026-06-17 amendment. The
  target n=400 is the amendment's "ideal" recommendation; the run is
  not aborted at n ∈ [100, 400) but the verdict's CI widens.
- **Seeds**: 8 (matches F-038's `n_seeds=8` for apples-to-apples
  paired comparison).
- **Cells**: 400 pairs × 2 arms (orig, perturbed) × 8 seeds = **6400
  cells**.

### Estimated cost

- **GPU-hours**: ~6-10h on the 3080 Ti (deepseek-r1-7b at temp=0.6,
  max_tokens=4096, ~30-90s/cell wall, k=lean_check timeout-bound).
  Cells split across orig + perturbed × 8 seeds.
- **Cloud calls (corpus-build only)**: ~$1-2 for kimi paraphrases of
  400 statements, one-shot, persisted to JSONL.
- **Wall**: 8-14h sequential single-GPU; pueue-managed under labjobs.

## Hypothesis (ADR-004 reliability discipline)

- **H1 (contamination floor — only hypothesis)**: the absolute
  difference of pass^k between orig and perturbed arms is below 0.10:

  ```
  |pass^k(orig, k=8) − pass^k(perturbed, k=8)| < 0.10
  ```

  with 95% paired-bootstrap CI on the **delta** (not on each arm
  separately) where CI_upper of |Δ| is also < 0.10. B=5000 bootstrap
  resamples over the (task, seed) paired grid.

  **PASS verdict**: F-038 promotes raw → `validity_passed` per ADR-008,
  importance 5 → 7, contamination caveat lifts from F-038 §Caveats.

  **FAIL verdict (|Δ| ≥ 0.10 OR CI_upper ≥ 0.10)**: memorization
  signal confirmed. F-038 stays at importance 5 with the contamination
  caveat permanent. The scoreboard `math_correctness` tier row sourced
  from F-038 converts to `informational_memorization` per the ADR-009
  amendment's contamination cadence rule.

  **INCONCLUSIVE verdict (point estimate < 0.10 but CI_upper ≥ 0.10)**:
  n was insufficient; either re-dispatch at n=600+ or accept F-038
  permanently at importance 5.

### Secondary observational reports (NOT gates)

These are recorded for diagnostic value but do not gate H1:

- **Per-stratum delta**: report `|pass^k(orig) − pass^k(perturbed)|`
  per stratum (competition, algebra, numbertheory, induction, other).
  Reveals whether a single stratum drives the aggregate delta.
- **Per-perturbation-type delta**: report variable_rename Δ separately
  from paraphrase_informal Δ. Variable-rename is the more diagnostic
  of the two (variable names are surface-level memorization signal;
  informal paraphrase preserves more semantic content).
- **Per-seed dispersion** on the delta. F-038 showed dispersion of
  0.034 across seeds; if the perturbed arm shows materially higher
  per-seed dispersion, that's a separate signal worth noting.

### Contamination probe self-reference

This EXP **is** the contamination probe owed by F-038 under the
2026-06-17 amendment. The amendment is satisfied by completing this
EXP at PASS or FAIL; no additional contamination probe is owed for
F-038. (A separate probe is owed for the eventual Phase-2 full-body
result — that probe is EXP-046 H5.)

## Success / failure criteria

H1 is the only gate. PASS / FAIL / INCONCLUSIVE verdicts are defined
under §Hypothesis above. Verdict mechanics summary:

| verdict | rule | F-038 consequence |
|---|---|---|
| **PASS** | \|Δ\| < 0.10 AND 95% paired-bootstrap CI_upper(\|Δ\|) < 0.10 | trust raw → validity_passed; importance 5 → 7 |
| **FAIL** | \|Δ\| ≥ 0.10 OR CI_upper(\|Δ\|) ≥ 0.10 with point ≥ 0.10 | contamination caveat permanent; importance stays 5 |
| **INCONCLUSIVE** | point < 0.10 but CI_upper ≥ 0.10 | n insufficient; re-dispatch at n≥600 OR accept the cap |

This is the only success/failure criterion this EXP defines. No secondary
gates promote or demote the verdict.

## Kill criteria

- **lean_check soft-degrade rate > 10%** (lean_unavailable +
  mathlib_unavailable) on either arm → halt; the same infra-failure
  mode that EXP-046b §Kill listed. Fix, re-dispatch.
- **First 200 cells per arm show pass_rate = 0.000** → the probe
  cannot detect a contamination delta when both arms are at-floor.
  Ship the partial result as evidence of "probe shape is sound but
  the perturbed arm collapsed model performance entirely" at
  importance 3.
- **Container start failure** (ADR-039 invariant — runner refused
  by lab-dispatch because spec absent) → halt at lab-dispatch.
  Author the container-spec declaration in the runner, re-dispatch.
- **Corpus shape error**: if `analysis/exp-046/probe-corpus.jsonl`
  contains < 400 lines OR < 100 lines per stratum, halt; corpus
  generator needs re-run with adjusted strata params.
- **Smoke**: 16-cell smoke (2 pairs × 1 stratum × 8 seeds) returns
  non-null lean_check verdicts on every cell before the full sweep
  dispatches.

## Confounders to control

- **Per-task variable identity**: variable_rename perturbations must
  preserve the Lean type signature. Validated offline in
  `scripts/minif2f_perturbed_twin.py` — every emitted perturbed
  statement is `lean_check`-compiled against the trivial `by sorry`
  proof to confirm it parses.
- **Paraphrase noise**: the kimi paraphrase generator can drift the
  informal statement away from the formal one. Mitigation: the
  formal statement is the ground truth that `lean_check` scores
  against; informal drift affects the prompt but does not change
  the rubric.
- **Seed identity across arms**: cell (task_i, seed_j) on orig must
  use the same seed as (task_i, seed_j) on perturbed for the paired
  bootstrap to be valid. ExpRun's checkpoint state guarantees this.
- **Retrieval index version**: Mathlib smoke index pinned at the
  same SHA as F-038's run. Re-embedding to a new index invalidates
  this probe's apples-to-apples comparison.
- **Lean toolchain version**: pinned at Lean 4.32.0-rc1 (matches
  with-lean.yaml's PATH ordering); Mathlib4 SHA pinned to
  `3685731497f316bb1b3ecbfa8282eca31494b20b`.
- **Driver model checkpoint**: `deepseek-r1-7b` weights pinned at
  the same hash F-038 measured. Re-quantization invalidates the
  apples-to-apples claim.

## Reproduction

```bash
# 1. Register the plan (this file)
lab exp register docs/exp/EXP-046c-l1-contamination-probe.md

# 2. Build the probe corpus (if not already at
#    analysis/exp-046/probe-corpus.jsonl from EXP-046 dispatch dep #6)
python scripts/minif2f_perturbed_twin.py --n 400 --stratified \
  --topics competition,algebra,numbertheory,induction,other \
  --out analysis/exp-046/probe-corpus.jsonl

# 3. Smoke (16 cells)
lab-dispatch --bash /tmp/exp046c-smoke.sh    # script TBD; see §Open items

# 4. Full dispatch (DISPATCH-GATED — runner TBD; see §Open items)
lab-dispatch --bash /tmp/exp046c-dispatch.sh  # TBD

# 5. Analyze with paired bootstrap on the delta
python scripts/exp046_analyze.py \
  --in-json analysis/exp-046c/sweep-v1.json \
  --paired-orig-perturbed \
  --out-json analysis/exp-046c/sweep-v1-analysis.json \
  --out-md analysis/exp-046c/sweep-v1.md

# 6. F-038 update (post-verdict edit, not a new finding):
#    - PASS: trust_level raw → validity_passed; importance 5 → 7;
#      contamination caveat lifts.
#    - FAIL: contamination caveat made permanent; importance stays 5.
```

## Pre-mortem

It's 2026-07-01 and EXP-046c failed badly. Plausible reasons:

- **Risk**: variable_rename perturbations don't actually break model
  performance (the model isn't surface-memorizing variable names; it's
  pattern-matching deeper). H1 looks like trivial PASS at |Δ| ~ 0.01,
  but the probe is uninformative. **Mitigation**: per-perturbation
  delta breakdown (variable_rename vs paraphrase_informal separately)
  reported in §Secondary; if both show ~0 delta we report "probe is
  weak rather than no contamination."
- **Risk**: paraphrase_informal silently corrupts the natural-language
  prompt enough to confuse the model on the underlying claim;
  perturbed arm collapses far below orig, |Δ| > 0.10, but the
  signal is "paraphrase broke the prompt," not "memorization."
  **Mitigation**: the paraphrase generator (kimi-k2.6 offline) is
  prompted with a strict "preserve mathematical content, change only
  surface" instruction; spot-check 20 random paraphrases pre-dispatch.
- **Risk**: 6400 cells × ~30-90s/cell exceeds the 12h container
  time_limit_sec in with-lean.yaml. **Mitigation**: ExpRun checkpoint
  + `--resume-from-trace` lets a second pueue task pick up where the
  first stopped; same multi-restart pattern F-038's implementation arc
  describes.
- **Risk**: Mathlib smoke-index retrieval is sensitive to the
  paraphrased query (paraphrase changes which Mathlib chunks rank
  top-6 for retrieval); a confound between "paraphrase changed the
  model's input" and "paraphrase changed the retrieved context."
  **Mitigation**: retrieval is run against the **formal** statement
  in both arms (formal is invariant by construction), not against
  the informal/paraphrased statement. Verify in the runner before
  dispatch.
- **Risk**: deepseek-r1-7b checkpoint drift between F-038's run
  (2026-06-19/22) and EXP-046c's run. **Mitigation**: pin the model
  weights hash in the runner; abort if `lab-litellm` reports a
  different weights hash than F-038 used.

## Out of scope

- L2 cloud-tier contamination probe (separate EXP, gated on EXP-046b
  dispatch if/when it runs).
- Phase-2 theorem_prover body contamination (covered by EXP-046 H5
  whenever the body lands).
- Test-split (miniF2F-test) — F-038 explicitly scoped to valid.
- Cross-corpus generalization probes (e.g., ProofNet, putnam-bench).

## Followups gated on this result

- **H1 PASS**: F-038 amendment lifts contamination caveat, promotes
  trust raw → validity_passed per ADR-008, importance 5 → 7;
  scoreboard `math_correctness` row from F-038 promotes to verified.
- **H1 FAIL (|Δ| ≥ 0.10)**: F-038 amendment makes contamination
  caveat permanent at importance 5; scoreboard row converts to
  `informational_memorization`; follow-on EXP designs a contamination-
  robust alternate suite (proofnet, putnam-bench, or a held-out
  proof-net-shadow generated via formal-statement-mutation).
- **INCONCLUSIVE**: re-dispatch at n=600+ OR accept the cap;
  decision lives with the lab user post-verdict.

## Open items (must clear before dispatch)

1. **Runner not yet written**. Structural template:
   `scripts/exp038_contam_n400.py` (paired-arm contamination orchestrator
   from EXP-038). New file `scripts/exp046c_contam_probe.py` MUST:
   - Declare `# CONTAINER_SPEC: conf/agents/with-lean.yaml` at the top
     per the ADR-039 invariant (lab-dispatch refuses without it).
   - Wrap its cell loop in `lab.platform.exp_persistence.ExpRun(...)`
     with `record_cell(...)` per the 2026-06-20 ExpRun invariant
     (`# EXP_PERSISTENCE_EXEMPT` is NOT acceptable for a sweep this
     size).
   - Wrap the dispatch in `lab.platform.labjobs.Job(...)` + a `bar`
     `update(...)` inside the cell loop per the labjobs lint.
   - Read pairs from `analysis/exp-046/probe-corpus.jsonl` (corpus
     generator output — `scripts/minif2f_perturbed_twin.py` is the
     generator, NOT the runner).
   - Reuse `scripts/exp046_theorem_prover.py`'s
     `_extract_proof_block` + `_call_lean_check` primitives for the
     proof-attempt-and-verify cell shape.
   - Emit to `analysis/exp-046c/sweep-v1.json` with per-pair
     (task_id, seed, arm) records.
2. **F-038 line 172 citation correction (follow-up edit)**. F-038's
   "Promotion path" §step 2 currently cites
   `scripts/minif2f_perturbed_twin.py` as the runner. That script is
   the **corpus generator**, not the runner. The line needs amendment
   to cite EXP-046c (this doc) + the eventual
   `scripts/exp046c_contam_probe.py` as the runner. This is a
   post-pre-reg edit; do not bundle with this commit.
3. **Smoke script** `/tmp/exp046c-smoke.sh` and full-dispatch script
   `/tmp/exp046c-dispatch.sh` are TBD; both wrap the runner under
   lab-dispatch.
4. **Probe corpus exists check**: confirm
   `analysis/exp-046/probe-corpus.jsonl` is on disk with n ≥ 400
   stratified entries before runner authoring. (EXP-046 dispatch dep
   #6 was marked DONE 2026-06-19 — verify the file is still present
   and matches stratum counts; re-run the generator if not.)

## Files

- `scripts/exp046c_contam_probe.py` — TBD, the runner (per §Open
  items #1).
- `scripts/minif2f_perturbed_twin.py` — corpus generator (already
  landed 2026-06-19 per EXP-046 dispatch dep #6).
- `scripts/exp046_analyze.py` — reused for the paired-bootstrap
  analyzer with `--paired-orig-perturbed` flag (verify flag exists
  before §Reproduction step 5; may need a small additive change).
- `analysis/exp-046/probe-corpus.jsonl` — paired corpus input.
- `analysis/exp-046c/` — post-run analysis dir; will contain
  `sweep-v1.json`, `sweep-v1-analysis.json`, `sweep-v1.md`.
- `conf/agents/with-lean.yaml` — container spec (already landed; the
  runner declares this).

## Amendments

(none — pre-reg this commit)

Status flip 2026-07-08: results recorded in F-038 (see findings index).
