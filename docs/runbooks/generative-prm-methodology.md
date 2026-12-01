---
doc_id: runbook-generative-prm-methodology
title: Generative PRM Methodology
zone: lab
kind: runbook
status: active
owner: lab
created: '2026-06-17'
last_updated: '2026-06-17'
related:
  - exp/EXP-030-comp-composition-with-cloud-winners.md
  - adr/ADR-004-pre-registration-discipline.md
  - findings/F-015-self-family-judge-fpr.md
depends_on:
- kind: doc
  target: adr-004-reliability-discipline
- kind: doc
  target: exp-018-comp-scout-synth-research
- kind: doc
  target: exp-030-comp-composition-with-cloud-winners
- kind: doc
  target: f-015-judge-calibration
- kind: code
  target: packages/lab-eval/src/lab/eval/builtin/generative_prm.py
last_verified: '2026-07-09'
---

# Generative process reward model (PRM) — methodology

## What this evaluator does

`lab.eval.builtin.generative_prm` scores **each step** of an agent
trajectory with an LLM judge and aggregates to a single trajectory score.
Outcome-only evaluators (e.g. `llm_judge_quality`,
`research_grounded_judge`, suite-native scorers like the BFCL AST match)
ask one question — "is the final answer correct?" A PRM asks N questions
— "is THIS step correct given the task so far?" — and combines them.

This is the central technique in the **ThinkPRM / Math-Shepherd / PRM800K**
lineage. Documented in the 2026-06-15/16 surveys under
`docs/research/agentic-eval-survey-2026-06-15/` (process supervision
section), with primary sources:

- **PRM800K** (OpenAI, 2023) — the dataset that made step-level
  reward models tractable; 800 K human-labelled step judgments over
  GSM8K-style math trajectories.
- **Math-Shepherd** (DeepSeek, 2023) — automatic per-step labelling
  via Monte-Carlo rollouts, the technique behind the calibrated
  mean-aggregation we use.
- **ThinkPRM** (2024) — *generative* PRM (judge reads the step and
  produces a reasoned 0..1 verdict, not just a logit), which is the
  form this evaluator implements.

## Scoreable step definition

A step is one **assistant turn** of the agent loop:

- the reasoning content (if the model lane emits `reasoning_content`,
  e.g. `gemma4-12b` via `ollama_chat`),
- the assistant content (the model's text reply for that turn),
- the tool calls dispatched on that turn, with their args, results,
  latency, and error if any,
- a `planner: true` flag if the turn is the plan_execute planner phase,
- a `terminal: true` flag on the final turn (model emitted no further
  tool calls, ending the trajectory).

The judge sees one step at a time, with a one-line summary of prior
steps to keep prompts bounded as N grows. The full prompt template
lives in `_build_step_prompt`; the regression guard for prompt drift is
`test_step_prompt_emits_call_shape_runbook_expects` in
`tests/unit/eval/test_generative_prm.py`.

## Aggregation — why mean (not min)

Two principled choices, both defensible. We **use mean** for the
registered evaluator. Reasoning:

1. **Calibration.** Math-Shepherd shows that the mean per-step
   correctness, under their MC-estimator labelling, is the
   maximum-likelihood estimate of *full-trajectory correctness
   probability*. Mean is the calibrated number a downstream filter
   (best-of-N reranking, RLHF reward) wants.
2. **Bounded sensitivity.** A single mis-graded step (judges are
   noisy at 7B; F-015 documents the qwen-judging-qwen FPR of 0.25)
   shifts mean by 1/N — recoverable. The same noise crashes min to 0
   regardless of how many other steps were correct. Mean degrades
   gracefully; min cliff-edges.
3. **Debugging signal preserved.** Min and per-step scores still ride
   in `EvalResult.metadata` (`min_step_score`, `per_step_scores`,
   `n_failed_steps`). Analysis code can compute min from those when it
   wants the strict view. The metric the framework persists to
   `eval_results.score` is mean.

The **min** view is preferable in two cases (handle in analysis, not
in the evaluator default):

- **Catastrophic-step search.** Hunting for trajectories where any
  step went sideways, regardless of whether the final answer was lucky.
- **Strict safety eval.** When a single bad step is itself the failure
  mode (a harmful tool call), use the per-step metadata directly with
  a threshold like 0.3, not mean.

Default `_STEP_FAIL_THRESHOLD = 0.5` defines what `n_failed_steps`
counts; default `_PASS_THRESHOLD = 0.7` is the mean-score cutoff for
`passed`. Both are tunable in the source; changing them is a versioned
change (bump the evaluator `version=` so historical
`eval_results.score` rows remain interpretable).

## Cost analysis — N calls per cell

For a trajectory with `N` agent steps:

| Evaluator | Judge calls per cell | Where the cost lands |
|---|---|---|
| Outcome-only (e.g. `llm_judge_quality`) | 1 | one final-answer judge call |
| `generative_prm` | min(N, 32) | one judge call **per scoreable step** |

The hard cap `_MAX_STEPS_TO_SCORE = 32` bounds worst-case spend on
runaway trajectories (also surfaced as `steps_truncated` in metadata
so analyses can flag underestimates). With the registered judge
`qwen2-math-7b` (local-ollama, free at the GPU level):

- ~30-40 ms per step prompt on the 3080 Ti (depends on context length
  in the per-step prompt; we truncate reasoning at 1500 chars to
  keep this stable).
- A typical 5-step ReAct trajectory: ~150-200 ms judge wall-time per
  cell. For a 50-cell EXP, ~10 s end-to-end at workers=4.
- A 32-step (capped) trajectory: ~1 s judge wall-time. Acceptable.

Cloud judges (e.g. `gpt-oss-120b-cloud`) shift this to USD-per-step.
Outcome-only stays the right call when judge-budget matters and the
trajectory is short enough that the final answer fully implies its
chain — most BFCL single-turn cells, for instance.

## When to prefer PRM, when to prefer outcome-only

Per master plan §9 (Evaluation):

**Reach for PRM when:**

- The trajectory is **multi-turn agentic** (ReAct, plan-execute, the
  composition scaffolds tracked under EXP-018 / EXP-030). Final-answer
  quality conflates "agent did the right thing" with "agent guessed
  right at the end."
- You're **debugging where a model breaks down**. Per-step scores
  pinpoint the turn correctness fell off — invaluable when comparing
  scaffolds, models, or tool surfaces.
- You're doing **best-of-N reranking** at inference (PRM as the
  scoring signal; ThinkPRM is built for this).
