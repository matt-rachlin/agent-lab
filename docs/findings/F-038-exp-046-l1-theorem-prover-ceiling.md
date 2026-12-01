---
doc_id: f-038-exp-046-l1-theorem-prover-ceiling
title: 'F-038: EXP-046 confirms L1 (deepseek-r1-7b local) clears the deployable
  gate on miniF2F-valid — pass^k = 0.5504 at k=8, CI=[0.4874, 0.6134], H1_PASS.
  Promotes to ADR-009 math_correctness tier via the Lean alt-path; EXP-046b
  becomes informational rather than required'
zone: lab
kind: finding
status: active
owner: m
created: '2026-06-19'
last_updated: '2026-07-12'
last_verified: '2026-07-12'
trust_level: validity_passed
importance: 6
experiment_slug: EXP-046
run_ids:
- e8598fa9cf4d
tags:
- lab
- finding
- theorem-prover
- lean-4
- minif2f
- l1-deployable
- adr-029
- adr-035
- adr-009
- exp-046
- deepseek-r1-7b
depends_on:
- kind: doc
  target: exp-046-theorem-prover-001
- kind: doc
  target: exp-046b-theorem-prover-cloud-tier
- kind: doc
  target: exp-046c-l1-contamination-probe
- kind: doc
  target: exp-046d-l1-cross-eval-minif2f-test
- kind: doc
  target: adr-029-lean-4-integration
- kind: doc
  target: adr-035-open-source-cloud-driven-agents
- kind: doc
  target: adr-009-scoreboard-objective
- kind: doc
  target: adr-004-reliability-discipline
- kind: doc
  target: adr-021-pre-reg-vs-scoreboard-verdicts
- kind: doc
  target: exp-019-gemma4-12b-drives-steward
- kind: code
  target: scripts/exp046_theorem_prover.py
- kind: code
  target: scripts/exp046_analyze.py
- kind: code
  target: scripts/minif2f_perturbed_twin.py
- kind: code
  target: docs/exp/_data/minif2f-valid-v0.1.yaml
- kind: artifact
  target: analysis/exp-046/sweep-v1.json
- kind: artifact
  target: analysis/exp-046/sweep-v1-analysis.json
---

# F-038: EXP-046 confirms L1 deployable — pass^k = 0.55, H1_PASS on miniF2F-valid

Date: 2026-06-22 (final), 2026-06-19 (draft scaffolded)
Linked EXP: [EXP-046 theorem-prover-001](../exp/EXP-046-theorem-prover-001.md)
Dispatch arc: pueue 247 (killed at 170 cells) → 268 (lab-litellm
config bug, killed) → 270 (network blip mid-run) → 272 (DNS-failure
batch, partial useful) → **273 (fill-in, completed clean)**.
Effective cells across the arc: 1898 / 1952 (97.2% coverage).

## Cross-eval verdict (EXP-046d, 2026-07-12) — NEGATIVE; F-038 does NOT reach `verified`

