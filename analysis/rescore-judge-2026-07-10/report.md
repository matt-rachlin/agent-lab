---
doc_id: rescore-judge-2026-07-10
title: Judge-metric re-scoring after the parse_judge_score fix (27339b5)
zone: lab
kind: guide
status: active
owner: m
created: '2026-07-10'
last_updated: '2026-07-10'
tags:
- lab
- guide
- analysis
- judge
- rescore
---
# Judge-metric re-scoring after the parse_judge_score fix (commit 27339b5)

Date: 2026-07-10. Scope: all experiments whose `trajectory_judge` /
`faithfulness` scores were produced by the pre-fix parser
(`parse_judge_response` clamped every rubric-compliant 1-5 JSON reply to
1.0 before the scale was applied). Affected set per the fix commit:
EXP-002, EXP-002b, EXP-003b, EXP-006, EXP-006b, EXP-013,
EXP-020 (DB slug `RAG-HELD-OUT-001`), and finding F-006.

Method: `scripts/rescore_judge_20260710.py` (no LLM calls). It enumerates
every judged cell in `agent_logs.turns->score_breakdown`, attempts to
re-parse a raw 1-5 score from the persisted text with the corrected parser
(`lab.eval.judge.parse_judge_score` + `rescale_to_unit(scale="one_to_five")`),
and verifies by sampling MinIO traces that no fuller judge record exists.
Raw data: `rescore_data.json`, `coverage.csv`, `cells.csv` alongside this file.

## Headline: raw judge replies were never persisted — 0% recoverable

The pre-fix pipeline persisted only `{value (post-clamp), explanation
(reasoning sentence)}` per judged cell. Every other candidate store was
checked and is empty of judge output:

| evidence source | checked | raw judge reply present? |
|---|---|---|
| `agent_logs.turns->score_breakdown` | all 828 judged cells | no — clamped value + reasoning sentence only; 0/828 explanations contain a `score: N` pattern |
| MinIO trace JSONL (`s3://lab/runs/...` `trajectory.jsonl`) | sampled 3/exp, all 6 exps + schema review | no — record types are `header/messages/turn/footer`; footer carries a bare `score` float only |
| `eval_results` (raw jsonb) | all affected slugs | no rows at all for these experiments |
| `llm_call_trace` | whole table | empty (0 rows) |
| MLflow runs | sampled | metrics only, no artifacts |
| inspect-ai `.eval` logs | code path | written to `tempfile.TemporaryDirectory` and deleted (`lab/sweep/runner/agent_cell.py`) — never persisted |

The reasoning sentence survives because the old parser returned it
separately; the numeric score inside the JSON reply was clamped in memory
and the original text discarded. Re-parsing is therefore impossible: the
information was destroyed at parse time, not at storage time.

## Coverage table

Status buckets (corrected-parser semantics): **PINNED** = persisted 1.0,
raw score was any of 1-5, unknowable; **EMPTY** = "empty judge response",
correctly NOANSWER now (was scored 0.0 and averaged in);
**UNPARSEABLE** = truncated reply snippet persisted (e.g. `'{"score":'`),
no score recoverable; **STRUCTURAL** = scorer NOANSWER by design (no
retrieved chunks to judge), not a parser artifact.

| exp | metric | judged cells | recoverable | PINNED (1.0) | EMPTY | UNPARSEABLE | STRUCTURAL / error |
|---|---|---|---|---|---|---|---|
| EXP-002 | trajectory_judge | 40 | **0 (0%)** | 39 | 1 | 0 | 0 |
| EXP-002b | trajectory_judge | 8 | **0 (0%)** | 8 | 0 | 0 | 0 |
| EXP-003b | trajectory_judge | 40 | **0 (0%)** | 16 | 22 | 2 | 0 |
| EXP-003b | faithfulness | 20 | **0 (0%)** | 4 | 11 | 0 | 5 structural |
| EXP-006 | trajectory_judge | 24 | **0 (0%)** | 24 | 0 | 0 | 0 |
| EXP-006b | trajectory_judge | 24 | **0 (0%)** | 24 | 0 | 0 | 0 |
| EXP-013 | (any judge metric) | 0 | n/a | — | — | — | — |
| EXP-020 | trajectory_judge | 672 | **0 (0%)** | 669 | 0 | 2 | 1 judge-timeout |

