"""Experiment-run persistence + observability — the lab's anti-amnesia helper.

Every lab experiment driver MUST wrap its sweep in :class:`ExpRun`. Three
deal-breakers are unacceptable in any sweep that takes more than a few
seconds:

1. **No incremental persistence.** A driver that holds results in memory
   and writes one final JSON at exit loses everything when the process
   dies (pueue kill, OOM, container restart, power blip).
2. **No per-cell trace.** A driver that only emits aggregates ("pass^k =
   0.12") gives no way to inspect what the model actually produced for
   any specific task — the failure modes are invisible.
3. **No MLflow run.** A driver that doesn't open an MLflow run can't
   participate in the scoreboard, can't be cross-linked from findings,
   and silently drops every per-call tag that ``lab_completion`` emits
   (the tier/model_id tags require an active run; see
   ``litellm_client._tag_mlflow_tier``).

:class:`ExpRun` makes the right thing easy:

    from lab.platform.exp_persistence import ExpRun

    with ExpRun(
        exp_slug="EXP-046",
        out_dir=Path("analysis/exp-046"),
        run_label="deepseek-r1-7b N=8 x 244 tasks",
        params={"model": "deepseek-r1-7b", "n_tasks": 244, "n_seeds": 8},
    ) as run:
        for cell in cells:
            result = run_cell(cell)
            run.record_cell({
                "task_slug": cell.slug,
                "seed": cell.seed,
                "verified": result.verified,
                "status": result.status,
                "proof": result.proof,
                "prompt": result.prompt,
                "response": result.raw_response,
            })
        run.write_final(payload)

Layout written under ``out_dir``:

    analysis/exp-046/
      trace-<run_id>.jsonl     # append-only, fsync per cell
      checkpoint-<run_id>.json # rewrites every N cells, atomic
      result.json              # final payload from write_final() (default name)

The MLflow run is tagged ``exp_slug=EXP-046`` and ``run_id=<run_id>``.
On exit the trace + checkpoint are logged as MLflow artifacts.

If MLflow is unreachable (server down, no LAB_MLFLOW_URL), the run
proceeds without it and logs a warning — disk persistence is the
non-negotiable part; MLflow is best-effort.
"""

from __future__ import annotations

import errno
import json
import logging
import os
import tempfile
import time
import uuid
from collections.abc import Mapping, Sequence
from contextlib import suppress
from pathlib import Path
from types import TracebackType
from typing import TYPE_CHECKING, Any, Protocol, TextIO

if TYPE_CHECKING:
    from lab.platform.labjobs import Bar, Job

logger = logging.getLogger(__name__)

# Consecutive-transport-error patterns (case-insensitive substrings). A run of
# these means the LLM proxy / DB / cache is DOWN, not that the tasks are hard —
# every cell will fail identically until the service comes back. Matches the
# real incidents: litellm restart -> stale pool -> "Connection refused" /
# APIConnectionError on 55+ cells; pg_hba reload -> PoolTimeout on 298 cells.
_TRANSPORT_ERROR_MARKERS: tuple[str, ...] = (
    "connection refused",
    "connectionrefused",
    "connect error",
    "connecterror",
    "connection reset",
    "connection error",
    "apiconnectionerror",
    "pooltimeout",
    "pool timeout",
    "read timed out",
    "readtimeout",
)


def _is_transport_error(text: str) -> bool:
    low = text.lower()
    return any(marker in low for marker in _TRANSPORT_ERROR_MARKERS)


class FastBailError(RuntimeError):
    """Raised by :meth:`ExpRun.record_cell` when a sweep hits a fast-bail
    threshold — a persistent failure mode is burning compute with no chance
    of a different outcome.

    Two triggers (see :class:`ExpRun` constructor):

    - **same-error-prefix**: N consecutive cells whose error text shares the
      same first-80-char prefix (chmod-drift / permission-cliff class — the
      EXP-059 incident that produced 1295 identical ``PermissionError`` cells
      over 6.5 h).
    - **consecutive-transport**: N consecutive cells whose error matches a
      connection-refused / ConnectError / Connection-reset / PoolTimeout /
      APIConnectionError pattern (litellm-restart / pg_hba-reload class).

    The failing cell's trace line and a fast-bail checkpoint are flushed to
    disk BEFORE this is raised, so persistence is never sacrificed to the
    bail.  A subclass of ``RuntimeError`` so ``ExpRun.__exit__`` ends the
    MLflow run FAILED like any other in-sweep exception.
    """


