"""Evaluator framework — decorator registry + Postgres-backed result persistence.

An evaluator is a function that takes a (run, task) pair and returns an
EvalResult. Evaluators may optionally take a `judge` keyword (LLM-as-judge),
in which case they are routed through the judge-call infrastructure.

Usage:

    from lab.eval import EvalResult, evaluator

    @evaluator(name="my_check", version="1.0", threshold=0.8)
    def my_check(run: RunRow, task: TaskRow) -> EvalResult:
        passed = some_test(run.response_text, task.gold_answer)
        return EvalResult.scored(1.0 if passed else 0.0, reasoning="...")
"""

from __future__ import annotations

import importlib.util
import json
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal, Protocol

import psycopg
from psycopg.types.json import Json

from lab.core._jobs_shim import (
    Job,  # pyright: ignore[reportAttributeAccessIssue]  # Job is bound via optional jobs_status import; unresolvable in lean/CI venv
)
from lab.core.settings import get_settings
from lab.observability.log import get_logger

log = get_logger(__name__)

# ---------------------------------------------------------------------------
# Row types — minimal projections of the underlying tables
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class RunRow:
    """One row from experiment_runs joined with model name + trace pointer."""

    run_id: str
    experiment_id: int | None
    model_id: int
    model_litellm_id: str
    task_id: int
    seed: int
    status: str
    tokens_in: int | None
    tokens_out: int | None
    latency_ms: int | None
    cost_usd: float | None
    trace_path: str | None
    response_text: str | None


@dataclass(frozen=True)
class TaskRow:
    """One row from tasks plus its parsed payload."""

    task_id: int
    suite: str
    slug: str
    category: str | None
    difficulty: str | None
    payload: dict[str, Any]


# ---------------------------------------------------------------------------
# Result type
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class EvalResult:
    """Outcome of evaluating one (run, task)."""

    score: float | None = None  # None when skipped
    passed: bool | None = None
    skipped: bool = False
    skip_reason: str | None = None
    reasoning: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def scored(
        cls,
        score: float,
        *,
        passed: bool | None = None,
        reasoning: str | None = None,
        **metadata: Any,
    ) -> EvalResult:
        return cls(score=score, passed=passed, reasoning=reasoning, metadata=dict(metadata))

    @classmethod
    def passed_(cls, *, reasoning: str | None = None, **metadata: Any) -> EvalResult:
        return cls(score=1.0, passed=True, reasoning=reasoning, metadata=dict(metadata))

    @classmethod
    def failed(cls, *, reasoning: str | None = None, **metadata: Any) -> EvalResult:
        return cls(score=0.0, passed=False, reasoning=reasoning, metadata=dict(metadata))

    @classmethod
    def skip(cls, reason: str, **metadata: Any) -> EvalResult:
        return cls(skipped=True, skip_reason=reason, metadata=dict(metadata))


class Judge(Protocol):
    """LLM-as-judge interface; consumed by llm_judge evaluators (Phase 2.4)."""

    def __call__(
        self,
        *,
        prompt: str,
        expected_format: Literal["score_only", "score_reasoning"] = "score_reasoning",
    ) -> tuple[float, str | None]: ...


# ---------------------------------------------------------------------------
# Evaluator decorator + registry
# ---------------------------------------------------------------------------


Evaluator = Callable[..., EvalResult]


@dataclass(frozen=True)
class RegisteredEvaluator:
    """Metadata + the underlying callable."""

    name: str
    version: str
    fn: Evaluator
    description: str
    threshold: float  # score >= threshold → passed (when fn doesn't set passed)
    category: Literal["deterministic", "llm_judge", "human", "external", "meta"]
    judge_model: str | None
    module_path: str


_REGISTRY: dict[str, RegisteredEvaluator] = {}


def evaluator(
    *,
    name: str,
    version: str,
    description: str = "",
    threshold: float = 1.0,
    category: Literal["deterministic", "llm_judge", "human", "external", "meta"] = "deterministic",
    judge_model: str | None = None,
) -> Callable[[Evaluator], Evaluator]:
    """Decorator that registers an evaluator."""

    def wrap(fn: Evaluator) -> Evaluator:
        entry = RegisteredEvaluator(
            name=name,
            version=version,
            fn=fn,
            description=description,
            threshold=threshold,
            category=category,
            judge_model=judge_model,
            module_path=f"{fn.__module__}.{fn.__qualname__}",
        )
        _REGISTRY[name] = entry
        return fn

    return wrap


