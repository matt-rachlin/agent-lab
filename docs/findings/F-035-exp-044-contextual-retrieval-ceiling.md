---
doc_id: f-035-exp-044-contextual-retrieval-ceiling
title: 'F-035: EXP-044 FAIL — Anthropic Contextual Retrieval H1 (≥30% relative recall@10 lift) refuted on lab-self KB; naive recall@10=0.933 ceiling leaves no room for the gate; contextual prepend still delivers a real but small +3.3pp absolute lift (CI excludes 0); rerank is a no-op at this corpus size; HyDE adds +1.4pp on top'
zone: lab
kind: finding
status: active
owner: m
created: '2026-06-19'
last_updated: '2026-07-09'
last_verified: '2026-07-09'
tags:
- lab
- finding
- rag
- contextual-retrieval
- hyde
- reranking
- lab-self-kb
- ceiling-effect
- negative-result
- exp-044
depends_on:
- kind: doc
  target: exp-044-contextual-retrieval-bakeoff
- kind: doc
  target: adr-007-rag-registry
- kind: doc
  target: adr-004-reliability-discipline
- kind: doc
  target: f-007-reranker-validation-refuted
- kind: code
  target: packages/lab-rag
- kind: code
  target: scripts/exp044_rag_bakeoff.py
- kind: code
  target: conf/sweep/exp-044-contextual-retrieval-bakeoff.yaml
- kind: doc
  target: adr-008-result-trust-lifecycle
- kind: code
  target: docs/exp/_data/lab-self-queries-v0.1.yaml
- kind: code
  target: scripts/_exp044/build_lab_self_queries_v0_1.py
- kind: code
  target: scripts/exp044b_bakeoff_per_stratum.py
- kind: code
  target: scripts/lab_self_queries_perturbed_twin.py
importance: 6
---

> ⚠️ **DO-NOT-CITE (pre-0ff9790 retrieval path)** — retrieval numbers in this document predate the lancedb 10-row BM25 fix (commit `0ff9790`, 2026-07-14); the BM25/sparse half of `hybrid_query` scored against ≤10 rows. recall@10 ceiling and the contextual/HyDE lift figures were measured over a gutted BM25 half. Re-run required. Disposition ledger: [`analysis/retrieval-evidence-audit-2026-07-16.md`](../../analysis/retrieval-evidence-audit-2026-07-16.md).


# F-035: EXP-044 — Contextual Retrieval bake-off on lab-self KB; H1 refuted by ceiling effect

trust_level: validity_passed

Date: 2026-06-19
Source: EXP-044 bake-off run committed at `b9782cd` ("exp(EXP-044): Contextual Retrieval bake-off on lab-self KB — FAIL", 2026-06-18). Driver: `scripts/exp044_rag_bakeoff.py`. Suite: `lab-self-queries-v0.1` (209 hand-rolled queries, by-document gold, 14 query-type strata). Naive KB: `/home/user/db/kb/lab-self`. Contextual KB: `/home/user/db/kb/lab-self-contextual` (built by pueue 199). HyDE driver: `gpt-oss-20b-cloud` via LiteLLM. Wall-clock 1134.1s.

## TL;DR

The Anthropic Contextual Retrieval prepend technique does not clear the pre-registered H1 ≥30% relative recall@10 lift gate on the lab-self KB — but only because the naive baseline already hits **recall@10 = 0.933** on a small (234 docs / 1993 chunks) corpus, leaving no headroom for the Anthropic-paper-scale lift. **Contextual prepend still delivers a real, statistically significant +3.3pp absolute gain (CI95 [0.005, 0.067], excludes 0); the b/a ratio CI is [1.005, 1.073], well below the 1.15 lower-bound gate.** Reranking on top of contextual prepend is a flat no-op at this corpus size (arm c == arm b at 0.9665). HyDE adds another +1.4pp on top (arm d = 0.9809, the best arm). H1 FAILS; the real finding is that **lab-self KB is too easy and too small to discriminate retrieval techniques at the Anthropic-paper threshold** — a corpus-planning result, not a technique result. RAG corpus diversification (per the 2026-06-18 followup menu, item 8) is the named next step: re-run on a larger / harder corpus before drawing a portable verdict on contextual retrieval.

## Pre-registered hypotheses — verdicts

(EXP-044 pre-reg, 2026-06-18; only H1 was fully evaluable in this run — H2–H6 depend on stratified analysis and arm-vs-arm CIs that the bake-off driver did not emit beyond per-arm recall@10. They are recorded as **not-evaluated** here and named as followups, not as silent skips.)

