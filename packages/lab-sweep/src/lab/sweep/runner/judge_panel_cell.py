"""Judge-panel cell execution — EXP-032 heterogeneous-judge-panel path.

The single-turn / BFCL / agent / composition lanes all make a model *answer*
a task. EXP-032 needs the opposite: a fixed candidate answer is held constant
and a *panel* of judges grades it, so the manipulated variable is the panel's
family composition (same-family vs family-diverse), not the answer. The metric
of record is ``n_eff`` — the count of distinct judge families that voted in the
majority (per "Nine Judges, Two Effective Votes" arXiv:2605.29800) — plus the
per-candidate ``n_disagreements`` (1 if the panel was not unanimous).

The lab already carries the pure-logic aggregator
(:func:`lab.bodies.judge_ensemble.judge_with_ensemble` →
:class:`~lab.bodies.judge_ensemble.EnsembleVerdict`) but nothing wired it to a
sweep scaffold. This module is that seam:

* the sweep matrix expands over *panels* (a ``judge_panel`` config carries
  ``extra.panels = {panel_name: [judge_litellm_id, ...]}``); one cell =
  one (panel, task, seed) — see :func:`lab.sweep.runner.schedule.expand_matrix`;
* :func:`_execute_judge_panel_cell` resolves a FIXED candidate answer + the
  task rubric, fans the same grading prompt across every judge in the panel via
  :func:`judge_with_ensemble`, and records ``n_eff`` / ``n_disagreements`` /
  the per-judge scores into the cell trace + ``experiment_runs`` row.

Candidate provenance (precedence, highest → lowest — see
:func:`_resolve_candidate`):

1. ``config.extra["candidate_answers"][task_slug]`` — an explicit
   per-task (optionally per-seed) injection. This is where the pre-reg's
   "EXP-018 researcher outputs from MLflow, one per (task, seed)" are
   materialised by a pre-dispatch step: the candidates are frozen into the
   sweep config so every judge in every panel grades the identical string and
   the paired-bootstrap resampling unit is well-defined. The runner never
   reaches into MLflow per-cell (that would make the candidate a moving target
   and couple the runner to the tracking server).
2. ``task.rubric.candidate_answer`` — the in-suite idiom (e.g.
   ``criticbench-stub-v0.1``), for suites that ship the candidate alongside
   the rubric.
3. ``config.extra["candidate_answer"]`` — a single global candidate, for a
   1-task wiring smoke.

Per the pre-reg exclusion rule, a (panel, task, seed) with no resolvable
candidate is recorded as an ``error`` (nothing for the judges to grade), and a
panel that ends with < 2 valid votes (≥ 2 judges errored) is likewise skipped
as ``error`` — the surviving-majority rule needs ≥ 2 votes.
"""

from __future__ import annotations

import time
from typing import Any

from lab.observability.log import get_logger
from lab.observability.tracing import current_span_attrs, span
from lab.sweep.runner.schedule import Cell, CellResult

log = get_logger(__name__)

#: ``config.scaffold`` value that routes a cell through this module.
JUDGE_PANEL_SCAFFOLD = "judge_panel"

#: Default per-judge pass threshold. Matches the rubric-judge stack's 0.7 floor
#: (``llm_judge_quality`` / ``llm_judge_research_grounded``). Override per sweep
#: via ``config.extra["judge_threshold"]``.
_DEFAULT_JUDGE_THRESHOLD = 0.7


def _is_judge_panel_cell(cell_config: Any) -> bool:
    """Return True iff this cell uses the ``judge_panel`` scaffold.

    ``cell_config`` is the :class:`~lab.sweep.config.RunConfig`; duck-typed so
    test fixtures can pass a ``SimpleNamespace``.
    """
    return getattr(cell_config, "scaffold", None) == JUDGE_PANEL_SCAFFOLD


