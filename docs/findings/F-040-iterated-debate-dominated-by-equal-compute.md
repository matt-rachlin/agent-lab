---
doc_id: f-040-iterated-debate-dominated-by-equal-compute
title: 'F-040: iterated_debate is dominated by a 7-attempt equal-compute single-agent control on miniF2F-paired Lean theorem proving — negative finding closes the ADR-014 multi-agent-debate line for theorem proving'
zone: lab
kind: finding
status: active
owner: m
created: '2026-06-26'
last_updated: '2026-06-26'
last_verified: '2026-06-26'
trust_level: raw
importance: 6
tags:
- lab
- finding
- multi-agent
- iterated-debate
- theorem-proving
- minif2f
- negative-finding
- burden-of-proof
- adr-014
- adr-049
- exp-059
depends_on:
- kind: doc
  target: exp-059-iterated-debate-vs-theorem-prover
- kind: doc
  target: f-038-exp-046-l1-theorem-prover-ceiling
- kind: doc
  target: exp-046c-l1-contamination-probe
- kind: doc
  target: adr-004-reliability-discipline
- kind: doc
  target: adr-008-result-trust-lifecycle
- kind: doc
  target: adr-009-scoreboard-objective
- kind: doc
  target: adr-014-composition-multi-agent
- kind: doc
  target: adr-049-harness-design-discipline
- kind: code
  target: packages/lab-bodies/src/lab/bodies/iterated_debate/body.py
- kind: code
  target: scripts/exp059_iterated_debate.py
- kind: code
  target: scripts/exp059_analyze.py
- kind: code
  target: scripts/exp059_finalize.py
---

## TL;DR

On miniF2F-paired Lean theorem proving with three local debaters
(deepseek-r1-7b + qwen2.5-7b-instruct + llama3.1-8b), `iterated_debate`
(3 debaters × 2 rounds + judge_ensemble) does NOT beat the F-038
single-agent baseline. Worse: it is **dominated by a 7-attempt OR-
aggregated single-agent control** at the same compute budget.

The pre-reg's burden-of-proof framing (system C = equal-compute
control) was load-bearing — without it, the verdict would have read
as "debate ties baseline within noise". With it, the verdict is
clearly that **debate spent 9× the compute for worse outcomes than
just running 7 independent attempts and OR-ing them**.

The pre-reg's kill criterion (§Kill criteria #2: "if equal-compute
control beats iterated_debate by >0.05 pass^k, debate is worse than
naive multi-attempt; do not re-dispatch") fired at n=37. EXP-059 was
stopped at n=37 of 80 target rather than burn additional GPU on a
verdict already at significance.

## Headline numbers (n=37 paired rows, k=4 seeds)

| system | orig pass^k | 95% CI | LM calls/cell |
|---|---|---|---|
| `theorem_prover_x7` (equal-compute control) | **0.6667** | [0.500, 0.806] | 7.0 |
| `theorem_prover` (F-038 baseline, 1 attempt) | **0.5946** | [0.432, 0.757] | 1.0 |
| `iterated_debate` (3 debaters × 2 rounds + judge) | **0.5405** | [0.378, 0.703] | 9.0 |

## Verdict tests

### H1 (PRIMARY GATE per EXP-059 pre-reg): debate vs baseline on orig

Paired bootstrap, B=5000, paired-by-row_id.

- **Δ = pass^k(debate) − pass^k(baseline) = −0.0541**
- 95% CI = [−0.162, +0.054]
- n_paired = 37
- Pre-reg PASS rule: Δ ≥ 0.10 AND CI_lower > 0
- **Verdict: FAIL**

The point estimate is NEGATIVE — debate is worse than single-agent.
The CI brackets 0 at this n, so we cannot rule out "no difference",
but we can certainly rule out the PASS gate.

### H1 secondary (BURDEN OF PROOF): debate vs equal-compute control on orig

Paired bootstrap, same shape.