class _MLflowModule(Protocol):
    """The small portion of MLflow's module API used by :class:`ExpRun`."""

    def set_tracking_uri(self, uri: str) -> None: ...

    def set_experiment(self, experiment_name: str) -> object: ...

    def start_run(self, *, run_name: str) -> object: ...

    def log_param(self, key: str, value: Any) -> object: ...

    def set_tag(self, key: str, value: Any) -> object: ...

    def log_metric(
        self,
        key: str,
        value: float,
        *,
        step: int | None = None,
    ) -> object: ...

    def end_run(self, *, status: str = "FINISHED") -> None: ...

    def log_artifact(self, local_path: str) -> None: ...


def _utc_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _fsync_dir(path: Path) -> None:
    """fsync a directory so a newly-created or just-renamed entry inside it is
    durable across POWER LOSS, not just process death.

    ``os.replace`` and file creation update the parent directory; without an
    fsync of that directory the rename/creation can be lost on a power blip even
    though the file's own data was fsync'd. Best-effort: platforms that reject a
    directory fsync (EINVAL/ENOTSUP) are tolerated; genuine IO errors propagate
    so the caller can mark the run degraded.
    """
    try:
        dir_fd = os.open(str(path), os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(dir_fd)
    except OSError as exc:
        if exc.errno not in (errno.EINVAL, errno.ENOTSUP):
            raise
    finally:
        os.close(dir_fd)


def _atomic_write_json(path: Path, payload: Any) -> None:
    """Write ``payload`` to ``path`` via tmp+rename so a crash mid-write
    leaves the prior version intact. The parent directory is fsync'd after the
    rename so the new version is durable across power loss (ENG-5), not only
    process death."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, indent=2, sort_keys=True, default=str)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
        _fsync_dir(path.parent)
    except Exception:
        with suppress(OSError):
            os.unlink(tmp)
        raise


#: Cell-dict keys that identify a cell, most-specific first. Families name their
#: cell differently (agentic: task_slug/instance_id; diffusion: model_id +
#: prompt_id + seed), and an empty bar message is a silently worse board — so
#: derive the label from whatever the family actually records.
_CELL_LABEL_KEYS = ("task_slug", "instance_id", "cell_id", "prompt_id", "task_id")


def _cell_label(record: Mapping[str, Any]) -> str:
    """Best available human label for a cell record (may be '')."""
    parts: list[str] = []
    model = record.get("model_id") or record.get("model")
    if model:
        parts.append(str(model))
    for key in _CELL_LABEL_KEYS:
        val = record.get(key)
        if val:
            parts.append(str(val))
            break
    if not parts:
        return ""
    seed = record.get("seed")
    if seed is not None:
        parts.append(f"s{seed}")
    status = record.get("status")
    if status:
        parts.append(str(status))
    return " ".join(parts)


class ExpRun:
    """Context-managed persistence handle for an experiment sweep.

    Required by ``scripts/lint_exp_persistence.py`` for every
    ``scripts/exp*.py`` and ``scripts/build_*.py`` driver. The lint gate
    is enforced at commit time (pre-commit hook ``exp-persistence-usage``)
    and at dispatch time (``~/scripts/lab-dispatch``).
    """

    def __init__(
        self,
        *,
        exp_slug: str,
        out_dir: Path,
        run_label: str,
        params: Mapping[str, Any] | None = None,
        checkpoint_every: int = 10,
        mlflow_tracking_uri: str | None = None,
        mlflow_experiment_name: str | None = None,
        total_cells: int | None = None,
        fast_bail_same_error: int = 50,
        fast_bail_transport: int = 10,
    ) -> None:
        self.exp_slug = exp_slug
        self.out_dir = Path(out_dir)
        self.run_label = run_label
        self.params: dict[str, Any] = dict(params or {})
        #: Optional cell count for the labjobs ``cells`` bar (ADR-077). When set,
        #: :meth:`record_cell` advances the bar (and marks failed cells) so the
        #: sweep renders as a live progress card. ``None`` → no bar (still a job).
        self.total_cells = total_cells
        # Fast-bail thresholds (moved into the shared runner from the
        # hand-rolled per-script guards that already saved EXP-059/060). Each
        # counts CONSECUTIVE failing cells and resets on any successful cell; a
        # threshold of 0 disables that guard. The point is to kill the
        # chmod-drift / litellm-restart / pg_hba cliff class for every future
        # sweep without each driver re-implementing it.
        self.fast_bail_same_error = max(0, int(fast_bail_same_error))
        self.fast_bail_transport = max(0, int(fast_bail_transport))
        self._same_error_prefix: str | None = None
        self._same_error_count = 0
        self._transport_count = 0
        # Default 10 (was 1): _write_checkpoint rewrites the FULL cumulative cell
        # list each time, so checkpoint_every=1 is O(n^2) checkpoint I/O over a
        # sweep. Durability is unchanged — the trace .jsonl is fsync'd PER CELL
        # (see _write_trace_line), so a crash between checkpoints loses no cell,
        # only forces a replay from the last checkpoint + trace tail.
        self.checkpoint_every = max(1, int(checkpoint_every))
        self._mlflow_tracking_uri = mlflow_tracking_uri or os.environ.get("LAB_MLFLOW_URL")
        self._mlflow_experiment_name = mlflow_experiment_name or exp_slug

        self.run_id = uuid.uuid4().hex[:12]
        self.started_at = _utc_iso()
        self.trace_path = self.out_dir / f"trace-{self.run_id}.jsonl"
        self.checkpoint_path = self.out_dir / f"checkpoint-{self.run_id}.json"

        self._trace_fh: TextIO | None = None
        self._cell_count = 0
        self._cell_summaries: list[dict[str, Any]] = []
        self._mlflow: _MLflowModule | None = None
        self._mlflow_run: object | None = None
        #: labjobs v2 job owned for the sweep's duration (ADR-077 chokepoint).
        #: Fail-soft: stays ``None`` if labjobs is unavailable — a down registry
        #: must never crash or slow a sweep.
        self._job: Job | None = None
        self._cells_bar: Bar | None = None
        self._t0 = time.monotonic()
        #: Set True if any trace/dir fsync fails — durability is then NOT
        #: guaranteed. Initialized here (not only in __enter__) so
        #: :attr:`persistence_degraded` is always readable.
        self._persistence_degraded = False

    @property
    def persistence_degraded(self) -> bool:
        """True iff a durability fsync failed during the run (ENG-5).

        Consumers: the run_end trace footer and the checkpoint JSON both carry
        this, and __exit__ logs loudly when set — so a degraded run is
        detectable without scraping logs. When True, cell counts /
        ``verified_rate`` may include cells whose trace line was NOT durably
        flushed."""
        return self._persistence_degraded

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    def __enter__(self) -> ExpRun:
        self.out_dir.mkdir(parents=True, exist_ok=True)
        self._persistence_degraded = False
        self._trace_fh = self.trace_path.open("a", encoding="utf-8", buffering=1)
        # Durably record the new trace file's directory entry (power-loss safe).
        try:
            _fsync_dir(self.out_dir)
        except OSError as exc:
            self._persistence_degraded = True
            logger.error("exp_persistence out_dir fsync FAILED — durability compromised: %s", exc)
        # Wave-4 reproducible-run provenance: stamp the exact code+deps fingerprint so a
        # finding is recreatable from its run (git sha pins the tracked model/dataset pins).
        if "provenance" not in self.params:
            from lab.platform import provenance as _prov

            prov = _prov.capture()
            self.params["provenance"] = {**prov.as_dict(), "captured_at": self.started_at}
        header = {
            "_event": "run_start",
            "exp_slug": self.exp_slug,
            "run_id": self.run_id,
            "run_label": self.run_label,
            "params": self.params,
            "started_at": self.started_at,
        }
        self._write_trace_line(header)
        # Own a labjobs v2 job for the sweep (adopt the dispatch-registered one if
        # LABJOBS_JOB_ID is set, else submit a fresh experiment job). Fail-soft —
        # done BEFORE mlflow so current_job() is live for the whole body (the GPU
        # lease stamps onto it) and so the mlflow run can be linked once it opens.
        self._start_labjob()
        self._start_mlflow()
        self._link_mlflow_run()
        # Seed the checkpoint immediately so something is on disk before
        # the first cell.
        self._write_checkpoint(reason="run_start")
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        wall = time.monotonic() - self._t0
        if self._persistence_degraded:
            # Loud, once, at the end — a degraded run must not be silently
            # trusted (ENG-5). The cell counts below may include cells whose
            # trace line was not durably flushed.
            logger.error(
                "exp_persistence run %s (%s) is DEGRADED — a durability fsync failed; "
                "n_cells=%d may include cells not durably persisted",
                self.run_id,
                self.exp_slug,
                self._cell_count,
            )
        footer = {
            "_event": "run_end",
            "exp_slug": self.exp_slug,
            "run_id": self.run_id,
            "ended_at": _utc_iso(),
            "wall_seconds": wall,
            "n_cells": self._cell_count,
            "persistence_degraded": self._persistence_degraded,
            "exception": (None if exc_type is None else f"{exc_type.__name__}: {exc}"),
        }
        try:
            self._write_trace_line(footer)
        finally:
            if self._trace_fh is not None:
                with suppress(Exception):
                    self._trace_fh.flush()
                    os.fsync(self._trace_fh.fileno())
                with suppress(Exception):
                    self._trace_fh.close()
                self._trace_fh = None
            self._write_checkpoint(reason="run_end")
            self._end_mlflow(exc_type, exc, wall)
            # Register/refresh the durable per-run marker in Postgres so
            # `lab exp list` stops showing ExpRun experiments as `planned / 0
            # runs` forever. Fail-soft (down PG is skipped + logged, never
            # raised) — see _write_db_marker. Done before _end_labjob so the
            # MLflow run_id is still readable off self._mlflow_run.
            self._write_db_marker(exc_type)
            # Close the labjob LAST, forwarding the sweep's exception so the job
            # goes done on clean exit and failed on an exception. Fail-soft.
            self._end_labjob(exc_type, exc, tb)

    # ------------------------------------------------------------------
    # Cell recording
    # ------------------------------------------------------------------

    def record_cell(self, cell: Mapping[str, Any]) -> None:
        """Persist a single cell. Writes to trace.jsonl (flushed) and,
        every ``checkpoint_every`` cells, rewrites the checkpoint JSON
        atomically. Also logs the cumulative verified-rate to MLflow if
        a run is active.
        """
        if self._trace_fh is None:
            raise RuntimeError("ExpRun.record_cell called outside __enter__/__exit__")
        record = dict(cell)
        record.setdefault("_recorded_at", _utc_iso())
        record.setdefault("_cell_idx", self._cell_count)
        self._write_trace_line(record)
        self._cell_count += 1

        summary = {
            "task_slug": record.get("task_slug"),
            "seed": record.get("seed"),
            "category": record.get("category"),
            "verified": bool(record.get("verified")),
            "status": record.get("status"),
            "elapsed_ms": record.get("elapsed_ms"),
            "error": record.get("error"),
        }
        self._cell_summaries.append(summary)

        if self._cell_count % self.checkpoint_every == 0:
            self._write_checkpoint(reason=f"cell_{self._cell_count}")

        self._log_running_metric()
        self._advance_cells_bar(record)

        # Fast-bail LAST — after the trace line (fsync'd per cell) and any
        # checkpoint for THIS cell are durable, so the bail never loses the
        # failing cell it is bailing on.
        self._evaluate_fast_bail(record)

    def _evaluate_fast_bail(self, record: Mapping[str, Any]) -> None:
        """Update the consecutive-failure counters and raise
        :class:`FastBailError` if a threshold is crossed.

        An "error cell" is one carrying a truthy ``error`` and ``verified`` is
        falsey (mirrors the hand-rolled ``cell.error and not cell.verified``
        guard the exp drivers used). Any successful cell resets both streaks.
        Before raising, a fast-bail checkpoint is written so the on-disk
        recovery surface reflects the exact cell that tripped the guard.
        """
        error = record.get("error")
        verified = bool(record.get("verified"))
        if not error or verified:
            # Successful / non-error cell: the failure streak is broken.
            self._same_error_prefix = None
            self._same_error_count = 0
            self._transport_count = 0
            return

        err_text = str(error)

        # Same-error-prefix streak (chmod-drift / permission-cliff class).
        if self.fast_bail_same_error > 0:
            prefix = err_text[:80]
            if prefix == self._same_error_prefix:
                self._same_error_count += 1
            else:
                self._same_error_prefix = prefix
                self._same_error_count = 1
            if self._same_error_count >= self.fast_bail_same_error:
                self._write_checkpoint(reason="fast_bail_same_error")
                raise FastBailError(
                    f"ExpRun fast-bail: {self._same_error_count} consecutive cells share "
                    f"error prefix {prefix!r} (threshold={self.fast_bail_same_error}); "
                    "halting sweep — a persistent failure mode (e.g. chmod drift, a broken "
                    "verifier) is burning compute with no chance of a different outcome."
                )

        # Consecutive-transport-error streak (service-down class).
        if self.fast_bail_transport > 0:
            if _is_transport_error(err_text):
                self._transport_count += 1
            else:
                # A non-transport error breaks the transport streak (the
                # same-error counter above still tracks it).
                self._transport_count = 0
            if self._transport_count >= self.fast_bail_transport:
                self._write_checkpoint(reason="fast_bail_transport")
                raise FastBailError(
                    f"ExpRun fast-bail: {self._transport_count} consecutive transport errors "
                    f"(threshold={self.fast_bail_transport}); latest={err_text[:120]!r}; "
                    "halting sweep — the LLM proxy / DB / cache is likely down "
                    "(check litellm / postgres / valkey), not a task-difficulty signal."
                )

    def write_final(self, payload: Mapping[str, Any]) -> Path:
        """Write the final aggregated payload (sweep JSON) atomically.
        ``payload`` is whatever the driver wants to ship as the sweep
        result; it is NOT mutated. Path is ``out_dir / <out_name>``;
        defaults to ``out_dir / "result.json"`` unless ``_path`` is set
        in the payload via ``write_final_to``.

        Returns the path actually written.
        """
        out_path = self.out_dir / "result.json"
        return self.write_final_to(out_path, payload)

    def write_final_to(self, path: Path, payload: Mapping[str, Any]) -> Path:
        path = Path(path)
        final = dict(payload)
        # Carry the run's provenance into the result so `lab repro` can read it back.
        if "provenance" not in final and "provenance" in self.params:
            final["provenance"] = self.params["provenance"]
        _atomic_write_json(path, final)
        self._log_artifact(path)
        return path

    def log_metric(self, key: str, value: float, step: int | None = None) -> None:
        """Forward a scalar metric to MLflow. No-op if MLflow is
        unavailable. The driver is free to call this for any custom
        scalar; the running verified-rate is logged automatically."""
        if self._mlflow is None or self._mlflow_run is None:
            return
        with suppress(Exception):
            self._mlflow.log_metric(key, float(value), step=step)

    def set_tag(self, key: str, value: str) -> None:
        if self._mlflow is None or self._mlflow_run is None:
            return
        with suppress(Exception):
            self._mlflow.set_tag(key, value)

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------

    def _write_trace_line(self, record: Mapping[str, Any]) -> None:
        if self._trace_fh is None:
            return
        line = json.dumps(record, default=str, ensure_ascii=False)
        self._trace_fh.write(line + "\n")
        # Buffer=1 (line-buffered) + explicit fsync = trace survives crash. A
        # swallowed fsync error (Codex exp_persistence.py:293) would let the sweep
        # keep believing a cell is durable when it is not — the exact failure the
        # ExpRun invariant exists to prevent. Surface it: mark the run degraded and
        # log loudly instead of silently discarding the error.
        try:
            self._trace_fh.flush()
            os.fsync(self._trace_fh.fileno())
        except OSError as exc:
            self._persistence_degraded = True
            logger.error("exp_persistence trace fsync FAILED — durability compromised: %s", exc)

    def _write_checkpoint(self, *, reason: str) -> None:
        verified = sum(1 for c in self._cell_summaries if c["verified"])
        payload = {
            "_event": "checkpoint",
            "_reason": reason,
            "exp_slug": self.exp_slug,
            "run_id": self.run_id,
            "run_label": self.run_label,
            "params": self.params,
            "started_at": self.started_at,
            "n_cells": self._cell_count,
            "n_verified": verified,
            "verified_rate": (verified / self._cell_count) if self._cell_count else 0.0,
            "wall_seconds_so_far": time.monotonic() - self._t0,
            "persistence_degraded": self._persistence_degraded,
            "cells": self._cell_summaries,
        }
        try:
            _atomic_write_json(self.checkpoint_path, payload)
        except OSError as exc:
            logger.warning("ExpRun checkpoint write failed: %s", exc)

    def _start_mlflow(self) -> None:
        try:
            import mlflow
        except Exception as exc:
            logger.warning("ExpRun: mlflow not importable (%s) — proceeding without it", exc)
            return
        try:
            if self._mlflow_tracking_uri:
                mlflow.set_tracking_uri(self._mlflow_tracking_uri)
            if self._mlflow_experiment_name:
                mlflow.set_experiment(self._mlflow_experiment_name)
            run = mlflow.start_run(run_name=self.run_label)
            for k, v in self.params.items():
                with suppress(Exception):
                    mlflow.log_param(k, v)
            with suppress(Exception):
                mlflow.set_tag("exp_slug", self.exp_slug)
                mlflow.set_tag("exp_run_id", self.run_id)
            self._mlflow = mlflow
            self._mlflow_run = run
        except Exception as exc:
            logger.warning("ExpRun: mlflow.start_run failed (%s) — proceeding without it", exc)
            self._mlflow = None
            self._mlflow_run = None

    def _end_mlflow(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        wall: float,
    ) -> None:
        if self._mlflow is None or self._mlflow_run is None:
            return
        with suppress(Exception):
            self._mlflow.log_metric("wall_seconds", float(wall))
            self._mlflow.log_metric("n_cells", float(self._cell_count))
            verified = sum(1 for c in self._cell_summaries if c["verified"])
            self._mlflow.log_metric("n_verified", float(verified))
            if self._cell_count:
                self._mlflow.log_metric("verified_rate", verified / self._cell_count)
        # Log trace + checkpoint as artifacts so the MLflow UI links them.
        for art in (self.trace_path, self.checkpoint_path):
            self._log_artifact(art)
        status = "FAILED" if exc_type is not None else "FINISHED"
        with suppress(Exception):
            self._mlflow.end_run(status=status)

    def _log_artifact(self, path: Path) -> None:
        if self._mlflow is None or self._mlflow_run is None:
            return
        if not path.exists():
            return
        with suppress(Exception):
            self._mlflow.log_artifact(str(path))

    def _log_running_metric(self) -> None:
        if self._mlflow is None or self._mlflow_run is None:
            return
        verified = sum(1 for c in self._cell_summaries if c["verified"])
        with suppress(Exception):
            self._mlflow.log_metric(
                "verified_rate_running",
                verified / max(1, self._cell_count),
                step=self._cell_count,
            )

    # ------------------------------------------------------------------
    # labjobs v2 wiring (ADR-077 §6 chokepoint) — all fail-soft
    # ------------------------------------------------------------------

    @property
    def job(self) -> Any | None:
        """The labjobs card this run owns — for extra bars/logs beside ``cells``.

        ``None`` when labjobs is unavailable or suppressed (fail-soft), so guard
        it: ``if run.job: bar = run.job.bar("repos", total=n)``.

        Exists because ExpRun owning the Job left drivers that wanted a second
        bar (a checkout/``repos`` phase, say) no way to attach it, so they
        hand-wired a whole second ``Job`` — minting two cards for one run, the
        ADR-077 §2 defect. 26 EXP drivers still carry it; this is the handle they
        need to drop the duplicate (see ADR-077 §Amendment (c)).
        """
        return self._job

    def _job_description(self) -> str:
        """One-line card description: the run label plus a params digest."""
        digest = ", ".join(f"{k}={v}" for k, v in self.params.items())
        return f"{self.run_label} ({digest})" if digest else self.run_label

    def _start_labjob(self) -> None:
        """Adopt (``LABJOBS_JOB_ID``) or submit the experiment job. Never raises."""
        # A test must never mutate live state. tests/unit exercises real ExpRuns
        # (mlflow is mocked, labjobs was not), and since ADR-077 gave ExpRun a
        # Job that meant every `just check` minted real cards into production
        # Postgres — 348 phantom EXP-TEST rows accumulated in one morning. Same
        # class as the crew hook's test pollution (96e6c279); same flag, which
        # `just test` sets and conftest already builds on. Integration runs (no
        # flag) still register for real.
        if os.environ.get("LAB_OFFLINE_TESTS"):
            return
        try:
            from lab.platform.labjobs import Job

            if os.environ.get("LABJOBS_JOB_ID") or os.environ.get("JOBS_STATUS_JOB_ID"):
                job = Job.adopt()
            else:
                job = Job.submit(
                    title=f"{self.exp_slug}:{self.run_label}"[:80],
                    kind="experiment",
                    description=self._job_description(),
                    links={"exp": self.exp_slug},
                )
            job.__enter__()
            self._job = job
            if self.total_cells is not None:
                self._cells_bar = job.bar("cells", total=self.total_cells)
        except Exception as exc:  # a down/absent labjobs must not break the sweep
            logger.debug("ExpRun: labjobs unavailable (%s) — proceeding without a job", exc)
            self._job = None
            self._cells_bar = None

    def _link_mlflow_run(self) -> None:
        """Stamp ``links.mlflow_run`` on the job once the MLflow run is open."""
        if self._job is None or self._mlflow_run is None:
            return
        with suppress(Exception):
            info = getattr(self._mlflow_run, "info", None)
            run_id = getattr(info, "run_id", None)
            if run_id:
                self._job.set_link("mlflow_run", run_id)

    def _advance_cells_bar(self, record: Mapping[str, Any]) -> None:
        """Advance the ``cells`` bar by one; mark it failed on a failed cell.

        Failed-cell convention (established by the exp*.py record_cell callers):
        a cell dict carries a truthy ``error`` field when it failed (a handful
        also use ``failed``); ``verified``/``status`` describe the outcome but a
        non-verified cell is not itself a *failure* of the cell's execution. So a
        truthy ``error``/``failed`` → ``bar.fail()``, else ``bar.advance()``.
        """
        if self._cells_bar is None:
            return
        with suppress(Exception):
            message = _cell_label(record)
            if record.get("error") or record.get("failed"):
                self._cells_bar.fail(message=message or None)
            else:
                self._cells_bar.advance(message=message or None)

    def _end_labjob(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        """Close the owned job, forwarding the sweep's exception. Never raises."""
        if self._job is None:
            return
        with suppress(Exception):
            self._job.__exit__(exc_type, exc, tb)
        self._job = None
        self._cells_bar = None

    # ------------------------------------------------------------------
    # Postgres run marker (DB-sync gap fix) — all fail-soft
    # ------------------------------------------------------------------

    def _write_db_marker(self, exc_type: type[BaseException] | None) -> None:
        """Register/refresh this run's row in ``exprun_runs`` and, on a clean
        exit, flip the soft-linked ``experiments`` row to ``done``.

        Mirrors the MLflow-optional contract exactly: if Postgres is unreachable
        (server down, no ``pg_dsn``, missing table) the run proceeds and a single
        debug line is logged. This method **never raises** and **never alters**
        the sweep's disk-persistence / trace / MLflow / labjobs behavior — it is
        purely additive at the tail of ``__exit__``. psycopg is imported lazily
        so module import stays dependency-clean for callers that never run.
        """
        # Same test-pollution guard as _start_labjob: `just check` executes real
        # ExpRuns, and an ungated write would mint marker rows (and flip
        # experiment statuses) in production Postgres on every gate run.
        if os.environ.get("LAB_OFFLINE_TESTS"):
            return
        try:
            import psycopg

            from lab.core.settings import get_settings

            status = "error" if exc_type is not None else "done"
            n_verified = sum(1 for c in self._cell_summaries if c["verified"])
            info = getattr(self._mlflow_run, "info", None)
            rid = getattr(info, "run_id", None)
            mlflow_run_id = str(rid) if rid else None
            prov = self.params.get("provenance")
            git_sha = (
                str(prov["git_sha"]) if isinstance(prov, Mapping) and prov.get("git_sha") else None
            )
            with psycopg.connect(get_settings().pg_dsn) as conn:
                record_exprun_marker(
                    conn,
                    run_id=self.run_id,
                    exp_slug=self.exp_slug,
                    out_dir=str(self.out_dir),
                    n_cells=self._cell_count,
                    n_verified=n_verified,
                    status=status,
                    mlflow_run_id=mlflow_run_id,
                    git_sha=git_sha,
                    started_at=self.started_at,
                    completed_at=_utc_iso(),
                )
                conn.commit()
        except Exception as exc:  # a down/absent Postgres must not break the sweep
            logger.debug("ExpRun: exprun_runs marker write skipped (%s)", exc)


def record_exprun_marker(
    conn: Any,
    *,
    run_id: str,
    exp_slug: str,
    out_dir: str | None,
    n_cells: int | None,
    n_verified: int | None,
    status: str,
    mlflow_run_id: str | None,
    git_sha: str | None,
    started_at: str | None,
    completed_at: str | None,
) -> None:
    """UPSERT one ``exprun_runs`` marker and, on ``status == 'done'``, flip the
    soft-linked ``experiments`` row to ``done``.

    Uses the passed psycopg ``conn`` and does **not** commit — the caller owns
    the transaction. Keeping the SQL in one pure, connection-injected function
    makes it unit-testable inside a rolled-back transaction (no durable write)
    and reusable by both :meth:`ExpRun._write_db_marker` and the backfill script.

    The experiments flip uses a tolerant slug match: exact, OR the recorded slug
    is a ``<db_slug>-<suffix>`` label variant (e.g. ``EXP-082-METRIC-RELIABILITY``
    for DB row ``EXP-082``) AND no experiments row matches the recorded slug
    exactly — so a variant flips its parent, but ``EXP-071-BFCL`` never steals
    from ``EXP-071``. ``left(...)`` is used instead of ``LIKE`` to avoid ``_``/``%``
    wildcard pitfalls in slugs. Only non-terminal (``planned``/``running``) rows
    are touched.
    """
    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO exprun_runs
                (run_id, exp_slug, out_dir, n_cells, n_verified, status,
                 mlflow_run_id, git_sha, started_at, completed_at)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (run_id) DO UPDATE SET
                exp_slug      = EXCLUDED.exp_slug,
                out_dir       = EXCLUDED.out_dir,
                n_cells       = EXCLUDED.n_cells,
                n_verified    = EXCLUDED.n_verified,
                status        = EXCLUDED.status,
                mlflow_run_id = COALESCE(EXCLUDED.mlflow_run_id, exprun_runs.mlflow_run_id),
                git_sha       = COALESCE(EXCLUDED.git_sha, exprun_runs.git_sha),
                started_at    = COALESCE(EXCLUDED.started_at, exprun_runs.started_at),
                completed_at  = EXCLUDED.completed_at
            """,
            (
                run_id,
                exp_slug,
                out_dir,
                n_cells,
                n_verified,
                status,
                mlflow_run_id,
                git_sha,
                started_at,
                completed_at,
            ),
        )
        if status == "done":
            cur.execute(
                """
                UPDATE experiments e
                   SET status = 'done',
                       completed_at = COALESCE(e.completed_at, now())
                 WHERE e.status IN ('planned', 'running')
                   AND (
                        e.slug = %(slug)s
                        OR (
                            left(%(slug)s, length(e.slug) + 1) = e.slug || '-'
                            AND NOT EXISTS (
                                SELECT 1 FROM experiments e2 WHERE e2.slug = %(slug)s
                            )
                        )
                   )
                """,
                {"slug": exp_slug},
            )


def completed_cell_keys(
    out_dir: Path | str,
    key_fields: Sequence[str] = ("task_slug",),
    *,
    count_failed: bool = False,
) -> set[tuple[str, ...]]:
    """Keys of cells already durably recorded under ``out_dir`` by ANY prior run.

    The write half of the persistence invariant has always been here: ``record_cell``
    flushes one JSON line per cell to ``trace-<run_id>.jsonl`` before returning, so a
    kill/OOM/crash never loses a completed cell. The read half was missing — this class
    docstring promised a "replay from the last checkpoint + trace tail" that no driver
    could perform, so every interrupted sweep restarted from zero.

    This is that replay. It unions the cell records across every ``trace-*.jsonl`` in
    ``out_dir`` (the trace, not the checkpoint: the trace is flushed per cell, while the
    checkpoint lags by ``checkpoint_every``) and returns the set of key tuples. A driver
    calls it at startup and skips cells whose key is already present.

    ``key_fields`` are the record fields that identify a cell — e.g.
    ``("model", "task_slug", "seed")``. Values are stringified so an int seed on disk
    matches an int seed in memory. Records missing any key field are ignored, as are
    ExpRun's own ``_event`` envelopes (run_start / run_end / checkpoint markers).

    Failed cells are NOT considered complete by default (``count_failed=False``): a cell
    that errored produced no usable result and should be retried on resume. Pass
    ``count_failed=True`` to treat any recorded attempt as done.

    Never raises on malformed/partial input — a torn final line from a hard kill is
    skipped, which is exactly the case this exists to survive.
    """
    directory = Path(out_dir)
    done: set[tuple[str, ...]] = set()
    if not directory.is_dir():
        return done
    for trace in sorted(directory.glob("trace-*.jsonl")):
        try:
            text = trace.read_text(errors="replace")
        except OSError:
            continue
        for line in text.splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                rec = json.loads(line)
            except ValueError:
                continue  # torn tail from a hard kill — by design, skip it
            if not isinstance(rec, dict) or "_event" in rec:
                continue
            if not count_failed and (
                rec.get("status") == "failed" or rec.get("error") not in (None, "")
            ):
                continue
            if any(f not in rec for f in key_fields):
                continue
            done.add(tuple(str(rec[f]) for f in key_fields))
    return done


def merged_cells(
    out_dir: Path | str,
    key_fields: Sequence[str] = ("task_slug",),
    *,
    count_failed: bool = False,
) -> list[dict[str, Any]]:
    """Full deduped cell RECORDS across every ``trace-*.jsonl`` under ``out_dir``.

    Companion to :func:`completed_cell_keys` — that returns just the key tuples (for
    resume-skip); this returns the complete records, so a resumed run's summary can be
    recomputed over the ENTIRE history rather than only the final invocation's tail.

    Why this exists: a driver's ``analyze()`` summarizes only the cells IT held in memory,
    so after a resume the on-disk ``summary.json`` covers just the last invocation's cells
    (e.g. EXP-082's summary covered 829 of 1600 cells). The per-cell data is all on disk
    across the trace files; feeding ``merged_cells(...)`` into the driver's own aggregator
    reconstructs the true full-design summary.

    Dedup: traces are read oldest-first by mtime and the LAST record for a key wins, so a
    cell that failed early and succeeded on a later retry resolves to the success. With the
    default ``count_failed=False``, failed records are skipped entirely, so a key present
    only as a failure is absent from the result (it never produced a usable cell).

    Never raises on malformed/partial input (torn tail from a hard kill is skipped).
    """
    directory = Path(out_dir)
    latest: dict[tuple[str, ...], dict[str, Any]] = {}
    if not directory.is_dir():
        return []
    for trace in sorted(directory.glob("trace-*.jsonl"), key=lambda p: p.stat().st_mtime):
        try:
            text = trace.read_text(errors="replace")
        except OSError:
            continue
        for line in text.splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                rec = json.loads(line)
            except ValueError:
                continue
            if not isinstance(rec, dict) or "_event" in rec:
                continue
            if not count_failed and (
                rec.get("status") == "failed" or rec.get("error") not in (None, "")
            ):
                continue
            if any(f not in rec for f in key_fields):
                continue
            latest[tuple(str(rec[f]) for f in key_fields)] = rec
    return list(latest.values())


__all__ = [
    "ExpRun",
    "FastBailError",
    "completed_cell_keys",
    "merged_cells",
    "record_exprun_marker",
]