def get_registry() -> dict[str, RegisteredEvaluator]:
    return dict(_REGISTRY)


def clear_registry() -> None:
    _REGISTRY.clear()


def load_evaluators_from(path: Path) -> list[str]:
    """Import every .py under `path` so its @evaluator decorators run.

    Returns the list of evaluator names that became (newly) registered.
    """
    before = set(_REGISTRY)
    files = [path] if path.is_file() else sorted(path.rglob("*.py"))
    for file in files:
        if file.name.startswith("_"):
            continue
        spec = importlib.util.spec_from_file_location(f"_lab_user_eval_{file.stem}", file)
        if spec is None or spec.loader is None:
            continue
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    return sorted(set(_REGISTRY) - before)


# ---------------------------------------------------------------------------
# Database helpers
# ---------------------------------------------------------------------------


def _evaluator_db_id(entry: RegisteredEvaluator) -> int:
    """Upsert an evaluator row; return its evaluator_id."""
    with psycopg.connect(get_settings().pg_dsn) as conn, conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO evaluators
                (name, version, category, module_path, threshold, registered_at)
            VALUES (%s, %s, %s, %s, %s, NOW())
            ON CONFLICT (name, version) DO UPDATE SET
                module_path = EXCLUDED.module_path,
                threshold   = EXCLUDED.threshold,
                category    = EXCLUDED.category
            RETURNING evaluator_id
            """,
            (entry.name, entry.version, entry.category, entry.module_path, entry.threshold),
        )
        row = cur.fetchone()
        assert row is not None
        return int(row[0])


_RUN_SELECT_SQL = """
SELECT r.run_id, r.experiment_id, r.model_id, m.litellm_id,
       r.task_id, r.seed, r.status,
       r.tokens_in, r.tokens_out, r.latency_ms, r.cost_usd, r.trace_path
