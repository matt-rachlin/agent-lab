---
doc_id: exp-020-rag-held-out
title: 'EXP-020: RAG-HELD-OUT-001 — re-evaluate hybrid retrieval on pbs-agent-rag-held-v0.1 (audit P4.5)'
zone: lab
kind: exp
status: complete
owner: m
created: '2026-06-15'
last_updated: '2026-07-10'
last_verified: '2026-06-15'
tags:
- lab
- exp
- rag
- held-out
- audit-followup
- adr-009
depends_on:
- kind: doc
  target: f-006-rag-hybrid-wins-locals-need-kb
- kind: doc
  target: exp-003b
- kind: doc
  target: adr-009-scoreboard-objective
- kind: doc
  target: adr-004-reliability-discipline
- kind: doc
  target: exp-003b-verdicts
- kind: doc
  target: exp-013-r3-hard-n8
- kind: doc
  target: exp-019-gemma4-12b-drives-steward
- kind: doc
  target: exp-013
---

> ⚠️ **DO-NOT-CITE (pre-0ff9790 retrieval path)** — retrieval numbers in this document predate the lancedb 10-row BM25 fix (commit `0ff9790`, 2026-07-14); the BM25/sparse half of `hybrid_query` scored against ≤10 rows. Source run for F-054. Disposition ledger: [`analysis/retrieval-evidence-audit-2026-07-16.md`](../../analysis/retrieval-evidence-audit-2026-07-16.md).


# EXP-020: RAG-HELD-OUT-001 — held-out RAG re-evaluation

Date created: 2026-06-15
Pre-registered: this commit
Status: complete — H2/H3 dispatch done 2026-07-08; verdict PARTIAL (H1-pending); finding F-054 written 2026-07-11. H1 (retriever alpha matrix) moves to a followup EXP. See § Results.

> Note on numbering: the audit's P4.5 originally referenced this as
> "EXP-019" but EXP-019 was already pre-registered as the gemma4-12b
> deployability gate in P1.6. This document takes the next free
> number (EXP-020). All audit references to "P4.5 EXP-019" should be
> read as "EXP-020".

## Background

The 2026-06-15 audit (`_audit/20260615T164700Z/findings/A4-data-hygiene.md`
row 3) flagged that the `pbs-agent-rag-v0.1` suite — the basis of F-006's
"hybrid retrieval beats endpoints" claim — has slug overlap with the
`lab_trajectories` SFT mix used to produce `qwen3-4b-ft-toolcall`
(EXP-013). Any evaluation that reuses those slugs is contaminated:
the model has seen the exact task surfaces in training.

`pbs-agent-rag-held-v0.1` (authored in the same audit commit chain
under P4.5) is a 12-task held-out replacement built from bash topics
NOT present in the original v0.1 six-task suite, with provably-disjoint
slugs. EXP-020 re-runs the F-006 comparison on that held-out suite.

## Hypothesis

- **H1 (replication)**: On the held-out suite, hybrid retrieval
  (`alpha=0.5`) outperforms dense-only and sparse-only by ≥0.10 on
  pass@1 across the 12-task held-out cohort, matching the F-006
  shape on v0.1.
- **H2 (no contamination boost)**: The held-out pass@1 for hybrid
  retrieval is within bootstrap 95% CI of the v0.1 hybrid pass@1
  (no >10pp drop). If held-out is dramatically lower, F-006's
  effect-size was inflated by SFT contamination.
- **H3 (local≈cloud on held-out)**: The local kb_query dependence
  pattern (F-006 §3 — locals call kb_query more than cloud) replicates
  on the held-out suite, demonstrating it's a retrieval-stack property
  not a slug-memorization artefact.

## Pre-registration

The commit creating this file IS the pre-registration. The held-out
suite was authored in the same commit chain, BEFORE any model was run
against it.

## Method

- Suite: `pbs-agent-rag-held-v0.1` (12 tasks).
- Seeds: N≥8 per cell (ADR-004 reliability discipline).
- Configs: same retriever sweep as EXP-003b (dense / sparse / hybrid
  alpha={0.0, 0.25, 0.5, 0.75, 1.0}).
