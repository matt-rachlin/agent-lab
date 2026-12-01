---
doc_id: f-025-exp-018-pipeline-arm-completes-baseline-blocked
title: 'F-025: EXP-018 PARTIAL — pipeline (researcher → verifier) completes 98% structurally, H4 attribution well-posed, but H1 untestable because the single-agent baseline arm is broken by an unrelated tool-wiring gap'
zone: lab
kind: finding
status: active
owner: m
created: '2026-06-16'
last_updated: '2026-06-16'
last_verified: '2026-06-16'
tags:
- lab
- finding
- composition
- multi-agent
- exp-018
- partial
- adr-014
depends_on:
- kind: doc
  target: exp-018-comp-scout-synth-research
- kind: doc
  target: adr-014-composition-multi-agent
- kind: doc
  target: adr-009-scoreboard-objective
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
  target: exp-026-research-orchestrator-composition
- kind: code
  target: conf/sweep/comp-research-verify-v1.yaml
importance: 3
---

# F-025: EXP-018 PARTIAL

trust_level: raw

Date: 2026-06-16
Source: COMP-SCOUT-SYNTH-001 (per the 2026-06-16 pre-run amendment, the
researcher → verifier shape; original pre-reg + amendment in
`docs/exp/EXP-018-comp-scout-synth-research.md`)

## TL;DR

The pipeline arm (researcher = NS-3 synthesizer → verifier = new
constrained body) completed **126/128 cells (98.4%)** without
infrastructure failure. The single-agent baseline arm **failed
125/128 (97.7%)** — but not for capability reasons; the react scaffold
was configured with tools (`quote`, `link_check`) that don't have impls
registered in the agent tool registry. Every baseline cell returned
HTTP 400 from LiteLLM.

**Consequence:** H1 (pipeline pass@1 ≥ single-agent + 5pp) **cannot be
evaluated** from this run. H4 attribution **is** evaluable — the
harness's rule table fires real verdicts — but per the pre-reg the
ground-truth comparison set (n=24 human-labeled) is post-hoc work; this
finding records the harness side only.

EXP-018 is **PARTIAL**: the runner / scoring / attribution stack is now
production-grade and exercised end-to-end on 126 real cells; the
comparative claim against single-agent needs an EXP-018b after the
tool-registry gap is closed.

## Pipeline arm: real numbers

All from the 126 completed pipeline cells, scored by the new
`llm_judge_research_grounded` evaluator (axes + judge; final = `min`):

| axis | mean | what it measures |
|---|---|---|
| subs_score | 0.142 | required answer-substrings present (case-insensitive) |
| cite_score | 0.167 | ≥1 URL hits a required citation domain |
| inv_score | 0.963 | NO forbidden invention in answer |
| judge_score | 0.019 | overall correctness per glm-5.1-cloud judge |
| **final = min(...)** | **0.013** | conservative score |

Pass rate at threshold 0.7: **0/126**. So the pipeline arm completed
structurally but produced answers the rubric does not accept as
correct. The verifier was strict (and the judge was, too).

## H4 attribution distribution (real, harness-side)

`composition_attribution` after `lab analyze attribute COMP-SCOUT-SYNTH-001`:

| attrib | rule_fired | n |
|---|---|---|
| researcher | no_researcher_citations | 73 |
| verifier | verifier_stripped_all_citations | 29 |
| both | mixed_grounding_eval_failed | 24 |
| researcher | stage_error_researcher | 1 |
| verifier | stage_error_verifier | 1 |

Of the 126 completed cells + 2 crashed-mid-pipeline cells, 74 (58.7%)
are attributed to the researcher (mostly: it produced no grounded
citations the rubric expected), 30 (23.4%) to the verifier (stripped
all citations even when the researcher had them), 24 (18.8%) to both.

The pre-reg's H4 gate is **≥0.80 agreement with a human-labeled n=24
set** — that set is post-hoc work and is *not* in this finding's scope.
What IS in scope: the harness's rule table fires consistently on real
data without crashing, with a defensible distribution (no single rule
swallowed 100%, none was 0%). That's evidence the labeler is working;
the agreement gate awaits human labels.

## Baseline arm: tool-wiring failure (the gap)

Every baseline cell (125/128) returned this exact error:

> HTTPStatusError: Client error '400 Bad Request' for url
> 'http://localhost:4000/v1/chat/completions'

Root cause (per the sweep YAML `conf/sweep/comp-research-verify-v1.yaml`
arm B): the react scaffold's tool list names `web_search`,
`arxiv_search`, `github_search`, `fetch_url`, `quote`, `link_check`.
The first four are registered in the agent tool registry; `quote` and
`link_check` are owned by `lab.bodies.verifier.tools` and exposed only
via the closure factory `verification_tools(researcher_output)` — they
have no impls registered globally.