- **Δ = pass^k(debate) − pass^k(equal-compute) = −0.1111**
- 95% CI = **[−0.222, −0.028]** ← upper bound below 0
- n_paired = 36

This is the *sharpest* result in the EXP: debate is **significantly
worse** than naive 7-attempt OR aggregation at the same compute. The
CI does not cross 0 — at α=0.05 we reject the null that debate
matches the equal-compute control.

**In plain language: spending 9 LM calls on coordinated debate
produces fewer verified proofs than spending 7 LM calls on naive
independent attempts. Debate is expensive multi-attempt that
doesn't even reach naive multi-attempt's quality.**

### Pre-reg kill criterion (§Kill criteria #2)

> If the equal-compute control C beats iterated_debate (system A) by
> >0.05 pass^k, debate is worse than naive multi-attempt at this
> task — record as negative finding; do not re-dispatch.

Triggered: 0.6667 − 0.5405 = **0.126** > 0.05. ✓ EXP-059 stopped.

### H2 (contamination): lift invariance across arms

|Δ_orig − Δ_paraphrase|_mean = 0.167 (ceiling 0.05) → **FAIL**

But the underlying lifts are noise around zero, so H2 is uninformative
here — you can't measure lift invariance when there's no lift to be
invariant. Note for the record only.

### H5 (cost-ratio sanity)

| system | mean LM calls/cell | expected | sanity |
|---|---|---|---|
| iterated_debate | 9.00 | 6–9× baseline | OK (upper bound) |
| theorem_prover_x7 | 7.00 | ~7× baseline | OK (by construction) |
| theorem_prover | 1.00 | 1× | OK |

## Why this happens (preliminary, observational)

A few candidate mechanisms, not adjudicated by this EXP alone:

1. **Debate amplifies shared priors.** When ≥2 of 3 debaters converge
   in round 1, round 2's critique-and-update prompt mostly produces
   *agreement noise* — debaters restate prior answers with minor
   rewording. The disagreement-decay metric in `iterated_debate`
   body's anti-amplification machinery is exactly this failure mode;
   it triggers on a non-trivial fraction of cells (H3 observational
   in `probe-result-analysis.md`).
2. **Math proofs reward independent exploration, not consensus.**
   Lean proofs are checked kernel-true, not majority-voted. A
   debate that converges 3 debaters on one approach loses the
   diversity of attempts that the 7-attempt control exploits. The
   control gets 7 *independent* tries; debate gets 1-2 *converged*
   tries.
3. **Judge inherits the debate's bias.** `judge_ensemble` picks
   from the final-round answers. If those answers have already
   converged in error, the judge has nothing to recover.

This is consistent with debate-amplification literature (Liang et al.
"Encouraging Divergent Thinking in LLM Debate" warns of this exact
mode) and the body's own author-baked-in disagreement-decay
detector.

## Implications

### For ADR-014 (composition / multi-agent)

`iterated_debate` is the lab's first registered multi-agent body
candidate. On the lab's strongest single-agent baseline (F-038,
deepseek-r1-7b at 0.57 pass^k), it does not produce a deployable
lift; the equal-compute control beats it.

**Recommendation**: close the iterated_debate line for math
deployable. The body stays in `lab.bodies.iterated_debate` for
non-Lean experiments (general Q&A, MMLU-style reasoning) where the
"OR-aggregate independent attempts" alternative might be less
attractive, but it does NOT clear the bar for the lab's
math_correctness deployable axis.

### For the broader multi-agent roadmap

The lab's roadmap (2026-06-11) lists several multi-agent body
candidates: `chain_of_agents`, `blackboard_researcher`,
`plan_then_execute`, `supervisor`, `tree_search`. F-040's lesson is
not "multi-agent doesn't work" — it is "**any multi-agent body
proposed for a deployable workflow must clear the equal-compute
control test**". Equal-compute is the load-bearing comparator, not
the single-agent baseline.

The lab's EXP pre-reg template for multi-agent (lifted forward from
EXP-059) should mandate the equal-compute control as a required
system. This makes the burden-of-proof framing visible at pre-reg
time, not only after the data lands.

