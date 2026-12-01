---
doc_id: exp-046-theorem-prover-001
title: 'EXP-046: THEOREM-PROVER-001 — does the theorem_prover body hit
  miniF2F-valid pass^8 ≥0.45 with CI lower ≥0.35 and clear the
  math_correctness scoreboard tier on pbs-math-prm-v0.1?'
zone: lab
kind: exp
status: parked
owner: m
created: '2026-06-18'
last_updated: '2026-06-19'
last_verified: '2026-06-18'
tags:
- lab
- exp
- symbolic-reasoning
- theorem-proving
- lean4
- mathlib
- minif2f
- math-correctness-tier
- adr-004
- adr-009
- adr-029
- pre-registered
- dispatch-gated
depends_on:
- kind: doc
  target: adr-004-reliability-discipline
- kind: doc
  target: adr-009-scoreboard-objective
- kind: doc
  target: adr-029-lean-4-integration
- kind: doc
  target: plan-agent-build-domain-survey-2026-06-18
- kind: doc
  target: group-a-domain-integration-2026-06-19
- kind: code
  target: packages/lab-bodies/src/lab/bodies/theorem_prover/
- kind: code
  target: packages/lab-agent/src/lab/agent/tools/lean_check.py
- kind: code
  target: conf/sweep/exp-046-theorem-prover-001.yaml
- kind: doc
  target: adr-026-cost-gated-tier-authority-for-cloud-actors
- kind: doc
  target: exp-029-cloud-model-bakeoff
- kind: doc
  target: adr-021-pre-reg-vs-scoreboard-verdicts
- kind: doc
  target: exp-046b-theorem-prover-cloud-tier
- kind: code
  target: docs/exp/_data/minif2f-valid-v0.1.yaml
- kind: code
  target: docs/exp/_data/pbs-math-prm-v0.1.yaml
- kind: code
  target: scripts/build_mathlib_retrieval_kb.py
- kind: code
  target: scripts/exp046_theorem_prover.py
- kind: code
  target: scripts/minif2f_perturbed_twin.py
---

# EXP-046: THEOREM-PROVER-001

Date created: 2026-06-18
Status: planned (DISPATCH-GATED)
Pre-registered: this commit

## Question

Does the **`theorem_prover` body** (Phase 2 commit `d7c461a`) — Lean 4
+ Mathlib retrieval + a tactic-search inner loop — achieve **miniF2F-
valid pass^k ≥ 0.45 at k=8** with **95% bootstrap CI lower bound
≥ 0.35**, **beating `plan_then_execute` baseline by ≥0.15 absolute**?
And separately, does the same body clear the **`math_correctness`
scoreboard tier** (ADR-009 amendment 2026-06-18) on `pbs-math-prm-v0.1`?

This EXP is the symbolic-reasoning domain's deployable gate AND the
gate for the new `math_correctness` tier on the scoreboard. The
math_correctness tier was added in the 2026-06-18 ADR-009 amendment
specifically so the lab can distinguish "agent does real proof-checked
math" from "agent emits plausible numbers."

## Setup

### Held fixed

- **Driver model**: a tier-1 cloud-winner from EXP-029 — pinned at
  dispatch and recorded in run metadata. Same driver inside every
  arm. Comparison is shape (theorem_prover vs PTE), not model.
