"""Tests for ``lab.platform.exp_persistence.ExpRun``.

The three deal-breaker properties tested here mirror the rule in the
module docstring + the lab CLAUDE.md "experiment persistence invariant"
section: incremental trace, crash-safe checkpoint, MLflow optional.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from unittest import mock

import pytest

from lab.platform.exp_persistence import ExpRun, FastBailError


def _read_trace(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def test_trace_persists_every_cell(tmp_path: Path) -> None:
    """Each record_cell call must hit disk before the next one — kill
    the process mid-run, the trace should still have every cell that
    completed."""
    with ExpRun(
        exp_slug="EXP-TEST",
        out_dir=tmp_path,
        run_label="trace test",
        params={"k": 3},
    ) as run:
        run.record_cell({"task_slug": "t1", "verified": True, "status": "accepted"})
        # Read the file BEFORE the next record_cell to prove the flush is
        # synchronous, not deferred to context-exit.
        partial = _read_trace(run.trace_path)
        slugs = [r.get("task_slug") for r in partial if "_event" not in r]
        assert slugs == ["t1"]
        run.record_cell({"task_slug": "t2", "verified": False, "status": "rejected"})

    records = _read_trace(run.trace_path)
    events = [r["_event"] for r in records if "_event" in r]
    assert events == ["run_start", "run_end"]
    cells = [r for r in records if "_event" not in r]
    assert [c["task_slug"] for c in cells] == ["t1", "t2"]
    assert cells[0]["_cell_idx"] == 0
    assert cells[1]["_cell_idx"] == 1


def test_checkpoint_atomic_and_contains_running_verified_rate(tmp_path: Path) -> None:
    with ExpRun(
        exp_slug="EXP-TEST",
        out_dir=tmp_path,
        run_label="cp test",
        params={},
        checkpoint_every=1,  # per-cell checkpoint to observe mid-run contents
    ) as run:
        run.record_cell({"task_slug": "a", "verified": True, "status": "accepted"})
        run.record_cell({"task_slug": "b", "verified": False, "status": "rejected"})
        cp_mid = json.loads(run.checkpoint_path.read_text())
        assert cp_mid["n_cells"] == 2
        assert cp_mid["n_verified"] == 1
        assert cp_mid["verified_rate"] == pytest.approx(0.5)
        # Cells in checkpoint are the running summaries (no proof / prompt).
        assert {c["task_slug"] for c in cp_mid["cells"]} == {"a", "b"}

    cp_end = json.loads(run.checkpoint_path.read_text())
    assert cp_end["_reason"] == "run_end"
    assert cp_end["n_cells"] == 2


def test_checkpoint_survives_crash_mid_run(tmp_path: Path) -> None:
    """If the driver raises mid-sweep, the trace + checkpoint already on
    disk are the recovery surface — they must contain the cells recorded
    before the crash."""
    with (  # noqa: PT012  — the ExpRun ctx-mgr nesting is the point of the test
        pytest.raises(RuntimeError, match="boom"),
        ExpRun(
            exp_slug="EXP-TEST",
            out_dir=tmp_path,
            run_label="crash test",
            params={},
        ) as run,
    ):
        run.record_cell({"task_slug": "x", "verified": True})
        run.record_cell({"task_slug": "y", "verified": False})
        raise RuntimeError("boom")
    cp = json.loads(run.checkpoint_path.read_text())
    assert cp["n_cells"] == 2
    assert cp["n_verified"] == 1
    # Run-end event still written so analyzers can tell "ended at" exists.
    records = _read_trace(run.trace_path)
    end_evt = next(r for r in records if r.get("_event") == "run_end")
    assert end_evt["exception"].startswith("RuntimeError: boom")


def test_write_final_atomic_and_returns_path(tmp_path: Path) -> None:
    with ExpRun(
        exp_slug="EXP-TEST",
        out_dir=tmp_path,
        run_label="final",
        params={},
    ) as run:
        run.record_cell({"task_slug": "t", "verified": True})
        final = run.write_final_to(tmp_path / "result.json", {"pass_at_k": 1.0, "cells": []})
    assert final == tmp_path / "result.json"
    payload = json.loads(final.read_text())
    assert payload["pass_at_k"] == 1.0
    # No leftover tmp file from the atomic write.
    leftovers = list(tmp_path.glob(".result.json.*.tmp"))
    assert not leftovers


def test_runs_without_mlflow(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """If MLflow is unimportable, ExpRun proceeds — disk persistence is
    the only non-negotiable part."""
    monkeypatch.setitem(sys.modules, "mlflow", None)
    with ExpRun(
        exp_slug="EXP-TEST",
        out_dir=tmp_path,
        run_label="no mlflow",
        params={},
    ) as run:
        run.record_cell({"task_slug": "t", "verified": True})
    assert run.trace_path.exists()
    assert run.checkpoint_path.exists()


def test_mlflow_called_when_available(tmp_path: Path) -> None:
    """If MLflow imports, we call start_run / log_param / log_metric /
    end_run. We don't care which server — what matters is that the
    discipline fires."""
    fake = mock.MagicMock()
    fake.active_run.return_value = mock.MagicMock()
    fake.start_run.return_value = mock.MagicMock()
    with (
        mock.patch.dict(sys.modules, {"mlflow": fake}),
        ExpRun(
            exp_slug="EXP-TEST",
            out_dir=tmp_path,
            run_label="mlflow on",
            params={"model": "x", "n_seeds": 2},
            mlflow_tracking_uri="http://fake:5050",
        ) as run,
    ):
        run.record_cell({"task_slug": "t1", "verified": True})
        run.record_cell({"task_slug": "t2", "verified": False})
    fake.set_tracking_uri.assert_called_once_with("http://fake:5050")
    fake.start_run.assert_called_once()
    # Params logged.
    logged_params = {c.args[0]: c.args[1] for c in fake.log_param.call_args_list}
    # The caller's params are logged verbatim...
    assert logged_params["model"] == "x"
    assert logged_params["n_seeds"] == 2
    # ...alongside the reproduction provenance ExpRun stamps into every run
    # (git sha + env-lock + clean-tree flag). Assert its shape rather than exact
    # equality on the whole dict, so adding a stamped field can't break this test.
    provenance = logged_params["provenance"]
    assert {"git_sha", "git_dirty", "env_lock_sha256", "python"} <= set(provenance)
    # Per-cell running rate logged.
    metric_keys = {c.args[0] for c in fake.log_metric.call_args_list}
    assert "verified_rate_running" in metric_keys
    assert "verified_rate" in metric_keys  # final summary
    fake.end_run.assert_called_once_with(status="FINISHED")


def test_mlflow_end_run_failed_on_crash(tmp_path: Path) -> None:
    fake = mock.MagicMock()
    fake.start_run.return_value = mock.MagicMock()
    with (  # noqa: PT012  — the ExpRun ctx-mgr nesting is the point of the test
        mock.patch.dict(sys.modules, {"mlflow": fake}),
        pytest.raises(ValueError, match="crashed"),
        ExpRun(
            exp_slug="EXP-TEST",
            out_dir=tmp_path,
            run_label="crash mlflow",
            params={},
        ) as run,
    ):
        run.record_cell({"task_slug": "t", "verified": False})
        raise ValueError("crashed")
    fake.end_run.assert_called_once_with(status="FAILED")


def test_record_cell_outside_context_raises(tmp_path: Path) -> None:
    run = ExpRun(
        exp_slug="EXP-TEST",
        out_dir=tmp_path,
        run_label="x",
        params={},
    )
    with pytest.raises(RuntimeError):
        run.record_cell({"task_slug": "t"})


def test_checkpoint_every_defaults_to_10(tmp_path: Path) -> None:
    """Default checkpoint_every is 10 (not 1) — _write_checkpoint rewrites the
    full cumulative cell list, so per-cell checkpointing is O(n^2) I/O. Trace is
    still fsync'd per cell, so durability is unchanged."""
    run = ExpRun(exp_slug="EXP-TEST", out_dir=tmp_path, run_label="d", params={})
    assert run.checkpoint_every == 10