- Models: at least the original F-006 cohort plus `gemma4-12b` and
  `qwen3-4b-ft-toolcall` (the SFT-contaminated model — its delta
  between v0.1 and held-out is the contamination probe).
- Judge: gpt-oss-120b-cloud for `include_judge: true` predicates;
  per P1.2 the judge calibration applies.
- Scoreboard: pass^k per the fixed P1.1 implementation.

Sweep config: `conf/sweep/rag-held-out-v0.1.yaml` (to be authored
before dispatch; will reference this EXP file in its `experiment.slug`).

## Success / failure criteria

- **CONFIRMED** iff H1 ∧ H2 ∧ H3. F-006 is re-confirmed on a held-out
  split; the original v0.1 finding stands and can drop the
  `data-hygiene-warning` tag added by audit P4.5.
- **PARTIAL** iff H1 ∧ ¬H2. Hybrid still wins on held-out but with a
  smaller effect than on contaminated v0.1 — F-006 is re-issued with
  corrected effect size and contamination note.
- **REFUTED** iff ¬H1. Hybrid does NOT beat dense/sparse on the
  held-out suite. F-006 is withdrawn; the v0.1 result was a
  contamination artefact.

## Kill criteria

- Held-out suite dispatch fails for non-trivial reason (KB indexing
  drift, judge unavailable): pause; do not partial-publish.
- `qwen3-4b-ft-toolcall` shows >30pp v0.1→held-out drop on hybrid
  pass@1: stop and write an interim finding — the SFT contamination
  evidence is strong enough on its own to warrant a separate
  pre-registered EXP (training-data leakage probe).

## Kill date

2026-07-15 (~4 weeks). If not run by then, F-006 stays tagged
`pending-held-out-replication` and is not citable in scoreboard
verdicts.

## Out of scope

- ANY change to the retrieval stack (chunker / embedder / reranker)
  — this is a re-eval, not a re-design.
- KB refresh. The bash KB content is FROZEN at the indexing snapshot
  EXP-003b used (any drift will be noted, not corrected, in this run).
- New retrieval techniques. Compare-only against the F-006 cohort.

## Followups gated on this result

- **CONFIRMED**: drop the audit P4.5 contamination tag from F-006;
  add a held-out evidence link to its frontmatter.
- **PARTIAL/REFUTED**: open a discussion ADR on RAG suite hygiene
  going forward (held-out-by-default for retrieval claims, similar
  to scoreboard).

## Amendment 2026-07-08 — H1 not computable as written; dispatch scope narrowed to H2+H3

Recorded BEFORE dispatch (claim trace `ep4-20260708T142207Z-02d4`).

Authoring the sweep config surfaced a category error in this pre-reg's
Method: the "same retriever sweep as EXP-003b (dense / sparse / hybrid
alpha={0.0..1.0})" instruction conflates two different experiments.
The alpha matrix belongs to **EXP-003a**, a retrieval-quality sweep
(recall@5 / MRR@10 over synthetic queries via `scripts/retrieval_sweep.py`)
— which is also what F-006's "hybrid wins" headline actually measured.
**EXP-003b**, the agent-task experiment this doc's H1 borrows its pass@1
framing from, swept with-kb vs without-kb and never pinned alpha: on the
agent path `alpha`/`fusion` are per-call arguments the model chooses
(`lab/agent/tools/kb_query.py`), and no sweep-level or env-level override
exists (`LAB_RAG_ALPHA`/`LAB_RAG_FUSION`: zero hits in packages/ and
scripts/).

Consequences, locked before any cell runs:

- **This dispatch** (`conf/sweep/rag-held-out-v0.1.yaml`, slug
  `RAG-HELD-OUT-001`) uses the EXP-003b two-config shape (with-kb
  hybrid-default vs without-kb), 12 tasks × 7 models × 2 configs × N=8.
- **H2 and H3 are computable** from this run and keep their criteria
  verbatim. The `qwen3-4b-ft-toolcall` v0.1→held-out delta (the
  contamination probe, incl. the >30pp kill criterion) is unaffected.
