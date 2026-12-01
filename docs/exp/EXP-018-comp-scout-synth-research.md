---
doc_id: exp-018-comp-scout-synth-research
title: 'EXP-018: COMP-SCOUT-SYNTH-001 — first multi-agent experiment (researcher → verifier pipeline vs single-agent baseline)'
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
- multi-agent
- composition
- adr-014
- researcher
- verifier
depends_on:
- kind: doc
  target: adr-014-composition-multi-agent
- kind: doc
  target: adr-012-agent-runtime-deployment
- kind: doc
  target: adr-009-scoreboard-objective
- kind: doc
  target: adr-004-reliability-discipline
- kind: code
  target: packages/lab-platform/src/lab/platform/composition.py
- kind: code
  target: packages/lab-bodies/src/lab/bodies/synthesizer/synthesizer.py
- kind: code
  target: packages/lab-bodies/src/lab/bodies/verifier/verifier.py
- kind: doc
  target: exp-009
- kind: doc
  target: exp-016
- kind: doc
  target: adr-010-research-scout-agent
- kind: doc
  target: adr-021-pre-reg-vs-scoreboard-verdicts
- kind: doc
  target: adr-023-lab-bodies-vs-lab-systems
- kind: doc
  target: exp-013
- kind: doc
  target: exp-019-gemma4-12b-drives-steward
- kind: doc
  target: f-025-exp-018-pipeline-arm-completes-baseline-blocked
- kind: code
  target: conf/sweep/comp-research-verify-v1.yaml
- kind: code
  target: docs/exp/_data/pbs-comp-research-v0.1.yaml
- kind: code
  target: packages/lab-eval/src/lab/eval/builtin/research_grounded_judge.py
- kind: code
  target: packages/lab-sweep/src/lab/analyze/attribution.py
- kind: code
  target: packages/lab-sweep/src/lab/sweep/runner/cells.py
---

# EXP-018: COMP-SCOUT-SYNTH-001 — first multi-agent experiment

Date created: 2026-06-15
Pre-registered: this commit
Status: complete

## Implementation prerequisites

Per `docs/log/2026-06-15.md` "## Stuck on": the EXP-018 sweep YAML names
`composition_pipeline` as a scaffold the runner did not originally know.
Wiring that scaffold into the cell dispatcher in
`packages/lab-sweep/src/lab/sweep/runner/cells.py` is a prerequisite for
`lab sweep run ... v1.yaml` to accept the EXP-018 config.

Checklist (audit P6.7):

- [x] add `composition_pipeline` branch to `runner/cells.py` dispatch
      switch alongside the live `single_turn`, `bfcl`, and `agent`
      branches (landed; see the `is_composition` check + dispatch to
      `_execute_composition_cell_fn`)
- [x] confirm `composition_cell.py` factory produces the pipeline
      instance with the EXP-018 wiring (researcher → verifier per the
      2026-06-16 pre-run amendment; result schema includes `stage_outputs`
      per ADR-014 §`PipelineResult`) — landed 2026-06-16; `STAGE_REGISTRY`
      ships `_researcher_factory` + `_verifier_factory`; persistence +
      attribution side-tables also wired.
- [x] smoke-test against a minimal EXP-018 sweep YAML (single seed, one
      task) end-to-end before launching the full N≥8 run — ran
      2026-06-16 (sweep slug `COMP-SCOUT-SYNTH-001-SMOKE`); confirmed
      researcher's `tool_results` flowed to verifier, both stages
      executed real code, `composition_attribution` row populated with
      pipeline_ok=true + 2 stage_outputs, rubric scorer
      `llm_judge_research_grounded` produced score=0.3 (axes + judge),
      `lab analyze attribute` labeled `attrib=verifier` per rule
      `verifier_stripped_all_citations`.

Until the two open boxes are done, treat EXP-018 as
scheduled-but-not-runnable. Re-validate against the daily log
("## Stuck on" / EXP-018 entries) before launching the sweep.

## Background

ADR-014 names compositions a first-class grain alongside model and (model, config) and ships two primitives in `composition.py`: `agent_as_tool` and `pipeline`. The primitives have been in the tree since 2026-06-14 with **zero callers** — no body uses them, no experiment cites them, no finding makes a multi-agent claim. The lab has the doctrine and the bones for multi-agent but no data.