FROM experiment_runs r
JOIN models m ON m.model_id = r.model_id
"""


def _rows_to_runs_and_tasks(
    run_rows: list[tuple[Any, ...]],
    cur: psycopg.Cursor[Any],
) -> tuple[list[RunRow], dict[int, TaskRow]]:
    task_ids = sorted({int(r[4]) for r in run_rows})
    if task_ids:
        cur.execute(
            "SELECT task_id, suite, slug, category, difficulty, payload "
            "FROM tasks WHERE task_id = ANY(%s)",
            (task_ids,),
        )
        tasks = {
            int(t[0]): TaskRow(
                task_id=int(t[0]),
                suite=t[1],
                slug=t[2],
                category=t[3],
                difficulty=t[4],
                payload=t[5],
            )
            for t in cur.fetchall()
        }
    else:
        tasks = {}

    runs: list[RunRow] = []
    for r in run_rows:
        runs.append(
            RunRow(
                run_id=r[0],
                experiment_id=int(r[1]) if r[1] is not None else None,
                model_id=int(r[2]),
                model_litellm_id=r[3],
                task_id=int(r[4]),
                seed=int(r[5]),
                status=r[6],
                tokens_in=int(r[7]) if r[7] is not None else None,
                tokens_out=int(r[8]) if r[8] is not None else None,
                latency_ms=int(r[9]) if r[9] is not None else None,
                cost_usd=float(r[10]) if r[10] is not None else None,
                trace_path=r[11],
                response_text=None,  # lazy: fetch from MinIO on demand
            )
        )
    return runs, tasks


def _runs_for_experiment(experiment_slug: str) -> tuple[list[RunRow], dict[int, TaskRow]]:
    """Fetch all done runs + their tasks for an experiment."""
    with psycopg.connect(get_settings().pg_dsn) as conn, conn.cursor() as cur:
        cur.execute(
            _RUN_SELECT_SQL + " JOIN experiments e ON e.experiment_id = r.experiment_id"
            " WHERE e.slug = %s AND r.status = 'done' ORDER BY r.started_at",
            (experiment_slug,),
        )
        run_rows = list(cur.fetchall())
        return _rows_to_runs_and_tasks(run_rows, cur)


def _runs_for_run_ids(run_ids: list[str]) -> tuple[list[RunRow], dict[int, TaskRow]]:
    """Fetch the named runs + their tasks (status filter NOT applied)."""
    with psycopg.connect(get_settings().pg_dsn) as conn, conn.cursor() as cur:
        cur.execute(
            _RUN_SELECT_SQL + " WHERE r.run_id = ANY(%s) ORDER BY r.started_at",
            (list(run_ids),),
        )
        run_rows = list(cur.fetchall())
        return _rows_to_runs_and_tasks(run_rows, cur)


def _fetch_response_text(trace_path: str) -> str | None:
    """Pull the response text out of a trace JSONL in MinIO.

    Handles two trajectory shapes:

    - **single_turn** (legacy single-LLM-call cells): line 0 is the
      whole record and carries ``response_text`` directly.
    - **agent** (multi-turn ReAct cells, added 2026-06-16): line 0 is a
      ``type=header`` record; the conversation lives in the
      ``type=messages`` line as ``messages: [...]``. The final
      assistant message's ``content`` is the response.

    Returns None on missing / unreadable / non-string content.
    """
    if not trace_path or not trace_path.startswith("s3://"):
        return None
    settings = get_settings()
    from minio import Minio

    client = Minio(
        settings.s3_endpoint.removeprefix("http://").removeprefix("https://"),
        access_key=settings.s3_access_key,
        secret_key=settings.s3_secret_key,
        secure=settings.s3_endpoint.startswith("https://"),
    )
    rest = trace_path.removeprefix("s3://")
    bucket, _, key = rest.partition("/")
    resp = client.get_object(bucket, key)
    try:
        data = resp.read()
    finally:
        resp.close()
        resp.release_conn()
    lines = data.decode("utf-8").splitlines()
    if not lines:
        return None

    # Shape 1 — single_turn: response_text on line 0.
    try:
        first = json.loads(lines[0])
    except json.JSONDecodeError:
        first = {}
    text = first.get("response_text") if isinstance(first, dict) else None
    if isinstance(text, str) and text.strip():
        return text

    # Shape 2 — agent: walk lines for type=messages, return the last
    # non-empty assistant content.
    for line in lines:
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(obj, dict) or obj.get("type") != "messages":
            continue
        msgs = obj.get("messages") or []
        for m in reversed(msgs):
            if not isinstance(m, dict) or m.get("role") != "assistant":
                continue
            content = m.get("content")
            if isinstance(content, str) and content.strip():
                return content
        break

    return None


def _insert_eval_result(
    *, run_id: str, evaluator_id: int, result: EvalResult, threshold: float
) -> None:
    if result.skipped:
        return  # don't persist skips for now
    score = float(result.score if result.score is not None else 0.0)
    passed = result.passed if result.passed is not None else (score >= threshold)
    raw: dict[str, Any] = {
        "reasoning": result.reasoning,
        "metadata": result.metadata,
        "skipped": result.skipped,
    }
    with psycopg.connect(get_settings().pg_dsn) as conn, conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO eval_results
                (run_id, evaluator_id, score, passed, raw, evaluated_at)
            VALUES (%(run_id)s, %(evaluator_id)s, %(score)s, %(passed)s, %(raw)s, NOW())
            ON CONFLICT (run_id, evaluator_id) DO UPDATE SET
                score    = EXCLUDED.score,
                passed   = EXCLUDED.passed,
                raw      = EXCLUDED.raw,
                evaluated_at = NOW();
            """,
            {
                "run_id": run_id,
                "evaluator_id": evaluator_id,
                "score": score,
                "passed": passed,
                "raw": Json(raw),
            },
        )


# ---------------------------------------------------------------------------
# Top-level: apply evaluators to an experiment's runs
# ---------------------------------------------------------------------------


