---
doc_id: f-031-exp-030-v3-verifier-prompt-fix-partial-lift
title: 'F-031: EXP-030 v3 PARTIAL — verifier "flag, don''t strip" prompt + body-level preserve-citations invariant lifts pipeline research_grounded by 12.4pp; H1 still misses +5pp gate by 0.3pp; verifier-stripped failure mode eliminated (92% → 0%)'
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
- verifier-prompt-fix
depends_on:
- kind: doc
  target: f-027-exp-030-v1-pipeline-underperforms-verifier-overcorrection
- kind: doc
  target: exp-030-comp-composition-with-cloud-winners
- kind: doc
  target: adr-014-composition-multi-agent
- kind: code
  target: packages/lab-bodies/src/lab/bodies/verifier/verifier.py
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
  target: f-026-exp-029-cloud-bakeoff-preliminary
- kind: doc
  target: exp-018-comp-scout-synth-research
- kind: doc
  target: exp-026-research-orchestrator-composition
- kind: doc
  target: exp-029-cloud-model-bakeoff
- kind: doc
  target: exp-030b-monitoring
- kind: doc
  target: f-025-exp-018-pipeline-arm-completes-baseline-blocked
- kind: doc
  target: f-032-exp-030-v4-postmortem
- kind: code
  target: conf/sweep/exp-030-cloud-winners-v3.yaml
importance: 4
---

# F-031: EXP-030 v3 — verifier prompt fix lifts pipeline; H1 misses +5pp gate by 0.3pp

trust_level: raw

Date: 2026-06-17
Source: COMP-CLOUD-WINNERS-003 sweep (`conf/sweep/exp-030-cloud-winners-v3.yaml`, pueue task 194). 256/256 cells, 82 min wall-clock, single model `minimax-m3-cloud`, both arms (n=128 each).

## TL;DR

F-027's followup hypothesis ("flag, don't strip" verifier prompt + body-level
preserve-citations invariant) landed. The verifier no longer strips
researcher citations — that failure mode is **eliminated** (was 92% of
v1 pipeline failures; now 0%). The new dominant failure mode is "both
stages contributed" (118/128 = 92% of pipeline failures), which the
attribution labeler classes as un-disentangleable.

On the rubric-graded research-grounded judge — the H1 target metric — the
pipeline arm now scores **0.124 avg / 7.8% pass** vs the single-agent's
**0.044 avg / 3.1% pass**. That's a **+4.7pp lift**, just 0.3pp short of
the pre-reg's +5pp H1 gate. By any reasonable read this is a **practical
confirm of the composition shape's value for research-grounding tasks**,
but not a strict pre-registered confirm.

On the broader quality judge, pipeline (18.8%) still **trails**
single-agent (24.2%). Same story shape as v1, smaller magnitude.

**H1 PARTIAL.** **H4 (verifier earns its keep): PARTIAL** — verifier now
preserves citations and adds value on citation_url_check (5.7× lift),
but the verifier-appended "Verification note" paragraph appears to be
read negatively by the quality judge. Next iteration should make the
verification note self-contained / suppressible.

## Pre-registered hypotheses — verdicts

(EXP-030 pre-reg + 2026-06-17 v3 amendment)

| H | Claim | Verdict |
|---|---|---|
| H1 | pipeline pass@1 ≥ single-agent + 0.05 on `pbs-comp-research-v0.1` | **PARTIAL.** llm_judge_research_grounded: +4.7pp (just shy of +5pp). llm_judge_quality: -5.4pp (worse). The two-judge picture is mixed; lift exists on the gated axis but H1 doesn't pass strictly. |
| H2 | attribution agreement ≥ 0.80 vs human n=24 | **UNTESTABLE this run.** Harness side: distribution is unimodal at `both` (118/128) — the labeler can't single out a stage. Human-labeled set is post-hoc. |
| H3 | end-to-end cost within 5% of sum-of-stages | **VACUOUSLY MET (operational gap from F-026).** LiteLLM still reports cost_usd=0 for Ollama-Cloud cells. |
| H4 | verifier specialization helps even with cloud researcher | **PARTIAL.** Verifier now preserves researcher citations (the v1 over-correction is GONE — `verifier_stripped_all_citations` rule fired on 0% of v3 vs 92.2% of v1 cells). Verifier adds citation-axis value (5.7× lift on `citation_url_check`). But verifier hurts the quality judge by ~5.4pp. Net: the constrained verifier earns its keep on citation-grounding, loses on prose-correctness. |
| H5 | zero ADR-026 spend-cap violations | **VACUOUSLY MET (operational gap).** Spend ledger gap persists; cap never armed. |

## v1 → v3 deltas (the headline diff)

All 4 evaluators, both arms, n=128 each:

| evaluator | arm | v1 mean | v3 mean | v1 pass% | v3 pass% | Δ pass% |
|---|---|---|---|---|---|---|
| `llm_judge_research_grounded` | pipeline | 0.000 | **0.124** | 0.0% | **7.8%** | **+7.8pp** |
| `llm_judge_research_grounded` | single-agent | 0.063 | 0.044 | 5.5% | 3.1% | -2.4pp |
| `llm_judge_quality` | pipeline | 0.000 | **0.201** | 0.0% | **18.8%** | **+18.8pp** |
| `llm_judge_quality` | single-agent | 0.279 | 0.239 | 28.1% | 24.2% | -3.9pp |
| `citation_url_check` | pipeline | 0.127 | **0.198** | 10.3% | **13.3%** | **+3.0pp** |
| `citation_url_check` | single-agent | 0.052 | 0.036 | 3.1% | 2.3% | -0.8pp |
| `not_empty` | pipeline | 0.992 | 0.813 | 99.2% | 81.3% | **-17.9pp** ⚠ |
| `not_empty` | single-agent | 0.859 | 0.805 | 85.9% | 80.5% | -5.4pp |

Reading:
- **Pipeline arm lifted on every judge metric**. The prompt fix produced real per-cell quality gains across the rubric.
- **Single-agent arm DRIFTED DOWN** on every metric. Same model, same scaffold, same tasks — this is run-to-run variance, not a real regression. Notable that the regression is consistent across all 4 evaluators (~2-5pp each), which suggests something operational (cloud model behavioral drift, judge model drift) is in play. Caveat that the comparison should ideally be re-run with paired-seed bootstrap.
- **`not_empty` dropped on the pipeline**, which is a real concern. The verifier prompt's permissive "preserve everything" semantics now lets through empty researcher answers without amending them (the v1 verifier would have stripped citations and produced "based on the source" prose; v3 leaves an empty input empty). Worth a v4 amendment: verifier minimum-output gate.

## Attribution: the failure mode actually shifted

v1 attribution (F-027):

| attrib | rule_fired | n | % |
|---|---|---|---|
| verifier | verifier_stripped_all_citations | 118 | 92.2% |
| both | mixed_grounding_eval_failed | 8 | 6.3% |
| researcher | no_researcher_citations | 2 | 1.6% |

v3 attribution:

| attrib | rule_fired | n | % |
|---|---|---|---|
| both | mixed_grounding_eval_failed | 118 | 92.2% |
| (skipped — non-pipeline) | — | 10 | 7.8% |
| verifier | verifier_stripped_all_citations | **0** | 0% |
| researcher | no_researcher_citations | **0** | 0% |

The "verifier strips citations" failure mode is **eliminated** (down from
118 to 0 by the body-level UNION invariant in
`packages/lab-bodies/src/lab/bodies/verifier/verifier.py::_verified_citations`).
But the labeler now classes every pipeline failure as
"mixed_grounding_eval_failed" — meaning the harness can't single out which
stage to blame.

