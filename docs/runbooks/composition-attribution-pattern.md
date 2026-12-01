---
doc_id: runbook-composition-attribution-pattern
title: 'Composition attribution: lab pattern for stage-level failure assignment'
zone: lab
kind: guide
status: active
owner: m
created: '2026-06-17'
last_updated: '2026-06-17'
last_verified: '2026-06-17'
tags:
- lab
- guide
- composition
- attribution
- adr-014
- exp-018
depends_on:
- kind: doc
  target: adr-014-composition-multi-agent
- kind: doc
  target: exp-018-comp-scout-synth-research
- kind: doc
  target: runbook-authority-union-trust-pattern
- kind: doc
  target: f-026-exp-029-cloud-bakeoff-preliminary
---

# Composition attribution: lab pattern for stage-level failure assignment

**Pattern.** When a multi-stage composition fails on an eval, the
lab assigns **stage-level blame** to one of `{researcher, verifier,
both, unknown}` via a deterministic rule list on the
`composition_attribution` table. That label is the data product
that feeds EXP-018 hypothesis H4 (verifier value-add over solo
researcher).

The lab makes the labeler a **first-class scorer**, not a
post-hoc analysis. This is the structural difference from
LangChain's pipeline tracing or Inspect AI's per-step recording:
those record traces, the lab records *verdicts*.

## Why a labeler is needed at all

EXP-018 has H4: "for failed pipeline cells, the verifier stage is
responsible for ≥ N% of failures (verifier value-add)." Without
stage-level attribution, the answer is unfalsifiable — the
composition's pass-fail rate alone can't distinguish:

- Researcher returns bad → verifier inherits bad → cell fails.
- Researcher returns good → verifier corrupts/over-prunes → cell
  fails.
- Both stages return plausible-individually but inconsistent
  outputs that compose to a failure.

The labeler implements a rule list that pulls apart these cases
using `pipeline_ok`, `error_stage_name`, and `stage_outputs` from
the cell row, then joined to the rubric eval verdict.

## The rule list (current)

Applied in order; **first match wins**:

1. `pipeline_ok = FALSE and error_stage_name = "researcher"` →
   `attrib = "researcher"`, rule=`stage_error_researcher`.
2. `pipeline_ok = FALSE and error_stage_name = "verifier"` →
   `attrib = "verifier"`, rule=`stage_error_verifier`.
3. `pipeline_ok = FALSE and other / unknown error_stage_name` →
   `attrib = "unknown"`, rule=`stage_error_unknown`.
4. `pipeline_ok = TRUE and rubric eval PASSED` → no row written
   (only failures get attributed).
5. `pipeline_ok = TRUE, eval FAILED, researcher_output["citations"]
   is empty` → `attrib = "researcher"`,
   rule=`researcher_no_citations`.
6. `pipeline_ok = TRUE, eval FAILED, verifier_output["verified_citations"]
   is a strict subset of researcher_output["citations"]` →
   `attrib = "verifier"`, rule=`verifier_pruned_citations`.
7. `pipeline_ok = TRUE, eval FAILED, no other rule matches` →
   `attrib = "both"`, rule=`fallthrough_both`.

The rules are intentionally narrow: the lab prefers
`attrib = "unknown"` over a noisy default. This is checked against
a human-labeled n=24 ground-truth (EXP-018 post-hoc work) before
the H4 calculation is published.

## How the lab implements it

- **Module:** `lab.analyze.attribution.label_pipeline_failures(slug)`.
- **CLI:** `lab analyze attribute <SLUG>` runs the labeler and
  upserts into `composition_attribution(run_id, attrib, rule_fired,
  labeled_at)`.
- **Trigger point:** post-run, after `lab eval apply <SLUG>` lands
  the rubric verdicts. The labeler joins eval_results to the cell's
  `pipeline_ok / error_stage_name / stage_outputs`.
- **Schema:** sidecar table, not a column on experiment_runs. Keeps
  the labeler purely additive and re-runnable (truncate +
  re-label is safe).

## Why the lab differs from published practice

Industry frameworks treat per-stage outputs as **trace data**,
read by a human. The lab makes the labeler a **scorer** because:

- A repeatable labeler is the only way to publish H4 with a
  statistical claim. A trace-and-look approach doesn't scale and
  isn't auditable.
- The rule list is itself an output of the experiment — if rule 5
  ("researcher no citations") fires 80% of the time, that IS the
  finding, even if rule 6 was the one the pre-reg expected to
  dominate.
- Stage-level attribution generalizes to other compositions
  (blackboard, MoA, supervisor) with a rule swap — the labeler is
  the seam, not the rule list.

No published agent-eval framework I've found ships a stage-level
attribution scorer as first-class. Inspect AI has per-step
recording but no canonical verdict-assignment; LangSmith logs
traces but the user reads them. The lab pattern is novel.

## When NOT to use this pattern

- **Single-stage compositions** (one body, one call). No
  attribution to assign — use the rubric verdict directly.
- **Compositions where stages don't have independent semantic
  meaning** (e.g. CoT inside a single body, MoA where layers are
  homogeneous). Stage-level attribution is meaningless; use the
  per-call evaluator's score breakdown instead.
- **Real-time gating** (the labeler is batch-mode; it joins
  eval_results which arrives after the cell). For real-time,
  use the cell's `pipeline_ok` flag directly.

## Extending the rule list

When adding a new composition shape (blackboard, MoA, supervisor):

1. Audit the new shape's `stage_outputs` schema — what's the
   stage's "this looks bad" signal?
2. Add rules **before** rule 7 (`fallthrough_both`) — the
   fallthrough should always be the last one.
3. Ground-truth: hand-label n ≥ 20 examples first. If the new
   rule fires on > 80% of your hand-labels, ship it; if it's
   noisy, narrow it before adding.
4. Document the rule's semantics here and in the docstring.

## Publication potential

Combined with [[runbook-authority-union-trust-pattern]] and
[[runbook-contamination-probe-methodology]], the
composition-attribution pattern rounds out the lab's three novel
methodology contributions:

- Trust = union(node tiers) (authority-union)
- Eval = paired probe always (contamination probe)
- Composition QA = stage-level labeler (this pattern)

These are the components of a credible *Methods for Deploying
Multi-Agent Systems* paper. Status: F-026 first, then the methods
paper draft can pull from all three runbooks plus the EXP-018 H4
result.