- **H1 is NOT computable** from this run. Since CONFIRMED requires
  H1 ∧ H2 ∧ H3, the best available verdict from this dispatch is
  **PARTIAL (H1-pending)**. H1 resolves via one of: (a) a small code
  change adding per-cell retriever pinning (env knobs or per-cell tool-arg
  injection) followed by a 3-arm follow-up dispatch, or (b) re-scoping H1
  to what F-006 actually claimed (retrieval-quality on held-out queries,
  EXP-003a shape). The choice is deferred to the readout — NOT decided
  post-hoc by whichever looks better; option (a) is the default unless
  the readout shows H2/H3 already refuted.
- Nothing else in the pre-reg (models, suite, judge, seeds, kill
  criteria, out-of-scope list) changes.

## Amendment — 2026-07-08 (registrar conformance + suite ingestion, mechanical)

- Heading `Hypotheses` → `Hypothesis` so `lab exp register`'s
  required-section validator accepts the plan. No content change.
- Suite yaml `tasks/pbs-agent-rag-held-v0.1/basics.yaml`: suite-level
  `held_out: true` metadata key moved into a comment (Task schema
  extra=forbid rejects it; the suite had never been ingested). Suite
  then loaded into the tasks table (12 tasks) via `lab tasks load`.

## Results — 2026-07-08

Sweep `RAG-HELD-OUT-001` (experiment_id 135, db `lab`), pueue task 49,
completed 2026-07-08 22:31 EDT. 1344/1344 cells `done`, 0 errors
(12 held-out tasks x 7 models x with-kb/without-kb x N=8). Analysis:
`analysis/EXP-020-rag-held-out/{summary.md, per-cell.csv}`.

**Verdict: PARTIAL (H1-pending)** — the ceiling fixed by the amendment above.

**Finding: [F-054](../findings/F-054-exp-020-rag-held-out-reconfirms-f006-dependence.md)**
(written 2026-07-11, audit X-3 — the finished sweep had gone unwritten). F-054
captures the load-bearing result: F-006's local-first kb_query-dependence
RE-CONFIRMED on the disjoint held-out suite (delta_local−delta_cloud +0.649 vs
+0.483), cohort with-kb effect-size corrected 0.760→0.619 (cloud-regression
only, NOT contamination), contamination probe NEGATIVE. Two followups it names:
amend F-006 with the held-out re-confirmation, and a pre-registered probe of the
cloud-kb_query-HURTS inversion.

Metric note: pass@1 = `end_state == 1.0` (binary programmatic scorer, the
primary agent scorer). `eval_results` is empty for this run, so per the F-032
operational-gap lesson the pass signal is read from cell-level
`agent_logs.turns -> score_breakdown -> end_state`, NOT the scoreboard mirror.
Bootstrap CI: 1000-sample, 95% (ADR-004).