def test_low_checkpoint_every_does_not_rewrite_every_cell(tmp_path: Path) -> None:
    """With the default cadence, a mid-run read after < 10 cells shows the
    seed (run_start) checkpoint, not a per-cell rewrite."""
    with ExpRun(exp_slug="EXP-TEST", out_dir=tmp_path, run_label="d", params={}) as run:
        for i in range(3):
            run.record_cell({"task_slug": f"t{i}", "verified": True})
        cp_mid = json.loads(run.checkpoint_path.read_text())
        # No checkpoint fired at cells 1..3 (cadence 10), so the on-disk cell
        # list is still the run_start seed (empty).
        assert cp_mid["n_cells"] == 0
    # On exit the run_end checkpoint captures all 3 cells (durability intact).
    cp_end = json.loads(run.checkpoint_path.read_text())
    assert cp_end["n_cells"] == 3


# ---------------------------------------------------------------------------
# ENG-5 — power-loss durability (dir fsync) + degraded-flag surfacing
# ---------------------------------------------------------------------------


def test_clean_run_reports_not_degraded(tmp_path: Path) -> None:
    with ExpRun(exp_slug="EXP-TEST", out_dir=tmp_path, run_label="clean") as run:
        run.record_cell({"task_slug": "t1", "verified": True})
    assert run.persistence_degraded is False
    footer = next(r for r in _read_trace(run.trace_path) if r.get("_event") == "run_end")
    assert footer["persistence_degraded"] is False
    cp = json.loads(run.checkpoint_path.read_text())
    assert cp["persistence_degraded"] is False