@dataclass
class ApplyReport:
    evaluator: str
    evaluator_id: int
    n_runs: int
    n_scored: int
    n_skipped: int
    n_passed: int
    n_failed: int
    # Runs that could not be scored AT ALL (no result row written) — e.g. the
    # run's task is missing, or an llm_judge evaluator was requested without a
    # judge. Previously these silently vanished (audit correctness #12); now
    # they are counted so the invariant
    #   n_scored + n_skipped + n_dropped == n_runs
    # holds. ``dropped_reasons`` maps a reason string to its count.
    n_dropped: int = 0
    dropped_reasons: dict[str, int] = field(default_factory=dict)


@dataclass
class _Scored:
    """A run that produced an EvalResult (scored or skipped)."""

    run_id: str
    result: EvalResult


@dataclass
class _Dropped:
    """A run that could not be scored at all — carries the reason for the tally."""

    run_id: str
    reason: str


def _resolve_evaluators(evaluator_names: list[str] | None) -> list[RegisteredEvaluator]:
    registry = get_registry()
    if evaluator_names:
        unknown = sorted(set(evaluator_names) - set(registry))
        if unknown:
            raise ValueError(f"unknown evaluator(s): {unknown}")
        entries = [registry[n] for n in evaluator_names]
    else:
        entries = list(registry.values())
    if not entries:
        raise RuntimeError("no evaluators registered; run `load_evaluators_from(...)` first")
    return entries