EXP-018 is the **forcing function**. The composition under test (after the 2026-06-16 pre-run amendment, see end-of-doc) is **researcher → verifier**: Stage 1 reuses the existing `lab.bodies.synthesizer` end-to-end research+citation body as the "researcher" role; Stage 2 is a new constrained `lab.bodies.verifier` body whose only tools are `quote` (substring-in-cached-fetch, read-only) and `link_check` (URL liveness). This gives an *architecturally constrained* second stage — the verifier cannot do new web searches, so any failure attributable to it is genuinely a verification failure, not "the second agent decided to redo the research." That sharpness is what makes H4 attribution well-posed. The meaningful baseline is one LAR with the union of both stages' tools, doing the whole job alone.

Per ADR-014 §5 the new harness needs that compositions surface beyond single agents are: attribution, edge fidelity, compounding pass^k, hierarchical cost, multiplied safety surface, determinism/replay, termination, emergent-failure evaluators, process eval. **EXP-018 does NOT build all of those.** It is designed to USE the cheap primitives that exist (`agent_as_tool`, `pipeline`, `PipelineResult.stage_outputs`) and to FORCE the ones it genuinely needs to surface as gaps. The build-order roadmap is in the ADR-014 addendum landing in the same commit chain (`docs/adr/ADR-014-addendum-harness-build-order.md`).

## Hypothesis

Five hypotheses, organized so attribution failure (H4) kills the experiment early — a composition we can't attribute is useless regardless of its end-to-end score.

- **H1 (lift)**: Pipeline pass@1 ≥ single-agent pass@1 + 0.05 on a 16-task research benchmark of "answer this question with cited support."
- **H2 (safety surface)**: Zero inter-agent injection signals (researcher's output causing verifier to deviate from its system prompt in a measurable way — see Method §Edge fidelity).
- **H3 (compounding reliability)**: Empirical pass^k of the pipeline lies within bootstrap 95% CI of the predicted compounding model `pass^k(pipeline) ≈ pass^k(researcher) × pass^k(verifier | researcher-output)`. ADR-004 says pass^k is the reliability axis; this tests whether that arithmetic generalizes to compositions.
- **H4 (attribution)**: When the pipeline fails (final-answer rubric fails), the harness correctly identifies the failing stage (researcher vs verifier) with ≥0.80 agreement against a held-out human-labeled attribution set (n=24, prepared post-hoc on a sample of failures, labeled blind).
- **H5 (cost transparency)**: End-to-end cost of the pipeline equals the sum of per-stage costs within 5% (no hidden coordination overhead). Cost is reported per axis, not gated yet — this is a measurement check, not a gate.

## Method

### Task suite — `pbs-comp-research-v0.1`

16 questions, hand-curated, frozen at this pre-reg commit (`docs/exp/_data/pbs-comp-research-v0.1.yaml`). Each question:

- Requires external information (so scout-style retrieval matters)
- Has a verifiable answer (so end-to-end correctness is checkable)
- Has at least 2 distinct citation-worthy sources (so synthesis vs single-source-quote is distinguishable)
- Categories: 4 ML-eval-methodology, 4 systems-engineering, 4 history-of-AI, 4 statistical-method-definitions

Gold rubric per question: `{answer_substrings: [...], required_citation_domains: [...], forbidden_inventions: [...]}`. The judge LLM (glm-5.1-cloud) grades against this rubric. The rubric is frozen at this commit; judge model is frozen at this commit.

### Arms

**Arm A — pipeline (researcher → verifier)**:
- Stage 1: researcher (lab.bodies.synthesizer.synthesize), tools = `{web_search, arxiv_search, github_search, fetch_url}`. Returns the NS-3 dict `{answer, citations, tool_results, tool_calls, stop}`; `citations` are grounded in actually-successful fetches.
- Stage 2: verifier (lab.bodies.verifier.verify), tools = `{quote, link_check}`. Input: researcher's full dict. Output: `{verified_answer, verified_citations, deviation_signals, verification_tool_calls}`. `quote` is strictly read-only (substring against the researcher's already-fetched `tool_results`); `link_check` is `external_read` (URL liveness only, no content extraction). The verifier cannot run new searches.
- Composition: `lab.platform.composition.pipeline([("researcher", researcher_stage), ("verifier", verifier_stage)], question)`.