**Conclusion: all pre-fix judge scores are INVALIDATED and the metrics are
unrecoverable from persisted data.** The re-scored value for every judge
metric below is "no valid score" — deltas are against that.

## Per-experiment: original vs re-scored, verdict impact

### EXP-002 — trajectory_judge on `code-read-and-explain`

Reported in `analysis/EXP-002/{trajectory_judge.csv,verdicts.md,SUMMARY.md}`
and `docs/reports/report-exp-002-verdicts.md`:

| model | original mean (n=8) | re-scored | delta |
|---|---|---|---|
| qwen3-14b-q4 | 1.000 | no valid score | metric invalidated |
| llama3.1-8b-q4 | 0.875 | no valid score | metric invalidated |
| gpt-oss-20b-cloud | 1.000 | no valid score | metric invalidated |
| glm-5.1-cloud | 1.000 | no valid score | metric invalidated |
| gpt-oss-120b-cloud | 1.000 | no valid score | metric invalidated |

The 0.875 was 7 pinned-1.0 + 1 empty-reply-scored-0.0 — both components
are artifacts. Counter-evidence that the pins are false: pinned cells carry
reasoning like *"The agent wrote an incorrect explanation of the function
despite using the tools correctly"* against a recorded 1.0.

**Verdict impact: none.** H1-H4 are all deterministic
(`tool_correctness`, `end_state`, cost/latency); `trajectory_judge` fed no
hypothesis. EXP-002's conclusions stand; only the judge slice is void.

### EXP-002b — trajectory_judge (8 cells)