def _apply_evaluators(
    runs: list[RunRow],
    tasks: dict[int, TaskRow],
    entries: list[RegisteredEvaluator],
    *,
    judge: Judge | None,
    skip_response_fetch: bool,
    job: Job | None = None,
    workers: int = 1,
) -> list[ApplyReport]:
    """Apply all evaluators to all runs.

    ``workers`` (>=1) bounds concurrency on the LLM-judge path AND on the
    MinIO response_text fetch — both are I/O-bound and benefit from
    threading. Deterministic evaluators run serially regardless (they're
    microseconds each; thread overhead would dominate).

    Per-(run, evaluator) work is independent, so threading is safe.
    Insertions to ``eval_results`` go through psycopg with one connection
    per call (already done) — the DB serializes.
    """
    from concurrent.futures import ThreadPoolExecutor

    workers = max(1, int(workers))

    # Fetch response_text once per run, share across evaluators.
    fetch_bar = job.bar("fetch_response_text", total=len(runs)) if job is not None else None
    if not skip_response_fetch:
        if workers > 1:
            # Parallel MinIO fetch — each worker pulls one trace.
            def _fetch_one(i_run: tuple[int, RunRow]) -> tuple[int, str | None]:
                i, run = i_run
                if run.trace_path and run.response_text is None:
                    return i, _fetch_response_text(run.trace_path)
                return i, run.response_text

            with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="evalfetch") as pool:
                for i, text in pool.map(_fetch_one, enumerate(runs)):
                    if text is not None and runs[i].response_text != text:
                        runs[i] = RunRow(**{**runs[i].__dict__, "response_text": text})
                    if fetch_bar is not None:
                        fetch_bar.advance(1)
        else:
            for i, run in enumerate(runs):
                if run.trace_path and run.response_text is None:
                    runs[i] = RunRow(
                        **{**run.__dict__, "response_text": _fetch_response_text(run.trace_path)}
                    )
                if fetch_bar is not None:
                    fetch_bar.advance(1)
    elif fetch_bar is not None:
        fetch_bar.update(len(runs))

    reports: list[ApplyReport] = []
    for entry in entries:
        eid = _evaluator_db_id(entry)
        n_scored = n_skipped = n_passed = n_failed = n_dropped = 0
        dropped_reasons: dict[str, int] = {}
        eval_bar = job.bar(f"eval:{entry.name}", total=len(runs)) if job is not None else None

        parallelize = workers > 1 and entry.category == "llm_judge"

        def _score_one(
            run: RunRow,
            entry: RegisteredEvaluator = entry,
        ) -> _Scored | _Dropped:
            task = tasks.get(run.task_id)
            if task is None:
                return _Dropped(run.run_id, f"task {run.task_id} not found for run")
            kwargs: dict[str, Any] = {}
            if entry.category == "llm_judge":
                if judge is None:
                    return _Dropped(
                        run.run_id, "llm_judge evaluator requested but no judge provided"
                    )
                kwargs["judge"] = judge
            try:
                result = entry.fn(run, task, **kwargs)
            except Exception as exc:
                result = EvalResult.scored(0.0, reasoning=f"evaluator error: {exc}")
            return _Scored(run.run_id, result)

        def _handle(
            outcome: _Scored | _Dropped,
            entry: RegisteredEvaluator = entry,
            eid: int = eid,
            dropped_reasons: dict[str, int] = dropped_reasons,
        ) -> None:
            # entry/eid/dropped_reasons bound as defaults (not free loop vars) so
            # the closure is safe under both the serial and pool.map call sites.
            nonlocal n_scored, n_skipped, n_passed, n_failed, n_dropped
            if isinstance(outcome, _Dropped):
                # A dropped run writes NO result row — count + log it (with the
                # run_id + reason) so it never silently vanishes.
                n_dropped += 1
                dropped_reasons[outcome.reason] = dropped_reasons.get(outcome.reason, 0) + 1
                log.warning(
                    "eval_run_dropped",
                    evaluator=entry.name,
                    run_id=outcome.run_id,
                    reason=outcome.reason,
                )
                if job is not None:
                    job.log(f"{entry.name}: DROPPED run {outcome.run_id}: {outcome.reason}")
                return
            result = outcome.result
            _insert_eval_result(
                run_id=outcome.run_id,
                evaluator_id=eid,
                result=result,
                threshold=entry.threshold,
            )
            if result.skipped:
                n_skipped += 1
            else:
                n_scored += 1
                passed = (
                    result.passed
                    if result.passed is not None
                    else (result.score or 0.0) >= entry.threshold
                )
                if passed:
                    n_passed += 1
                else:
                    n_failed += 1

        if parallelize:
            with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="evaljudge") as pool:
                for outcome in pool.map(_score_one, runs):
                    _handle(outcome)
                    if eval_bar is not None:
                        eval_bar.advance(1)
        else:
            for run in runs:
                _handle(_score_one(run))
                if eval_bar is not None:
                    eval_bar.advance(1)

        if job is not None:
            job.log(
                f"{entry.name}: {n_scored} scored, {n_passed} passed, "
                f"{n_failed} failed, {n_skipped} skipped, {n_dropped} dropped"
            )
        # Invariant: every run is accounted for exactly once.
        assert n_scored + n_skipped + n_dropped == len(runs), (
            f"{entry.name}: run accounting broken "
            f"({n_scored}+{n_skipped}+{n_dropped} != {len(runs)})"
        )
        reports.append(
            ApplyReport(
                evaluator=entry.name,
                evaluator_id=eid,
                n_runs=len(runs),
                n_scored=n_scored,
                n_skipped=n_skipped,
                n_passed=n_passed,
                n_failed=n_failed,
                n_dropped=n_dropped,
                dropped_reasons=dropped_reasons,
            )
        )
    return reports


def apply_to_experiment(
    experiment_slug: str,
    *,
    evaluator_names: list[str] | None = None,
    judge: Judge | None = None,
    skip_response_fetch: bool = False,
    job: Job | None = None,
    workers: int = 1,
    sample_pct: float = 100.0,
    sample_seed: int = 0,
) -> list[ApplyReport]:
    """Apply selected (or all registered) evaluators to every done run of an experiment.

    ``workers`` (>=1) bounds concurrency on the MinIO response_text fetch
    and on LLM-judge evaluator calls. Default 1 keeps the prior
    bit-for-bit serial behavior; cloud-judge sweeps benefit from 3 (the
    Ollama Cloud Pro tier ceiling).

    ``sample_pct`` (default 100.0 = all runs) is the **continuous-eval
    sampling mode** added in Wave 1 of plan-master-2026-06-17. When set
    < 100, runs are deterministically subsampled by hashing
    ``(sample_seed, run_id)`` so re-applying with the same seed scores
    the same subset (auditable). ``sample_pct=1.0`` is the LLMOps survey
    target for production shadow-eval.

    Pass ``job`` to surface per-evaluator progress bars + log lines.
    The function never CREATES a Job — callers control the label.

    Returns one ApplyReport per evaluator.
    """
    entries = _resolve_evaluators(evaluator_names)
    runs, tasks = _runs_for_experiment(experiment_slug)
    if not runs:
        raise RuntimeError(f"no done runs found for experiment {experiment_slug!r}")
    runs = _subsample_runs(runs, sample_pct=sample_pct, sample_seed=sample_seed)
    if not runs:
        raise RuntimeError(
            f"sample_pct={sample_pct} retained 0 runs for experiment "
            f"{experiment_slug!r}; raise the pct or check sample_seed."
        )
    return _apply_evaluators(
        runs,
        tasks,
        entries,
        judge=judge,
        skip_response_fetch=skip_response_fetch,
        job=job,
        workers=workers,
    )