def test_persistence_degraded_is_surfaced(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """A failing fsync must set the flag AND surface it — property, run_end
    footer, and a loud ERROR log — not just be swallowed (ENG-5)."""
    import logging

    import lab.platform.exp_persistence as ep

    def boom(_fd: int) -> None:
        raise OSError("simulated disk-full fsync failure")

    monkeypatch.setattr(ep.os, "fsync", boom)

    with caplog.at_level(logging.ERROR):
        with ExpRun(exp_slug="EXP-TEST", out_dir=tmp_path, run_label="degraded") as run:
            run.record_cell({"task_slug": "t1", "verified": True})
        # property observable
        assert run.persistence_degraded is True

    # loud log emitted (at least the per-write fsync failure)
    assert any(
        "durability" in r.getMessage().lower() or "degraded" in r.getMessage().lower()
        for r in caplog.records
    )
    # the trace .write() itself still succeeds (only fsync failed), so the
    # run_end footer is present and records the degradation.
    footer = next(r for r in _read_trace(run.trace_path) if r.get("_event") == "run_end")
    assert footer["persistence_degraded"] is True


def test_fsync_dir_tolerates_unsupported(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """_fsync_dir swallows EINVAL/ENOTSUP (filesystem can't fsync a dir) but
    lets real IO errors propagate."""
    import errno

    import lab.platform.exp_persistence as ep

    def einval(_fd: int) -> None:
        raise OSError(errno.EINVAL, "not supported")

    monkeypatch.setattr(ep.os, "fsync", einval)
    # Should not raise.
    ep._fsync_dir(tmp_path)


# ---------------------------------------------------------------------------
# labjobs v2 wiring (ADR-077 §6) — the sweep owns a Job; all fail-soft
# ---------------------------------------------------------------------------


class _FakeBar:
    def __init__(self) -> None:
        self.advanced = 0
        self.failed = 0
        self.messages: list[tuple[str, object]] = []

    def advance(self, message: object = None) -> None:
        self.advanced += 1
        self.messages.append(("advance", message))

    def fail(self, message: object = None) -> None:
        self.failed += 1
        self.messages.append(("fail", message))


class _FakeJob:
    def __init__(self) -> None:
        self.links: dict[str, object] = {}
        self.entered = False
        self.exit_args: tuple[object, object, object] | None = None
        self.bar_obj = _FakeBar()
        self.bar_name: str | None = None
        self.bar_total: int | None = None

    def __enter__(self) -> _FakeJob:
        self.entered = True
        return self

    def __exit__(self, et: object, ev: object, tb: object) -> bool:
        self.exit_args = (et, ev, tb)
        return False

    def bar(self, name: str, total: int) -> _FakeBar:
        self.bar_name = name
        self.bar_total = total
        return self.bar_obj

    def set_link(self, key: str, value: object) -> None:
        self.links[key] = value


def _install_fake_submit(monkeypatch: pytest.MonkeyPatch, job: _FakeJob) -> None:
    """Point ExpRun's Job.submit/adopt at a fake, and opt out of the live guard.

    ExpRun skips its labjobs wiring entirely under LAB_OFFLINE_TESTS so the unit
    suite cannot mint real cards into production Postgres (it did — 348 of them).
    A test that has installed a fake writes nothing live, so it opts back in here:
    installing the fake IS the opt-out, which keeps the guard un-bypassable by
    accident (a test with no fake stays protected).
    """
    from lab.platform.labjobs import Job

    monkeypatch.delenv("LAB_OFFLINE_TESTS", raising=False)
    monkeypatch.setattr(Job, "submit", staticmethod(lambda **kw: job))
    monkeypatch.setattr(Job, "adopt", staticmethod(lambda *a, **kw: job))


def test_exprun_submits_job_and_drives_cells_bar(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No LABJOBS_JOB_ID -> ExpRun submits an experiment job, creates a cells bar,
    advances it per cell, marks failed cells, and completes on clean exit."""
    monkeypatch.delenv("LABJOBS_JOB_ID", raising=False)
    monkeypatch.delenv("JOBS_STATUS_JOB_ID", raising=False)
    fake = _FakeJob()
    _install_fake_submit(monkeypatch, fake)

    with ExpRun(
        exp_slug="EXP-T",
        out_dir=tmp_path,
        run_label="run",
        params={"model": "x"},
        total_cells=3,
    ) as run:
        assert run._job is fake
        assert fake.entered is True
        assert fake.bar_name == "cells"
        assert fake.bar_total == 3
        run.record_cell({"task_slug": "a", "verified": True})
        run.record_cell({"task_slug": "b", "error": "boom"})
        run.record_cell({"task_slug": "c", "verified": False, "status": "rejected"})

    # one advance for the ok cell, one for the non-verified-but-not-errored cell,
    # one fail for the errored cell.
    assert fake.bar_obj.advanced == 2
    assert fake.bar_obj.failed == 1
    # clean exit -> Job.__exit__ received no exception -> job completes.
    assert fake.exit_args is not None
    assert fake.exit_args[0] is None


def test_exprun_adopts_when_env_set(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """LABJOBS_JOB_ID present -> ExpRun adopts (Job.adopt), not submit."""
    from lab.platform.labjobs import Job

    monkeypatch.setenv("LABJOBS_JOB_ID", "J-ADOPT")
    # Installs its own fakes (below), so it writes nothing live and opts out of
    # the LAB_OFFLINE_TESTS guard that keeps the unit suite off production PG.
    monkeypatch.delenv("LAB_OFFLINE_TESTS", raising=False)
    fake = _FakeJob()
    monkeypatch.setattr(Job, "adopt", staticmethod(lambda: fake))

    def _no_submit(**kw: object) -> object:
        raise AssertionError("submit must not be called when LABJOBS_JOB_ID is set")

    monkeypatch.setattr(Job, "submit", staticmethod(_no_submit))

    with ExpRun(exp_slug="EXP-T", out_dir=tmp_path, run_label="run") as run:
        assert run._job is fake


def test_exprun_forwards_exception_to_job(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A sweep exception must reach Job.__exit__ so the job goes failed."""
    monkeypatch.delenv("LABJOBS_JOB_ID", raising=False)
    fake = _FakeJob()
    _install_fake_submit(monkeypatch, fake)

    with (
        pytest.raises(ValueError, match="blew up"),
        ExpRun(exp_slug="EXP-T", out_dir=tmp_path, run_label="run"),
    ):
        raise ValueError("sweep blew up")

    # The sweep's exception reached Job.__exit__ → the job goes failed.
    assert fake.exit_args is not None
    assert fake.exit_args[0] is ValueError


def test_exprun_failsoft_when_labjobs_unavailable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Job.submit raising (labjobs/PG/Valkey down) must NOT break the sweep -- the
    trace/checkpoint still land and record_cell still works with no bar."""
    from lab.platform.labjobs import Job

    monkeypatch.delenv("LABJOBS_JOB_ID", raising=False)

    def boom(**kw: object) -> object:
        raise RuntimeError("labjobs down")

    monkeypatch.setattr(Job, "submit", staticmethod(boom))

    with ExpRun(exp_slug="EXP-T", out_dir=tmp_path, run_label="run", total_cells=2) as run:
        assert run._job is None
        assert run._cells_bar is None
        run.record_cell({"task_slug": "a", "verified": True})
        run.record_cell({"task_slug": "b", "error": "x"})

    cells = [r for r in _read_trace(run.trace_path) if "_event" not in r]
    assert [c["task_slug"] for c in cells] == ["a", "b"]


def test_exprun_links_mlflow_run_when_available(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """When an MLflow run opens, its run_id is stamped onto links.mlflow_run."""
    monkeypatch.delenv("LABJOBS_JOB_ID", raising=False)
    fake = _FakeJob()
    _install_fake_submit(monkeypatch, fake)

    class _Info:
        run_id = "MLF-42"

    class _Run:
        info = _Info()

    with ExpRun(exp_slug="EXP-T", out_dir=tmp_path, run_label="run") as run:
        # Simulate MLflow being live for the link step.
        run._mlflow_run = _Run()
        run._link_mlflow_run()

    assert fake.links.get("mlflow_run") == "MLF-42"


# ---------------------------------------------------------------------------
# Fast-bail — kill the chmod-drift / litellm-restart / pg_hba cliff class
# ---------------------------------------------------------------------------


def test_fast_bail_same_error_prefix_triggers_at_threshold(tmp_path: Path) -> None:
    """N consecutive cells sharing the same 80-char error prefix raise
    FastBailError naming the prefix + count."""
    with (  # noqa: PT012  — the ExpRun ctx-mgr nesting is the point of the test
        pytest.raises(FastBailError, match="consecutive cells share") as excinfo,
        ExpRun(
            exp_slug="EXP-TEST",
            out_dir=tmp_path,
            run_label="bail",
            fast_bail_same_error=5,
            fast_bail_transport=0,
        ) as run,
    ):
        for i in range(10):
            run.record_cell(
                {"task_slug": f"t{i}", "verified": False, "error": "PermissionError: denied"}
            )
    msg = str(excinfo.value)
    assert "PermissionError: denied" in msg
    assert "5" in msg
    # The failing cell that tripped the guard is on disk (trace + checkpoint).
    cp = json.loads(run.checkpoint_path.read_text())
    assert cp["n_cells"] == 5
    cells = [r for r in _read_trace(run.trace_path) if "_event" not in r]
    assert len(cells) == 5


def test_fast_bail_different_prefixes_do_not_trigger(tmp_path: Path) -> None:
    """Distinct error prefixes never accumulate — only a *consecutive run* of
    the same prefix bails."""
    with ExpRun(
        exp_slug="EXP-TEST",
        out_dir=tmp_path,
        run_label="mixed",
        fast_bail_same_error=3,
        fast_bail_transport=0,
    ) as run:
        for i in range(12):
            run.record_cell(
                {"task_slug": f"t{i}", "verified": False, "error": f"DistinctError number {i}"}
            )
    assert run._cell_count == 12


def test_fast_bail_resets_on_success(tmp_path: Path) -> None:
    """A successful cell resets the streak, so an interleaved success prevents
    the bail even though the same error recurs."""
    with ExpRun(
        exp_slug="EXP-TEST",
        out_dir=tmp_path,
        run_label="reset",
        fast_bail_same_error=3,
        fast_bail_transport=0,
    ) as run:
        for i in range(9):
            verified = i % 3 == 2  # every third cell succeeds -> streak never hits 3
            run.record_cell(
                {
                    "task_slug": f"t{i}",
                    "verified": verified,
                    "error": None if verified else "PermissionError: denied",
                }
            )
    assert run._cell_count == 9


def test_fast_bail_transport_counter(tmp_path: Path) -> None:
    """Consecutive connection/transport errors bail at the transport threshold
    even when the exact text differs (matched by pattern, not prefix)."""
    transport_errors = [
        "httpx.ConnectError: Connection refused",
        "APIConnectionError: connection reset by peer",
        "psycopg_pool.PoolTimeout: couldn't get a connection",
    ]
    with (  # noqa: PT012  — the ExpRun ctx-mgr nesting is the point of the test
        pytest.raises(FastBailError, match="consecutive transport errors"),
        ExpRun(
            exp_slug="EXP-TEST",
            out_dir=tmp_path,
            run_label="transport",
            fast_bail_same_error=0,
            fast_bail_transport=4,
        ) as run,
    ):
        for i in range(8):
            run.record_cell(
                {
                    "task_slug": f"t{i}",
                    "verified": False,
                    "error": transport_errors[i % len(transport_errors)],
                }
            )


def test_fast_bail_transport_resets_on_non_transport_error(tmp_path: Path) -> None:
    """A non-transport error breaks the transport streak (it is not a
    service-down signal)."""
    with ExpRun(
        exp_slug="EXP-TEST",
        out_dir=tmp_path,
        run_label="transport-mixed",
        fast_bail_same_error=0,
        fast_bail_transport=3,
    ) as run:
        for i in range(9):
            # Every third cell is a non-transport error, breaking the streak.
            err = "ValueError: bad task" if i % 3 == 2 else "Connection refused"
            run.record_cell({"task_slug": f"t{i}", "verified": False, "error": err})
    assert run._cell_count == 9


def test_fast_bail_opt_out_disables_same_error(tmp_path: Path) -> None:
    """fast_bail_same_error=0 disables the same-error guard entirely."""
    with ExpRun(
        exp_slug="EXP-TEST",
        out_dir=tmp_path,
        run_label="opt-out",
        fast_bail_same_error=0,
        fast_bail_transport=0,
    ) as run:
        for i in range(200):
            run.record_cell(
                {"task_slug": f"t{i}", "verified": False, "error": "PermissionError: denied"}
            )
    assert run._cell_count == 200


def test_fast_bail_flushes_trace_and_checkpoint_before_raise(tmp_path: Path) -> None:
    """The whole point of ExpRun: the failing cell must be durably persisted
    BEFORE the bail raises, so recovery sees exactly what tripped the guard.
    checkpoint_every=100 means no cadence checkpoint fires on cell 3 — only the
    fast-bail's forced write does (before __exit__'s run_end write)."""
    reasons: list[str] = []
    with (  # noqa: PT012  — the ExpRun ctx-mgr nesting is the point of the test
        pytest.raises(FastBailError),
        ExpRun(
            exp_slug="EXP-TEST",
            out_dir=tmp_path,
            run_label="flush",
            checkpoint_every=100,
            fast_bail_same_error=3,
            fast_bail_transport=0,
        ) as run,
    ):
        orig_write = run._write_checkpoint

        def _spy(*, reason: str) -> None:
            reasons.append(reason)
            orig_write(reason=reason)

        run._write_checkpoint = _spy  # type: ignore[method-assign]
        for i in range(3):
            run.record_cell(
                {"task_slug": f"t{i}", "verified": False, "error": "PermissionError: denied"}
            )
    # A fast-bail checkpoint was written, and it happened BEFORE the run_end
    # checkpoint __exit__ writes on the way out.
    assert "fast_bail_same_error" in reasons
    assert reasons.index("fast_bail_same_error") < reasons.index("run_end")
    # Trace has all 3 failing cells fsync'd per-cell.
    cells = [r for r in _read_trace(run.trace_path) if "_event" not in r]
    assert [c["task_slug"] for c in cells] == ["t0", "t1", "t2"]
    cp = json.loads(run.checkpoint_path.read_text())
    assert cp["n_cells"] == 3
