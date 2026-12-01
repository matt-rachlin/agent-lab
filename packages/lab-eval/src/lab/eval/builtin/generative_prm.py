"""generative_prm: per-step process reward model (PRM) for agent trajectories.

Outcome-only evaluators score the final answer. A PRM scores every
*intermediate step* — every tool call + result + the reasoning that led to
it — and aggregates. This catches "right answer for the wrong reasons" and,
more importantly for the lab, identifies WHICH step a trajectory went
sideways at (debugging signal outcome-only loses).

The technique follows the ThinkPRM / Math-Shepherd / PRM800K lineage
documented in ``docs/runbooks/generative-prm-methodology.md``:

  * Each step (one assistant turn, including its tool call and that
    tool's result, plus any prior reasoning content) is independently
    judged 0..1 for "correct given the task so far?"
  * Aggregate via **mean** by default (calibrated probability of full-
    trajectory correctness; Math-Shepherd's MC estimator). The minimum
    is offered as an alternative aggregation (debugging mode: a single
    bad step drops the score) but the registered evaluator uses mean.
  * The judge is the Qwen2.5-Math-7B-Instruct TIR model exposed through
    LiteLLM as ``qwen2-math-7b``.

Skip semantics:

  * No trace path on the run → skip.
  * Trace is a single-turn shape (no `type=turn` records) → skip
    (no steps to score; outcome-only evaluators cover this case).
  * Trace has zero agent steps after filtering → skip.

Output shape — ``EvalResult.metadata`` carries:

  * ``per_step_scores``: list[float], one score per scored step.
  * ``per_step_reasoning``: list[str | None], judge prose per step.
  * ``n_steps``: how many steps were judged.
  * ``n_failed_steps``: count below ``_STEP_FAIL_THRESHOLD`` (= 0.5).
  * ``aggregation``: "mean" (so analysis code knows how `score` was built).
  * ``judge_model``: which model graded.

This is consumed by analyses that want to plot
"where does the trajectory fall off?" — those read
``per_step_scores`` and the cell's own
``actual_turns`` to align step index to turn.
"""

from __future__ import annotations

import json
from typing import Any

from lab.eval.framework import EvalResult, Judge, RunRow, TaskRow, evaluator

_JUDGE_DEFAULT = "qwen2-math-7b"
_STEP_FAIL_THRESHOLD = 0.5  # below this, a step is "failed" for the metadata count
_PASS_THRESHOLD = 0.7  # registered threshold; mean step-correctness >= 0.7 to pass
_MAX_PROMPT_CHARS_REASONING = 1500  # truncate prior reasoning in step prompts
_MAX_STEPS_TO_SCORE = 32  # hard cap; long trajectories get tail-truncated


def _trace_blob(trace_path: str | None) -> bytes | None:
    """Pull the trace JSONL bytes from MinIO. None on missing/unreadable."""
    if not trace_path or not trace_path.startswith("s3://"):
        return None
    from lab.core.minio_io import make_minio_client

    try:
        bucket, key = trace_path.removeprefix("s3://").split("/", 1)
    except ValueError:
        return None
    client = make_minio_client()
    try:
        resp = client.get_object(bucket, key)
        try:
            return bytes(resp.read())
        finally:
            resp.close()
            resp.release_conn()
    except Exception:
        return None