| H | Result | Detail |
|---|---|---|
| H1 | PENDING | alpha matrix not computable on the agent path (see amendment) |
| H2 | **FAIL** | held-out cohort with-kb pass@1 = 0.619 [0.575, 0.663] vs v0.1 0.760 → −14.1pp (>10pp), v0.1 outside CI |
| H3 | **MIXED** | dependence reading CONFIRMED & sharper (delta_local−delta_cloud = +0.649 vs F-006's +0.483); invocation-rate reading REFUTED (cloud calls kb_query more: 2.90 vs local 1.71) |
| Contamination probe | **KILL did not fire — not evaluable** | ft model has no v0.1 RAG eval in the lab, so the within-model v0.1→held-out delta is not computable; surrogate is contamination-*negative* |

Per-model with-kb − without-kb paired delta (paired by task+seed): every local
gains from kb_query (ft +0.781, qwen3-14b +0.750, llama3.1 +0.146, gemma4
+0.104; all CIs exclude 0); every cloud model is *hurt* by it (glm −0.177,
gpt-oss-120b −0.208, gpt-oss-20b −0.219; all CIs exclude 0).

**Contamination probe (qwen3-4b-ft-toolcall-q4-latest).** The pre-registered
>30pp v0.1→held-out KILL criterion is **not evaluable**: the ft model was never
run on `pbs-agent-rag-v0.1` (its only RAG evaluation anywhere is this held-out
run), so there is no v0.1 leg to difference against — a computability gap
analogous to H1. Best-available surrogate evidence is **contamination-negative**:
ft held-out with-kb pass@1 = 0.781 [0.698, 0.865] is the 2nd-highest of all 7
models (behind qwen3-14b 0.917) and above the F-006 cohort v0.1 mean (0.760) —
a memorization-inflated model would *drop* on the disjoint-slug held-out suite,
not sit near the top. ft without-kb = 0.000 (full kb_query dependence, like the
other locals) is consistent with genuine retrieval, not slug memorization.

**F-006 disposition.**
- Core local-first claim ("locals depend on kb_query more than cloud",
  EXP-003b H1): **RE-CONFIRMED on held-out**, stronger (+0.649 vs +0.483).
  The disjoint held-out slugs rule out the audit-A4 slug-memorization concern
  for this dependence finding.
- **Effect-size corrected (downward)** for the cohort-absolute with-kb pass@1
  (0.760 → 0.619), driven entirely by the two cloud gpt-oss models regressing
  on harder held-out topics (gpt-oss-120b −0.708, gpt-oss-20b −0.417).
- **NOT contamination-flagged.** The H2 drop is in never-SFT'd models, so it is
  not SFT contamination; the pre-reg's "held-out lower ⇒ SFT-inflated v0.1"
  interpretation is mis-specified for this all-stock cohort. The one SFT-exposed
  model (ft) is contamination-negative on the surrogate.
- "Hybrid beats endpoints" (EXP-003a recall@5) is **untouched** here (H1-pending).

**Surprises flagged** (detail in `analysis/EXP-020-rag-held-out/summary.md`):
(1) cloud gpt-oss collapse + kb_query-*hurts*-cloud inversion (sole driver of H2
fail); (2) `trajectory_judge` non-discriminating — pass=1.0 on 669/671 judged
cells (mean 0.997) vs true end_state 0.614, a 38.9% disagreement (F-035 red flag,
≫5%) — headline uses programmatic end_state only *(post-fix 2026-07-10: this
non-discrimination is now root-caused as the parser clamp bug fixed in 27339b5,
not a judge-model property — see the post-fix note below)*; (3) `cost_usd` NULL on all 1344
cells (spend unrecoverable); (4) `eval_results` empty (scoreboard would falsely
read incomplete/fail; cell data refutes, F-032).

Follow-ups unblocked by this readout: (a) to resolve H1, add per-cell retriever
pinning (env knobs / tool-arg injection) then a 3-arm dispatch — the amendment's
default; (b) the cloud kb_query-hurts inversion + the non-discriminating judge
each warrant their own pre-registered probe before any RAG deployability claim.

## Post-fix note — 2026-07-10 (judge re-score, commit 27339b5)

The "trajectory_judge non-discriminating" surprise in the Results above is
now root-caused: the pre-fix judge parser clamped every rubric-compliant
1-5 JSON reply to 1.0 before the scale was applied. The ~~pass=1.0 on
669/671 judged cells (mean 0.997)~~ figure is a parser artifact, not a
judge-model or rubric property; re-scored composition: 669 pinned
(raw 1-5 score unknowable), 2 truncated-unparseable, 1 judge-timeout.
Raw judge replies were **not persisted** — the pre-fix `trajectory_judge`
scores are **INVALIDATED and unrecoverable**, and the 38.9%
judge-vs-end_state disagreement was a measurement artifact.

**Verdict unchanged: PARTIAL (H1-pending) stands.** H2/H3 and the
contamination probe use programmatic `end_state` only; the judge was
already excluded from the headline. Follow-up (b) in the Results — a
pre-registered probe of the "non-discriminating judge" — is **superseded**
by the parser fix; if judge quality on this suite still matters, re-judge
the persisted trajectories with the fixed `run_judge(scale="one_to_five")`.
Full audit: `analysis/rescore-judge-2026-07-10/report.md`.