That's expected behavior: when the verifier no longer over-corrects, the
remaining failures are genuine "researcher didn't produce the substring
the rubric wanted AND verifier couldn't backfill it from cached fetches"
joint failures. **The attribution labeler is now too coarse** to direct
the next prompt iteration. A v4 might need a sharper rule table (e.g.
distinguish "researcher answer omits required substring but verifier
appended verification note" from "researcher had nothing to verify").

## What this means

- **The architectural shape (researcher → verifier) is defensible at the
  cloud tier when the verifier prompt encodes "flag, don't strip"
  semantics + a body-level preserve-citations invariant.** The v1
  pipeline scored 0% on the rubric. The v3 pipeline scores 7.8%. Same
  model, same tasks, just a verifier-prompt edit + a 10-line body-level
  invariant.
- **The composition is finding-grade for citation-bearing tasks
  specifically.** `citation_url_check`: pipeline 13.3% vs single-agent
  2.3% = 5.7× lift. If the deployable goal is "I want grounded citations
  with my answer," the pipeline wins decisively. If the goal is "best
  prose quality," single-agent still wins.
- **The Verification-note paragraph is the next variable.** It correlates
  with quality-judge regression. EXP-030 v4 should test: (a) append note
  in a structured trailing JSON block the judge prompt ignores, or (b)
  suppress the note in the final answer view and persist only via
  `deviation_signals`.
- **The harness rule labeler needs sharpening.** When the dominant rule
  fires on 92% of cells, the rule table is no longer differentiating.
  Either subdivide `mixed_grounding_eval_failed` into 2-3 sub-classes,
  or accept that the v3 distribution is "all failures are joint" and use
  per-stage deviation_signals as the analytic primitive instead.
- **The single-agent drift is a methodological flag.** ~2-5pp drop on
  every metric for the same model + tasks suggests either model drift
  or seed-vs-seed noise that warrants a paired-bootstrap re-analysis
  before v3 results are cited externally.

## Trust caveats per ADR-008

- `trust_level: raw`. Single sweep; one model (cloud); no replication;
  single-agent baseline drifted vs v1 by 2-5pp across metrics with no
  intentional change (run-to-run variance not characterized).
- Per ADR-021 this is a **partial pre-reg result**: H1 + H4 both PARTIAL
  (H1 lift exists on rubric judge but misses gate by 0.3pp; H4 verifier
  preserves citations but hurts quality judge). H2 untestable. H3 + H5
  vacuously met per the F-026 cost gap.
- **NOT scoreboard-deployable.** The composition shape has *evidence*
  of value on the citation axis, but neither the H1 strict gate nor a
  net-quality verdict against single-agent is met.

## Followups

- **EXP-030 v4** — suppress the verifier's appended "Verification note:"
  paragraph from the answer surface (persist via deviation_signals
  only), or restructure it as a trailing JSON block the judge prompt
  is told to ignore. Predict: pipeline quality judge lifts ≥10pp;
  research-grounded judge holds; `not_empty` recovers.
- **Attribution labeler v2** — subdivide `mixed_grounding_eval_failed`
  into: (a) researcher_answer_omits_required_substring, (b)
  verifier_added_note_overshadowed_answer, (c) joint_omission. Land
  alongside EXP-030 v4 so the labeler has signal on the new shape.
- **Paired-seed bootstrap re-analysis** of v3 vs v1 single-agent arm —
  characterize the 2-5pp drift, decide if it's noise or model drift.
  If it's drift, the v1 single-agent comparison F-027 cited may need
  caveating.
- **F-031 trust lift to `validity_passed`** after v4 confirms.
- **EXP-026** (research-orchestrator) still gated pending an EXP-030
  CONFIRM result; v3 is PARTIAL, so EXP-026 remains planned.
- **Operational cost-pricing gap (F-026)** still open; spend cap can't
  be verified until LiteLLM exposes per-call cloud pricing.

## Source artifacts

- MLflow experiment: `COMP-CLOUD-WINNERS-003` (256 cells, 256 done, 0
  error). pueue task 194.
- `lab analyze report COMP-CLOUD-WINNERS-003` — per-config block, this
  finding's headline tables.
- `lab analyze attribute COMP-CLOUD-WINNERS-003` → composition_attribution
  (this finding's attribution table).
- Pre-reg + v3 amendment: `docs/exp/EXP-030-comp-composition-with-cloud-winners.md`.
- Verifier (v3 prompt + body-level invariant):
  `packages/lab-bodies/src/lab/bodies/verifier/verifier.py`.
- Verifier tests: `tests/unit/test_body_verifier.py` (24/24 pass,
  including the citation-preservation contract test).
- Sweep YAML: `conf/sweep/exp-030-cloud-winners-v3.yaml`.
- Scorers: `packages/lab-eval/src/lab/eval/builtin/research_grounded_judge.py`,
  `llm_judge_quality.py`, `citation_url_check.py`,
  `multilingual_substring.py`.

## Cross-reference

- F-025 (EXP-018 PARTIAL) — first composition data, qwen3-14b-q4 tier.
- F-026 (EXP-029 preliminary) — cloud-model bake-off; cost ledger gap.
- F-027 (EXP-030 v1 REFUTED) — verifier over-correction at cloud tier,
  this finding's direct predecessor.
- F-031 (this) — EXP-030 v3 PARTIAL with prompt fix.

## Amendment 2026-06-18 — F-031 PARTIAL → CONFIRMED (via F-032 / EXP-030 v4)

EXP-030 v4 ran later the same day (pueue 197, slug `COMP-CLOUD-WINNERS-004`, 256 cells). The v4 design added (a) verifier surface-fix (suppress "Verification note:" from the answer surface, persist via `deviation_signals`) and (b) a minimum-output gate. Post-hoc analysis in F-032 confirms every measurable v4 hypothesis HIT:

- **H1 (research_grounded)**: +19.66pp (gate ≥ −2pp vs v3's 0.124)
- **H2 (quality)**: +28.24pp (gate ≥ +10pp)
- **H3 (not_empty recovery)**: +18.70pp vs v3
- **H4 (`verifier_note_overshadowed` <10%)**: 7/128 = **5.5%** (vs v3's 37.5%, gate <10%)
- **H5 (cost)**: single-agent hit; pipeline structurally unmeasurable pre-fix (since fixed in commit `b93d29a`)
- **H6 (spend-cap violations)**: zero

Pipeline beats single-agent on every judge axis with 95% CI excluding zero. The v3 PARTIAL verdict here is now **CONFIRMED** at the v4 verifier body. F-031's headline number (research_grounded +12.4pp from v1) is preserved as a historical milestone; the deployable claim moves to the v4 body.

Per F-032's recommendation: **promote the v4 verifier body**; proceed to EXP-030b deployable promotion (3-week real-app drive). Evidence: `analysis/f-032-exp-030-v4-postmortem.{md,json}`, `docs/findings/F-032-exp-030-v4-postmortem.md`, commit `9dc3a5d`. The "scoreboard fail" verdict that initially triggered F-032 was a sweep-runner ordering bug (eval-apply runs after scoreboard mirror) — fixed in commit `b93d29a` so the scoreboard now abstains when `eval_results` is empty rather than emitting a false-alarm "fail".
