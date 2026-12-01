"""Headless smoke test: mount the app with fake data injected at the data layer.

Runs the real Textual app via ``App.run_test()`` (no live Postgres/Valkey) so the
compose/layout, table population, detail-card ProgressBar mounting, filtering,
GPU jump, and the full-card modal all execute end-to-end.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta

from labjobs_tui.app import LabjobsApp
from labjobs_tui.data import JobRow, Ledger


def _job(**kw) -> JobRow:
    now = datetime.now(UTC)
    defaults = {
        "job_id": "01J000000000000000000RUN",
        "kind": "experiment",
        "title": "EXP-078 fault sweep",
        "description": "128-cell fault sweep grounding H2/H3 (ADR-039).",
        "issuer": "opal-walrus",
        "status": "running",
        "links": {"exp": "EXP-078", "pueue_task": 341, "mlflow_run": "abc123def456"},
        "resources": {"gpu": True, "vram_mb": 8000},
        "progress": {"bars": {"cells": {"label": "cells", "current": 40, "total": 128}}},
        "est_seconds": 5400,
        "error": None,
        "host": "m-box",
        "pid": 1234,
        "created_at": now - timedelta(minutes=12),
        "started_at": now - timedelta(minutes=12),
        "finished_at": None,
        "last_hb": now,
        "cleared_at": None,
        "meta": {"schedule": "daily 07:15"},
    }
    defaults.update(kw)
    return JobRow(**defaults)  # type: ignore[arg-type]


FAKE_JOBS = [
    _job(),
    _job(
        job_id="01J000000000000000000FAIL",
        kind="pipeline",
        title="nyx render",
        status="failed",
        resources={},
        progress={},
        error="RuntimeError: CUDA OOM at tile 3\n  ...traceback tail...",
        links={},
        est_seconds=None,
        meta={},
    ),
    _job(
        job_id="01J000000000000000000UREG",
        kind="unregistered",
        title="pueue task 999",
        issuer="pueue",
        status="running",
        resources={},
        progress={},
        links={"pueue_task": 999},
        meta={},
    ),
]


class FakeLedger(Ledger):
    def available(self) -> bool:
        return True

    def table_present(self) -> bool:
        return True

    def jobs(self, include_cleared: bool = False):  # type: ignore[override]
        return list(FAKE_JOBS)

    def recent_events(self, limit: int = 200):  # type: ignore[override]
        return []

    def live_bars(self, job_id: str):  # type: ignore[override]
        return None  # force PG progress fallback

    def live_box_lines(self, job_id: str):  # type: ignore[override]
        return None

    def clear_job(self, job_id: str) -> None:
        pass

    def clear_all_done(self) -> int:
        return 0

    def send_control(self, job_id: str, action: str) -> bool:
        return True


def test_smoke(monkeypatch) -> None:
    monkeypatch.setattr("labjobs_tui.app.valkey_up", lambda: False)
    monkeypatch.setattr("labjobs_tui.app.gpu_lease_holder", lambda: None)

    async def _run() -> None:
        app = LabjobsApp(ledger=FakeLedger())
        async with app.run_test() as pilot:
            await pilot.pause()
            # All fake jobs populate the table.
            assert app.jobs.row_count == len(FAKE_JOBS)
            # Detail card mounted for the cursor (running) job.
            assert app.detail.children
            # Refresh, filter cycle, GPU jump, clear-done all run without error.
            await pilot.press("r")
            await pilot.press("f")
            await pilot.pause()
            await pilot.press("f")  # back toward "all" eventually
            await pilot.press("g")  # jump to GPU holder
            await pilot.pause()
            await pilot.press("K")  # terminate (fake control publish)
            await pilot.press("X")  # clear all done
            await pilot.pause()
            # Full-card modal opens and closes.
            await pilot.press("enter")
            await pilot.pause()
            await pilot.press("escape")
            await pilot.pause()

    asyncio.run(_run())


def test_check_probe(monkeypatch) -> None:
    """--check returns non-zero when PG/table are unreachable, and prints lines."""
    import labjobs_tui.app as app_mod

    monkeypatch.setattr(app_mod.Ledger, "available", lambda self: False)
    monkeypatch.setattr(app_mod, "valkey_up", lambda: False)
    rc = app_mod.main(["--check"])
    assert rc == 1


def test_scroll_survives_refresh() -> None:
    """A poll tick must not reset the user's scroll position (2026-07-15).

    The board rebuilt its DataTable every 3 s, which zeroed scroll_y and let
    move_cursor(scroll=True) snap the viewport back — a scroll sprang back on
    the next tick. Unchanged data must not rebuild at all; changed data must
    rebuild while preserving the scroll offset.
    """

    async def _run() -> None:
        jobs = [
            _job(job_id=f"01J00000000000000000{i:04d}", title=f"job {i}", progress={})
            for i in range(60)
        ]

        class ScrollLedger(FakeLedger):
            def jobs(self, include_cleared: bool = False):  # type: ignore[override]
                return list(jobs)

        app = LabjobsApp(ledger=ScrollLedger())
        async with app.run_test() as pilot:
            await pilot.pause()
            table = app.jobs
            table.scroll_to(y=20, animate=False)
            await pilot.pause()
            parked = table.scroll_y
            assert parked > 0, "precondition: table must be scrollable"

            # 1. No data change → no rebuild → scroll untouched.
            app._refresh_jobs()
            await pilot.pause()
            assert table.scroll_y == parked

            # 2. Data changed (a status flip) → rebuild, scroll preserved.
            jobs[0] = _job(job_id=jobs[0].job_id, title="job 0", status="done", progress={})
            app._refresh_jobs()
            await pilot.pause()
            assert table.scroll_y == parked

    asyncio.run(_run())


def test_detail_bars_update_in_place_no_flash() -> None:
    """A poll tick must not remount the card's ProgressBar (2026-07-15).

    _refresh_detail used to remove_children() + mount() every 3 s, destroying and
    recreating the ProgressBar — a visible flash. Advancing counters must mutate
    the SAME widget object; only a structural change (new job / new bar set) may
    rebuild.
    """

    async def _run() -> None:
        from textual.widgets import ProgressBar

        job = _job(progress={"bars": {"cells": {"label": "cells", "current": 10, "total": 128}}})
        state = {"job": job}

        class OneJobLedger(FakeLedger):
            def jobs(self, include_cleared: bool = False):  # type: ignore[override]
                return [state["job"]]

        app = LabjobsApp(ledger=OneJobLedger())
        async with app.run_test() as pilot:
            await pilot.pause()
            bar_before = app.detail.query_one(ProgressBar)
            assert bar_before.progress == 10

            # Counter advances → same widget object, new value, no remount.
            state["job"] = _job(
                progress={"bars": {"cells": {"label": "cells", "current": 64, "total": 128}}}
            )
            app.refresh_all()
            await pilot.pause()
            bar_after = app.detail.query_one(ProgressBar)
            assert bar_after is bar_before, "ProgressBar was remounted (this is the flash)"
            assert bar_after.progress == 64

            # Idle tick (nothing changed) → still the same widget.
            app.refresh_all()
            await pilot.pause()
            assert app.detail.query_one(ProgressBar) is bar_before

            # Structural change (different job) → rebuild is expected.
            state["job"] = _job(
                job_id="01J0000000000000000OTHER",
                title="other job",
                progress={"bars": {"cells": {"label": "cells", "current": 1, "total": 8}}},
            )
            app.refresh_all()
            await pilot.pause()
            assert app.detail.query_one(ProgressBar).progress == 1

    asyncio.run(_run())


# ── the board is work, in run order (ADR-077 amendment) ──────────────────────
_BOARD_JOBS = [
    _job(
        job_id="01J00000000000000000SVC1",
        kind="service",
        title="heddle serve :8180",
        status="running",
        created_at=datetime.now(UTC) - timedelta(hours=3),
        links={},
        progress={},
        resources={},
        meta={},
    ),
    _job(
        job_id="01J0000000000000000QOLD",
        kind="pipeline",
        title="queued first",
        status="queued",
        created_at=datetime.now(UTC) - timedelta(minutes=30),
        links={},
        progress={},
        resources={},
        meta={},
    ),
    _job(
        job_id="01J0000000000000000QNEW",
        kind="pipeline",
        title="queued second",
        status="queued",
        created_at=datetime.now(UTC) - timedelta(minutes=5),
        links={},
        progress={},
        resources={},
        meta={},
    ),
    _job(
        job_id="01J00000000000000000RUN2",
        kind="pipeline",
        title="already running",
        status="running",
        created_at=datetime.now(UTC) - timedelta(minutes=10),
        links={},
        progress={},
        resources={},
        meta={},
    ),
]


class _BoardLedger(FakeLedger):
    def jobs(self, include_cleared: bool = False):  # type: ignore[override]
        return list(_BOARD_JOBS)


def test_services_are_not_shown_on_the_board() -> None:
    """A server never finishes, so it can never clear itself off the board."""

    async def _run() -> None:
        app = LabjobsApp()
        app.ledger = _BoardLedger()
        async with app.run_test():
            titles = [j.title for j in app._visible_jobs()]
            assert "heddle serve :8180" not in titles, "a service leaked onto the board"
            assert "already running" in titles

    asyncio.run(_run())


def test_board_reads_in_queue_run_order() -> None:
    """Running first, then queued oldest-first — the order the work happens.

    Asserted through _visible_jobs, not the data layer: the TUI re-sorts client
    side, so a correct ORDER BY in SQL proves nothing about what is displayed.
    That gap is exactly how this shipped newest-first the first time.
    """

    async def _run() -> None:
        app = LabjobsApp()
        app.ledger = _BoardLedger()
        async with app.run_test():
            titles = [j.title for j in app._visible_jobs()]
            assert titles == ["already running", "queued first", "queued second"]

    asyncio.run(_run())


def test_service_filter_still_reveals_services() -> None:
    """Excluded from the default view, not hidden from the tool."""

    async def _run() -> None:
        app = LabjobsApp()
        app.ledger = _BoardLedger()
        async with app.run_test():
            from labjobs_tui.app import _KIND_FILTERS

            app._kind_filter = _KIND_FILTERS.index("service")
            titles = [j.title for j in app._visible_jobs()]
            assert titles == ["heddle serve :8180"]

    asyncio.run(_run())


# ── the job log is history (ADR-077 amendment c) ─────────────────────────────
_HISTORY_JOBS = [
    _job(
        job_id="01J0000000000000000HFAIL",
        kind="pipeline",
        title="lora train: test-lora",
        status="failed",
        error="RuntimeError: CUDA OOM at tile 3\n  ...traceback tail...",
        created_at=datetime.now(UTC) - timedelta(minutes=20),
        started_at=datetime.now(UTC) - timedelta(minutes=20),
        finished_at=datetime.now(UTC) - timedelta(minutes=18),
        cleared_at=datetime.now(UTC) - timedelta(minutes=18),
        links={},
        progress={},
        resources={},
        meta={},
    ),
    _job(
        job_id="01J0000000000000000HDONE",
        kind="experiment",
        title="EXP-082 sweep",
        status="done",
        error=None,
        created_at=datetime.now(UTC) - timedelta(minutes=10),
        started_at=datetime.now(UTC) - timedelta(minutes=10),
        finished_at=datetime.now(UTC) - timedelta(minutes=2),
        cleared_at=datetime.now(UTC) - timedelta(minutes=2),
        links={},
        progress={},
        resources={},
        meta={},
    ),
]


class _HistoryLedger(FakeLedger):
    def jobs(self, include_cleared: bool = False):  # type: ignore[override]
        return []  # board is empty: everything finished and cleared itself off

    def history(self, limit: int = 200):  # type: ignore[override]
        return sorted(_HISTORY_JOBS, key=lambda j: j.finished_at, reverse=True)


def test_job_log_shows_history_even_when_the_board_is_empty() -> None:
    """A failure that cleared itself off the board must still be findable.

    The board holds live work only, so this pane is the only place a finished
    job surfaces in the TUI — if it were still tailing the *selected* job's box
    log it would be blank here, since there is no row to select.
    """

    async def _run() -> None:
        app = LabjobsApp()
        app.ledger = _HistoryLedger()
        async with app.run_test():
            app._refresh_log()
            rendered = "\n".join(str(seg) for seg in app.joblog.lines)
            assert "lora train: test-lora" in rendered
            assert "EXP-082 sweep" in rendered
            assert "CUDA OOM" in rendered, "a failure's error must show in the log"

    asyncio.run(_run())


def test_history_line_carries_status_duration_and_error() -> None:
    from labjobs_tui.app import _history_line

    failed, done = _HISTORY_JOBS
    line = _history_line(failed)
    assert "failed" in line
    assert "CUDA OOM" in line
    assert "2m" in line  # started 20m ago, finished 18m ago
    assert "traceback tail" not in line, "only the first error line belongs on the log line"
    assert "✓" in _history_line(done)


def test_history_is_newest_first() -> None:
    ledger = _HistoryLedger()
    rows = ledger.history()
    assert [j.title for j in rows] == ["EXP-082 sweep", "lora train: test-lora"]