No judge number was ever published (no analysis artifacts; F-008 retracted
2026-06-14; the doc's 2026-07-09 audit note says the sweep never ran).
The lab DB does hold 96 done `EXP-002b` runs from 2026-05-27 (qwen3-14b-q4)
including 8 judged cells, all pinned 1.0 — flagged here once as a
discrepancy with the audit note, not re-litigated. **Verdict impact: none**
(nothing was concluded from this experiment).

### EXP-003b — faithfulness on `rag-bash-faithful-answer-shopt` (feeds F-006 H3)

Reported (F-006 §H3): with-kb mean faithfulness **0.267** (15 scored / 20);
without-kb UNDEFINED (structural). Re-scored composition of those 15
"scores": 4 pinned-1.0 (qwen3-14b) + 11 empty-replies-scored-0.0 (cloud +
locals). Under corrected semantics: **0 valid faithfulness scores in either
arm** (4 unknowable, 16 NOANSWER).

- H3 verdict was UNDEFINED and **stays UNDEFINED** (a fortiori — now zero
  scores instead of an undefined delta).
- The *informational* within-arm claim in F-006 ("4/4 qwen3-14b-q4 seeds
  score 1.0 (faithful), 11/11 cloud + smaller-local cells score 0.0
  (unfaithful or judge-empty)") is **INVALIDATED in both directions**: the
  1.0s were clamp artifacts (one pinned cell's own reasoning reads *"The
  response makes an unsupported claim not backed by any retrieved
  passage"*), and the 0.0s were empty replies that should have been
  NOANSWER, not zeros.
- `trajectory_judge` (40 cells on `rag-bash-param-expansion-forms`) was
  collected but never reported; also invalid (16 pinned / 22 empty /
  2 truncated).

**Verdict impact: H1, H2, H4 (end_state / kb_query counts, deterministic)
unchanged; H3 unchanged in verdict, changed in basis.**

### EXP-006 / EXP-006b — trajectory_judge (24 cells each)

All 24+24 judged cells pinned at 1.0; raw scores unrecoverable. The judge
column appears only in `analysis/EXP-006*/per_cell.csv`; it feeds no
number in SUMMARY.md / verdicts.md and no hypothesis (H1-H4 are
end_state/latency/token-based). **Verdict impact: none.** F-009 and the
6b re-anchor conclusions stand.

### EXP-013 (FT-TOOLCALL-001) — no judge-scored metric exists

Listed as suspect in the fix commit; audit result: **not judge-dependent.**
Zero judged cells in the DB (no `experiment_runs` under any EXP-013 slug).
Its training-data "faithfulness cross-checks" are deterministic filters
(alignment / truncation / recovered-call, `/data/lab/ft/build_sft_dataset.py`)
— not `parse_judge_*` paths — and trajectory selection used
`end_state == 1.0` only. H1-H4 rest on BFCL AST, pass@1, and mechanical
trajectory_audit classifiers. **Verdict impact: none; suspect flag cleared.**

### EXP-020 (RAG-HELD-OUT-001) — trajectory_judge (672 cells)

Reported (EXP-020 Results §Surprises, `analysis/EXP-020-rag-held-out/summary.md`):
"trajectory_judge non-discriminating — pass=1.0 on 669/671 judged cells
(mean 0.997) vs true end_state 0.614, 38.9% disagreement (F-035 red flag)".

Re-scored: 669 pinned (unrecoverable), 2 unparseable-truncated, 1
judge-timeout. The doc's own instinct was right to exclude the judge from
the headline — and the "non-discrimination" is now **root-caused as the
parser clamp, not a property of the judge model or rubric**. The
38.9% judge-vs-end_state disagreement was a measurement artifact.

**Verdict impact: none.** PARTIAL (H1-pending), the H2 FAIL, and the H3
MIXED readings all use programmatic `end_state` only. The flagged
follow-up "pre-registered probe of the non-discriminating judge" is
**superseded** by the parser fix (a fresh judge pass post-fix would answer
it directly if still wanted).

### F-006 — finding disposition

- Core claims (EXP-003a retrieval quality; EXP-003b H1/H2/H4 on
  end_state/kb_query) are untouched — no judge input.
- §H3 numbers (with-kb mean 0.267, the qwen3-faithful/cloud-unfaithful
  split) annotated as invalidated; H3 remains UNDEFINED.
- The EXP-020 held-out re-check of F-006 (2026-07-08) was already
  judge-free in its headline.

**F-006 conclusion stands.**

## Verdict-survival summary

| exp / finding | conclusion depended on judge metric? | conclusion after re-score |
|---|---|---|
| EXP-002 | no (H1-H4 deterministic) | **stands** |
| EXP-002b | nothing concluded | n/a |
| EXP-003b | H3 only, already UNDEFINED | **stands** (H1/H2/H4 unchanged; H3 still UNDEFINED) |
| EXP-006 | no | **stands** |
| EXP-006b | no | **stands** |
| EXP-013 | no (no judge metric exists) | **stands** |
| EXP-020 | no (judge excluded from headline) | **stands** (judge anomaly root-caused) |
| F-006 | H3 informational slice only | **stands** (within-arm faithfulness claim withdrawn) |

## Re-run candidates (per instruction: noted, NOT executed)

**None required.** No experiment's conclusion materially depended on a
judge metric, so no re-run is mandated by this re-score.

Optional, if the signal ever becomes load-bearing: full conversation
transcripts ARE persisted (trace JSONL `messages` records), so any judged
slice can be **re-judged from persisted trajectories** with the fixed
`run_judge(scale="one_to_five")` at the cost of new LLM calls. The only
slice with a live consumer would be EXP-003b faithfulness / F-006 H3
(20 cells) and, if the EXP-020 judge follow-up probe is pursued, its
672-cell slice.

## Post-fix hygiene notes

1. Post-fix, `JudgeOutcome.raw_score` is persisted in Score metadata going
   forward — the destroyed-at-parse failure mode is closed.
2. Empty judge replies now surface as NOANSWER instead of 0.0 — historical
   means that averaged empty-reply zeros (EXP-002 llama 0.875; EXP-003b
   faithfulness 0.267) were biased even independently of the clamp.
3. Affected docs amended 2026-07-10 with dated post-fix notes (originals
   struck through, not deleted): EXP-002, EXP-002b, EXP-003b, EXP-006,
   EXP-006b, EXP-013, EXP-020, F-006.