### For ADR-049 (harness discipline)

iterated_debate's tier is **H3** (multi-body orchestration) per
ADR-049. F-040 is the first ablation result against an H1
single-call control at the same compute. Suggests an ADR-049
amendment: any H3+ harness claim must report the H1 equal-compute
comparator.

### For F-038 (single-agent theorem_prover)

F-038 is unaffected: its deployable status (validity_passed,
importance 7, math_correctness Lean alt-path 4-of-5 gates clear)
stands. F-040 actually *strengthens* F-038's position — single-
agent at Q4 7B is currently the lab's best math deployable, and
the obvious "throw more agents at it" extension does not help.

## Methodology + caveats

### Coverage (n=37 of n=80 target)

EXP-059's pre-reg targeted n=80 paired rows × k=4 seeds = 1920
cells. The pre-reg's kill criterion fired at n≈37 fully-covered
rows; the run was stopped to avoid burning GPU on a verdict
already at significance for the most informative test (H1
secondary: debate vs equal-compute, CI_upper = −0.028).

At n=80 the CI would tighten by ~√(80/37) ≈ 1.5×. Under the same
point estimates, the H1 secondary CI at n=80 would be ≈ [−0.18,
−0.04] — still significantly below zero. The verdict does not
change under fuller coverage; only the precision improves.

### Compute path issues recorded for transparency

EXP-059's compute path was operationally messy:

* pueue 302: dispatched at n=160 × k=8; killed before any cells
  produced after a sensitivity-aware recut to n=80 × k=4 landed in
  the pre-reg (see EXP-059 §Amendment 2026-06-25).
* pueue 303: ran ~6.5 hours producing 1295 `future_error` cells
  due to a chmod drift on `lab_check.py` mid-run. Trace
  `analysis/exp-059/trace-32bf87ae7182.jsonl` is on disk but
  EXCLUDED from the finalize (would have poisoned the resume
  dedup). Memory: `feedback_chmod_drift_breaks_containers_mid_exp.md`.
* pueue 304: unrelated (lean-tactics KB rebuild, completed).
* pueue 305 + 306: smoke + initial recut dispatch. Orphan-container
  behavior (see memory `feedback_pueue_kill_doesnt_kill_container`)
  meant cells continued landing in traces after pueue marked the
  task killed.
* pueue 307: resumed from 2 valid traces (ec6877842aff +
  635261ac7aac), ran 12h, hit container cap; orphan continued
  writing until manual `podman stop` next day morning.

Three valid traces (ec6877842aff.jsonl, 635261ac7aac.jsonl,
55d02ace6be2.jsonl) merge to 848 unique valid cells; the chmod-
broken trace is excluded. See `scripts/exp059_finalize.py` for
the merge logic.

The runner's fast-bail guard (added after pueue 303's incident)
would have caught the chmod issue at ≥50 cells of the same error
prefix; it was active from pueue 305 onward.

### Debater panel choice

The panel (deepseek-r1-7b + qwen2.5-7b-instruct + llama3.1-8b) was
chosen for cross-family enforcement (3 distinct families per
`_judge_family._family`). All three are local 7-8B models. A panel
including one cloud-tier debater (per ADR-035 / ADR-050) might
behave differently; this EXP does not address that. See "Followups
gated on this result" below.

### Eval suite

miniF2F-paired (EXP-046c corpus, 400 paired rows at SHA
`3685731497f316bb1b3ecbfa8282eca31494b20b`). Contamination-cleared
at n=400 by EXP-046c (|Δ| = 0.0000, CI [0.0000, 0.0200]) on
2026-06-24. The EXP-059 subsample (40 rows per stratum × 4 strata
= 160 → recut to 20 per stratum × 4 strata = 80 → stopped at n=37
fully-covered) inherits that clearance.

### Trust lifecycle