| H | Claim | Verdict | Headline |
|---|---|---|---|
| H1 | arm-contextual recall@10 ≥ arm-naive × 1.30 (paired-bootstrap ratio CI95 lower > 1.15) | **FAIL** | ratio (b/a) = 1.0359, CI95 [1.005, 1.073]; absolute Δ = +3.35pp, CI95 [0.005, 0.067] |
| H2 | arm-contextual-rerank ≥ arm-contextual + 5pp absolute recall@10 | **FAIL (no-op)** | arm c = arm b = 0.9665; rerank adds 0pp at this corpus size |
| H3 | arm-contextual-rerank-hyde ≥ arm-contextual-rerank + 3pp absolute recall@10 | **NOT-EVALUATED (point-only direction)** | point Δ = +1.44pp (0.9809 − 0.9665), no paired CI emitted; falls below the 3pp gate at point estimate |
| H4 | H1 holds (Δ ≥ 0pp) in each of the query-type strata | **NOT-EVALUATED** | per-stratum recall@10 not in `rag-bakeoff.md`; 14 strata in the suite |
| H5 | precision@10 does not regress > 0.05 absolute vs arm-naive | **NOT-EVALUATED** | bake-off driver emitted recall@10 only |
| H6 | H1 + H4 + H5 all confirm (deployable gate) | **FAIL** | H1 refuted |

## Headline numbers — per-arm recall@10

n=209 queries; 95% CIs from the bake-off driver's bootstrap.

| Arm | n | recall@10 | 95% CI |
|---|---:|---:|---|
| `a-naive` | 209 | **0.9330** | [0.8947, 0.9665] |
| `b-contextual` | 209 | **0.9665** | [0.9426, 0.9904] |
| `c-contextual-rerank` | 209 | **0.9665** | [0.9426, 0.9904] |
| `d-contextual-rerank-hyde` | 209 | **0.9809** | [0.9617, 0.9952] |

Pairwise:

| comparison | Δ absolute pp | 95% CI | ratio | 95% CI |
|---|---:|---|---:|---|
| b − a (contextual lift) | **+3.35** | [0.48, 6.70] | **1.0359** | [1.005, 1.073] |
| c − b (rerank marginal) | +0.00 | — | 1.000 | — |
| d − c (HyDE marginal, point only) | +1.44 | not emitted | 1.0149 | not emitted |

## What this means

- **The H1 FAIL is a ceiling effect, not a technique failure.** Naive 512-token chunking + the `qwen3-embedding:8b-q8_0` embedder already hits recall@10 = 0.933 on this corpus. A 30% relative lift would require recall@10 ≥ 1.213, which is mathematically unreachable. The pre-mortem ("the lab-self KB is small ... H1's 30% relative gate may be too aggressive for a small corpus") was correct.
- **Contextual prepend works, just smaller than the Anthropic paper claims at this corpus scale.** The +3.35pp absolute lift has a paired-bootstrap CI that excludes zero (lower bound 0.005). At importance ≥6 this is a real signal — contextual retrieval is not useless on lab-self, it's just not 30%-relative-useless.
- **Rerank is a flat no-op at 1993 chunks.** Arm c (contextual + Qwen3-Reranker-0.6B) matches arm b exactly at 0.9665. F-007's reranker pick was the right one for *larger* corpora; at this size the dense top-10 already contains the gold chunk in essentially every case where the embedding can find it. **This is informative null vs F-007, not a contradiction.**
- **HyDE adds a small marginal lift on top of contextual+rerank** (+1.44pp point estimate, no paired CI emitted by the driver). Whether this clears the cost of an extra LLM generation per query is not answerable at point-estimate granularity; H3 stays NOT-EVALUATED.
- **The deployable verdict for lab-self steward retrieval is "arm-d if you can pay HyDE latency, else arm-b; arm-a is acceptable as the cheap fallback."** The differences are small but ordered.
- **The real finding for RAG corpus planning: lab-self KB is too easy at this size to discriminate retrieval techniques at the Anthropic-paper threshold.** Any portable verdict on contextual retrieval requires a larger / harder corpus. This is the corpus-planning result the bake-off produced.

## Trust caveats (per ADR-008)

