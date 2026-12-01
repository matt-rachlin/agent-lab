# EXP-030 v3 attribution — labeler v2 re-label

Generated: 2026-06-18.
Source: `lab.analyze.attribution.label_pipeline_failures("COMP-CLOUD-WINNERS-003")` after the v2 sub-rule subdivision landed.
Companion JSON: `analysis/exp-030-v3-attribution-v2.json`.

## Setup

EXP-030 v3 (`COMP-CLOUD-WINNERS-003`, pueue task 194) had 128
pipeline-arm cells. The pre-v2 labeler classed 118/128 (92.2%) as
`both / mixed_grounding_eval_failed` and skipped 10 clean successes.
That single bucket was too coarse to direct EXP-030 v4 prompt iteration
(F-031 §Followups).

The v2 labeler subdivides the 5c bucket by inspecting answer-surface
text on top of the existing citation-list checks:

- `joint_omission` — both `researcher.answer` and `verifier.verified_answer` are empty / whitespace-only.
- `researcher_omits` — researcher answer empty / whitespace-only but verifier produced a non-empty `verified_answer`.
- `verifier_note_overshadowed` — `verified_answer` contains the literal `"Verification note:"` marker (the v3 verifier's appended paragraph).
- `mixed_grounding_eval_failed` (fallback) — none of the above; preserved verbatim for back-compat with v1/v2 historical analyses.

Sub-rule priority is checked in the order above (joint first, then researcher_omits, then verifier note, then fallback).

## Counts

| attrib | rule_fired | n | % of labeled (118) | % of cells (128) |
|---|---|---:|---:|---:|
| both | mixed_grounding_eval_failed (fallback) | 65 | 55.1% | 50.8% |
| both | verifier_note_overshadowed | 48 | 40.7% | 37.5% |
| both | researcher_omits | 5 | 4.2% | 3.9% |
| both | joint_omission | 0 | 0.0% | 0.0% |
| (None) | skipped (clean success) | 10 | — | 7.8% |

Total labeled: 118. All landed in the `attrib = "both"` bucket; sub-rule disambiguation is the new signal.

## What this tells EXP-030 v4

- **`verifier_note_overshadowed` (48 / 40.7%) is the single biggest disambiguated failure mode.** This is exactly the failure shape EXP-030 v4 is being designed to fix: suppress the appended "Verification note:" paragraph from the answer surface (persist via `deviation_signals` only) or restructure it as a trailing JSON block the judge prompt ignores. The labeler now has cell-level instrumentation for whether v4 actually moves that bucket.
- **`mixed_grounding_eval_failed` fallback (65 / 55.1%)** is the remaining unresolved coarse bucket. These cells have non-empty researcher answers, non-empty verified answers, and no "Verification note:" marker — meaning the verifier left the answer essentially intact. The pipeline still failed grading, so this is the genuine "verifier didn't make the answer better" mass. A future v3 of the labeler may need to split this further (substring-omission vs prose-quality regression vs judge-disagrees-with-citations), but v4 design doesn't need that resolution today.
- **`researcher_omits` (5 / 4.2%)** is small but real. These are cells where the researcher returned an empty answer but the verifier synthesized something anyway. v4 should consider whether the verifier minimum-output gate (mentioned in `docs/log/2026-06-18.md` §Tomorrow #1) interacts with this — the verifier shouldn't be the only producer of grounded prose, but at the moment it sometimes is.
- **`joint_omission` (0)** — no cell in this sweep had both stages emit empty answers. This isn't surprising for the cloud researcher; expect non-zero counts on local 3-7B tier runs.

## Followups for the orchestrator

- After EXP-030 v4 dispatches, re-run `lab analyze attribute COMP-CLOUD-WINNERS-004` (or whatever the v4 slug is) and re-generate this analysis pair against the v4 sweep. Predict: `verifier_note_overshadowed` drops to ~0; the `mixed_grounding_eval_failed` fallback bucket shifts (probably both up and down — verifier-note cells now grade-pass or fall into the fallback).
- The labeler's return dict now includes `rule.<name>` sub-counts. Callers that want the v2 signal can read those without hitting Postgres.