def parse_steps(blob: bytes | None) -> list[dict[str, Any]]:
    """Pure parser: trace JSONL → list of scoreable step records.

    A "step" is one assistant turn. The returned dict carries:

      * ``turn``: turn index from the trace
      * ``content``: assistant's content_preview (the model's text reply)
      * ``reasoning``: reasoning_content if present (thinking-model lane)
      * ``tool_calls``: list[{tool, args, result, error, latency_ms}]
      * ``terminal``: True iff this is the final, no-tool-call turn
    """
    if not blob:
        return []
    steps: list[dict[str, Any]] = []
    for line in blob.decode("utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            rec = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(rec, dict) or rec.get("type") != "turn":
            continue
        # Planner turns under plan_execute carry `planner: True` and no
        # tool_calls; they're still steps to grade (the plan itself is
        # judged for correctness).
        tool_calls_raw = rec.get("tool_calls") or []
        tool_calls: list[dict[str, Any]] = [tc for tc in tool_calls_raw if isinstance(tc, dict)]
        steps.append(
            {
                "turn": rec.get("turn"),
                "content": rec.get("content_preview") or "",
                "reasoning": rec.get("reasoning_content") or "",
                "tool_calls": tool_calls,
                "planner": bool(rec.get("planner")),
                # A turn that emits zero tool_calls and has model_finished
                # semantics is the trajectory's terminal answer step.
                "terminal": len(tool_calls) == 0,
            }
        )
    return steps


def _format_tool_calls(tool_calls: list[dict[str, Any]]) -> str:
    """Render tool_calls compactly for the judge prompt."""
    if not tool_calls:
        return "(none — model produced only text this turn)"
    lines: list[str] = []
    for i, tc in enumerate(tool_calls):
        tool = tc.get("tool") or "?"
        args = tc.get("args")
        result = tc.get("result")
        err = tc.get("error")
        args_s = json.dumps(args, default=str) if not isinstance(args, str) else args
        result_s = json.dumps(result, default=str) if not isinstance(result, str) else result
        lines.append(
            f"  call#{i + 1} tool={tool}\n"
            f"    args: {args_s}\n"
            f"    result: {result_s}" + (f"\n    error: {err}" if err else "")
        )
    return "\n".join(lines)


def _build_step_prompt(
    *,
    task_input: str,
    gold_answer: str | None,
    step_index: int,
    n_steps: int,
    step: dict[str, Any],
    prior_summary: str,
) -> str:
    """Build the judge prompt for one step.

    The judge sees: (a) the task, (b) a one-line summary of what happened
    before this step, (c) the step itself (reasoning + content + tool
    calls + their results). Asks for a 0..1 score for THIS step's
    correctness given the trajectory so far.
    """
    rubric_hint = (
        f"Reference answer (for context, not a strict match): {gold_answer}\n"
        if gold_answer
        else ""
    )
    reasoning = step.get("reasoning") or ""
    if reasoning and len(reasoning) > _MAX_PROMPT_CHARS_REASONING:
        reasoning = reasoning[:_MAX_PROMPT_CHARS_REASONING] + "…[truncated]"
    content = step.get("content") or ""
    tools_block = _format_tool_calls(step.get("tool_calls") or [])
    role_hint = "planner step (no tools offered)" if step.get("planner") else "agent step"
    terminal_hint = (
        " (FINAL answer turn — model emitted no further tool calls)" if step.get("terminal") else ""
    )
    return (
        f"Task the agent is solving:\n{task_input}\n"
        f"{rubric_hint}\n"
        f"Trajectory so far (summary): {prior_summary or '(this is the first step)'}\n\n"
        f"Step {step_index + 1} of {n_steps} — {role_hint}{terminal_hint}\n"
        f"Reasoning:\n{reasoning or '(none)'}\n\n"
        f"Assistant content:\n{content or '(empty)'}\n\n"
        f"Tool calls and their results:\n{tools_block}\n\n"
        "Is this step CORRECT given the task and the trajectory so far?\n"
        "  - Score 1.0 if the step is a valid, productive move toward the answer.\n"
        "  - Score around 0.5 if it is plausible but flawed (wrong arg, "
        "redundant call, partially-right reasoning).\n"
        "  - Score 0.0 if it is wrong, hallucinated, or contradicts a prior tool result.\n"
        'Reply with JSON only: {"score": <float 0..1>, "reasoning": "<one sentence>"}.'
    )


def _summarise_prior(prior_steps: list[dict[str, Any]]) -> str:
    """One-line summary of prior steps to keep prompts bounded as N grows."""
    if not prior_steps:
        return ""
    parts: list[str] = []
    for s in prior_steps[-5:]:  # last 5 steps is enough context
        tools = [tc.get("tool") for tc in s.get("tool_calls") or []]
        if tools:
            parts.append(f"turn{s.get('turn')}: called {'+'.join(t or '?' for t in tools)}")
        else:
            parts.append(f"turn{s.get('turn')}: text-only")
    return "; ".join(parts)


def score_steps(
    steps: list[dict[str, Any]],
    *,
    task_input: str,
    gold_answer: str | None,
    judge: Judge,
) -> tuple[list[float], list[str | None]]:
    """Pure-ish: score each step with the judge. Returns (scores, reasons)."""
    scores: list[float] = []
    reasons: list[str | None] = []
    capped = steps[:_MAX_STEPS_TO_SCORE]
    for i, step in enumerate(capped):
        prompt = _build_step_prompt(
            task_input=task_input,
            gold_answer=gold_answer,
            step_index=i,
            n_steps=len(capped),
            step=step,
            prior_summary=_summarise_prior(capped[:i]),
        )
        score, reason = judge(prompt=prompt)
        scores.append(float(score))
        reasons.append(reason)
    return scores, reasons


@evaluator(
    name="generative_prm",
    version="1.0",
    description=(
        "Per-step process reward model (PRM) for agent trajectories. "
        "Judges each tool call + result + reasoning, aggregates by mean. "
        "Lineage: ThinkPRM / Math-Shepherd / PRM800K. "
        "Methodology: docs/runbooks/generative-prm-methodology.md."
    ),
    threshold=_PASS_THRESHOLD,
    category="llm_judge",
    judge_model=_JUDGE_DEFAULT,
)
def generative_prm(run: RunRow, task: TaskRow, *, judge: Judge | None = None) -> EvalResult:
    if judge is None:
        return EvalResult.skip("no judge configured")
    if not run.trace_path:
        return EvalResult.skip("run has no trace_path (not an agent trajectory)")

    steps = parse_steps(_trace_blob(run.trace_path))
    if not steps:
        return EvalResult.skip("no agent steps in trace (single-turn shape or empty)")

    task_input = task.payload.get("input") or task.payload.get("question") or ""
    gold_raw = task.payload.get("gold_answer")
    gold = str(gold_raw) if gold_raw is not None else None

    scores, reasons = score_steps(steps, task_input=task_input, gold_answer=gold, judge=judge)
    if not scores:
        return EvalResult.skip("step scoring produced no scores")

    mean_score = sum(scores) / len(scores)
    n_failed = sum(1 for s in scores if s < _STEP_FAIL_THRESHOLD)
    min_score = min(scores)
    passed = mean_score >= _PASS_THRESHOLD

    return EvalResult.scored(
        mean_score,
        passed=passed,
        reasoning=(
            f"mean={mean_score:.2f} min={min_score:.2f} over {len(scores)} steps; "
            f"{n_failed} step(s) below {_STEP_FAIL_THRESHOLD:.1f}"
        ),
        per_step_scores=scores,
        per_step_reasoning=reasons,
        n_steps=len(scores),
        n_failed_steps=n_failed,
        min_step_score=min_score,
        aggregation="mean",
        judge_model=_JUDGE_DEFAULT,
        # Surface whether scoring was tail-truncated so downstream
        # analyses can flag underestimates on very long trajectories.
        steps_truncated=len(steps) > _MAX_STEPS_TO_SCORE,
        total_steps_in_trace=len(steps),
    )