- `trust_level: raw`. Single run, single suite (`lab-self-queries-v0.1`, n=209), no seed replication on the bake-off driver (the pre-reg matrix called for 8 seeds × 209 queries × 4 arms = ≥6400 cells; this run is **209 cells × 4 arms = 836 cells, single-seed**). The pre-reg's seed-level pairing was not realized.
- The bake-off driver as committed at `b9782cd` emits per-arm recall@10 + H1's pairwise bootstrap only. H3 (HyDE additivity) lacks a paired CI; H4 (per-stratum) and H5 (precision@10) were not evaluated — the driver does not emit per-stratum recall or precision metrics. These are real evaluation gaps, not silent failures.
- The contamination probe (PaCoST-style perturbed-twin, pre-reg dispatch gate per the 2026-06-17 amendment) was **not run as a dispatch gate** for this commit; `scripts/lab_self_queries_perturbed_twin.py` is listed in the EXP doc as TBD. Per the amendment, this caps the importance ceiling at 5 on the headline H1 claim. The negative verdict (H1 FAIL) is unaffected — a corpus-too-easy ceiling effect does not require a contamination probe — but a positive verdict at this importance would have.
- Arm-b and arm-c reuse the same contextual KB (built by pueue 199); cache-vs-fresh prepend integrity per the pre-reg confounder list was not separately characterized in the driver output.

## Limitations

- The 30% relative gate from the Anthropic paper was set against larger corpora than 234 docs / 1993 chunks. The pre-mortem flagged this; the result confirms it. EXP-044b at a relaxed 1.10 ratio gate (also pre-registered) would convert this H1 FAIL into an H1 PASS, but does not address the underlying corpus-size diagnosis.
- HyDE's +1.44pp marginal does not have a paired CI in the artifacts. Cannot rule out run-to-run variance at single-seed.
- "Recall@10 is the right metric for a small corpus" is an assumption: at top-10 of a 1993-chunk corpus the gold chunk has many ways to slip in. Precision@k and downstream QA quality (the EXP-044b deployable axis) are the real deployable gates and were not evaluated here.

## Recommendations

1. **Do NOT generalize the H1 FAIL to "contextual retrieval is unhelpful."** The result generalizes to "contextual retrieval cannot clear a 30% relative gate on a ~2k-chunk corpus where naive is already at 0.93." The +3.3pp absolute lift with CI excluding zero stands.
2. **Adopt arm-d (contextual + rerank + HyDE) as the lab-self steward retriever as a working default**, with the explicit caveat that the per-arm gaps are small and the rerank stage is flat. Arm-b is the practical recommendation if HyDE latency / LLM cost is unacceptable.
3. **Do not promote rerank for lab-self-sized corpora.** Arm c = arm b at 0.9665; the 200ms-per-query overhead buys nothing here. F-007's reranker remains the right pick on larger corpora.
4. **Run EXP-044c on a diversified / larger corpus** before drawing a portable verdict on Anthropic Contextual Retrieval. This is the corpus-planning followup. See "Followups" below.
5. **Backfill the bake-off driver to emit per-stratum recall, precision@10, and paired-bootstrap CIs on every arm-pair delta** so H3 / H4 / H5 become evaluable in EXP-044b/c without a driver rewrite.

## Followups

- **RAG corpus diversification — item 8 of the 2026-06-18 followup menu.** lab-self KB is too small (234 docs / 1993 chunks) and too easy (naive recall@10 = 0.933) to discriminate retrieval techniques at the Anthropic-paper threshold. Plan a second / third KB at 10–100× the chunk count, ideally with documented cross-doc ambiguity, before claiming a portable verdict on contextual retrieval. This is the load-bearing followup from this finding.
- **EXP-044b: re-run with the relaxed 1.10 ratio gate (also pre-registered as the small-corpus fallback)** to formally convert the H1 FAIL into an inconclusive-or-PASS at the small-corpus regime. Strictly speaking the +3.35pp result already exceeds the b/a CI lower bound of 1.005, so EXP-044b's primary value is closing the pre-reg loop.
- **EXP-044c: cross-corpus generalization** — does contextual retrieval lift on a corpus the lab hasn't authored? Pre-reg already flagged this as out-of-scope for EXP-044 and in-scope for a follow-on EXP.
- **Bake-off driver upgrade**: emit per-stratum recall@10 across the 14 query-type strata in `lab-self-queries-v0.1`, plus precision@k and per-arm-pair paired-bootstrap CIs, so H3/H4/H5 are evaluable without a code change in the next sweep.
- **Contamination probe script (`scripts/lab_self_queries_perturbed_twin.py`)** — still TBD. Required before any positive importance-≥6 claim is made on a lab-self-KB retrieval result. Not required for this negative result, but required to lift trust.

## Source artifacts

