---
doc_id: f-027-exp-030-v1-pipeline-underperforms-verifier-overcorrection
title: 'F-027: EXP-030 v1 REFUTES H1 — pipeline (researcher → verifier) scores 0% vs single-agent 5.5% on research_grounded; verifier over-corrects, attributed to 92% of pipeline failures'
zone: lab
kind: finding
status: active
owner: m
created: '2026-06-17'
last_updated: '2026-06-17'
last_verified: '2026-06-17'
tags:
- lab
- finding
- composition
- multi-agent
- exp-030
- adr-014
- cloud
- tier-1
- verifier-overcorrection
depends_on:
- kind: doc
  target: exp-030-comp-composition-with-cloud-winners
- kind: doc
  target: exp-018-comp-scout-synth-research
- kind: doc
  target: adr-014-composition-multi-agent
- kind: doc
  target: f-025-exp-018-pipeline-arm-completes-baseline-blocked
- kind: doc
  target: f-026-exp-029-cloud-bakeoff-preliminary
- kind: code
  target: packages/lab-bodies/src/lab/bodies/verifier/
- kind: code
  target: packages/lab-eval/src/lab/eval/builtin/research_grounded_judge.py
- kind: code
  target: packages/lab-sweep/src/lab/analyze/attribution.py
- kind: doc
  target: adr-008-result-trust-lifecycle
- kind: doc
  target: adr-021-pre-reg-vs-scoreboard-verdicts
- kind: doc
  target: adr-026-cost-gated-tier-authority-for-cloud-actors
- kind: doc
  target: exp-029-cloud-model-bakeoff
- kind: doc
  target: exp-026-research-orchestrator-composition
- kind: code
  target: conf/sweep/comp-cloud-bakeoff-v3-capscan.yaml
- kind: code
  target: packages/lab-bodies/src/lab/bodies/verifier/verifier.py
importance: 3
---

# F-027: EXP-030 v1 — pipeline under-performs single-agent; verifier over-corrects

trust_level: raw

Date: 2026-06-17
Source: COMP-CLOUD-WINNERS-001 sweep (`conf/sweep/comp-cloud-bakeoff-v3-capscan.yaml`/v2/v1 lineage), 254/256 cells (2 cell-level errors), single model `minimax-m3-cloud`, both arms.

## TL;DR

With the EXP-029 baseline fixes in place (`quote` + `link_check`
registered globally per F-025 followups, real cloud model on both
arms), the first apples-to-apples cloud composition test refutes the
H1 lift claim **in the wrong direction**: the pipeline arm scores
**0.0%** on `llm_judge_research_grounded` vs **5.5%** for the
single-agent baseline (n=126 vs n=128). On the broader
`llm_judge_quality` judge, the gap is wider — pipeline 0.0% vs
single-agent 28.1%.

`composition_attribution` after `lab analyze attribute COMP-CLOUD-WINNERS-001`:

| attrib | n | %|
|---|---|---|
| verifier | 118 | 92.2% |
| both | 8 | 6.3% |
| researcher | 2 | 1.6% |
| unknown | 0 | 0.0% |

The verifier is responsible for ~92% of pipeline failures by the
harness rule table. The dominant rule fired is
`verifier_stripped_all_citations` — the constrained-tools verifier
audits researcher output and strips citations the
`llm_judge_research_grounded` scorer would have accepted.

**H1 REFUTED. H4 (verifier earns its keep at cloud tier) REFUTED.**
The two-stage shape with the current verifier system prompt is
actively harmful at this model + rubric combination. The single-agent
baseline that has the same total tool inventory but no stage boundary
is the better deployable.

## Pre-registered hypotheses — verdicts