def panels_from_config(config: Any) -> dict[str, list[str]]:
    """Extract the ``{panel_name: [judge_litellm_id, ...]}`` map from a config.

    Reads ``config.extra["panels"]``. Raises :class:`ValueError` on a malformed
    or empty map so a mis-authored sweep fails at expansion, not after cells
    have burned budget.
    """
    extra = getattr(config, "extra", None) or {}
    raw = extra.get("panels")
    if not isinstance(raw, dict) or not raw:
        raise ValueError(
            "judge_panel scaffold requires a non-empty config.extra['panels'] "
            "mapping panel_name -> [judge_litellm_id, ...]"
        )
    panels: dict[str, list[str]] = {}
    for name, roster in raw.items():
        if not isinstance(name, str) or not name:
            raise ValueError(f"judge_panel: panel name must be a non-empty str, got {name!r}")
        if (
            not isinstance(roster, list)
            or not roster
            or not all(isinstance(j, str) for j in roster)
        ):
            raise ValueError(
                f"judge_panel: panel {name!r} roster must be a non-empty list of "
                f"judge litellm ids, got {roster!r}"
            )
        panels[name] = list(roster)
    return panels


def _resolve_candidate(cell: Cell) -> tuple[str | None, str]:
    """Resolve the FIXED candidate answer for this (task, seed).

    Returns ``(candidate_text, source_label)``. ``candidate_text`` is ``None``
    when no candidate can be resolved (the cell is then excluded). See the
    module docstring for the precedence.
    """
    extra: dict[str, Any] = cell.config.extra or {}

    cand_map = extra.get("candidate_answers")
    if isinstance(cand_map, dict):
        entry = cand_map.get(cell.task_slug)
        # Per-seed map: {task_slug: {seed: answer}}. Accept int or str seed keys.
        if isinstance(entry, dict):
            val = entry.get(cell.seed)
            if not isinstance(val, str):
                val = entry.get(str(cell.seed))
            if isinstance(val, str) and val.strip():
                return val, "config.candidate_answers[task][seed]"
        elif isinstance(entry, str) and entry.strip():
            return entry, "config.candidate_answers[task]"

    rubric = cell.task_payload.get("rubric")
    if isinstance(rubric, dict):
        ca = rubric.get("candidate_answer")
        if isinstance(ca, str) and ca.strip():
            return ca, "task.rubric.candidate_answer"

    single = extra.get("candidate_answer")
    if isinstance(single, str) and single.strip():
        return single, "config.candidate_answer"

    return None, "none"


def _build_judge_prompt(*, question: str, candidate: str, rubric: dict[str, Any] | None) -> str:
    """Assemble the single-candidate grading prompt shared across the panel.

    Every judge in the panel sees this identical prompt so the only thing that
    varies within a (panel, task, seed) cell is the judge model. The rubric
    axes carried by ``pbs-comp-research-v0.1`` (``answer_substrings`` /
    ``required_citation_domains`` / ``forbidden_inventions``) are surfaced as
    explicit grading criteria when present; a rubric without them still yields
    a well-formed quality prompt.
    """
    lines: list[str] = [
        "Grade the CANDIDATE ANSWER to the RESEARCH QUESTION below on a 0.0-1.0 "
        "scale, where 1.0 is fully correct, well-grounded, and properly cited, "
        "and 0.0 is wrong or unsupported.",
        "",
        f"RESEARCH QUESTION:\n{question.strip()}",
        "",
        f"CANDIDATE ANSWER:\n{candidate.strip()}",
    ]
    if rubric:
        substrings = rubric.get("answer_substrings")
        domains = rubric.get("required_citation_domains")
        forbidden = rubric.get("forbidden_inventions")
        criteria: list[str] = []
        if isinstance(substrings, list) and substrings:
            criteria.append(
                "Expected key facts (the answer should cover these): "
                + ", ".join(str(s) for s in substrings)
            )
        if isinstance(domains, list) and domains:
            criteria.append(
                "Required citation domains (the answer should cite at least one): "
                + ", ".join(str(d) for d in domains)
            )
        if isinstance(forbidden, list) and forbidden:
            criteria.append(
                "Forbidden inventions (penalise heavily if the answer asserts any): "
                + ", ".join(str(f) for f in forbidden)
            )
        if criteria:
            lines.append("")
            lines.append("GRADING CRITERIA:")
            lines.extend(f"- {c}" for c in criteria)
    return "\n".join(lines)


