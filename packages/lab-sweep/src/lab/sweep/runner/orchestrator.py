"""Top-level sweep orchestrator: run_sweep and main entry point.

Design note: functions that the test suite patches via
``monkeypatch.setattr(runner_mod, "X", ...)`` are looked up through
``sys.modules["lab.sweep.runner"]`` at call time so the monkeypatch takes
effect.  Names that tests do NOT patch are imported normally at module level.
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import psycopg
from rich.console import Console
from rich.progress import (
    BarColumn,
    MofNCompleteColumn,
    Progress,
    SpinnerColumn,
    TextColumn,
    TimeElapsedColumn,
    TimeRemainingColumn,
)

from lab.core._jobs_shim import (
    Job,  # pyright: ignore[reportAttributeAccessIssue]  # Job is bound via optional jobs_status import; unresolvable in lean/CI venv
)
from lab.core.settings import get_settings
from lab.observability.log import get_logger
from lab.observability.tracing import span
from lab.platform.model_pool import ModelPool
from lab.sweep.config import SweepConfig
from lab.sweep.runner.cells import _is_agent_cell
from lab.sweep.runner.persistence import _mirror_scoreboard_tags_to_mlflow
from lab.sweep.runner.runtime import (
    ImageHashDriftError,
)
from lab.sweep.runner.schedule import (
    Cell,
    CellResult,
    SlowModelGateError,
)
from lab.sweep.runner.transport import _resident_batch_model

console = Console()
log = get_logger(__name__)


def _detect_pueue_task_id() -> int | None:
    """Find this process's pueue task ID by matching against pueue status.

    Pueue sets PUEUE_WORKER_ID and PUEUE_GROUP in the spawned task's environment
    but not PUEUE_TASK_ID itself; we infer the task ID by querying pueue and
    matching the running task in our (group). With the lab's 1-parallel groups
    that identifies us uniquely. Returns None if pueue isn't installed, the
    daemon isn't reachable, or we're not running under pueue.
    """
    if "PUEUE_WORKER_ID" not in os.environ:
        return None
    group = os.environ.get("PUEUE_GROUP")
    if group is None:
        return None
    try:
        r = subprocess.run(
            ["pueue", "status", "--json"],
            capture_output=True,
            text=True,
            check=False,
            timeout=5,
        )
        if r.returncode != 0:
            return None
        data = json.loads(r.stdout)
    except (FileNotFoundError, json.JSONDecodeError, subprocess.TimeoutExpired):
        return None
    for tid_str, info in data.get("tasks", {}).items():
        if info.get("group") != group:
            continue
        status = info.get("status")
        if not (isinstance(status, dict) and "Running" in status):
            continue
        try:
            return int(tid_str)
        except ValueError:
            continue
    return None


def _jobs_status_label(slug: str) -> str:
    """Card label for jobs-status. Includes pueue task ID when discoverable."""
    tid = _detect_pueue_task_id()
    if tid is not None:
        return f"pueue {tid}  {slug}"
    return slug


def _r() -> Any:
    """Return the lab.sweep.runner package module (for late-bound lookups)."""
    return sys.modules["lab.sweep.runner"]


def _model_defaults_for(spec: SweepConfig, cell: Cell) -> tuple[str | None, dict[str, Any] | None]:
    """Per-model system prompt + extra overrides for a cell (or (None, None))."""

    md = spec.model_defaults.get(cell.model_litellm_id)
    if md is None:
        return None, None
    return md.system_prompt, (dict(md.extra) if md.extra else None)


def _run_resident_batch(
    *,
    todo: list[Cell],
    spec: SweepConfig,
    litellm_key: str,
    model_pool: ModelPool | None,
    batch_model: str,
    on_result: Callable[[Cell, CellResult], None],
) -> None:
    """Throughput path for a resident-batch backend (SGLang). Implements the
    three coordinated SGLang Phase 1 runner changes together:

    * **G1 (concurrency):** dispatch cells through a ``ThreadPoolExecutor`` of
      ``spec.max_concurrency`` workers so they hit the resident SGLang server
      concurrently and exploit continuous batching. ``on_result`` is invoked
      from THIS (main) thread as each future completes, so the caller's
      progress bar / summary / progress-log stay single-threaded.
    * **M1 (one lease per batch):** acquire a SINGLE ``gpu_lease`` wrapping the
      whole concurrent dispatch and pass ``skip_cell_lease=True`` to every cell,
      so the per-cell lease can't re-serialize the concurrency. The lease TTL
      must outlast the entire batch (there is no renewal); pueue's ``gpu`` group
      is the real cross-job serializer, the lease is the in-host backstop, and
      the sweep signal handler force-releases it on SIGTERM/SIGINT.
    * **M2 (sweep-scoped lifecycle):** ``declare(preflight=False)`` once before
      dispatch (records the plan for teardown without the load+evict that would
      pay SGLang's ~5-min CUDA-graph capture twice) and ``teardown()`` once
      after. The first dispatched cell triggers the single resident load;
      llama-swap keeps it warm across the batch. Each cell runs with
      ``model_pool=None`` so it does no per-cell declare/teardown.

    Resident-batch is single-turn / BFCL only (B2 keeps the ``-awq`` arm off the
    agent path), so there is no sandbox image and the per-cell image-hash drift
    guard does not apply here.
    """

    from concurrent.futures import ThreadPoolExecutor, as_completed

    # Late-bound: tests patch these on runner_mod.
    _pkg = _r()
    _gpu_lease = _pkg.gpu_lease
    _plan_for_cell = _pkg.plan_for_cell
    _execute_cell = _pkg.execute_cell

    max_workers = max(1, int(spec.max_concurrency))

    # M2: record the resident model for teardown WITHOUT a preflight load+evict.
    if model_pool is not None:
        try:
            model_pool.declare(
                _plan_for_cell(
                    pipeline_id=f"sweep:{spec.experiment.slug}",
                    model_id=batch_model,
                    tools=None,
                ),
                preflight=False,
            )
        except Exception as exc:
            log.warning("sweep_resident_declare_failed", error=str(exc))

    # M1: one lease for the whole resident batch. No renewal, so the TTL is a
    # generous ceiling that comfortably covers the cold ~5-min SGLang load plus
    # the batched run; force-released on cancel/signal.
    lease_ttl = max(spec.request_timeout_sec + 60, 1800)
    log.info(
        "sweep_resident_batch_start",
        model=batch_model,
        concurrency=max_workers,
        cells=len(todo),
        lease_ttl=lease_ttl,
    )
    try:
        with (
            span(
                "gpu_lease_acquire",
                **{"lab.model": batch_model, "lab.batch_lease": True},
            ),
            _gpu_lease(
                f"sweep:{spec.experiment.slug}:{batch_model}:batch",
                ttl_sec=lease_ttl,
            ),
            ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="sweepcell") as pool,
        ):
            futures: dict[Any, Cell] = {}
            for cell in todo:
                md_sys, md_extra = _model_defaults_for(spec, cell)
                fut = pool.submit(
                    _execute_cell,
                    cell,
                    litellm_key=litellm_key,
                    timeout=spec.request_timeout_sec,
                    model_default_system=md_sys,
                    model_default_extra=md_extra,
                    model_pool=None,  # M2: lifecycle is sweep-scoped
                    skip_cell_lease=True,  # M1: batch lease held above
                )
                futures[fut] = cell
            for fut in as_completed(futures):
                done_cell = futures[fut]
                try:
                    result = fut.result()
                except Exception as exc:  # a worker died hard; record + continue
                    log.error(
                        "sweep_concurrent_cell_crashed",
                        run_id=done_cell.run_id,
                        error=f"{type(exc).__name__}: {exc}",
                    )
                    result = CellResult(
                        run_id=done_cell.run_id,
                        status="error",
                        tokens_in=None,
                        tokens_out=None,
                        latency_ms=0,
                        cost_usd=None,
                        error=f"{type(exc).__name__}: {exc}",
                        response_text=None,
                        raw_response=None,
                    )
                on_result(done_cell, result)
    finally:
        # M2: single teardown — evict the resident model so the next GPU job
        # gets the VRAM back without waiting for llama-swap's TTL.
        if model_pool is not None:
            try:
                model_pool.teardown()
            except Exception as exc:
                log.warning("sweep_resident_teardown_failed", error=str(exc))


def _run_cloud_concurrent_batch(
    *,
    todo: list[Cell],
    spec: SweepConfig,
    litellm_key: str,
    max_workers: int,
    on_result: Callable[[Cell, CellResult], None],
) -> None:
    """Throughput path for ollama-cloud cells (2026-06-17).

    Dispatches cells through a ``ThreadPoolExecutor`` of ``max_workers`` and
    invokes ``on_result`` from THIS (main) thread per completion so the
    caller's progress bar / summary / progress-log stay single-threaded —
    mirrors the resident-batch ergonomics.

    Differs from :func:`_run_resident_batch` in three ways: NO ``gpu_lease``
    (cloud has no local GPU to serialize on), NO ``model_pool`` lifecycle
    (cloud has no resident slot), and the matrix MAY span multiple models
    (Ollama Cloud Pro tier allows 3 concurrent models simultaneously). Each
    cell still calls ``_execute_cell`` with its own ``model_pool=None`` and
    ``skip_cell_lease=False`` — the per-cell lease is a no-op when no local
    backend is involved.
    """

    from concurrent.futures import ThreadPoolExecutor, as_completed

    _pkg = _r()
    _execute_cell = _pkg.execute_cell

    log.info(
        "sweep_cloud_concurrent_batch_start",
        concurrency=max_workers,
        cells=len(todo),
        models=sorted({c.model_litellm_id for c in todo}),
    )
    with ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="sweepcloudcell") as pool:
        futures: dict[Any, Cell] = {}
        for cell in todo:
            md_sys, md_extra = _model_defaults_for(spec, cell)
            fut = pool.submit(
                _execute_cell,
                cell,
                litellm_key=litellm_key,
                timeout=spec.request_timeout_sec,
                model_default_system=md_sys,
                model_default_extra=md_extra,
                model_pool=None,
                skip_cell_lease=False,
            )
            futures[fut] = cell
        for fut in as_completed(futures):
            done_cell = futures[fut]
            try:
                result = fut.result()
            except Exception as exc:
                log.error(
                    "sweep_cloud_concurrent_cell_crashed",
                    run_id=done_cell.run_id,
                    error=f"{type(exc).__name__}: {exc}",
                )
                result = CellResult(
                    run_id=done_cell.run_id,
                    status="error",
                    tokens_in=None,
                    tokens_out=None,
                    latency_ms=0,
                    cost_usd=None,
                    error=f"{type(exc).__name__}: {exc}",
                    response_text=None,
                    raw_response=None,
                )
            on_result(done_cell, result)


def _run_cloud_concurrent_process_batch(
    *,
    todo: list[Cell],
    spec: SweepConfig,
    litellm_key: str,
    max_workers: int,
    on_result: Callable[[Cell, CellResult], None],
) -> None:
    """Process-pool variant of :func:`_run_cloud_concurrent_batch`, for
    agent-path cloud cells (2026-06-17).

    ``inspect_ai.eval`` (the agent path) uses a single process-global
    asyncio event loop and rejects concurrent invocations — thread-pool
    dispatch trips ``RuntimeError: Multiple concurrent calls to eval_async
    are not allowed``. Each subprocess has its own loop, so process-pool
    dispatch is safe.

    Trade-off: workers pay a one-time ~3-5 s inspect_ai import cost on
    first cell. Amortized across an N=256-cell sweep at 3 workers this is
    < 1% overhead, well worth the 3x wall-clock speedup. Workers stay
    alive between cells in a ProcessPoolExecutor by design.

    Cell arguments must be picklable; ``Cell`` is a frozen dataclass and
    ``model_pool=None`` is passed, so this holds. Results return through
    the future as picklable ``CellResult`` dataclasses.
    """

    from concurrent.futures import ProcessPoolExecutor, as_completed
    from multiprocessing import get_context

    # Late-bound: tests can still patch on runner_mod (but a child process
    # picks up the un-patched module — patching ProcessPoolExecutor itself
    # is the test seam).
    _pkg = _r()
    _execute_cell = _pkg.execute_cell

    # spawn is required: fork inherits the parent's asyncio loop reference
    # and the inspect_ai check would still trip. spawn gives each worker
    # a fresh interpreter.
    ctx = get_context("spawn")

    log.info(
        "sweep_cloud_concurrent_process_batch_start",
        concurrency=max_workers,
        cells=len(todo),
        models=sorted({c.model_litellm_id for c in todo}),
        executor="process",
    )
    with ProcessPoolExecutor(max_workers=max_workers, mp_context=ctx) as pool:
        futures: dict[Any, Cell] = {}
        for cell in todo:
            md_sys, md_extra = _model_defaults_for(spec, cell)
            fut = pool.submit(
                _execute_cell,
                cell,
                litellm_key=litellm_key,
                timeout=spec.request_timeout_sec,
                model_default_system=md_sys,
                model_default_extra=md_extra,
                model_pool=None,
                skip_cell_lease=False,
            )
            futures[fut] = cell
        for fut in as_completed(futures):
            done_cell = futures[fut]
            try:
                result = fut.result()
            except Exception as exc:
                log.error(
                    "sweep_cloud_concurrent_process_cell_crashed",
                    run_id=done_cell.run_id,
                    error=f"{type(exc).__name__}: {exc}",
                )
                result = CellResult(
                    run_id=done_cell.run_id,
                    status="error",
                    tokens_in=None,
                    tokens_out=None,
                    latency_ms=0,
                    cost_usd=None,
                    error=f"{type(exc).__name__}: {exc}",
                    response_text=None,
                    raw_response=None,
                )
            on_result(done_cell, result)


def run_sweep(
    spec: SweepConfig,
    *,
    litellm_key: str,
    resume: bool = True,
    dry_run: bool = False,
    allow_slow_models: bool = False,
    exploratory: bool = False,
) -> dict[str, Any]:
    """Execute the full sweep. Returns a summary dict.

    `allow_slow_models` (Phase 19e) opts into using ceiling-class models
    (capabilities contain `slow_mode`, e.g. llama-3.3-70b-q4). Default
    False so a stray reference can't melt a sweep's wall-clock budget;
    the dispatcher fails fast with `SlowModelGateError` naming the
    offending models.

    `exploratory` (the `lab sweep run --exploratory` escape hatch) marks
    an unregistered / hypothesis-generating sweep: every run this sweep
    produces is stamped `legacy = true`, which ADR-008 caps at
    `validity_passed` (usable to generate hypotheses, never to confirm
    them). The stamp is applied in the finalize block so it covers every
    cell inserted on any exit path.
    """
    # Late-bound: tests patch these on runner_mod.
    _pkg = _r()
    _preflight = _pkg.preflight_litellm_keep_alive_or_raise
    _ensure_exp = _pkg._ensure_experiment
    _models_lkp = _pkg._models_lookup
    _slow_models = _pkg._slow_models_in
    _expand = _pkg.expand_matrix
    _done_ids = _pkg._done_run_ids
    _install_sigs = _pkg._install_signal_handlers
    _write_pid = _pkg._write_pidfile
    _clear_pid = _pkg._clear_pidfile
    _ModelPool = _pkg.ModelPool
    _get_settings = _pkg.get_settings
    _read_hash = _pkg._read_sandbox_image_hash
    _execute_cell_fn = _pkg.execute_cell

    # Preflight: refuse to start if proxy config has Ollama models without keep_alive
    if not dry_run:
        _preflight()
    # Audit P3.8 — emit warn-only model_pin diagnostics alongside the keep_alive
    # check. Does not fail the sweep; promoted to error in Phase 8 POST-SPIKE.
    try:
        from lab.sweep.preflight import check_model_pin

        for _w in check_model_pin(spec):
            print(f"[preflight WARN] {_w}")
    except Exception as _exc:
        print(f"[preflight WARN] model_pin check skipped: {_exc}")
    # Audit P4.3 — dataset-overlap gate (memorization-ceiling refuse).
    if not dry_run:
        from lab.sweep.preflight import check_dataset_overlap

        for _n in check_dataset_overlap(spec):
            print(f"[preflight INFO] {_n}")
    # ADR-026 — tier-spend-authority gate. Refuses tier-1 sweeps from
    # private actors (steward / finance-* / personal-* / private-*) AND
    # tier-1 sweeps whose actor has already burned today's per-day cap.
    # Cheap: one short SQL per tier seen.
    if not dry_run:
        from lab.sweep.preflight import TierAuthorityError, check_tier_spend_authority

        try:
            for _n in check_tier_spend_authority(spec):
                print(f"[preflight INFO] {_n}")
        except TierAuthorityError:
            raise
        except Exception as _exc:
            print(f"[preflight WARN] tier-authority check skipped: {_exc}")
    experiment_id = _ensure_exp(spec)
    models = _models_lkp(spec.models)
    missing = sorted(set(spec.models) - set(models))
    if missing:
        raise ValueError(f"models not registered in lab.models: {missing}")

    # Phase 19e — slow-model gate. The capability check uses the DB row so
    # adding future ceiling-class models is a registration concern, not a
    # code edit. Runs before matrix expansion so the operator sees the
    # rejection without paying for any task lookups.
    if not allow_slow_models:
        slow = _slow_models(list(spec.models))
        if slow:
            raise SlowModelGateError(
                "sweep references slow_mode (ceiling-class) models without "
                f"--allow-slow-models: {slow}. These run 6-10 tok/s; pass the "
                "flag explicitly to opt in, or drop them from spec.models."
            )

    cells = _expand(spec, experiment_id, models)
    done = _done_ids(experiment_id) if resume else set()
    todo = [c for c in cells if c.run_id not in done]

    console.print(
        f"[bold]sweep[/]: experiment={spec.experiment.slug} "
        f"cells={len(cells)} done={len(done)} todo={len(todo)}"
    )
    if not dry_run:
        from lab.observability.tracing import configure_mlflow_tracing

        configure_mlflow_tracing(os.environ.get("LAB_MLFLOW_URL"), spec.experiment.slug)
    if dry_run:
        console.print("[yellow]dry-run: not executing")
        # Phase 19c — log the model_pool plan for the first cell so an
        # operator can confirm pre-flight/predictive-load wiring is right
        # without paying the cost of an actual run.
        if todo:
            sample = todo[0]
            _plan_for_cell = _pkg.plan_for_cell
            sample_plan = _plan_for_cell(
                pipeline_id=sample.run_id,
                model_id=sample.model_litellm_id,
                tools=sample.task_payload.get("tools")
                if _is_agent_cell(sample.task_payload)
                else None,
            )
            log.info(
                "sweep_dry_run_model_pool_plan",
                pipeline_id=sample_plan.pipeline_id,
                models=sample_plan.unique_models(),
                steps=len(sample_plan.steps),
            )
            console.print(
                f"[cyan]model_pool plan (sample cell):[/] "
                f"pipeline_id={sample_plan.pipeline_id} "
                f"models={sample_plan.unique_models()}"
            )
        return {"total": len(cells), "done": len(done), "todo": len(todo), "executed": 0}

    # Record the BFCL pin before dispatch; probe drivers enrich the same schema.
    tasks_ref: Any = spec.tasks
    tasks_suite = tasks_ref.suite if hasattr(tasks_ref, "suite") else tasks_ref.get("suite")
    if tasks_suite == "bfcl-v3-ast":
        from lab.eval.bfcl_collapse_preflight import record_bfcl_run_manifest

        repo_root = Path(__file__).resolve().parents[6]
        analysis_name = "-".join(spec.experiment.slug.lower().split("-")[:2])
        commit = subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=repo_root, text=True
        ).strip()
        routes = {
            model: {"tool_choice": "auto" if "ollama" in models[model][1].lower() else "required"}
            for model in spec.models
        }

        def _model_digest(model: str) -> dict[str, Any] | None:
            defaults = spec.model_defaults.get(model)
            return (
                defaults.model_pin.model_dump(mode="json")
                if defaults and defaults.model_pin
                else None
            )

        digests = {model: _model_digest(model) for model in spec.models}
        record_bfcl_run_manifest(
            repo_root / "analysis" / analysis_name,
            run_fields={
                "pinned_commit": commit,
                "container_digest": (repo_root / "conf/lab-experiment-image.sha")
                .read_text(encoding="utf-8")
                .strip(),
                "config_hash": hashlib.sha256(
                    json.dumps(spec.model_dump(mode="json"), sort_keys=True).encode()
                ).hexdigest(),
                "experiment_slug": spec.experiment.slug,
                "backends": routes,
                "model_digests": digests,
            },
            required_passes=spec.models,
        )

    _install_sigs(spec.experiment.slug)
    _write_pid(spec.experiment.slug)

    # Mark the experiment live the moment execution begins, so the dashboard
    # shows 'running' during the sweep instead of only at the end. total_cells
    # is set unconditionally (drives the dashboard's done/total progress and its
    # derived running count); the status->'running' promotion only fires on a
    # freshly-registered 'planned' row (a resume of a 'done'/terminal row is left
    # alone — the finally re-stamps completion).
    if experiment_id is not None:
        _settings = _get_settings()
        with psycopg.connect(_settings.pg_dsn) as _c, _c.cursor() as _cur:
            _cur.execute(
                "UPDATE experiments SET total_cells = %s WHERE experiment_id = %s",
                (len(cells), experiment_id),
            )
            _cur.execute(
                "UPDATE experiments SET status = 'running',"
                " started_at = COALESCE(started_at, NOW())"
                " WHERE experiment_id = %s AND status = 'planned'",
                (experiment_id,),
            )

    # Plain-text progress log for the Lab console panel — pueue-independent, so
    # it works for direct (`nohup`) runs as well as pueue-enqueued ones. Bridge
    # tails it at /ws/experiment/<slug>/log. The full rich console additionally
    # lands in pueue's own log when the sweep is launched via `--queue`.
    _plog = None
    try:
        _plog_path = get_settings().runs_root / "logs" / f"{spec.experiment.slug}.log"
        _plog_path.parent.mkdir(parents=True, exist_ok=True)
        _plog = _plog_path.open("a", buffering=1)  # line-buffered
        _plog.write(
            f"=== {time.strftime('%H:%M:%S')} sweep start {spec.experiment.slug}: "
            f"{len(todo)} to run, {len(done)} already done, {len(cells)} total ===\n"
        )
    except OSError as exc:
        log.warning("sweep_progress_log_open_failed", error=str(exc))
        _plog = None

    # Phase 19c — single ModelPool for the entire sweep; each cell
    # re-declares its plan. The pool itself is a thin HTTP client, so
    # sharing across cells is fine. Failures in the pool degrade
    # gracefully (the cell's own inference call triggers loads if
    # llama-swap is down).
    _settings_for_pool = _get_settings()
    model_pool: ModelPool | None
    try:
        model_pool = _ModelPool(llama_swap_url=_settings_for_pool.llama_swap_url)
    except Exception as exc:
        log.warning("sweep_model_pool_init_failed", error=str(exc))
        model_pool = None

    # Group by model to minimize swap cost (outer = model)
    todo_sorted = sorted(
        todo, key=lambda c: (c.model_litellm_id, c.config.name, c.task_slug, c.seed)
    )

    # Cache the sandbox image hash at sweep start. The drift guard re-reads
    # `conf/sandbox-image.sha` before each cell and aborts if the value
    # changes. `None` at start (no agent cells / non-agent sweep) disables
    # the check entirely; `None` mid-sweep means the file vanished, which
    # is also drift.
    starting_image_hash: str | None = _read_hash()
    summary: dict[str, Any] = {
        "total": len(cells),
        "done_before": len(done),
        "executed": 0,
        "errors": 0,
        "starting_image_hash": starting_image_hash,
        "image_hash_drift": None,
    }
    try:
        with (
            Job(_jobs_status_label(spec.experiment.slug)) as js_job,
            Progress(
                SpinnerColumn(),
                TextColumn("[bold blue]{task.description}"),
                BarColumn(),
                MofNCompleteColumn(),
                TextColumn("•"),
                TimeElapsedColumn(),
                TextColumn("•"),
                TimeRemainingColumn(),
                console=console,
            ) as progress,
        ):
            bar = progress.add_task("sweeping", total=len(todo_sorted))
            # Mirror the cell count into jobs-status. The Job context is the
            # whole sweep; the "cells" bar advances in _on_result alongside
            # the Rich progress bar. No log textbox is created — keeps the
            # TUI card clean (label + bar only).
            js_bar = js_job.bar("cells", total=len(todo_sorted))

            # Shared post-cell bookkeeping. Invoked once per finished cell from
            # the MAIN thread on both the serial and the concurrent path (the
            # resident-batch dispatcher calls it as futures complete), so the
            # progress bar / summary / progress-log are only ever touched by one
            # thread.
            def _on_result(done_cell: Cell, result: CellResult) -> None:
                summary["executed"] += 1
                if result.status == "error":
                    summary["errors"] += 1
                    progress.console.log(
                        f"[red]ERROR[/] {done_cell.model_litellm_id} "
                        f"{done_cell.task_slug} seed={done_cell.seed}: {result.error}"
                    )
                    log.error(
                        "sweep_cell_error",
                        model=done_cell.model_litellm_id,
                        task=done_cell.task_slug,
                        seed=done_cell.seed,
                        run_id=done_cell.run_id,
                        error=result.error,
                    )
                progress.update(bar, advance=1)
                js_bar.advance(1)
                if _plog is not None:
                    _plog.write(
                        f"[{time.strftime('%H:%M:%S')}] "
                        f"{summary['executed']}/{len(todo_sorted)} "
                        f"{done_cell.model_litellm_id} {done_cell.task_slug} "
                        f"seed={done_cell.seed} -> {result.status}"
                        + (f": {result.error}" if result.status == "error" else "")
                        + "\n"
                    )

            # SGLang Phase 1 G1/M1/M2: a resident-batch backend (SGLang) at
            # max_concurrency>1 takes the throughput path — concurrent dispatch
            # under one batch lease with sweep-scoped lifecycle. Ollama Cloud
            # (2026-06-17) takes a *separate* concurrent path: no lease, no
            # model lifecycle, multi-model OK up to the Pro-tier 3-way ceiling.
            # Everything else (mixed matrices, max_concurrency<=1) runs the
            # unchanged serial loop.
            from lab.sweep.runner.transport import (
                _cloud_concurrent_process_workers,
                _cloud_concurrent_workers,
            )

            batch_model = _resident_batch_model(todo_sorted, spec.max_concurrency)
            cloud_workers = _cloud_concurrent_workers(todo_sorted, spec.max_concurrency)
            cloud_proc_workers = _cloud_concurrent_process_workers(
                todo_sorted, spec.max_concurrency
            )
            if batch_model is not None:
                console.print(
                    f"[cyan]resident-batch[/]: model={batch_model} "
                    f"concurrency={spec.max_concurrency} cells={len(todo_sorted)}"
                )
                if _plog is not None:
                    _plog.write(
                        f"=== resident-batch dispatch: {batch_model} "
                        f"concurrency={spec.max_concurrency} ===\n"
                    )
                _run_resident_batch(
                    todo=todo_sorted,
                    spec=spec,
                    litellm_key=litellm_key,
                    model_pool=model_pool,
                    batch_model=batch_model,
                    on_result=_on_result,
                )
            elif cloud_workers > 0:
                models = sorted({c.model_litellm_id for c in todo_sorted})
                console.print(
                    f"[cyan]cloud-concurrent[/]: workers={cloud_workers} "
                    f"models={models} cells={len(todo_sorted)}"
                )
                if _plog is not None:
                    _plog.write(
                        f"=== cloud-concurrent dispatch: workers={cloud_workers} "
                        f"models={models} ===\n"
                    )
                _run_cloud_concurrent_batch(
                    todo=todo_sorted,
                    spec=spec,
                    litellm_key=litellm_key,
                    max_workers=cloud_workers,
                    on_result=_on_result,
                )
            elif cloud_proc_workers > 0:
                models = sorted({c.model_litellm_id for c in todo_sorted})
                console.print(
                    f"[cyan]cloud-concurrent[/] (process pool): "
                    f"workers={cloud_proc_workers} models={models} "
                    f"cells={len(todo_sorted)}"
                )
                if _plog is not None:
                    _plog.write(
                        f"=== cloud-concurrent process dispatch: "
                        f"workers={cloud_proc_workers} models={models} ===\n"
                    )
                _run_cloud_concurrent_process_batch(
                    todo=todo_sorted,
                    spec=spec,
                    litellm_key=litellm_key,
                    max_workers=cloud_proc_workers,
                    on_result=_on_result,
                )
            else:
                for cell in todo_sorted:
                    # Image-hash drift guard. If we know a starting hash, refuse
                    # to dispatch a cell whose image hash disagrees. We re-read
                    # the file each iteration so an out-of-band rebuild (e.g.
                    # `podman image prune` reaping layers + a rebuild on the
                    # next pull) trips the guard the same way a manual change
                    # would. Sweep aborts cleanly; the already-executed cells
                    # remain in the DB tagged with their actual hash, so F-005-
                    # style attribution still works.
                    if starting_image_hash is not None:
                        current_image_hash = _read_hash()
                        if current_image_hash != starting_image_hash:
                            summary["image_hash_drift"] = {
                                "starting": starting_image_hash,
                                "current": current_image_hash,
                                "at_cell": cell.run_id,
                                "executed": summary["executed"],
                            }
                            progress.console.log(
                                f"[red]image_hash_drift[/]: "
                                f"starting={starting_image_hash[:12]}, "
                                f"current={(current_image_hash or 'MISSING')[:12]}, "
                                f"at_cell={cell.run_id}; "
                                f"aborting sweep after {summary['executed']} cells"
                            )
                            log.error(
                                "sweep_image_hash_drift",
                                starting=starting_image_hash,
                                current=current_image_hash,
                                at_cell=cell.run_id,
                                executed=summary["executed"],
                            )
                            raise ImageHashDriftError(
                                "sandbox image hash drifted mid-sweep: "
                                f"starting={starting_image_hash}, "
                                f"current={current_image_hash}, "
                                f"at_cell={cell.run_id}, "
                                f"executed={summary['executed']}/{len(todo_sorted)}"
                            )

                    model_default_system, model_default_extra = _model_defaults_for(spec, cell)
                    result = _execute_cell_fn(
                        cell,
                        litellm_key=litellm_key,
                        timeout=spec.request_timeout_sec,
                        model_default_system=model_default_system,
                        model_default_extra=model_default_extra,
                        model_pool=model_pool,
                    )
                    _on_result(cell, result)
    finally:
        _clear_pid(spec.experiment.slug)
        if _plog is not None:
            try:
                _plog.write(
                    f"=== {time.strftime('%H:%M:%S')} sweep end: "
                    f"executed={summary['executed']} errors={summary['errors']} ===\n"
                )
                _plog.close()
            except OSError:
                pass
        # Finalize on EVERY exit path (success, error, signal) so a finished
        # sweep never stays 'running'. 'done' = executed, awaiting analysis; the
        # analyze step later advances it to 'analyzed'/'written_up', so don't
        # clobber a terminal lifecycle if a re-run passed through here.
        # completed_at is the authoritative "execution ended" marker the
        # dashboard keys on.
        # Distinguish a clean finish from an aborted one (Codex orchestrator.py:788):
        # the finalizer runs on EVERY exit path, so unconditionally stamping 'done'
        # mislabels a sweep that raised (a cell crash, image-hash drift) or was
        # signalled (SystemExit/KeyboardInterrupt) before all cells ran. The status
        # CHECK constraint has no 'failed'/'cancelled', so an aborted or incomplete
        # sweep maps to 'abandoned' (an existing terminal state the analyze step +
        # NOT-IN guard already respect); only a complete, exception-free run is 'done'.
        _exc_type = sys.exc_info()[0]
        _executed = int(summary.get("executed", 0))
        _expected = len(todo_sorted)
        if _exc_type is not None or _executed < _expected:
            _final_status = "abandoned"
            log.warning(
                "sweep_finalized_incomplete",
                slug=spec.experiment.slug,
                status=_final_status,
                executed=_executed,
                expected=_expected,
                exception=(_exc_type.__name__ if _exc_type is not None else None),
            )
        else:
            _final_status = "done"
        if experiment_id is not None:
            try:
                with psycopg.connect(_get_settings().pg_dsn) as _c, _c.cursor() as _cur:
                    _cur.execute(
                        """
                        UPDATE experiments
                           SET status = %s,
                               completed_at = NOW(),
                               started_at = COALESCE(started_at, NOW())
                         WHERE experiment_id = %s
                           AND status NOT IN ('analyzed', 'written_up', 'abandoned')
                        """,
                        (_final_status, experiment_id),
                    )
                    # ADR-008 exploratory escape hatch: stamp every run of this
                    # sweep legacy so the trust ladder caps it at
                    # validity_passed. Runs after the per-cell inserts on every
                    # exit path, so a signalled/aborted exploratory sweep is
                    # still stamped for the cells it did produce.
                    if exploratory:
                        _cur.execute(
                            "UPDATE experiment_runs SET legacy = true "
                            "WHERE experiment_id = %s AND legacy = false",
                            (experiment_id,),
                        )
            except Exception as _exc:
                log.warning("experiment_finalize_failed", error=str(_exc))

        # Mirror scoreboard tier verdicts to MLflow experiment-level tags so the
        # dashboard and reviewers can find the tier verdict without re-running
        # the scoreboard CLI. Runs after the experiment row is 'done' so the DB
        # query sees the final verified results. Uses a separate connection from
        # the finalize block to avoid transaction entanglement.
        _mirror_scoreboard_tags_to_mlflow(spec.experiment.slug)

    # Best-effort notification on sweep completion
    try:
        from lab.core.notify import notify as _notify

        n_exec = summary.get("executed", 0)
        n_err = summary.get("errors", 0)
        priority = "high" if n_err else "default"
        tag = "x" if n_err else "white_check_mark"
        _notify(
            f"{spec.experiment.slug}: {n_exec} runs ({n_err} errors)",
            title="lab sweep done",
            priority=priority,  # type: ignore[arg-type]
            tags=[tag],
        )
    except Exception as exc:
        log.warning("sweep_notify_failed", error=str(exc))

    return summary


def main() -> int:
    import argparse

    parser = argparse.ArgumentParser(description="Run a sweep")
    parser.add_argument("config", type=str, help="Path to sweep YAML/JSON")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--no-resume", action="store_true")
    parser.add_argument(
        "--allow-slow-models",
        action="store_true",
        help=(
            "Opt into ceiling-class models tagged `slow_mode` in lab.models "
            "(e.g. llama-3.3-70b-q4 at 6-10 tok/s). Default off so a stray "
            "reference can't blow a sweep's wall-clock budget."
        ),
    )
    parser.add_argument(
        "--exploratory",
        action="store_true",
        help=(
            "Run an unregistered/hypothesis-generating sweep; stamps every run "
            "legacy (ADR-008 caps legacy runs at validity_passed)."
        ),
    )
    args = parser.parse_args()

    from lab.sweep.config import load_sweep

    spec = load_sweep(Path(args.config))

    litellm_key_path = get_settings().services_root / "litellm-master-key"
    litellm_key = litellm_key_path.read_text().strip()

    summary = run_sweep(
        spec,
        litellm_key=litellm_key,
        resume=not args.no_resume,
        dry_run=args.dry_run,
        allow_slow_models=args.allow_slow_models,
        exploratory=args.exploratory,
    )
    console.print(f"[bold green]summary[/]: {summary}")
    return 0 if summary.get("errors", 0) == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