- **Theorem prover body**: `lab.bodies.theorem_prover` at commit
  `d7c461a` (Phase 2). Wrapped around the existing `lean_check` tool
  (Phase 0 #7, commit `9c3a2f0`) per ADR-029.
- **Mathlib retrieval**: top-k=20 lemma retrieval over a Mathlib4
  index (TBD wiring — see dispatch deps). Embedder pinned at
  dispatch.
- **Tactic-search inner loop**: best-first over proposed tactics,
  branch factor 4, depth limit 32. Pinned in the body config.
- **Tools**: `{lean_check, mathlib_retrieve, scratchpad}` for the
  theorem_prover arm; `{scratchpad, fs_read}` for the PTE baseline
  (PTE doesn't get the Lean tool — that's the whole point).
- **Sandbox**: gVisor per `lab.agent.gvisor`; Lean 4 binary mounted
  read-only.
- **Rubric**:
  - For miniF2F-valid: `lean_check` verdict — the proof either
    compiles against the stated theorem under Lean 4 + Mathlib, or
    it does not. Binary per task.
  - For `pbs-math-prm-v0.1`: the suite's existing scorer
    (`math_correctness` per ADR-009's gating). Already landed.

### Eval suite(s)

- **miniF2F-valid**: 244 tasks (the canonical miniF2F validation
  split). Held-out from any prior lab eval. NOT YET VENDORED — see
  dispatch deps.
- **pbs-math-prm-v0.1**: 200 math reasoning tasks. ALREADY LANDED at
  `docs/exp/_data/pbs-math-prm-v0.1.yaml`.

### Arms

- **`arm-pte-baseline`**: `plan_then_execute(coder, debugger,
  diff_reviewer)` adapted for theorem statements (the `coder` stage
  is asked to produce a Lean proof; the `debugger` runs `lean_check`
  if it has the tool, else not; the `diff_reviewer` is a no-op for
  proofs). PTE has NO inner tactic-search. PTE has NO Mathlib
  retrieval.
- **`arm-theorem-prover`**: `lab.bodies.theorem_prover` at commit
  `d7c461a`. Mathlib retrieval + tactic-search inner loop + Lean 4
  verification gate.
- **`arm-tp-no-retrieval`** (ablation): theorem_prover body without
  Mathlib retrieval. Isolates the retrieval contribution.
- **`arm-tp-no-tactic-search`** (ablation): theorem_prover body with
  tactic-search depth=1 (greedy first tactic). Isolates the search
  contribution.

### Matrix

- **miniF2F-valid path**: 4 arms × 244 tasks × 8 seeds = **7,808 cells**.
- **pbs-math-prm-v0.1 path**: 1 arm (`arm-theorem-prover`) × 200
  tasks × 8 seeds = **1,600 cells** for the scoreboard gate. The
  ablation arms are NOT run on the scoreboard path — they're
  diagnostic only.

### Estimated cost

- GPU-hours: 0 (cloud driver; Lean runs on CPU).
- Cloud calls: ~$120-$180 end-to-end (cell count + tactic-search
  branching) via ADR-026 actor `theorem-prover-eval` (per-day cap
  $30, end-to-end hard cap $250).
- Wall time: ~3-5 days at `max_concurrency=4` against tier-1 (Lean
  compilation per cell is the long pole at ~10-60s per check).

## Hypotheses

- **H1 (miniF2F lift)**: mean pass^8 on miniF2F-valid for
  `arm-theorem-prover` ≥ **0.45**, with 95% bootstrap CI lower bound
  ≥ **0.35**, AND ≥ `arm-pte-baseline` + **0.15 absolute** with the
  paired CI lower bound > 0. The combined absolute + lift gate.
- **H2 (math_correctness scoreboard, ADR-009 amendment 2026-06-18)**:
  on `pbs-math-prm-v0.1`, `arm-theorem-prover` reaches
  `math_correctness` mean ≥ **0.80**, with 95% bootstrap CI lower
  bound ≥ **0.70**. Per the ADR-009 amendment verbatim. This is the
  scoreboard tier gate.
- **H3 (retrieval contribution)**: `arm-theorem-prover` mean pass^8
  on miniF2F-valid ≥ `arm-tp-no-retrieval` mean pass^8 + **0.05
  absolute**. If H3 fails, Mathlib retrieval is decorative; the
  deployable shape is theorem_prover-without-retrieval.
- **H4 (tactic-search contribution)**: `arm-theorem-prover` mean
  pass^8 on miniF2F-valid ≥ `arm-tp-no-tactic-search` mean pass^8 +
  **0.05 absolute**. If H4 fails, the inner search loop is
  decorative.
- **H5 (contamination)**: per the 2026-06-17 amendment, paired
  orig/perturbed eval at **n=400** stratified by topic
  (algebra/number-theory/geometry/combinatorics — 100 per stratum)
  shows `|Δ(orig − perturbed)| < 0.10` absolute on pass^8 for
  `arm-theorem-prover`. Drop-in-accuracy < 0.10 required (the EXP
  brief's per-EXP gate; tighter than the general 0.05 amendment
  because miniF2F is famously contaminated in frontier training
  mixes — the EXP brief explicitly named 0.10 as the acceptable
  drop, with a paired-stratified n=400 to gain power).
- **H6 (no test-time leak via lean_check)**: the `lean_check`
  verdict is the ground-truth scorer AND a tool the prover uses.
  H6 asserts the rubric is the FINAL lean_check verdict on the
  emitted proof against the ORIGINAL theorem statement (not the
  intermediate verdicts the prover saw during tactic-search). Audit
  trace asserts that on each cell.

H1 + H5 is the deployable headline for symbolic-reasoning. H2 is
the scoreboard-tier gate (separately importance-7 if confirmed).
H3 + H4 are mechanism checks; H6 is a methodology audit gate.

## Kill criteria

- **Lean compilation flake**: if `lean_check` returns non-
  deterministic verdicts on the same proof + theorem on > 5% of
  re-runs, halt; the Lean binary or sandbox mount is mis-shaped.
- **Mathlib retrieval failure**: if the retrieval API returns
  empty result lists on > 30% of queries, halt; the index is
  broken.
- **Cost overrun**: ADR-026 hard cap $250; halt at $200 to leave
  margin.
- **Wall-clock blowup**: if `arm-theorem-prover` median cell wall-
  clock exceeds 10× `arm-pte-baseline` median, halt and reduce
  tactic-search depth from 32 → 16 → 8 in a follow-on EXP.
- **Smoke**: a 12-task smoke run (3 per arm × 1 task class ×
  1 seed) must produce a non-null `lean_check` verdict on every
  cell before the full sweep dispatches.

## Confounders to control

- **Per-task tool registry**: miniF2F + pbs-math-prm task manifests
  declare per-task tool lists.
- **Driver-model variance**: held fixed.
- **Frozen body SHAs**: theorem_prover at `d7c461a`; `lean_check`
  at `9c3a2f0`; Mathlib at the git tag recorded in dispatch
  metadata.
- **Lean / Mathlib version**: Lean 4.x.y binary + Mathlib4 git rev
  PINNED at dispatch. Re-running with a different Mathlib gives
  a different result — same proof may compile against one tag and
  not another.
- **Retrieval embedder pinning**: the embedder used for the Mathlib
  index is held fixed; re-embedding on a new embedder invalidates
  the H1 number and requires a re-dispatch.
- **Sandbox lifecycle**: each cell runs in a fresh gVisor sandbox;
  no cross-cell Mathlib cache leakage (else the tactic-search
  memoizes proofs across runs).

### Contamination posture

Per the 2026-06-17 amendment (PaCoST-style probe, n ≥ 100
stratified): **probe is in scope and at elevated n** because:

- The driver model is a tier-1 cloud model whose training mix
  almost certainly includes miniF2F (it is a canonical theorem-
  proving benchmark published 2021 and trained on by every frontier
  model).
- The headline claims include the scoreboard `math_correctness`
  tier — the highest-leverage capability claim the lab can make
  about a deployable. The amendment's hard gate fires.

Probe design:

- **Probe corpus**: paired orig/perturbed twin of miniF2F-valid.
  Perturbation = variable rename + statement paraphrase + constant
  shift (e.g. `∀ n : ℕ, n + 0 = n` → `∀ k : ℕ, k + 0 = k` with
  unrelated context shuffled). The underlying theorem is invariant;
  if the model memorized surface form, perturbed pass^8 drops; if
  it proved, perturbed pass^8 holds.
- **n**: **400 paired pairs**, stratified by topic
  (algebra/number-theory/geometry/combinatorics; 100 per stratum).
  Larger than the amendment's n=100 floor because the contamination
  risk on miniF2F is high enough to warrant the additional power.
- **Pass criterion**: `|Δ(orig − perturbed)| < 0.10` absolute on
  pass^8 for `arm-theorem-prover`. (The per-EXP brief named 0.10 as
  the acceptable drop, which is looser than the amendment's 0.05
  default — justified because miniF2F is acknowledged-contaminated
  in frontier mixes; the 0.10 threshold accepts a small
  memorization signal but rejects gross overfit.)
- **If probe blocked at dispatch time** (perturbation-twin script
  not landed): sweep does NOT dispatch. Hard gate.

## Reproduction

```bash
# 1. Register the plan (this file)
lab exp register docs/exp/EXP-046-theorem-prover-001.md

# 2. Land miniF2F-valid suite manifest (pre-dispatch dep):
#    docs/exp/_data/minif2f-valid-v0.1.yaml (244 tasks)

# 3. Install Lean 4 binary + Mathlib4 + pin SHAs in
#    conf/runtime/lean.yaml.

# 4. Build Mathlib retrieval index + pin embedder in
#    conf/runtime/mathlib_retrieval.yaml.

# 5. Land the perturbation-twin script:
#    scripts/minif2f_perturbed_twin.py (TBD)

# 6. Run the contamination probe (dispatch gate):
python scripts/minif2f_perturbed_twin.py --n 400 --stratified \
  --topics algebra,number-theory,geometry,combinatorics \
  --arms arm-theorem-prover

# 7. Wait for ADR-029 to flip status: proposed → accepted (currently
#    proposed at commit 2e0a4af). The sweep does NOT dispatch on a
#    proposed ADR per ADR-021's pre-reg discipline.

# 8. DISPATCH-GATED — only after probe passes AND ADR-029 accepted:
lab sweep run conf/sweep/exp-046-theorem-prover-001.yaml \
  --enforce-pre-registration

# 9. Analyze and write F-NNN. Target importance 7 (H1 + H5
#    confirm: deployable symbolic-reasoning composition). H2
#    confirm = separate scoreboard-tier achievement at importance
#    7 (math_correctness tier first cleared).
```

## Pre-mortem

- **Risk**: `theorem_prover` body's tactic-search is greedy-flat
  (no real best-first heuristic); the search doesn't find non-
  trivial proofs; H1 fails. Mitigation: H4 ablation catches this
  cleanly; finding ships at "tactic-search needs upgrade" + EXP-
  046b designs a real heuristic.
- **Risk**: Mathlib retrieval embedder is poorly-tuned for proof
  prefixes; retrieval surfaces irrelevant lemmas; H3 fails.
  Mitigation: H3 ablation isolates; if retrieval contributes < 5pp,
  EXP-046c does an embedder-bakeoff before the next iteration.
- **Risk**: 0.45 absolute on miniF2F is too aggressive — published
  numbers from non-FT systems are typically lower; H1's absolute
  gate fails even when H1's relative gate holds. Mitigation:
  secondary H1' ("≥ 0.30 absolute with the same CI shape") is
  reported as a partial.
- **Risk**: `math_correctness` tier's 0.80 mean on pbs-math-prm-v0.1
  is too aggressive; the existing PTE baseline is already < 0.50 on
  this suite; even a real prover can't reach 0.80 on the math-
  reasoning suite (which is broader than miniF2F). Mitigation: if
  H2 fails but H1 holds, the finding ships as
  "deployable on miniF2F formal-proof tasks; not yet at
  math_correctness on the broader stats/math suite"; EXP-046d
  designs a hybrid theorem_prover + stats_consultant composition
  for math_correctness.
- **Risk**: Lean compilation is wall-clock-dominant; the cell-
  count × seeds × tactic-branching blows past the cost cap.
  Mitigation: per-cell wall-clock cap (60s for `lean_check`); cells
  that time out are scored failure for that cell, not retried.
- **Risk**: Contamination probe at n=400 stratified is itself
  expensive (~$30 just for the probe). Mitigation: probe cost is
  pre-budgeted as part of the actor's hard cap.
- **Risk**: ADR-029 stays `proposed` past the planned dispatch
  window; the sweep cannot dispatch. Mitigation: dispatch dep #1
  is "ADR-029 accepted"; the sweep yaml's `dispatch_gated: true`
  flag won't be overridden.

## Out of scope

- Other formal-proof assistants (Coq, Isabelle/HOL). Phase 3 pins
  Lean 4.
- Auto-formalization (English → Lean statement). EXP-046b.
- Larger miniF2F splits (test split, contest split). EXP-046c once
  the valid split signal is calibrated.
- Multi-driver comparison. EXP-046d.
- Local-tier mirror. 12 GB box cannot host a frontier-class proof
  generator at sufficient quality.

## Files

- `conf/sweep/exp-046-theorem-prover-001.yaml` — sweep config
  (DISPATCH-GATED).
- `docs/exp/_data/minif2f-valid-v0.1.yaml` — TBD, 244 miniF2F-valid
  tasks.
- `docs/exp/_data/pbs-math-prm-v0.1.yaml` — already landed.
- `scripts/minif2f_perturbed_twin.py` — TBD, contamination probe at
  n=400 stratified by topic.
- `conf/runtime/lean.yaml` — TBD, Lean 4 binary + Mathlib4 SHA pins.
- `conf/runtime/mathlib_retrieval.yaml` — TBD, retrieval index +
  embedder pins.
- `analysis/exp-046/` — post-run analysis dir; includes
  per-topic stratum verdict + tactic-search depth distribution +
  Mathlib hit-rate per task + the math_correctness scoreboard
  upgrade card.

## Followups gated on this result

- **H1 + H5 confirmed** with H3 + H4 holding → `theorem_prover`
  promoted to deployable for formal-proof tasks; the scoreboard
  gets a `formal_proof` row; ADR-029 transitions `proposed → active`
  (already accepted as a prerequisite — this confirms its operating
  envelope).
- **H2 confirmed** → `math_correctness` tier first cleared; the
  scoreboard pane in the eval-dashboard adds the
  `math_correctness=cleared` badge for this agent-config; the
  stats_consultant role can use this deployable.
- **H1 confirmed but H3 fails (retrieval no-op)** → deployable
  shape is `theorem_prover-without-Mathlib-retrieval`; F-NNN names
  the retrieval as decorative; EXP-046b investigates better
  retrieval design.
- **H1 confirmed but H4 fails (tactic-search no-op)** → deployable
  shape is `theorem_prover-without-inner-search`; F-NNN names the
  search as decorative; EXP-046c upgrades the search heuristic.
- **H1 partial (≥0.30 but <0.45)** → finding at importance 5;
  EXP-046d at stronger driver or better tactic heuristic before
  deployable.
- **H1 refuted** → Lean theorem-proving is not yet within reach at
  this driver tier with this body design; scope tighter (specific
  topic strata?) or wait for stronger drivers.
- **H5 fails (contamination Δ ≥ 0.10)** → memorization caveat;
  finding capped at importance 5; the scoreboard `math_correctness`
  tier is NOT cleared (per ADR-009 amendment cadence rule:
  contamination probe failure converts the tier to
  `informational_memorization`).

## Un-met dispatch dependencies (2026-06-19 update)

1. **ADR-029 accepted** — **ACCEPTED 2026-06-19**. See ADR-029
   §"Acceptance amendment 2026-06-19". The Lean-alt-path for ADR-009's
   `math_correctness` tier is locked in the same commit.
2. **Lean 4 binary** installed at a pinned version + SHA recorded
   in `conf/runtime/lean.yaml`. **DONE**: v4.31.0 at
   `~/.elan/bin/lean` (installed 2026-06-18); pinned in
   `conf/runtime/lean.yaml`.
3. **Mathlib4** cloned at a pinned git tag + SHA recorded in
   `conf/runtime/lean.yaml`. **DONE**: cloned 2026-06-19 to
   `/data/lab/datasets/mathlib4/`; SHA `3685731497f316bb1b3ecbfa8282eca31494b20b`
   pinned in `conf/runtime/lean.yaml`.
4. **miniF2F dataset** vendored at
   `/data/lab/datasets/minif2f/` + suite manifest
   `docs/exp/_data/minif2f-valid-v0.1.yaml`. **DONE**: 244 tasks
   vendored from `cat-searcher/minif2f-lean4` validation split, sourced
   directly into the suite manifest at 2026-06-19; strata
   competition=80 / algebra=70 / numbertheory=60 / induction=8 /
   other=26.
5. **Mathlib retrieval index** built + embedder pinned in
   `conf/runtime/mathlib_retrieval.yaml`. **SMOKE INDEX BUILT
   2026-06-19**: 3000 chunks over Mathlib/Algebra + Mathlib/Data/Nat +
   Mathlib/Data/Int + Mathlib/Logic at
   `~/db/kb/mathlib4-smoke/`, embedder `Qwen/Qwen3-Embedding-0.6B`
   (1024-dim), build wall ~25s. Full Mathlib index (~150k chunks,
   multi-hour) runs out-of-band via
   `scripts/build_mathlib_retrieval_kb.py --full` and replaces
   `~/db/kb/mathlib4/` when complete. Dispatch can use the smoke
   index for the first sweep run and bump to the full index in a
   subsequent run.
6. **Perturbation-twin script** `scripts/minif2f_perturbed_twin.py`
   at n=400 stratified by topic. **DONE 2026-06-19**: ships
   variable_rename + paraphrase_informal perturbations stratified by
   suite manifest category; output at
   `analysis/exp-046/probe-corpus.jsonl`.
7. **ADR-026 actor `theorem-prover-eval`** provisioned (per-day cap
   $30, end-to-end hard cap $250). **PROVISIONED 2026-06-19**:
   tier-0, NULL cap (local-only, no cloud spend; the $30/$250 limits
   in the original pre-reg are vestigial — `lean_check` is local).
8. **Smoke run** (12 cells, see kill criteria) returns non-null
   `lean_check` verdicts on every cell. **PASSED 2026-06-19**:
   `lean_check` ran 12 trivial Lean 4 theorems (arithmetic +
   propositional logic + Nat tactics + Nat.add_comm from Mathlib);
   12/12 verified=True, status=accepted, wall 3.1s, mean elapsed
   ~258ms/cell. Result at `analysis/exp-046/smoke-v1.json`. Kill
   criterion (non-null verdicts) passed. The smoke does NOT test the
   theorem_prover body's proving capability — only that the
   `lean_check` + Mathlib pipeline is end-to-end functional.
9. **`math_correctness` scoreboard row** wired in the eval-dashboard
   (ADR-009 amendment 2026-06-18 was the gating spec; the
   dashboard's tier-display code may not yet handle the new tier;
   verify before dispatch). **PARTIAL**: ADR-009 Lean-alt-path
   amendment landed 2026-06-19 (same commit as ADR-029 acceptance);
   dashboard tier-display code change tracked as a separate followup.

## Amendment 2026-06-18 — rework to integration-validation scale

Parked. The N=8 sweep with Mathlib retrieval is dropped at this stage.
Per the 2026-06-18 strategic call, big falsification sweeps don't
make sense when the body under test hasn't been exercised end-to-end
yet. The `theorem_prover` body (commit `d7c461a`) shipped but has
never been run against Lean. Lean 4.31.0 is installed on the box
(commit `fdb9583`), but the body's invocation pipeline — tactic-
search loop, Lean process management, verdict parse-back — has not
been smoke-tested.

**Replacement run (integration-validation scale)**:

- Composition: `theorem_prover` body, standalone.
- Tasks: 5 miniF2F-v0.1 tasks, picked for variety (1 trivial, 2 mid,
  2 hard from the upstream miniF2F-valid split).
- Seeds: N=1 → 5 cells.
- Retrieval: NONE. Use core Lean stdlib only + the body's tactic-
  search loop. The Mathlib clone (~7 GB) and retrieval index are
  explicitly deferred.
- Goal: validate Lean integration end-to-end — body launches Lean,
  feeds the tactic-search prompts, parses `lean_check` verdicts,
  returns a pass/fail.

**Decision point (drives the followup)**:

- If 5/5 fail without Mathlib → Mathlib clone is justified. Schedule
  the clone + retrieval index as the next deliverable.
- If ≥1 passes → a smaller Mathlib slice (top-k most-cited lemmas)
  is sufficient. Full Mathlib clone deferred further.

**Deferred until the integration is proven**:

- N=8 falsification grid with Mathlib retrieval.
- `math_correctness` scoreboard wiring in the eval-dashboard.
- pbs-math-prm-v0.1 process-reward arm.
- All statistical hypotheses (pass^8 ≥ 0.45, CI lower ≥ 0.35).

## Amendments

### 2026-06-19 — Add ThinkPRM (process reward model) arm

Per Group A integration writeup (docs/research/group-a-domain-integration-2026-06-19.md #5) and the 2025 PRM literature (ThinkPRM arxiv 2504.16828 + reward-modeling-prms paper queue tag).

Motivation: EXP-046 scores theorems via outcome-only pass^k. Process reward models (PRMs) score each reasoning step — they can detect a wrong-step / correct-final-answer trajectory (which an outcome RM misses) and a correct-step / wrong-final-answer trajectory (which gives partial credit). Adding a ThinkPRM arm gives EXP-046 process-level evidence that complements the outcome verdict. Per the ThinkPRM abstract (arxiv 2504.16828): "a long CoT verifier fine-tuned on orders of magnitude fewer process labels than those required by discriminative PRMs … outperforms LLM-as-a-Judge and discriminative verifiers — using only 1% of the process labels in PRM800K — across ProcessBench, MATH-500, and AIME '24 under best-of-N selection and reward-guided search." This is the property we need at the theorem-prover step level: a per-step accept/reject signal whose CoT is inspectable.

New arm: `prm-thinkprm`
- Scorer: ThinkPRM (arxiv 2504.16828) — generative PRM, emits CoT verification per reasoning step
- Deployment: cloud-lane via litellm by default — the ThinkPRM paper does not pin a single released checkpoint to the lab's 12 GB Ampere envelope, and the released variants in the paper's experiments are long-CoT fine-tunes whose parameter counts (and bf16 footprint) need confirmation before a local-host decision. If a released ThinkPRM checkpoint at ≤7B is verified to fit in bf16 on the 3080 Ti, the arm runs locally; otherwise via cloud actor `theorem-prover-eval` under the existing ADR-026 budget envelope.
- Scoring: per-step accept/reject + final aggregated verdict; record both
- Comparison axes vs baseline outcome-only arm:
  - **A**: per-step false-negative rate (ThinkPRM rejects step that leads to correct proof)
  - **B**: per-step false-positive rate (ThinkPRM accepts step that leads to wrong proof)
  - **C**: final pass^k delta when ThinkPRM gates step selection vs free generation
  - **D**: cost_usd delta per cell (ThinkPRM adds verification calls)

Pre-reg gates: H1 (existing pass^k floor) unchanged. New H7: ThinkPRM-gated arm achieves pass^k within 0.05 of baseline AND per-step false-negative rate <0.20. If both hold, ThinkPRM ships as a default theorem-prover companion; if false-negative rate exceeds 0.20, ThinkPRM is documented as a fragile complement, not a substitute.

(Note: existing pre-reg hypotheses are H1-H6; this amendment adds H7 to avoid collision with H6 "no test-time leak via lean_check". The original task brief's "H6" label for the ThinkPRM hypothesis is renumbered here.)

Sweep config: add a new arm in `conf/sweep/exp-046-theorem-prover-001.yaml` mirroring the existing arms but with the ThinkPRM scorer. Dispatch-gated; do not run as part of this amendment.

Followup: ThinkPRM body promotion to `packages/lab-bodies/.../prm/thinkprm.py` if H7 passes.

### 2026-06-19 — `arm-direct-lean-check` first-pass shape

The pre-reg cites `lab.bodies.theorem_prover at commit d7c461a (Phase 2)` and 4-arm comparison (PTE baseline + theorem_prover + 2 ablations). The Phase 2 body has not yet been built (per ADR-029 §"`theorem_prover` body phase" — stays Phase 2; EXP-046 dispatches against the `lean_check` primitive directly).

Operational consequence: the **first dispatch** of EXP-046 has only one arm — **`arm-direct-lean-check`** — defined as:

- Driver: `scripts/exp046_theorem_prover.py` (committed 2026-06-19)
- Inner loop: for each task, retrieve top-k Mathlib signatures from `~/db/kb/mathlib4-smoke` (or `~/db/kb/mathlib4` after the full index is built), single-shot model proof attempt, single `lean_check` call
- Model: `deepseek-r1-7b` (local, reasoning-trained, math-aware) — kept local to honor the ADR-029 §"local-only" cost rule
- Retrieval: top-6 Mathlib lemma signatures (embedder `Qwen/Qwen3-Embedding-0.6B`, 1024-dim)
- No tactic search, no self-correction loop, no retrieval reranker — the simplest possible measurement

Status: this is the **lower bound** of what EXP-046 can ship. A pass^8 on this arm characterizes "what does the lab's local 7B model + a single lean_check call achieve on miniF2F-valid". The pre-reg's 4-arm comparison drops to a single arm for the first dispatch; the PTE baseline + theorem_prover body + ablations rejoin in a follow-on dispatch (EXP-046b) once Phase 2 body work lands.

Numerical gates (H1: pass^8 ≥ 0.45, CI ≥ 0.35) are NOT re-anchored — they are gates on the deployable claim, not on this specific arm. A `arm-direct-lean-check` result below 0.45 ships as `arm-direct-lean-check below gate`, importance 3, with the EXP-046b follow-on (the body version) deciding whether the deployable gate is reachable on this hardware.