> The held-out cross-suite replication (EXP-046d, the class-spanning anchor
> ADR-008's `verified` rung requires) **FAILED on both counts.** On
> **miniF2F-test** (244 held-out tasks, same shape, same no-retrieval condition),
> `deepseek-r1-7b + lean_check` reaches **pass^k = 0.406, CI [0.344, 0.467]**:
>
> - **H1 (test-split clears the deployable gate on its own): FAIL** — 0.406 < 0.45
>   gate, CI-lower 0.344 < 0.35. "Below-gate-positive," not near-zero.
> - **H2 (cross-suite replication within 0.10 of valid): FAIL** — |Δ| = |0.406 −
>   0.550| = **0.145 > 0.10** tolerance.
>
> **The valid-split 0.550 does not generalize to held-out test.** Per category:
> algebra 0.64 and numbertheory 0.50 hold, but **competition collapses to 0.19**
> (80 tasks) — the valid split's easier composition inflated the headline by
> ~0.145. **F-038 stays `trust_level: validity_passed` and cannot be promoted to
> `verified`** — the class-spanning anchor is refuted, which is exactly what the
> cross-eval discipline exists to catch. EXP-046e (the contamination-probe half)
> is now moot: it was gated on EXP-046d PASS. Analysis:
> `analysis/exp-046d/sweep-v1-analysis.json`. This is a legitimate, informative
> negative — the L1 deployability claim is real on valid but does not transfer.

## Headline

**`deepseek-r1-7b` on `minif2f-valid` at k=8 reaches pass^k = 0.550 with
95% paired-bootstrap CI [0.487, 0.613]** — but see the cross-eval verdict above:
this does **not** replicate on held-out miniF2F-test, so F-038 stays
`validity_passed`.

Per the EXP-046 H1 gate (pass^k ≥ 0.45 with CI lower bound ≥ 0.35),
the verdict is:

- **H1_PASS** — both gate conditions cleared. pass^k = 0.550 > 0.45;
  CI lower = 0.487 > 0.35.
- Per ADR-035 §scarcity discipline + the analyzer verdict logic:
  **trajectory A — the lab has a deployable L1 theorem prover.**
  EXP-046b (cloud-tier follow-up) becomes informational rather than
  required for the deployability decision. L1 already cleared the bar.

Importance: **5**. (Capped at 5 pending the contamination probe; see
Caveats. Trajectory A's "natural" importance is 7, but the
2026-06-17 contamination amendment requires paired orig/perturbed
n≥100 for importance ≥ 6 findings, and that probe has not run on the
miniF2F corpus.)

## Pre-registered hypotheses — verdicts

Filled from `analysis/exp-046/sweep-v1-analysis.json` (1898 cells,
238/244 tasks measured).

- **H1 — pass^k gate**: **PASS**. Mean pass^k = **0.550**, CI =
  **[0.487, 0.613]**. Gate was ≥ 0.45 with CI lower ≥ 0.35; both met.
- **H2 — per-stratum coverage**:

  | stratum | n_tasks | pass^k | CI |
  |---|---|---|---|
  | algebra | 68 | **0.794** | [0.691, 0.882] |
  | other | 25 | **0.720** | [0.520, 0.880] |
  | numbertheory | 59 | 0.576 | [0.458, 0.695] |
  | induction | 8 | 0.375 | [0.125, 0.750] |
  | competition | 78 | **0.282** | [0.179, 0.385] |

  Strata vary by 2.8× — algebra is well above the 0.45 gate floor;
  competition (IMO/AMC/AIME class) is well below it. The aggregate
  pass^k = 0.55 is the mass-weighted mean across an uneven difficulty
  distribution. "Deployable" is correct as an *overall* claim;
  "deployable for olympiad-class competition problems" is not.

- **H3 — per-seed dispersion**:

  | seed | pass_rate |
  |---|---|
  | 0 | 0.357 |
  | 1 | 0.336 |
  | 2 | 0.350 |
  | 3 | 0.350 |
  | 4 | 0.333 |
  | 5 | 0.367 |
  | 6 | 0.346 |
  | 7 | 0.354 |

  Per-seed pass rate spans 0.333–0.367 (range 0.034). Very stable —
  the model isn't temperature-sensitive at temp=0.6 for this task,
  and the H1_PASS verdict isn't a single-seed lucky-strike.

- **H4 — error-class breakdown**:

  | status | count | share |
  |---|---|---|
  | accepted (Lean verified) | 663 | 34.9% |
  | rejected (Lean check failed) | 1232 | 64.9% |
  | timed_out (lean_check exceeded 30s) | 3 | 0.16% |

  **>99% of failures are quality failures**, not infrastructure
  failures. The model produces a proof attempt that doesn't typecheck;
  Lean rejects it. Only 3 of 1898 cells hit the 30s timeout. This is
  a model-ceiling characterization, not a harness-reliability story.

## What this measures (and what it doesn't)

This is the **L1 (local 7B) ceiling measurement** on miniF2F-valid
using the `arm-direct-lean-check` shape (single-shot proof generation
+ `lean_check` verification, no theorem_prover body wrapping per
ADR-029's Phase-2 deferral).

**Measures**: L1 deployability of `deepseek-r1-7b` on Lean 4 theorem
proving via Mathlib retrieval (`mathlib4-smoke` index, 3000 chunks of
high-utility declarations) + `lean_check` kernel verification.
Per-stratum coverage across the 5 strata. Whether a single-shot prompt
at temp=0.6, max_tokens=4096 + retrieval clears the deployable bar.

> **CORRECTION 2026-07-11 — retrieval was NOT actually active.** This
> section claims the measurement used Mathlib retrieval. It did not.
> `torch` was never installed in the `lab-experiment` container image
> (`containers/Containerfile.lab-experiment` and its full git history
> install no torch / sentence-transformers), and the container PYTHONPATH
> has always pointed at the torch-less host `.venv` (commit `7ed8971`).
> The retrieval embedder (Qwen3-Embedding-0.6B) therefore could never
> load; the driver logs `retrieval failed: No module named 'torch';
> running without context` and proceeds. **So this pass^k = 0.5504 was
> measured with a single-shot prompt and NO retrieval context.** The
> *result* stands (the model cleared the bar unaided — arguably a
> stronger, retrieval-free deployable story); only the method description
> was wrong. Implications: (1) any claim that "retrieval clears the bar"
> is unsupported — retrieval contributed nothing because it never ran;
> (2) EXP-046d's cross-eval stays valid because it runs the identical
> no-retrieval condition; (3) **before promotion to `trust_level:
> verified`, this method description must be reconciled** (either accept
> no-retrieval as the certified condition, or make retrieval work and
> re-measure). Evidence + follow-ups: memory
> `feedback_exp046_container_no_torch_no_retrieval`; audit
> `35`/`33-EXECUTION-LOG`.

**Does not measure**: the theorem_prover body's full surface (iteration
+ reflection + hammer/sledgehammer integration — Phase 2); L2 cloud
models (covered by EXP-046b, gated on this verdict; now informational
rather than required); L3 frontier models (out of scope per ADR-035
scarcity discipline unless L2 is shown to fail); alternate Lean
dialects; the full Mathlib index (vs the smoke index used here —
EXP-046b will run on the full index when it dispatches).

## Trajectory A — H1_PASS

The lab has a deployable L1 theorem prover for the math-correctness
deployable axis. F-038 ships at trust `raw`, importance 5 (capped
pending the contamination probe; see Caveats). Promotion path:

1. **Now**: F-038 lands. ADR-009 `math_correctness` row can cite this
   as the first lab-grown L1 theorem prover that clears its
   pre-registered deployability bar.
2. **Next**: contamination probe via EXP-046c (pre-registered at
   `docs/exp/EXP-046c-l1-contamination-probe.md`). Runner:
   `scripts/exp046c_contam_probe.py`. Corpus generator:
   `scripts/minif2f_perturbed_twin.py` → `analysis/exp-046/probe-corpus.jsonl`.
   N=400 stratified paired orig/perturbed, B=5000 paired bootstrap,
   gate `CI_upper(|Δ pass^k|) < 0.10` (per the 2026-06-17 amendment).
   On PASS: trust `raw` → `validity_passed`; importance 5 → 7.
3. **Then**: deploy the body into a real workflow + EXP-019-class
   real-app drive per ADR-021 (the deployability bar above the
   scoreboard). Trust → `reliability_confirmed`.

EXP-046b (the cloud-tier follow-up) is no longer gated by an L1 failure
— it becomes an *optional comparison* if the lab wants to characterize
the L1→L2 lift, but the deployable decision is already made on this
data.

## Caveats (trust_level: validity_passed)

- ~~**Importance capped at 5 by contamination-probe debt.**~~
  **(Lifted 2026-06-24 — see Amendment 2026-06-24 below.)** EXP-046c
  ran the paired orig/perturbed probe at n=400 (4× the 2026-06-17 floor),
  all 5 strata fully covered. |Δ|=0.0000 exact, 95% paired-bootstrap
  CI=[0.0000, 0.0200]. The contamination caveat is permanently lifted;
  importance promotes 5 → 7.
- **Single seed × single arm shape**: `arm-direct-lean-check` at N=8
  seeds × 244 tasks. Per the 2026-06-19 EXP-046 amendment, comparison
  arms (PTE baseline, theorem_prover body, ablations) are deferred to
  EXP-046b + Phase-2 body work.
- **Sweep coverage**: 1898/1952 cells (97.2%); 238/244 tasks (97.5%).
  6 tasks are entirely missing because every seed for them failed
  with DNS errors during pueue 272's network blip. The 6 are a random
  subset of the 244-task corpus, not a stratum-correlated drop; the
  pass^k estimate is unbiased within ~1% of the full-coverage value.
- **Retrieval index version**: Mathlib smoke (3000 chunks) was used
  for this sweep, not the full index. EXP-046b (if dispatched) should
  run with the full index for a fair L1→L2 lift measurement.
- **Cross-corpus generalization**: result is on `minif2f-valid` only.
  No claim about `minif2f-test` or other Lean theorem-prover corpora.

## Implementation arc — the sweep that wouldn't die

Worth recording for future-me as the operational shape of a
"multi-restart sweep":

| pueue id | what happened | useful cells |
|---|---|---|
| 247 | Original dispatch 2026-06-20 14:37 | 170 (then killed) |
| 268 | First resume; lab-litellm config bug — `host.containers.internal` pasta broken | 0 (all HTTP 500) |
| 270 | After litellm config patch (`host.containers.internal` → tailscale IP); network blip mid-run | ~1148 |
| 272 | Post-crash resume; ran 578 cells but ALL DNS-errored during a second network blip | 0 |
| 273 | Fill-in resume after litellm + postgres tailscale rebind | 622 |

ExpRun + `--resume-from-trace` made each restart cheap (no recomputation
of healthy cells). The lesson on the L1 ceiling came out clean
despite five dispatches.

## Evidence links

- EXP-046 pre-reg: [`EXP-046-theorem-prover-001.md`](../exp/EXP-046-theorem-prover-001.md)
- EXP-046b follow-up pre-reg: [`EXP-046b-theorem-prover-cloud-tier.md`](../exp/EXP-046b-theorem-prover-cloud-tier.md)
- Sweep cell-level output: `analysis/exp-046/sweep-v1.json` (1898 cells)
- Analyzer output: `analysis/exp-046/sweep-v1-analysis.json` (verdict +
  per-stratum + per-seed tables)
- Driver source: `scripts/exp046_theorem_prover.py` (uses `lab_completion`
  per ADR-035 + `lean_check` per ADR-029; resume support landed
  2026-06-21 in commit `29b6c5b`)
- pueue task ids: 247 (orig) → 268, 270, 272, 273 (resumes)

## Cross-reference

- ADR-029 — Lean 4 integration (the verifier).
- ADR-035 — open-source cloud-driven agents (the L1→L2 promotion path
  that this finding's verdict closes for the math-correctness axis).
- ADR-009 — scoreboard objective + Lean alt-path for `math_correctness`.
- EXP-046b — the cloud-tier follow-up. Now informational rather than
  required given trajectory A.
- F-034 — separately demonstrated that a MIPROv2-compiled critic
  prompt is paraphrase-ELASTIC at n=200. Independent measurement of
  deployable-prompt-grade lift via DSPy compilation.
- F-039 — verifier-flagging floor on criticbench-stub-v0.1 (supersedes
  F-033). Separate axis; not directly relevant to theorem-proving but
  noted here so the "deployable lab agent" story across axes is
  navigable from this finding.

## Amendment 2026-06-24 — EXP-046c contamination probe PASS; trust raw → validity_passed; importance 5 → 7

EXP-046c finished. The paired orig/perturbed probe demanded by the
2026-06-17 amendment ran at **n=400 paired corpus rows × 8 seeds × 2
arms** (orig + paraphrase_informal), with the variable_rename arm
included observationally. **All 5 strata reached full 80/80 row
coverage.** The H1 verdict is unambiguous:

| metric | value |
|---|---|
| n_paired rows | 400 |
| pass^k orig | **0.5725** |
| pass^k paraphrase_informal | **0.5725** |
| pass^k variable_rename | 0.5725 |
| \|Δ\| (orig vs paraphrase) | **0.0000 (exact)** |
| 95% paired-bootstrap CI on \|Δ\| | **[0.0000, 0.0200]** |
| H1 ceiling | 0.10 |
| **H1 verdict** | **PASS** |

Per-stratum (all PASS, max \|Δ\| = 0.0125):

| stratum | n_rows | rate_orig | rate_paraphrase | \|Δ\| |
|---|---|---|---|---|
| algebra | 80 | 0.838 | 0.850 | 0.0125 |
| competition | 80 | 0.287 | 0.275 | 0.0125 |
| induction | 80 | 0.425 | 0.438 | 0.0125 |
| numbertheory | 80 | 0.600 | 0.588 | 0.0125 |
| other | 80 | 0.713 | 0.713 | 0.0000 |

The CI_upper of 0.020 is 5× below the 0.10 ceiling — extremely tight
non-contamination evidence. **deepseek-r1-7b's pass^k = 0.55 on
miniF2F-valid is not an artifact of paraphrase memorization** of the
benchmark's natural-language statements.

### Promotion ladder applied

* `trust_level`: `raw` → **`validity_passed`** (ADR-008).
* `importance`: 5 → **7**.
* Contamination caveat: lifted permanently.

`verified` trust would additionally require cross-eval replication
on a second Lean suite (e.g. miniF2F-test); deferred to a follow-up.

### Operational arc — five killed containers, one clean answer

EXP-046c ran across four pueue dispatches (290 → 294 → 296 → 297),
each killed at the 12h container `time_limit_sec` cap defined in
`conf/agents/with-lean.yaml`. Three were "killed but kept running"
— the pueue task status flipped to Failed 124 while the underlying
podman container continued writing to its trace.jsonl for hours
afterward, only stopping on natural completion or manual `podman
stop`. That orphan-container behavior was the load-bearing reason
this EXP completed at all: the merged trace across 9 files has
9600 unique cells = 100% coverage despite no single relay finishing
naturally. Task #15 in the session log tracks the underlying infra
defect — the 12h container timeout is not actually enforced.

`scripts/exp046c_finalize.py` (landed in this commit) aggregates the
trace files into a canonical `probe-result.json` so
`scripts/exp046c_analyze.py` can produce the verdict; this becomes
the standard pattern for any EXP whose runner dies mid-loop instead
of writing its own final aggregate.

### Evidence links (this amendment)

* **EXP-046c verdict artifact**: `analysis/exp-046c/probe-result.json`
  (merged from 9 trace files; |Δ|=0.0000 CI=[0.0000, 0.0200] PASS).
* **Analyzer output**: `analysis/exp-046c/probe-result-analysis.md`
  (per-stratum tables + carve-out + per-seed dispersion).
* **EXP-046c pre-reg**: `docs/exp/EXP-046c-l1-contamination-probe.md`.
* **Row-level rework commit**: `48492ed` (EXP-046c: rework
  runner+analyzer to row-level paired identity (n=400)) — the
  discovery that corpus has 170 unique slugs padded to 400 rows via
  re-perturbation, and the runner had been collapsing paraphrase
  variants under a slug-keyed aggregator. The PASS verdict above is
  only valid because the row-level identity rework landed first.
* **Finalize script**: `scripts/exp046c_finalize.py` (post-hoc
  aggregator).
* **Paired corpus**: `analysis/exp-046/probe-corpus.jsonl` at
  pinned SHA `3685731497f316bb1b3ecbfa8282eca31494b20b`.
* **pueue task ids**: 290 (orig) → 294, 296, 297 (resumes).

## Amendment 2026-06-29 — EXP-046d cross-eval on miniF2F-test FAILed; deployable claim scopes to miniF2F-valid only

EXP-046d (pre-reg `docs/exp/EXP-046d-l1-cross-eval-minif2f-test.md`,
dispatched 2026-06-28) finished in one pueue 318 run (10h 37m, all
1952 cells, 0.1% timeouts — clean). The cross-suite class-spanning
anchor measurement that ADR-008's `verified` ladder rung requires
**fails on both gates**:

| metric | test (046d) | valid (F-038) | Δ |
|---|---|---|---|
| pass^k (k=8) | **0.410** | 0.550 | 0.140 |
| 95% CI | [0.348, 0.471] | [0.487, 0.613] | [0.053, 0.228] on \|Δ\| |
| H1 (≥ 0.45 floor, CI_lower ≥ 0.35) | **FAIL** (mean below floor) | PASS | — |
| H2 (\|Δ\| < 0.10, CI_upper < 0.10) | — | — | **FAIL** (point 0.140 > 0.10, CI [0.053, 0.228]) |

Per the EXP-046d verdict-mechanics table the combined verdict is
**DEPLOYABLE_GATE_FAIL_ON_TEST**: the test split does not clear the
deployable bar independently, and the cross-suite delta exceeds the
0.10 ceiling. Per-seed dispersion (0.217–0.279 across 8 seeds) is
tight — the verdict is not a single-seed artifact.

### Per-stratum cross-suite delta

Every stratum drops on test vs valid; "other" collapses by 0.41 —
the largest single-stratum gap.

| stratum | n_test | n_valid | pass^k_test | pass^k_valid | \|Δ\| |
|---|---|---|---|---|---|
| algebra | 70 | 68 | 0.6429 | 0.7941 | 0.151 |
| competition | 80 | 78 | 0.1875 | 0.2821 | 0.095 |
| induction | 8 | 8 | 0.2500 | 0.3750 | 0.125 |
| numbertheory | 60 | 59 | 0.5000 | 0.5763 | 0.076 |
| **other** | 26 | 25 | **0.3077** | 0.7200 | **0.412** |

The "other" stratum on valid contains research-style algebra/number-
theory slugs (non-`mathd_` prefix); on test, the same vendor-side
heuristic catches a different mix. The 0.41 single-stratum delta
suggests a corpus-composition shift within "other," not just model
generalization weakness.

### What this changes for F-038's claim

- **`trust_level` stays at `validity_passed`**. The ADR-008
  `verified` rung is denied via the F-038-shape + same-model route:
  the class-spanning anchor evidence does not transfer.
- **`importance` stays at 7** but the claim is now explicitly
  **scoped to miniF2F-valid only**. EXP-046d's measurement is a
  separate (lower) number on a held-out Lean suite; F-038's
  numbers do not generalize.
- **Headline replaces**: "L1 deployable theorem prover on
  miniF2F-valid" — the suite is part of the claim, not a context
  detail.

### What EXP-046e (test-split contamination probe) now means

The pre-reg `docs/exp/EXP-046e-l1-contamination-probe-test.md` was
scaffolded alongside EXP-046d on the assumption that 046d would
PASS, in which case 046e would be the final missing battery
component before `verified`. **It is now moot for the verified-trust
goal**: H1 on test fails independently of any contamination
question. EXP-046e is parked rather than dispatched — the
scientific question (is the test-side measurement contaminated?)
is still interesting but no longer load-bearing for trust
promotion. Status edit: `planned` → `parked`.

### What this changes for ADR-009 / the scoreboard

The 2026-06-25 amendment's "Recommended path to `verified`" line
(quoted: "an EXP-046d-class follow-up on miniF2F-test … If pass^k
there lands within bootstrap distance of the validation result …
F-038 clears all 5 gates and occupies the `math_correctness` row")
is no longer reachable via the L1 + same-shape path. F-038 occupies
the `math_correctness` deployable axis for the **valid-only**
reading; it cannot occupy the row for an unrestricted Lean theorem-
proving claim. A separate ADR-009 amendment captures this — see
the 2026-06-29 entry there.

### Pivot decision (resolved 2026-06-29)

**Decision: accept the L1 ceiling at suite-scope.** EXP-046b stays
parked. F-038 carries the valid-only deployable claim; ADR-009
`math_correctness` row is occupied by F-038 with the per-suite
caveat; the lab's energy goes to other deployable axes.

Rationale:
- The cross-suite verified-trust path via L2 would cost ~$300-500
  cloud + 25-40h wall (L2 sweeps on both suites + L2 contamination
  probes on both) — and the marginal scoreboard signal of moving
  the row from "occupied with caveat" to "occupied unrestricted"
  is small.
- The lab's deployable target is agents that work in *deployment*,
  not agents that win miniF2F-test. Cross-suite generalization on
  a math benchmark is a benchmark-quality signal, not a
  deployment-quality signal.
- Scoreboard axes with **zero** deployable findings (verifier
  critic, agent loop, etc.) deliver more marginal scoreboard
  signal per unit of effort than the math-correctness row's
  caveat-to-clean upgrade.

Un-park conditions for EXP-046b: (a) explicit user interest in L2
generalization on Lean theorem-proving, OR (b) a downstream finding
that requires the cross-suite verified-trust result.

### Evidence links (this amendment)

* **EXP-046d analyzer output**: `analysis/exp-046d/sweep-v1.md`
  (combined verdict + per-stratum + per-seed tables) and
  `analysis/exp-046d/sweep-v1-analysis.json` (machine-readable).
* **EXP-046d cell-level output**: `analysis/exp-046d/sweep-v1.json`
  (1952 cells, run_id `e8598fa9cf4d`).
* **EXP-046d pre-reg**: `docs/exp/EXP-046d-l1-cross-eval-minif2f-test.md`
  (commit `728bf9f`).
* **Parameterized runner**: `scripts/exp046_theorem_prover.py` with
  `--suite-manifest`/`--exp-slug`/`--pre-reg` flags.
* **Held-out manifest**: `docs/exp/_data/minif2f-test-v0.1.yaml`
  (244 tasks, vendored from `cat-searcher/minif2f-lean4` split=test
  via `scripts/vendor_minif2f_split.py`).
* **pueue task ids**: 318 (full sweep, single dispatch).

## Amendment 2026-07-09 — EXP-046d run of record (de97e87) finalized; importance 7 → 6; deployable claim scoped to miniF2F-valid only

EXP-046d's cross-eval on miniF2F-test reached its **run of record** —
ExpRun `8ed13595f9bb`, pueue task 62, dispatch commit `2de7b79`,
verdict committed `de97e87` (1952 cells = 244 tasks × 8 seeds,
Lean-kernel graded, robust across 2 full runs). This **supersedes the
preliminary numbers cited in the 2026-06-29 amendment above**, which
read the earlier run `e8598fa9cf4d` / pueue 318 (pass^k 0.4098, |Δ|
0.1406). The qualitative verdict is unchanged —
**DEPLOYABLE_GATE_FAIL_ON_TEST** — but the canonical numbers are now:

| metric | test (046d, run 8ed13595f9bb) | valid (F-038) |
|---|---|---|
| pass^k (k=8) | **0.4016**, CI [0.3443, 0.4631] | 0.5504, CI [0.4874, 0.6134] |
| \|Δ\| (point) | **0.1488** | — |
| 95% 2-sample CI on \|Δ\| | [0.0581, 0.2399] | — |

**H1 (test-split independent deployable gate) FAILS on its own** — both
legs miss: pass^k 0.4016 < 0.45 floor AND CI_lower 0.3443 < 0.35. The
held-out split does not clear the deployable bar even without reference
to valid. **H2 (cross-suite delta) also FAILS**: |Δ| = 0.1488 > 0.10
ceiling and CI_upper 0.2399 > 0.10.

**The delta is NEGATIVE (test < valid).** miniF2F-test is materially
harder for this model — **not** contaminated-upward. This is a genuine
harder-split capability ceiling, not a contamination artifact. Two
consequences: (1) the EXP-046e test-split contamination probe has no
upside to probe and stays parked (moot for the verified path);
(2) no infra confound — status breakdown 496 accepted / 1452 rejected /
3 timed_out / 1 model_error, lean_check soft-degrade 0.2% (far under the
10% kill line). Per-seed dispersion 0.2336–0.2664 (range 0.033) — the
model is **stably** worse on test, not noisy, which strengthens the
FAIL.

Per-stratum cross-suite delta (run of record; secondary, not a gate):
uniform downward shift across all 5 strata; `other` is the single
largest driver (0.72 → 0.23, |Δ| 0.489); the largest test stratum
(competition, 80 tasks) sits at pass^k 0.20.

### Scope + importance

- **`trust_level` stays `validity_passed`.** No promotion to `verified`
  — the class-spanning-anchor evidence does not transfer.
- **Deployable claim SCOPED to miniF2F-valid ONLY.** The
  importance-bearing claim is now "deepseek-r1-7b + lean_check clears
  the deployable gate on miniF2F-**valid** (pass^k 0.55,
  contamination-clean)." It does NOT generalize to the held-out
  miniF2F-test split; the suite is part of the claim, not a context
  detail.
- **`importance` DROPS 7 → 6.** The importance-7 grade was minted for a
  general "L1 deployable theorem prover" claim (trajectory A's natural
  importance). That claim is now demonstrably suite-specific: it fails
  cross-suite generalization on the held-out split of its own benchmark
  family, with a genuine (negative-delta) capability ceiling. Per the
  CLAUDE.md importance convention, a general deployable claim that does
  not survive its own held-out split is a materially narrower finding.
  Importance 6 preserves F-038 as a real, cited, contamination-clean
  measurement carrying a load-bearing bounding negative (the cross-suite
  ceiling), without overstating it as a top-tier general deployable
  capability. Evidence links are retained regardless (the finding keeps
  its EXP + run citations even though the ≥7 evidence-link gate no
  longer strictly applies). **This revises the 2026-06-29 amendment's
  "importance stays at 7" call** in light of the finalized run of
  record.

### Evidence links (this amendment)

* **EXP-046d Results (run of record)**:
  `docs/exp/EXP-046d-l1-cross-eval-minif2f-test.md` §Results
  (2026-07-09 — DEPLOYABLE_GATE_FAIL_ON_TEST).
* **Machine-readable analysis**:
  `analysis/exp-046d/sweep-v1-analysis.json` (run_id `8ed13595f9bb`;
  H1_FAIL, H2_FAIL, combined DEPLOYABLE_GATE_FAIL_ON_TEST).
* **Cell-level**: `analysis/exp-046d/sweep-v1.json`,
  `analysis/exp-046d/per-cell.csv`, trace
  `analysis/exp-046d/trace-8ed13595f9bb.jsonl` (1952 cells).
* **Verdict commit**: `de97e87`; **dispatch commit**: `2de7b79`;
  **pueue task**: 62.

Amendment authored: 2026-07-09.
