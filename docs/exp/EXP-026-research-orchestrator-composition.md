---
doc_id: exp-026-research-orchestrator-composition
title: 'EXP-026: research-orchestrator composition — N parallel researchers + verifier merge, testing the composition primitives at fan-out scale (gates on EXP-018 CONFIRM)'
zone: lab
kind: exp
status: planned
owner: m
created: '2026-06-16'
last_updated: '2026-06-16'
last_verified: '2026-06-16'
tags:
- lab
- exp
- composition
- research-orchestrator
- depth-vs-width
- adr-014
depends_on:
- kind: doc
  target: adr-014-composition-multi-agent
- kind: doc
  target: exp-018-comp-scout-synth-research
- kind: code
  target: packages/lab-platform/src/lab/platform/composition.py
- kind: code
  target: packages/lab-bodies/src/lab/bodies/verifier/
- kind: doc
  target: exp-027-code-reviewer-deployable
---

# EXP-026: research-orchestrator composition

Date created: 2026-06-16
Pre-registered: this commit
Status: planned (gated on EXP-018 CONFIRM)

## Background

EXP-018 tests a 2-stage linear pipeline (researcher → verifier). If H4
attribution holds, the next-level question is **width**: does N parallel
researchers + a verifier-merge produce better answers than the
linear-deep-1 pipeline?

ADR-014 §1 / §7 names cyclic / peer compositions as **deferred** — but
N-parallel followed by a merge is **NOT** peer / cyclic. It's a
**fan-out + reduce** topology, the natural next primitive after linear
pipeline. `lab.platform.composition.pipeline` can compose it today as
`pipeline([(parallel_researchers_as_tool), (verifier_merge)])` where the
first stage is an `agent_as_tool` that internally fans out.

This EXP measures whether fan-out + merge:

- helps (lift over linear-pipeline) — H1
- preserves attribution (the merge stage can label which researcher
  contributed which fact) — H2
- preserves cost transparency (sum of parallel costs is at most 2× the
  best researcher's cost; coordination overhead bounded) — H3

## Hypothesis

- **H1 (width-lift)**: N=3 parallel researchers + verifier-merge has
  pass@1 ≥ linear-pipeline pass@1 + 0.05 on the same
  `pbs-comp-research-v0.1` suite EXP-018 uses. (Re-uses the suite for
  apples-to-apples.)
- **H2 (per-source attribution)**: the verifier's `verified_citations`
  carries a `source_researcher_id` field. ≥0.80 agreement vs a
  human-labeled per-citation attribution set (n=24, post-hoc).
- **H3 (cost bound)**: total cost ≤ 2.5× best-single-researcher's cost
  (i.e., parallelism doesn't blow up tokens > N× the best, but stays
  near a small constant of best-researcher because not all 3 redo all
  searches).
- **H4 (composition primitive holds)**: zero pipeline-error cells in the
  fan-out stage. (Validates that `agent_as_tool` + `pipeline` compose
  cleanly to fan-out + reduce.)

## Method

### Body changes

- `lab.bodies.verifier`: add an optional `source_researcher_ids: list[str]`
  parameter to `verify(...)` so the merge stage can carry per-researcher
  provenance. Backward compatible (None = single-source mode).

### Composition wiring

New stage entries in `STAGE_REGISTRY`:

- `parallel_researchers`: a stage that internally runs N synthesizer
  instances on the same question (different seeds for diversity) and
  returns a merged `{researchers: [{answer, citations, tool_results,
  source_id}, ...]}` dict.
- `verifier_merge`: a verifier variant that consumes the merged dict and
  produces `{verified_answer, verified_citations_with_source,
  deviation_signals}`.

### Arms

- **Arm A — width-3**: `pipeline([("parallel_researchers", ...),
  ("verifier_merge", ...)])` with N=3 internal researchers.
- **Arm B — width-1 baseline (= EXP-018 pipeline arm)**: the existing
  researcher → verifier pipeline.

### Seeds and N

16 tasks × 8 outer seeds × 2 arms = 256 cells. Each width-3 cell
internally runs 3 researcher sub-calls; total researcher runs = 16 × 8 ×
(3 + 1) = 512 vs EXP-018's 16 × 8 × 1 = 128, so the cost ceiling is real.

## Success / failure criteria

- **CONFIRMED**: H1 + H2 + H3 + H4 all pass. → ADR-014 §7 unlocks
  "fan-out + reduce" as a registered first-class composition primitive;
  packaging it as `lab.platform.composition.fan_out_merge` becomes a
  follow-on PR.
- **PARTIAL**: H1 + H4 pass; H2 fails. The body works but per-source
  attribution is too noisy. Useful as "more answers" but not for credit
  assignment.
- **REFUTED**: H1 fails — width doesn't help on this task class. Useful
  null result; documents that linear pipelines are not the bottleneck.

## Out of scope

- **Adversarial / debate compositions** (still deferred per ADR-014 §7).
- **Different researchers** (e.g., gemma4-12b in parallel with
  qwen3-14b-q4). Single-model controls for capability; the EXP is about
  topology, not heterogeneity.

## Followups gated on this result

- **CONFIRMED** → first-class `fan_out_merge` primitive in
  `composition.py`. EXP-027 tries it on a harder task class.
- **REFUTED** → write a "width didn't help" finding and pivot the
  composition track to depth-3 linear (researcher → analyst → verifier).

## Gating notes

This EXP is **NOT runnable until EXP-018 lands CONFIRMED or PARTIAL**
(via H4 attribution). If EXP-018 REFUTES via H4, the H2 of this EXP is
not meaningfully testable, and the EXP must be re-pre-registered.