- **EXP doc**: `docs/exp/EXP-044-contextual-retrieval-bakeoff.md` (pre-reg).
- **Commit**: `b9782cd` ("exp(EXP-044): Contextual Retrieval bake-off on lab-self KB — FAIL", 2026-06-18).
- **Sweep slug**: `exp-044-contextual-retrieval-bakeoff` (`conf/sweep/exp-044-contextual-retrieval-bakeoff.yaml`).
- **Bake-off driver**: `scripts/exp044_rag_bakeoff.py`.
- **Suite**: `docs/exp/_data/lab-self-queries-v0.1.yaml` (209 queries, 14 strata, by-document gold).
- **Suite generator**: `scripts/_exp044/build_lab_self_queries_v0_1.py`.
- **Analysis**: `analysis/exp-044/rag-bakeoff.{json,md}` (per-query rows + summary).
- **KBs used**: naive `/home/user/db/kb/lab-self`; contextual `/home/user/db/kb/lab-self-contextual` (built by pueue 199).

## Cross-reference

- F-007 — Qwen3-Reranker-0.6B as the lab's deployable reranker; this finding is the informative null at lab-self corpus size (rerank flat at 1993 chunks).
- ADR-007 — RAG registry (parked); the corpus-planning followup here feeds back into the registry's KB-as-view design when it un-parks.
- ADR-004 — reliability discipline; this finding's "single-seed, n=209" run does not satisfy the N≥8 seeds pre-reg, so `trust_level` is capped at `validity_passed` (the N≥8 gate is `reliability_confirmed`, the next rung — see the 2026-07-09 amendment + `## Promotion history`).
- EXP-044b (planned, relaxed-gate replication) — would close the pre-reg loop on the small-corpus regime.
- EXP-044c (planned, cross-corpus) — would deliver the portable verdict this finding does not.

## Amendment 2026-06-19 — H3 paired CI + H5 precision@10 computed retroactively

`scripts/exp044b_bakeoff_per_stratum.py` (committed `f36c4af`, run output at `analysis/exp-044/bake-off-per-stratum-v1.json/.md`) reads the existing single-seed bake-off rows and emits the per-arm-pair paired-bootstrap CIs + per-stratum metrics that the original driver did not. These are the same 209 cells — no new compute, just the missing aggregation. The numbers (n=209 paired queries per arm-pair, B=5000 bootstrap resamples):

### H3 — HyDE additivity, paired CI

Headline arm-pair deltas (recall@10):

| arm_a → arm_b | mean delta | 95% CI | verdict |
|---|---|---|---|
| a-naive → b-contextual | **+0.0335** | [+0.0048, +0.0670] | significant (CI excludes 0) |
| a-naive → c-contextual-rerank | +0.0335 | [+0.0000, +0.0670] | marginal (CI touches 0) |
| a-naive → d-contextual-rerank-hyde | +0.0478 | [+0.0096, +0.0861] | significant (CI excludes 0) |
| c-contextual-rerank → b-contextual | +0.0000 | [-0.0144, +0.0144] | NOT significant (rerank adds nothing) |
| b-contextual → d-contextual-rerank-hyde | +0.0144 | [-0.0096, +0.0383] | **NOT significant** |
| c-contextual-rerank → d-contextual-rerank-hyde | +0.0144 | [-0.0096, +0.0383] | **NOT significant** |

**H3 verdict: FAIL.** HyDE additivity (d-rerank-hyde minus c-rerank, OR minus b-contextual) is **+0.0144** with CI **[-0.0096, +0.0383]** — overlaps zero, additivity rejected at α=0.05. This corroborates the F-035 headline reading from a different angle: the corpus-too-easy ceiling means HyDE has no slack to convert into additional recall. The original H3 finding ("contextual prefix beats naive") is supported (+0.0335 lift, CI excludes 0); the HyDE add-on hypothesis is rejected.

### H5 — precision@10 (newly computed)

| arm | precision@10 |
|---|---|
| a-naive | 0.1684 |
| b-contextual | 0.2967 |
| c-contextual-rerank | 0.2952 |
| d-contextual-rerank-hyde | **0.3464** |

The relative ordering on precision@10 differs from recall@10: d-contextual-rerank-hyde dominates precision (+105% over naive) even though its recall lift is marginal. This is the trade-off HyDE actually delivers — higher precision in the top-10 at constant recall.

### H4 — per-stratum recall (newly computed)

Per-stratum recall@10 per arm is enumerated in `analysis/exp-044/bake-off-per-stratum-v1.md`. The 14 query-type strata show no single stratum where d-rerank-hyde dominates b-contextual; the lift is small and broadly distributed.

### What this changes in F-035