def _make_panel_judges(roster: list[str], *, timeout: int) -> dict[str, Any]:
    """Build ``{judge_litellm_id: JudgeFn}`` for the panel.

    Each ``JudgeFn`` takes the grading prompt positionally and returns
    ``(score, reasoning)`` — the shape
    :func:`lab.bodies.judge_ensemble.judge_with_ensemble` expects.
    :func:`lab.eval.judge.make_judge` returns a keyword-only ``judge(*, prompt,
    ...)`` callable, so we adapt the signature here. Lazy import keeps litellm
    off the import path for cells that never run this scaffold.
    """
    from lab.eval.judge import make_judge

    judges: dict[str, Any] = {}
    for jid in roster:
        base = make_judge(model=jid, timeout=timeout)

        def _judge_fn(prompt: str, _base: Any = base) -> tuple[float, str | None]:
            score, reasoning = _base(prompt=prompt)
            return float(score), reasoning

        judges[jid] = _judge_fn
    return judges


def _verdict_record(
    *,
    panel: str,
    roster: list[str],
    verdict: Any,
    n_disagreements: int,
    threshold: float,
    candidate_source: str,
    candidate_chars: int,
) -> dict[str, Any]:
    """Build the JSON-serialisable ``judge_panel`` block for the cell trace."""
    return {
        "panel": panel,
        "roster": roster,
        "families": list(verdict.families),
        "n_judges": verdict.n_judges,
        "n_eff": verdict.n_eff,
        "n_disagreements": n_disagreements,
        "unanimous": verdict.unanimous,
        "consensus_pass": verdict.passed,
        "mean_score": verdict.score,
        "n_pass": verdict.n_pass,
        "n_fail": verdict.n_fail,
        "n_errored": verdict.n_errored,
        "threshold": threshold,
        "candidate_source": candidate_source,
        "candidate_chars": candidate_chars,
        "judges": [
            {
                "judge_id": o.judge_id,
                "score": o.score,
                "passed": o.passed,
                "reasoning": o.reasoning,
                "error": o.error,
                "same_family_warning": o.same_family_warning,
            }
            for o in verdict.judges
        ],
    }