def apply_to_runs(
    run_ids: list[str],
    *,
    evaluator_names: list[str] | None = None,
    judge: Judge | None = None,
    skip_response_fetch: bool = False,
    job: Job | None = None,
    workers: int = 1,
    sample_pct: float = 100.0,
    sample_seed: int = 0,
) -> list[ApplyReport]:
    """Apply registered evaluators to a specific list of run_ids.

    Parallel to `apply_to_experiment`. ``workers``, ``sample_pct``, and
    ``sample_seed`` semantics match.
    """
    if not run_ids:
        raise ValueError("apply_to_runs: empty run_ids")
    entries = _resolve_evaluators(evaluator_names)
    runs, tasks = _runs_for_run_ids(run_ids)
    if not runs:
        raise RuntimeError(
            f"no runs found for run_ids={run_ids[:3]}{'…' if len(run_ids) > 3 else ''}"
        )
    runs = _subsample_runs(runs, sample_pct=sample_pct, sample_seed=sample_seed)
    if not runs:
        raise RuntimeError(
            f"sample_pct={sample_pct} retained 0 runs out of {len(run_ids)} requested; "
            "raise the pct or check sample_seed."
        )
    return _apply_evaluators(
        runs,
        tasks,
        entries,
        judge=judge,
        skip_response_fetch=skip_response_fetch,
        job=job,
        workers=workers,
    )


def _subsample_runs(runs: list[RunRow], *, sample_pct: float, sample_seed: int) -> list[RunRow]:
    """Deterministically subsample ``runs`` to ``sample_pct`` percent.

    Hashes ``(sample_seed, run_id)`` mod 1_000_000 and keeps rows whose
    hash falls below ``sample_pct * 10_000``. This is **deterministic**
    (same seed → same subset across re-runs) and **stable** (adding new
    runs at the tail doesn't reshuffle the existing subset) — both are
    required properties for continuous-eval audit (EU AI Act / SOC 2):
    rerunning with the same parameters must produce the same scoring
    cohort.

    ``sample_pct >= 100.0`` returns the input unchanged (the fast path
    for the existing serial behaviour). ``sample_pct <= 0.0`` returns
    an empty list.
    """
    if sample_pct >= 100.0:
        return runs
    if sample_pct <= 0.0:
        return []
    import hashlib

    threshold = int(sample_pct * 10_000)  # sample_pct=1.0 -> 10_000 / 1_000_000

    def _keep(run: RunRow) -> bool:
        # SHA-256 to avoid the Python hash() randomization (which would
        # break determinism across processes/runs).
        h = hashlib.sha256(f"{sample_seed}:{run.run_id}".encode()).digest()
        # First 4 bytes -> uint32 -> mod 1_000_000.
        bucket = int.from_bytes(h[:4], "big") % 1_000_000
        return bucket < threshold

    return [r for r in runs if _keep(r)]


def main() -> int:
    """Entry point: `uv run python -m lab.eval` to list registered evaluators."""
    from lab.eval.builtin import register_all

    register_all()
    log.info("registered %d evaluator(s):", len(_REGISTRY))
    for entry in sorted(_REGISTRY.values(), key=lambda e: e.name):
        log.info(
            "  %-30s v%s  %-14s  threshold=%s  (%s)",
            entry.name,
            entry.version,
            entry.category,
            entry.threshold,
            entry.description,
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