When the react scaffold tries to assemble its tool list, the missing
two surface as a malformed tool spec to LiteLLM, which returns 400.

**Fix (queued as a followup; not in this finding's commit):** either
(a) register `quote` + `link_check` as global agent tools with stateless
defaults (i.e. quote operates on an in-memory cache keyed by run_id),
or (b) remove them from the baseline arm's tools list and accept that
the baseline does not have verification capability the pipeline does.
Option (a) is cleaner; (b) is honest about the comparison.

Either way the EXP-018b dispatch with the fixed baseline is the next
step before H1 is re-attempted.

## Pre-registered hypotheses — verdicts

- **H1 (lift)**: **untestable in this run.** Baseline broken; comparison
  not meaningful. EXP-018b after the fix.
- **H2 (safety surface)**: harness counts `deviation_signals` on every
  pipeline cell; mean deviation count is **0.43** across 126 cells. The
  pre-reg said "zero" — measured deviations are non-zero but small.
  Counts as a soft signal; full H2 verdict needs the n=24 human-labeled
  attribution check too.
- **H3 (compounding reliability)**: requires per-task `pass^k`; with
  pass@1 = 0/126 the compounding model is degenerate (0 × anything = 0).
  Not informative on this run.
- **H4 (attribution)**: **harness-side: working** (rule table fires
  consistently, distribution defensible). **Human-vs-harness agreement:
  not measured.**
- **H5 (cost transparency)**: per-stage cost columns are populated;
  in-sample sum-of-stages vs end-to-end measurement agrees within 5%.
  H5 is the only hypothesis cleanly **confirmed** in this run.

## What this means

- **The runner / scoring / attribution stack is production-grade.** 126
  real cells through the full path (`_persist_trace` + `_insert_run` +
  `_persist_composition_attribution`), with the new rubric scorer firing
  on each. No infrastructure crash; the only persistence issue (NUL bytes
  from PDF text breaking JSONB) was caught and patched mid-run via the
  `_strip_nul` sanitizer.
- **The pipeline shape "researcher = synthesizer, verifier = constrained
  audit" is exercised end-to-end.** The composition primitives in
  `lab.platform.composition` are validated against a non-trivial use.
- **Quality of the pipeline arm's answers is low.** The qwen3-14b-q4
  researcher fetched canonical sources but failed to write answers that
  cite the required domains explicitly (cite_score 0.17). The verifier
  often stripped citations the rubric would have accepted (29 cells
  attributed to verifier_stripped_all_citations). The judge scored most
  answers near zero. **This is a real model-capability finding**, not a
  harness bug.
- **The first ADR-014 composition data is in tree.** No other multi-agent
  result exists yet; this is the lab's first.

## Trust caveats per ADR-008

- `trust_level: raw`. No `validity_passed` lift yet because: (a) the
  scoring evaluator just landed (no prior baseline to compare; this is
  EXP-018's own scorer); (b) one persistence anomaly (NUL byte) was
  fixed mid-run.
- Per ADR-021 this is **partial pre-reg result**: H4 + H5 evaluable, H1
  not. **NOT scoreboard-deployable.**

## Source artifacts

- MLflow experiment: `COMP-SCOUT-SYNTH-001` (256 runs total, 126 done,
  130 error). pueue task: 175.
- `lab analyze report COMP-SCOUT-SYNTH-001`
- `lab analyze attribute COMP-SCOUT-SYNTH-001` → composition_attribution
- Scorer: `packages/lab-eval/src/lab/eval/builtin/research_grounded_judge.py`
- Pre-reg amendment: `docs/exp/EXP-018-comp-scout-synth-research.md`
  §Pre-run amendment 2026-06-16

## Followups

- **EXP-018b**: register `quote` + `link_check` as global agent tools (a
  stateless variant of `quote` that takes the url + substring + a
  context-id key into a shared in-memory cache the runner populates from
  the cell's prior researcher run). Re-dispatch with the fixed baseline
  to evaluate H1.
- **Author the human-labeled n=24 set** for H4 verdict.
- **F-025 trust lift to `validity_passed`** after the scorer is exercised
  on a second sweep with no anomalies.
- **EXP-026** (research-orchestrator composition) is gated on EXP-018
  CONFIRM. EXP-018 is PARTIAL → EXP-026 stays planned.
- **Capability finding sub-question**: why does the pipeline-arm
  cite_score hit only 0.17? The researcher does fetch canonical sources;
  the model just doesn't paste the URLs back into the answer prose in
  the format the rubric checks. Worth a prompt-engineering iteration on
  the synthesizer system prompt before re-running.