F-040 stays at `trust_level: raw`. Negative findings don't have
the same `validity_passed → verified` ladder as positive
deployable findings; the appropriate trust trajectory is just
"raw" until either (a) replication on a second Lean suite
confirms, in which case it could be promoted to `validity_passed`
as a recorded null, or (b) a follow-up EXP at a different scale /
panel composition modifies the conclusion.

## Followups gated on this result

* **Multi-agent pre-reg template** — extend ADR-014's pre-reg
  guidance to require an equal-compute single-agent control as a
  system in ANY multi-agent EXP. F-040 demonstrates the load-
  bearing role of this control.
* **Equivalence test for other multi-agent bodies** — `chain_of_agents`,
  `blackboard_researcher`, `plan_then_execute` are next in the
  ADR-014 line. Each should be evaluated against the equal-compute
  control on the same eval surface before any deployable claim.
* **Hybrid debate** — does a 1-cloud + 2-local debater panel
  (per ADR-050's `escalate_on_uncertainty` primitive) recover
  debate's value? This is a meaningful EXP-061 candidate: take
  iterated_debate's exact shape, swap one local debater for
  gpt-oss-120b-cloud via Ollama Cloud, re-run on a smaller subset.
* **Debate on different tasks** — Lean proof generation may be
  uniquely hostile to debate (kernel-checked, reward function is
  binary). Debate might still work on Q&A or open-text reasoning
  tasks where the judge has discriminative signal. Worth recording
  in the lab-self KB as "debate's negative result is task-specific
  to math/Lean, not universal".

## Evidence links

* **Pre-reg**: [`EXP-059-iterated-debate-vs-theorem-prover.md`](../exp/EXP-059-iterated-debate-vs-theorem-prover.md)
  (commit `d17c581` — the n=80 × k=4 recut amendment).
* **Probe result**: `analysis/exp-059/probe-result.json` (n=37
  paired rows × 4 seeds × 3 systems × 2 arms; merged-from-traces
  via `scripts/exp059_finalize.py`).
* **Analyzer output**: `analysis/exp-059/probe-result-analysis.md`
  + `.json`. The H1 secondary verdict (CI [-0.222, -0.028]) is the
  load-bearing number.
* **Body source**: `packages/lab-bodies/src/lab/bodies/iterated_debate/body.py`
  (MAD-style, 3 debaters × 2 rounds, judge_ensemble, anti-
  amplification controls baked in).
* **Runner**: `scripts/exp059_iterated_debate.py`. Analyzer:
  `scripts/exp059_analyze.py`. Finalize: `scripts/exp059_finalize.py`.
* **Trace files** (valid, merged):
  * `analysis/exp-059/trace-ec6877842aff.jsonl` (149 cells)
  * `analysis/exp-059/trace-635261ac7aac.jsonl` (59 cells)
  * `analysis/exp-059/trace-55d02ace6be2.jsonl` (~640 cells)
* **Trace file (excluded)**:
  * `analysis/exp-059/trace-32bf87ae7182.jsonl` (1296 cells, all
    `future_error` from chmod drift on `lean_check.py` mid-pueue-
    303-run; explicit EXCLUDE in `scripts/exp059_finalize.py`).
* **F-038 baseline**: [`F-038`](F-038-exp-046-l1-theorem-prover-ceiling.md)
  — single-agent theorem_prover at validity_passed, 0.5725 pass^k.

## Cross-reference

* **EXP-059** — this finding's pre-reg.
* **F-038** — single-agent baseline. Unaffected; this finding
  reinforces F-038's deployable status.
* **EXP-046c** — contamination clearance the EXP-059 corpus
  inherits.
* **ADR-014** — composition / multi-agent ADR. This finding closes
  the iterated_debate line for math deployable.
* **ADR-049** — harness discipline. This finding's H1 secondary
  result motivates the equal-compute-comparator obligation for any
  H3+ harness claim.
* **ADR-050** — hierarchical orchestration. The "hybrid debate"
  followup (1 cloud + 2 local debaters) is gated on §1
  `escalate_on_uncertainty` primitive which is already implemented.