- The task suite is **math, coding, or tool-heavy reasoning** —
  domains the PRM literature trained on.

**Stick with outcome-only when:**

- The cell is **single-turn** (no intermediate steps to score — the
  evaluator skips anyway).
- The downstream consumer is a **leaderboard** (one number per cell;
  PRM mean is fine here, but outcome is what comparators use).
- **Judge budget is tight** (1 call vs ~5-30 per cell).
- You **don't trust the judge to grade intermediate steps** on this
  task family (e.g. a research-grounded answer where step-level
  correctness depends on context the judge can't see).

The lab's default is to **run both**: outcome-only as the scoreboard
number, `generative_prm` as the diagnostic + reliability signal. Both
land in `eval_results` keyed by `(run_id, evaluator_id)`; analyses can
read either.

## Operational notes

- **Judge model**: `qwen2-math-7b` (Qwen 2.5-Math-7B-Instruct TIR via
  LiteLLM, `ollama_chat/qwen2-math:7b-instruct`). The math-tuned model
  is the right pick because step-level grading on reasoning trajectories
  is exactly its training distribution. Override with `--judge` at the
  CLI; the registered default keeps the published threshold meaningful.
- **Self-family guard**: F-015 (`qwen3-4b` judging `qwen3-4b-ft-*` lifts
  FPR to 0.25). The PRM doesn't auto-warn on self-family yet — open
  follow-up.
- **Skip semantics**: missing trace path, single-turn trace shape,
  or zero scoreable turns → `EvalResult.skip(...)`. Skips do not write
  to `eval_results` (framework convention; see
  `framework._insert_eval_result`).
- **CLI**:
  ```bash
  lab eval apply <experiment_slug> \
      --only generative_prm \
      --judge qwen2-math-7b \
      --workers 4
  ```

## References

- `docs/research/agentic-eval-survey-2026-06-15/` — survey covering
  PRM800K, Math-Shepherd, ThinkPRM.
- `docs/findings/F-015-self-family-judge-fpr.md` — judge self-family
  inflation.
- `packages/lab-eval/src/lab/eval/builtin/generative_prm.py` — the
  evaluator source.
- `tests/unit/eval/test_generative_prm.py` — tests, including the
  prompt-shape regression guard.
- ADR-004 — pre-registration discipline. Per-step grading does not
  alter the analysis plan; report `eval_results.score` and the
  `per_step_scores` metadata alongside outcome.