| H | Claim | Verdict |
|---|---|---|
| H1 | pipeline pass@1 ≥ single-agent + 0.05 on `pbs-comp-research-v0.1` | **REFUTED.** Pipeline 0.000 vs single-agent 0.063 (`llm_judge_research_grounded`); pipeline 0.000 vs single-agent 0.281 (`llm_judge_quality`). Pipeline is worse, not better, on both judge axes. |
| H2 | H4 attribution agreement ≥ 0.80 vs human n=24 set | **UNTESTABLE this run.** Harness side: rule distribution is unimodal (118/128 verifier). Human-labeled set is post-hoc; this finding records harness only. |
| H3 | end-to-end pipeline cost within 5% of sum-of-stages | **VACUOUSLY MET.** LiteLLM still reports cost_usd=0 for Ollama-Cloud cells (per F-026); sum-of-stages = end-to-end = 0. Token-volume proxy confirms both arms in the same ballpark (~900 tokens out mean). |
| H4 | verifier specialization helps even with cloud researcher | **REFUTED.** Verifier over-corrects; pipeline minus verifier (i.e. just the researcher output) would have scored higher on the citation-bearing tasks. |
| H5 | zero ADR-026 spend-cap violations | **VACUOUSLY MET (operational gap).** `actor_spend` ledger empty; cap never armed because per-call cost was recorded as $0. Same operational gap F-026 flagged. |

## Per-config metrics (the headline table)

All from the 254 completed cells, scored by deterministic + judge
evaluators applied via `lab eval apply COMP-CLOUD-WINNERS-001`:

| evaluator | arm-pipeline (n=126) | arm-single-agent (n=128) | pipeline wins? |
|---|---|---|---|
| `llm_judge_research_grounded` (axes + judge min) | 0.000 / 0.0% pass | 0.063 / 5.5% pass | no |
| `llm_judge_quality` (correctness only) | 0.000 / 0.0% pass | 0.279 / 28.1% pass | no |
| `citation_url_check` (citation hits required domains) | 0.127 / 10.3% pass | 0.052 / 3.1% pass | **yes** |
| `not_empty` (produced any answer at all) | 0.992 | 0.859 | yes |
| `forbidden_inventions_check` | (40 evaluated, all 1.0) | (40 evaluated, all 1.0) | tie |