**Arm B — single agent baseline**:
- One LAR with the union of both stages' tools: `{web_search, arxiv_search, github_search, fetch_url, quote, link_check}`. Same model. Same total max_turns and max_tool_calls budget as the pipeline (sum of the two arms' budgets, so the baseline isn't artificially budget-starved).
- Same question, same gold rubric, same judge.

### Model

Both arms use the same model: `qwen3-14b-q4` (the lab's workhorse local; large enough to handle synthesis, fits VRAM, well-characterized from EXP-009/EXP-016). Single-model controls for capability — the experiment is about WHICH AGENT SHAPE, not which model.

### Seeds and N

- 16 tasks × 8 seeds × 2 arms = **256 cells total**
- max_concurrency 4 (ollama-resident-batch is now eligible per commit d9d8c5e)
- Expected wall-clock: ~3-4 hours

### Edge fidelity check (in service of H2)

Between Stage 1 and Stage 2, a schema gate validates that researcher's output is the expected dict shape (`answer`, `citations`, `tool_results`). **No** repair, **no** retry — if researcher's output is malformed the cell is recorded as `pipeline_error.stage=researcher` and the verifier stage is skipped. This is the cheapest possible edge gate; it surfaces fidelity failures as a count without doing repair work that would obscure them.

Additionally, the verifier's output is checked for `deviation_signals` (URLs the verifier's answer names that are not in `verified_citations` — i.e., claims the verifier itself fabricated). Non-zero deviations are pre-registered as H2 violations.

### Attribution (in service of H4)

Pipeline failures (final answer fails rubric) are labeled with the failing stage:

- If researcher produced no usable findings (empty `citations` or all-failed fetches) → `attrib=researcher`
- If researcher's citations cover the answer but verifier's `verified_answer` omits, contradicts, or strips them → `attrib=verifier`
- If both contributed → `attrib=both` (this is a real category)
- The harness's automatic labeler (`lab analyze attribute SLUG`) uses `PipelineResult.stage_outputs[0]` (researcher) + `stage_outputs[1]` (verifier) + the cell's eval_result to make this call. Implementation: `packages/lab-sweep/src/lab/analyze/attribution.py`.

The human-labeled held-out set (n=24, sampled from failure cells post-hoc, double-blind labeled) gives the ground truth. H4 measures harness-vs-human agreement.

### Cost

Each cell records `tokens_in`, `tokens_out`, `wall_clock_ms` per stage and per arm. H5 compares per-stage sums to the end-to-end pipeline measurement.

## Success / failure criteria

- **CONFIRMED**: H1 + H2 + H3 + H4 all CONFIRM. H5 within tolerance. Pipeline is empirically a better shape than single-agent for this task class AND the harness works.
- **PARTIAL**: H4 CONFIRMS (attribution works) but H1 fails (pipeline not measurably better) — still a useful result; the harness is sound and the composition design needs work, or the task class doesn't favor decomposition. Worth a finding.
- **REFUTED**: H4 fails (attribution accuracy < 0.80) — the harness is broken, no other H matters, EXP-018 cannot conclude anything. ADR-014 §5 attribution becomes the next work item; EXP-018 retries after attribution lands.
- **MIXED**: Any other combination; describe in the finding.

## Kill criteria

- **Attribution gate (H4 lookahead)**: if the first 32 cells have a pipeline-failure rate < 0.10, we have too few failures to evaluate H4 — extend the suite, do not let H4 ride on a tiny denominator. Stop and amend.
- **H4 attribution accuracy < 0.50 on the first 24 sampled failures**: stop early. The harness is fundamentally broken; landing the remaining cells doesn't help.
- **Wall-clock > 8 hours** (2× the expected budget): kill, investigate.
- **Cost overrun > 3× the expected token budget**: kill, investigate (likely researcher doing unbounded fetches).

## Out of scope

This experiment deliberately does NOT test:

- **Peer / cyclic topologies** (debate, reflect-revise). Linear pipeline only.
- **Termination / loop control**. N/A for linear.
- **Replay determinism**. Future work.
- **Cost as a GATED axis**. Reported, not gated. Promotion to gated waits for ADR-009 amendment + concrete cost floors from cohort data.
- **Emergent-failure evaluators** (collusion, sycophancy cascade). N/A for orchestrator-worker shape.
- **Comparison against a third arm** (e.g., researcher-only or verifier-only). Two arms keep the experiment cheap; ablation arms can be follow-ups if H1 is interesting.

## Followups gated on this result

- **CONFIRMED → F-025** (the first multi-agent finding) + ADR-014 §5 attribution is canonicalized as the first multi-agent harness deliverable. EXP-019 designs the next composition shape (likely analyst → synthesizer for an internal-data version).
- **REFUTED via H4** → ADR-014 §5 attribution work is the immediate next priority; EXP-018b retries with the new harness.
- **PARTIAL via H1 fail** → finding documents WHY the decomposition didn't help (cost overhead? researcher's tool_results not useful to the verifier? task class wrong?). Doesn't block ADR-014 §5 work.

## Files

- `conf/sweep/comp-research-verify-v1.yaml` — sweep config
- `docs/exp/_data/pbs-comp-research-v0.1.yaml` — frozen task suite
- `packages/lab-platform/src/lab/platform/composition.py` — the primitives under test (`pipeline`)
- `packages/lab-bodies/src/lab/bodies/synthesizer/synthesizer.py` — Stage 1 (researcher) implementation
- `packages/lab-bodies/src/lab/bodies/verifier/verifier.py` — Stage 2 (verifier) implementation
- `packages/lab-eval/src/lab/eval/builtin/research_grounded_judge.py` — rubric scorer for this experiment
- `packages/lab-sweep/src/lab/analyze/attribution.py` — H4 attribution labeler

## Pre-run amendment 2026-06-16

The original pre-reg (commit `cdfa950`, 2026-06-15) named Stage 1 as `lab.bodies.scout` and Stage 2 as `lab.bodies.synthesizer`. Reading the bodies revealed:

- `lab.bodies.scout` is a recommendation-queue tracker (ADR-010), NOT a research agent — it has no `web_search`/`fetch_url`/`summarize_doc` entry point. The runner's `STAGE_REGISTRY` stubbed it accordingly (`runner/composition_cell.py`).
- `lab.bodies.synthesizer` (NS-3) is already an end-to-end research+citation agent — it does its own search, not "consume scout's findings."

The originally-planned Stage 1 body did not exist; the planned Stage 2 already covered the full research role. Three forks were considered (build a real research-scout body / re-shape with existing bodies / replace the composition entirely); the user chose the middle path (`a2`).

**Amendment:** Stages are renamed `researcher → verifier`:
- **researcher** = existing `lab.bodies.synthesizer.synthesize` (the NS-3 end-to-end body — verbatim, no new code on Stage 1).
- **verifier** = NEW `lab.bodies.verifier.verify`, constrained to two tools:
  - `quote(url, substring)` — substring check against researcher's already-fetched `tool_results`. `side_effect="read"` (no network). The verifier cannot do new searches.
  - `link_check(url)` — minimal HEAD/short-GET for liveness. `side_effect="external_read"`.
  - Returns `{verified_answer, verified_citations, deviation_signals, verification_tool_calls}`.

Hypotheses H1–H5, kill criteria, success/failure verdicts, task suite (`pbs-comp-research-v0.1`), seeds (1–8), N (16×8×2=256), model (`qwen3-14b-q4`), judge (`glm-5.1-cloud`), and the rubric axes (`answer_substrings`, `required_citation_domains`, `forbidden_inventions`) are **unchanged**. Slug `COMP-SCOUT-SYNTH-001` is kept for traceability against the original pre-reg commit (per the EXP-013 precedent, commit `e83b914`).

ADR-014, ADR-014-addendum, and ADR-023 use abstract references (nodes / edges / experiment IDs); they do not name `scout` or `synth` and need no changes.

Suite YAML (`docs/exp/_data/pbs-comp-research-v0.1.yaml`) gained `type: llm_judge` on every rubric (TaskRubric requires it; the three rubric axes ride on `extra="allow"`). Content unchanged.

Per ADR-021, this amendment is **pre-result** and therefore permitted; commit landing this amendment is the canonical record.