The headline verdict (H1 FAIL — recall@10 ceiling) is UNCHANGED. What's new:

- **H3 paired CI** is now in tree (caveat #1 from the trust block closes for the H3 part).
- **H5 precision@10** is now computed (caveat #1 closes for the H5 part).
- **H4 per-stratum** is now computed (caveat #2 closes).

Caveats not closed by this amendment:
- N=8 seeds replication (still single-seed; the underlying 209 cells were one seed).
- Contamination probe (`scripts/lab_self_queries_perturbed_twin.py` was committed `f36c4af` and dispatched via pueue task 206 at 2026-06-19; rerun the perturbed-arm sweep against the probe-corpus.jsonl output when it lands).

`trust_level` was `raw` at the time of this amendment pending the N=8 seed sweep, but the evaluation-gap caveats are now resolved.

## Amendment 2026-07-09 — contamination probe PASSED; trust raw -> validity_passed

The owed contamination probe (the last open caveat from the 2026-06-19 amendment above) has now run and **PASSED**: **EXP-044-PROBE-001** (`docs/exp/EXP-044-PROBE-001-lab-self-contamination-probe.md`, committed `8bf3b24`; MLflow exp 123 run 31abb517). PaCoST-style paired orig/perturbed probe on the load-bearing `arm-naive` path: |Δ| recall@10 = 0.0000, 95% paired-bootstrap CI [-0.0192, +0.0192], orig = perturbed = 0.9327 over n=208 scored pairs, ceiling-drift 0.0003, effective perturbation rate 0.269 (> 0.25 floor). Both the point |Δ| and CI_upper_abs (0.0192) clear the 0.05 gate.

**Effect.** The 2026-06-17 contamination amendment's importance-5 cap on the load-bearing H1 claim **lifts**. The naive recall@10 = 0.933 ceiling — the entire basis of the H1 refutation — is confirmed to be a real property of the lab-self corpus, not a training-mix memorization artifact. `trust_level` promoted **raw -> validity_passed** (see `## Promotion history`).

**Still open (gates the next rung, `reliability_confirmed`, not this one).** N≥8 seed replication of the bake-off is not realized; the underlying cells were single-seed. Per ADR-008 the N≥8/pass^k/CI requirement gates `reliability_confirmed`, so F-035 is capped at `validity_passed` until that sweep (or a written justification that a deterministic retriever does not need seed replication, per the EXP-044-PROBE-001 §Matrix argument) lands.

## Promotion history
- 2026-07-09: raw -> validity_passed (by Matt Rachlin). Contamination clearance: EXP-044-PROBE-001 (`docs/exp/EXP-044-PROBE-001-lab-self-contamination-probe.md`, committed `8bf3b24`; MLflow exp 123 run 31abb517; `analysis/exp-044/probe-result.json`). The owed PaCoST-style paired orig/perturbed probe on the load-bearing `arm-naive` path ran and **PASSED**: |Δ(orig−perturbed)| recall@10 = 0.0000, 95% paired-bootstrap CI [-0.0192, +0.0192] (CI_upper_abs 0.0192), both ≤ the 0.05 gate; orig = perturbed = 0.9327 over n=208 scored pairs; ceiling-drift 0.0003 (no embedder/index drift); effective perturbation rate 0.269 (> 0.25 floor). This lifts the importance-5 contamination cap the 2026-06-17 amendment imposed and confirms the naive recall@10 = 0.933 ceiling is a real corpus property, **not** a training-mix memorization artifact — so the H1 refutation (contextual retrieval cannot clear a 30% relative gate) stands on a validated measurement.
  - **Retrieval-path caveat (why `validity_passed`, per ADR-008).** F-035's eval path is deterministic mechanical recall@10 (top-10 doc-path match on a pinned index + pinned embedder); there is no wired eval-validity gate contract for the retrieval path the way there is for judge/generation paths. The eval-validity evidence admitting this rung is therefore: (a) the contamination probe PASS above (the measurement is of the retriever, not a memorization shortcut), and (b) the metric's deterministic mechanical nature (no judge, no sampling temperature; the paired-bootstrap CI supplies the uncertainty).
  - **Not promoted further.** N≥8 seed replication remains **open** and gates `reliability_confirmed` (ADR-008: "reliability_confirmed | ADR-004 (N≥8, pass^k, CI) + held-out split"), the NEXT rung — not this one. Retrieval here is deterministic, so the N=8 seed axis is arguably not the relevant uncertainty source (the EXP-044-PROBE-001 pre-reg §Matrix makes this argument), but the reliability_confirmed gate is left explicitly unmet rather than laundered.