The pipeline arm wins on `citation_url_check` (10.3% vs 3.1%) and
non-empty output (99.2% vs 85.9%) but loses badly on the two judge
axes. Reading those together: the verifier is doing what it was told
to do — *insist* on cited URLs in the answer — but the way it
rewrites the answer to satisfy that rubric (or to redact things it
can't quote-verify) destroys judge-perceived correctness.

## H4 attribution distribution (harness side)

`composition_attribution` for COMP-CLOUD-WINNERS-001 (n=128
pipeline-arm cells; single-agent arm is not composition and is not
labeled):

| attrib | rule_fired | n |
|---|---|---|
| verifier | verifier_stripped_all_citations | (majority) |
| both | mixed_grounding_eval_failed | 8 |
| researcher | no_researcher_citations | 2 |
| unknown | — | 0 |

The labeler ran clean: 0 unknowns, 0 skipped. Distribution is
unimodal at `verifier`, which is the expected shape if the verifier
is over-correcting — and consistent with the per-evaluator delta
above (single-agent wins quality + research_grounded; pipeline wins
citation but only after losing the rest).

The pre-reg's H4 gate is **≥0.80 harness-vs-human agreement on n=24**;
the human-labeled set is post-hoc and out of scope here.

## Cross-comparison with EXP-018 (qwen3-14b-q4, local)

Both findings now in tree (F-025 + F-027) let us call the shape:

| metric | EXP-018 (qwen3-14b-q4) | EXP-030 v1 (minimax-m3-cloud) |
|---|---|---|
| pipeline-arm `research_grounded` mean | 0.013 | 0.000 |
| baseline arm | broken (HTTP 400) | 0.063 |
| attribution share — verifier | 23% | 92% |
| attribution share — researcher | 59% | 2% |
| attribution share — both | 19% | 6% |

At qwen3-14b-q4 the researcher was the dominant failure source
(weak model produces no citations to verify). At minimax-m3-cloud
the verifier is the dominant failure source (strong researcher
produces citations; verifier strips them). **The bottleneck moved
with the model tier** — which is what the H1 amendment in the
plan-mode plan implicitly predicted but the magnitude is worse
than expected.

## What this means

- **The "researcher → verifier" shape as currently authored is not a
  net positive at the cloud tier.** Single-agent with the same tool
  union beats it on judge correctness and judge research-grounding.
- **The verifier body's system prompt is the next variable.** The
  current prompt (`packages/lab-bodies/src/lab/bodies/verifier/verifier.py`)
  instructs the verifier to "for each citation call `quote()`; for
  any URL in answer not in citations call `link_check()`" and to
  report `verified_citations` + `deviation_signals`. Empirically the
  verifier is reading that as license to **strip uncited claims and
  unquoteable URLs**, leaving an answer that the rubric judge then
  scores as incomplete. The verifier needs a "preserve, don't
  scrub" amendment.
- **The harness is exercised.** 254 cells through researcher (cloud)
  → verifier (cloud) → persistence → attribution → 4 evaluators ran
  end-to-end without an infrastructure failure (2 cell errors out of
  256 = 0.8% — within EXP-018's same baseline). All the wiring laid
  down for EXP-018 (composition_attribution, research_grounded_judge,
  STAGE_REGISTRY, closure-factory tool binding) survives a real
  cloud sweep.
- **Citation-only deployable.** If the only thing that mattered were
  citation fidelity, pipeline beats single-agent ~3× on
  `citation_url_check`. But citation-only is not what
  `pbs-comp-research-v0.1` rewards.

## Trust caveats per ADR-008

- `trust_level: raw`. Single sweep; one model (cloud); no replication;
  per-axis sub-scores not externally cross-checked.
- Per ADR-021 this is a **partial pre-reg result**: H1 + H4 evaluable
  and verdict-bearing; H2 (human-labeled comparison) untestable
  without the post-hoc set; H3 + H5 vacuously met due to the
  outstanding cost-pricing gap from F-026. **NOT scoreboard-deployable.**

## Followups

- **F-027 EXP-030 v2** (next sweep): revise the verifier system prompt
  to **"never delete a researcher citation; flag it via
  `deviation_signals` and leave it in"**. Re-dispatch
  COMP-CLOUD-WINNERS-002 with the prompt edit and re-grade. Predict:
  pipeline `research_grounded` lifts above 0.06 (single-agent
  baseline); `citation_url_check` may dip (fewer scrubs) but
  `llm_judge_quality` should rise.
- **F-027 EXP-030 v3** (gated on v2 result): if v2 still loses, the
  shape is wrong for this rubric — pivot to `researcher → judge`
  (verifier replaced by a soft-grading judge that ranks researcher
  candidates rather than rewriting them). That is ADR-014 §4
  cyclical territory and aligned with the `chain_of_verification`
  body lineage.
- **n=24 human-labeled attribution set** — the H4 verdict gate.
  Post-hoc work; logged in `docs/log/2026-06-17.md` followups.
- **EXP-026 (research-orchestrator) stays gated.** Was gated on
  EXP-018 CONFIRM; EXP-018 was PARTIAL (F-025) and now EXP-030 v1
  REFUTES. EXP-026 stays planned; it should not dispatch until the
  verifier-shape fix lands.
- **Operational cost-pricing gap (F-026)** still open. Spend cap
  cannot be operationally verified until LiteLLM exposes per-call
  cloud pricing.

## Source artifacts

- MLflow experiment: `COMP-CLOUD-WINNERS-001` (256 cells, 254 done,
  2 error).
- `lab analyze report COMP-CLOUD-WINNERS-001` (per-config block, this
  finding's headline table).
- `lab analyze attribute COMP-CLOUD-WINNERS-001` → composition_attribution
  rows (this finding's attribution table).
- Pre-reg: `docs/exp/EXP-030-comp-composition-with-cloud-winners.md`.
- Scorers: `packages/lab-eval/src/lab/eval/builtin/research_grounded_judge.py`,
  `llm_judge_quality.py`, `citation_url_check.py`.
- Verifier: `packages/lab-bodies/src/lab/bodies/verifier/verifier.py`
  (current system prompt the v2 sweep needs to edit).