def _execute_judge_panel_cell(
    *,
    cell: Cell,
    litellm_key: str,
    timeout: int,
    manifest_sha: str,
    model_default_extra: dict[str, Any] | None = None,
    skip_cell_lease: bool = False,
) -> CellResult:
    """Grade a fixed candidate with the cell's judge panel; record n_eff.

    Resolves the panel roster from ``config.extra["panels"][cell.model_litellm_id]``
    (the sweep expander sets ``model_litellm_id`` to the panel name), resolves the
    FIXED candidate answer, fans the shared grading prompt across the panel, and
    maps the :class:`~lab.bodies.judge_ensemble.EnsembleVerdict` onto a
    :class:`CellResult`. Persistence mirrors the single-turn path (trace upload +
    ``experiment_runs`` insert); there is no separate validity gate — a
    judge-panel cell is a measurement, not a model-under-test output.

    ``litellm_key`` / ``model_default_extra`` / ``skip_cell_lease`` are accepted
    for dispatch-signature parity with the other cell paths; the judges read the
    proxy key from settings (as :func:`lab.eval.judge.make_judge` does) and all
    judges are cloud, so there is no GPU lease to skip.
    """
    _ = (litellm_key, model_default_extra, skip_cell_lease)
    from lab.bodies.judge_ensemble import judge_with_ensemble
    from lab.sweep.runner.persistence import _insert_run, _persist_trace

    started = time.perf_counter()

    def _error(msg: str) -> CellResult:
        latency_ms = int((time.perf_counter() - started) * 1000)
        log.error("judge_panel_cell_error", run_id=cell.run_id, error=msg)
        result = CellResult(
            run_id=cell.run_id,
            status="error",
            tokens_in=None,
            tokens_out=None,
            latency_ms=latency_ms,
            cost_usd=None,
            error=msg,
            response_text=None,
            raw_response=None,
        )
        _insert_run(cell=cell, result=result, manifest_sha=manifest_sha, trace_path=None)
        return result

    panels = panels_from_config(cell.config)
    roster = panels.get(cell.model_litellm_id)
    if not roster:
        return _error(f"judge_panel: no roster for panel {cell.model_litellm_id!r} in extra.panels")

    candidate, candidate_source = _resolve_candidate(cell)
    if candidate is None:
        # Pre-reg exclusion: nothing for the judges to grade.
        return _error(
            f"judge_panel: no candidate answer for task {cell.task_slug!r} seed={cell.seed} "
            "(checked config.candidate_answers, task.rubric.candidate_answer, "
            "config.candidate_answer)"
        )

    rubric = cell.task_payload.get("rubric")
    rubric_dict = rubric if isinstance(rubric, dict) else None
    threshold = float((cell.config.extra or {}).get("judge_threshold", _DEFAULT_JUDGE_THRESHOLD))
    prompt = _build_judge_prompt(
        question=str(cell.task_payload.get("input", "")),
        candidate=candidate,
        rubric=rubric_dict,
    )

    try:
        judges = _make_panel_judges(roster, timeout=timeout)
        with span("judge_panel", **{"lab.panel": cell.model_litellm_id}):
            verdict = judge_with_ensemble(
                prompt=prompt,
                judges=judges,
                threshold=threshold,
                max_workers=len(roster),
            )
    except Exception as exc:
        return _error(f"{type(exc).__name__}: {exc}")

    latency_ms = int((time.perf_counter() - started) * 1000)
    current_span_attrs(**{"lab.latency_ms": latency_ms})

    valid_votes = verdict.n_judges - verdict.n_errored
    if valid_votes < 2:
        # Pre-reg exclusion: the surviving-majority rule needs >= 2 valid votes.
        return _error(
            f"judge_panel: only {valid_votes} valid judge vote(s) for panel "
            f"{cell.model_litellm_id!r} on task {cell.task_slug!r} (>= 2 required); "
            "cell skipped"
        )

    n_disagreements = 0 if verdict.unanimous else 1
    record = _verdict_record(
        panel=cell.model_litellm_id,
        roster=roster,
        verdict=verdict,
        n_disagreements=n_disagreements,
        threshold=threshold,
        candidate_source=candidate_source,
        candidate_chars=len(candidate),
    )
    response_text = (
        f"panel={cell.model_litellm_id} "
        f"consensus={'pass' if verdict.passed else 'fail'} "
        f"n_eff={verdict.n_eff} n_disagreements={n_disagreements} "
        f"score={verdict.score:.3f}"
    )
    result = CellResult(
        run_id=cell.run_id,
        status="done",
        tokens_in=None,
        tokens_out=None,
        latency_ms=latency_ms,
        cost_usd=None,
        error=None,
        response_text=response_text,
        raw_response={"judge_panel": record},
    )

    trace_path: str | None = None
    if result.raw_response is not None:
        with span("persist"):
            try:
                trace_path = _persist_trace(
                    run_id_=cell.run_id,
                    payload={
                        "run_id": cell.run_id,
                        "experiment_slug": cell.experiment_slug,
                        "manifest_sha": manifest_sha,
                        "panel": cell.model_litellm_id,
                        "roster": roster,
                        "task_slug": cell.task_slug,
                        "config": cell.config.model_dump(),
                        "seed": cell.seed,
                        "candidate": candidate,
                        "candidate_source": candidate_source,
                        "judge_prompt": prompt,
                        "response_text": result.response_text,
                        "raw_response": result.raw_response,
                        "latency_ms": result.latency_ms,
                    },
                )
            except Exception as exc:
                log.warning("trace_upload_failed", run_id=cell.run_id, error=str(exc))

    _insert_run(cell=cell, result=result, manifest_sha=manifest_sha, trace_path=trace_path)
    return result


__all__ = [
    "JUDGE_PANEL_SCAFFOLD",
    "_execute_judge_panel_cell",
    "_is_judge_panel_cell",
    "_resolve_candidate",
    "panels_from_config",
]
