"""labjobs v2 TUI — the job board (ADR-077 §7).

Crew-style Textual app over Postgres db ``lab`` (source of truth) + Valkey (live
layer). Four regions:

1. **Jobs** (60%, top-left) — ``DataTable`` of **live work**: title, kind,
   issuer, status, progress, eta, gpu, age. Sorted running → paused → queued,
   oldest-first within each (queue run order); unregistered pueue tasks in a
   dim-red bottom group. Finished jobs clear themselves off; services are not
   work and never appear (ADR-077 amendments).
2. **Detail** (40%, top-right) — the job card for the cursor row: description,
   issuer + schedule, cross-linked links, a Textual ``ProgressBar`` per bar,
   resource line, error tail on failure.
3. **Event stream** (55%, bottom-left) — ``labjob_event`` history + live
   ``labjobs:events`` (survives TUI restarts, unlike v1).
4. **Job log** (45%, bottom-right) — what has finished, newest first, with the
   failure's first error line. The board's counterpart: it holds what left it.

Keys: ``r`` refresh · ``x`` clear job · ``X`` clear all done · ``K`` terminate ·
``p`` pause · ``P`` resume · ``enter`` full card · ``f`` filter kind · ``g`` jump
to GPU holder · ``q`` quit. Postgres is polled every 3 s; a ``labjobs:events``
listener thread pushes prompt refreshes and degrades to poll-only when Valkey is
down (shown in the status bar).
"""

from __future__ import annotations

import contextlib
import os
import re
import sys
import threading
import time
import traceback
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from rich.text import Text
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widget import Widget
from textual.widgets import DataTable, Footer, Header, ProgressBar, RichLog, Static

from labjobs_tui.data import (
    KIND_SERVICE,
    BarState,
    JobRow,
    Ledger,
    bars_from_progress,
    fmt_age,
    fmt_dur,
    gpu_lease_holder,
    subscribe,
    valkey_up,
)

POLL_S = 3.0
STREAM_MAX_LINES = 500
_EWMA_ALPHA = 0.3
_STALE_AFTER_S = 30.0

# Group ordering: running → paused → queued → terminal, unregistered last.
_STATUS_GROUP = {
    "running": 0,
    "starting": 0,
    "paused": 1,
    "queued": 2,
    "done": 3,
    "failed": 3,
    "terminated": 3,
}

_STATUS_STYLE = {
    "running": "yellow",
    "starting": "yellow",
    "queued": "cyan",
    "paused": "magenta",
    "done": "green",
    "failed": "bold red",
    "terminated": "dim red",
}

_KIND_FILTERS: tuple[str | None, ...] = (
    None,
    "experiment",
    "pipeline",
    "agent-run",
    "service",
    "adhoc",
    "unregistered",
)

# Cross-link tokens highlighted in job links/descriptions (v1 coloring kept).
_CROSS_LINK_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\b(EXP-\d{3}[a-z]*(?:-[a-z]+)*)\b"), "cyan"),
    (re.compile(r"\b(F-\d{3})\b"), "magenta"),
    (re.compile(r"\b(ADR-\d{3})\b"), "yellow"),
    (re.compile(r"\b(pueue#\d+)\b"), "bright_blue"),
    (re.compile(r"\b([a-f0-9]{7,12})\b"), "dim"),
)


def _highlight_cross_links(text: str) -> Text:
    """Return a Rich ``Text`` with EXP/F/ADR/pueue/SHA tokens colored."""
    out = Text(text)
    for pat, color in _CROSS_LINK_PATTERNS:
        for m in pat.finditer(text):
            out.stylize(color, m.start(1), m.end(1))
    return out


def _block_bar(pct: float, width: int = 6) -> str:
    pct = max(0.0, min(1.0, pct))
    filled = round(width * pct)
    return "▰" * filled + "▱" * (width - filled) + f" {int(pct * 100):>3}%"


def _primary_bar(bars: list[BarState]) -> BarState | None:
    return max(bars, key=lambda b: b.total) if bars else None


def _sort_key(j: JobRow) -> tuple[int, float]:
    """Group by status, then **oldest-first** within the group — queue run order.

    The group ranks running → paused → queued, which is already the order the
    work happens; ascending time inside each group finishes the thought, so the
    queued block reads in the order it will actually run. This used to be
    ``-timestamp`` (newest-first), which is log ordering — and it silently
    overrode the ``ORDER BY`` the data layer sends, so the sort had to be fixed
    in both places or not at all.
    """
    group = 9 if j.is_unregistered else _STATUS_GROUP.get(j.status, 4)
    return (group, j.created_at.timestamp())


_HISTORY_MARK = {"done": "✓", "failed": "✗", "terminated": "⊘"}


def _history_line(j: JobRow) -> str:
    """One finished job, as a log line: when, how it ended, what it was, how long.

    A failure's line carries its error's first line. Once failures clear
    themselves off the board this pane is where you find out one happened, so
    "failed" alone would send you to `labjobs show` for the one fact you wanted.
    """
    when = j.finished_at.astimezone().strftime("%H:%M:%S") if j.finished_at else "--:--:--"
    mark = _HISTORY_MARK.get(j.status, "·")
    dur = ""
    if j.started_at and j.finished_at:
        dur = f" ({fmt_dur((j.finished_at - j.started_at).total_seconds())})"
    line = f"{when} {mark} {j.status:10s} {j.kind:9s} {j.title}{dur}"
    if j.status == "failed" and j.error:
        line += f"\n             └─ {j.error.strip().splitlines()[0][:110]}"
    return line


def _is_stale(j: JobRow) -> bool:
    if j.status not in ("running", "starting"):
        return False
    if j.last_hb is None:
        return False
    from datetime import UTC
    from datetime import datetime as _dt

    return (_dt.now(UTC) - j.last_hb).total_seconds() > _STALE_AFTER_S


def _render_links(links: dict) -> Text:
    """One-line cross-linked rendering of the job's links jsonb."""
    parts: list[str] = []
    for key, val in links.items():
        if val is None or val == "":
            continue
        if key == "pueue_task":
            parts.append(f"pueue#{val}")
        else:
            parts.append(f"{key}:{val}")
    return _highlight_cross_links("  ".join(parts))


def _render_resources(resources: dict) -> str:
    bits: list[str] = []
    if resources.get("gpu"):
        holder = resources.get("gpu_holder") or ""
        bits.append(f"gpu{'(' + str(holder) + ')' if holder else ''}")
    if resources.get("vram_mb"):
        bits.append(f"vram {resources['vram_mb']}MB")
    if resources.get("ram_gb"):
        bits.append(f"ram {resources['ram_gb']}GB")
    return "resources: " + (", ".join(bits) if bits else "none")


def _bar_slug(label: str) -> str:
    """DOM-safe id fragment for a bar label (ids address widgets for in-place updates)."""
    return re.sub(r"[^a-zA-Z0-9_-]", "-", label) or "bar"


def _bar_caption(b: BarState) -> str:
    counter = f"{b.current}/{b.total}"
    if b.failed:
        counter += f" (✗{b.failed})"
    label = f"{b.label}  {counter}"
    if b.message:
        label += f"  · {b.message}"
    return label


def card_bars(ledger: Ledger, job: JobRow) -> list[BarState]:
    """Bars for a job: live Valkey, falling back to the PG progress snapshot."""
    return ledger.live_bars(job.job_id) or bars_from_progress(job.progress)


def build_card_widgets(
    ledger: Ledger, job: JobRow, *, full: bool = False, bars: list[BarState] | None = None
) -> list[Widget]:
    """Build the detail-card widgets for ``job``.

    Bars render as live Textual ``ProgressBar``s (never hand-drawn), sourced from
    the Valkey hot layer with the PG ``progress`` snapshot as fallback. Bar
    widgets carry stable ids so a poll tick can update them in place rather than
    remounting the card (which made the bars visibly flash).
    """
    widgets: list[Widget] = []
    title = Text(job.title, style="bold")
    if job.is_unregistered:
        title = Text("⚠ ", style="dim red") + title
    widgets.append(Static(title))

    kind_issuer = f"{job.kind} · {job.issuer or '?'}"
    sched = job.meta.get("schedule")
    if sched:
        kind_issuer += f" · {sched}"
    widgets.append(Static(Text(kind_issuer, style="dim")))

    if job.description:
        widgets.append(Static(job.description))

    if job.links:
        widgets.append(Static(_render_links(job.links)))

    # Bars: live Valkey, fall back to the PG progress snapshot.
    if bars is None:
        bars = card_bars(ledger, job)
    for b in bars:
        slug = _bar_slug(b.label)
        widgets.append(Static(Text(_bar_caption(b), style="dim"), id=f"pbl-{slug}"))
        pb = ProgressBar(
            total=max(1, b.total), show_eta=False, show_percentage=True, id=f"pb-{slug}"
        )
        pb.progress = b.current
        widgets.append(pb)

    widgets.append(Static(Text(_render_resources(job.resources), style="dim")))

    if job.status == "failed" and job.error:
        tail = job.error if full else job.error[-600:]
        widgets.append(Static(Text("error:", style="bold red")))
        widgets.append(Static(Text(tail, style="red")))

    if full:
        widgets.append(Static(Text("── events ──", style="dim")))
        for ev in ledger.recent_events(limit=400):
            if ev.job_id != job.job_id:
                continue
            widgets.append(Static(Text(f"{fmt_age(ev.ts)}  {ev.type}", style="dim")))

    return widgets


class FullCardModal(ModalScreen[None]):
    """Full-screen expansion of a job card (``enter``)."""

    CSS = """
    FullCardModal { align: center middle; }
    #card_modal {
        width: 80%;
        height: 80%;
        border: solid $accent;
        background: $surface;
        padding: 1 2;
    }
    """

    BINDINGS = [
        Binding("escape", "close", "Close"),
        Binding("q", "close", "Close"),
    ]

    def __init__(self, ledger: Ledger, job: JobRow) -> None:
        super().__init__()
        self._ledger = ledger
        self._job = job

    def compose(self) -> ComposeResult:
        with VerticalScroll(id="card_modal"):
            yield from build_card_widgets(self._ledger, self._job, full=True)

    def action_close(self) -> None:
        self.dismiss(None)


class LabjobsApp(App):
    CSS = """
    Screen { layout: vertical; }
    #top { height: 1fr; }
    #jobs_pane { width: 60%; border-right: solid $accent; }
    #detail_pane { width: 40%; }
    #bottom { height: 1fr; }
    #stream_pane { width: 55%; border-right: solid $accent; }
    #log_pane { width: 45%; }
    .section_title { color: $accent; text-style: bold; padding: 0 1; }
    RichLog { background: $boost; }
    DataTable { height: 1fr; }
    #detail_body { height: 1fr; }
    #status { height: 1; color: $text-muted; }
    """

    BINDINGS = [
        Binding("r", "refresh", "Refresh", show=True),
        Binding("x", "clear_job", "Clear job", show=True),
        Binding("X", "clear_done", "Clear done", show=True),
        Binding("K", "terminate", "Terminate", show=True),
        Binding("p", "pause", "Pause", show=True),
        Binding("P", "resume", "Resume", show=True),
        Binding("enter", "expand", "Full card", show=True),
        Binding("f", "filter", "Filter kind", show=True),
        Binding("g", "goto_gpu", "GPU holder", show=True),
        Binding("q", "quit_app", "Quit", show=True, priority=True),
    ]

    def __init__(self, ledger: Ledger | None = None) -> None:
        super().__init__()
        self.ledger = ledger or Ledger()
        self._stop = threading.Event()
        self._listener: threading.Thread | None = None
        self._jobs: list[JobRow] = []
        #: Last rendered row signatures — a rebuild (which costs the user their
        #: scroll position) only happens when this changes.
        self._rows_signature: list[tuple[Any, ...]] | None = None
        self._kind_filter: int = 0
        self._live = "starting"
        self._stream_seeded = False
        # EWMA ETA state: job_id -> (sample_time, current, ewma_rate).
        self._eta: dict[str, tuple[float, int, float]] = {}
        self._detail_job: str | None = None
        #: Structural signatures — a rebuild (which flashes the widgets) only
        #: happens when these change; live counters update in place.
        self._detail_sig: tuple[Any, ...] | None = None
        self._log_sig: tuple[Any, ...] | None = None

    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        with Horizontal(id="top"):
            with Vertical(id="jobs_pane"):
                yield Static("Jobs (live work)", classes="section_title")
                self.jobs = DataTable(cursor_type="row", zebra_stripes=True)
                yield self.jobs
            with Vertical(id="detail_pane"):
                yield Static("Job detail", classes="section_title")
                self.detail = VerticalScroll(id="detail_body")
                yield self.detail
        with Horizontal(id="bottom"):
            with Vertical(id="stream_pane"):
                yield Static("Event stream", classes="section_title")
                self.stream = RichLog(max_lines=STREAM_MAX_LINES, highlight=False, markup=False)
                yield self.stream
            with Vertical(id="log_pane"):
                yield Static("Job log", classes="section_title")
                self.joblog = RichLog(max_lines=400, highlight=False, markup=False)
                yield self.joblog
        self.status = Static("", id="status")
        yield self.status
        yield Footer()

    def on_mount(self) -> None:
        self.title = "labjobs"
        self.sub_title = "live work"
        self.jobs.add_columns("title", "kind", "issuer", "status", "progress", "eta", "gpu", "age")
        self._seed_stream()
        self.refresh_all()
        self.set_interval(POLL_S, self.refresh_all)
        self._start_listener()
        self.set_interval(5.0, self._supervise_listener)

    # -- refresh ------------------------------------------------------------
    def refresh_all(self) -> None:
        self._refresh_jobs()
        self._refresh_detail()
        self._refresh_log()
        self._refresh_status()

    def _visible_jobs(self) -> list[JobRow]:
        """The board: work, in run order. Services are not work.

        A server/daemon never finishes, so it can never clear itself off — left
        in the default view it is a permanent resident of a surface that is
        supposed to mean "these things want attention". Selecting the `service`
        filter still shows them.
        """
        kind = _KIND_FILTERS[self._kind_filter]
        jobs = self.ledger.jobs()
        if kind is None:
            jobs = [j for j in jobs if j.kind != KIND_SERVICE]
        else:
            jobs = [j for j in jobs if j.kind == kind]
        return sorted(jobs, key=_sort_key)

    def _refresh_jobs(self) -> None:
        jobs = self._visible_jobs()
        # The 3 s poll used to clear() + re-add unconditionally, which resets the
        # DataTable's scroll offset to 0 and (via move_cursor's default
        # scroll=True) snaps the viewport back to the cursor — a scroll would
        # spring back on the next tick. Two guards: skip the rebuild entirely
        # when nothing rendered changed, and preserve scroll/cursor when it does.
        signature = [self._row_signature(j) for j in jobs]
        if signature == self._rows_signature:
            self._jobs = jobs
            return
        self._rows_signature = signature
        row = self.jobs.cursor_row
        scroll_y, scroll_x = self.jobs.scroll_y, self.jobs.scroll_x
        self.jobs.clear()
        self._jobs = jobs
        for j in self._jobs:
            dim = j.is_unregistered
            title = Text(("⚠ " if dim else "") + j.title[:44], style="dim red" if dim else "")
            kind = Text(j.kind, style="dim red" if dim else "dim")
            issuer = Text((j.issuer or "-")[:16], style="dim red" if dim else "")
            status = self._status_cell(j)
            bars = bars_from_progress(j.progress)
            pb = _primary_bar(bars)
            prog = _block_bar(pb.pct) if pb else "-"
            eta = self._eta_text(j, bars)
            gpu = "●" if j.resources.get("gpu") else ""
            self.jobs.add_row(
                title,
                kind,
                issuer,
                status,
                Text(prog, style="dim red" if dim else ""),
                eta,
                gpu,
                fmt_age(j.created_at),
            )
        if self._jobs:
            # scroll=False: restoring the cursor must not drag the viewport.
            self.jobs.move_cursor(row=min(max(0, row), len(self._jobs) - 1), scroll=False)
        self.jobs.scroll_to(y=scroll_y, x=scroll_x, animate=False)

    @staticmethod
    def _row_signature(j: JobRow) -> tuple[Any, ...]:
        """Everything a rendered row depends on — cheap change detector."""
        bars = bars_from_progress(j.progress)
        pb = _primary_bar(bars)
        return (
            j.job_id,
            j.title,
            j.kind,
            j.issuer,
            j.status,
            round(pb.pct, 3) if pb else None,
            bool(j.resources.get("gpu")),
            _is_stale(j),
            fmt_age(j.created_at),
        )

    def _status_cell(self, j: JobRow) -> Text:
        style = _STATUS_STYLE.get(j.status, "")
        cell = Text(j.status, style=style)
        if _is_stale(j):
            cell.append(" ⚠stale", style="dim yellow")
        if j.cleared_at is not None:
            cell = Text(j.status, style="dim")
        return cell

    def _eta_text(self, j: JobRow, bars: list[BarState]) -> str:
        now = time.time()
        started = (j.started_at or j.created_at).timestamp()
        elapsed = now - started
        if j.status not in ("running", "starting", "paused"):
            return "-"
        primary = _primary_bar(bars)
        pct = primary.pct if primary else 0.0
        if primary and pct >= 0.05:
            prev = self._eta.get(j.job_id)
            rate = 0.0
            if prev:
                pt, pc, pewma = prev
                dt = now - pt
                dcur = primary.current - pc
                if dt > 0.5 and dcur > 0:
                    inst = dcur / dt
                    rate = _EWMA_ALPHA * inst + (1 - _EWMA_ALPHA) * pewma if pewma > 0 else inst
                else:
                    rate = pewma
            self._eta[j.job_id] = (now, primary.current, rate)
            if rate > 0:
                remaining = (primary.total - primary.current) / rate
                return f"~{fmt_dur(remaining)}·L"
        if j.est_seconds:
            remaining = j.est_seconds - elapsed
            if remaining > 0:
                return f"~{fmt_dur(remaining)}·e"
        return fmt_dur(elapsed)

    def _current_job(self) -> JobRow | None:
        row = self.jobs.cursor_row
        if 0 <= row < len(self._jobs):
            return self._jobs[row]
        return None

    def _refresh_detail(self) -> None:
        job = self._current_job()
        if job is None:
            if self._detail_sig is not None:
                self.run_worker(
                    self._rebuild_detail_empty(),
                    exclusive=True,
                    group="detail",
                    name="detail-empty",
                )
            self._detail_job = None
            self._detail_sig = None
            return
        bars = card_bars(self.ledger, job)
        # Remounting the card every 3 s destroyed and recreated the ProgressBars,
        # which read as a visible flash. Only the card's *structure* forces a
        # rebuild; counters advancing update the existing widgets in place.
        sig = self._detail_signature(job, bars)
        if sig == self._detail_sig:
            self._update_detail_bars(bars)
            return
        self._detail_sig = sig
        self._detail_job = job.job_id
        # remove_children() is deferred: mounting straight after would leave the
        # outgoing card briefly in the DOM and collide on the bar ids. Await the
        # teardown in an exclusive worker so a rebuild can't interleave.
        self.run_worker(
            self._rebuild_detail(job, bars), exclusive=True, group="detail", name="detail-rebuild"
        )

    async def _rebuild_detail(self, job: JobRow, bars: list[BarState]) -> None:
        await self.detail.remove_children()
        await self.detail.mount(*build_card_widgets(self.ledger, job, bars=bars))

    async def _rebuild_detail_empty(self) -> None:
        await self.detail.remove_children()
        await self.detail.mount(Static(Text("no job selected", style="dim")))

    @staticmethod
    def _detail_signature(job: JobRow, bars: list[BarState]) -> tuple[Any, ...]:
        """What forces a card rebuild — identity/text/shape, never live counters."""
        return (
            job.job_id,
            job.status,
            job.title,
            job.description,
            tuple(sorted(job.links.items(), key=lambda kv: str(kv[0]))),
            tuple(sorted(job.resources.items(), key=lambda kv: str(kv[0]))),
            job.error,
            tuple((b.label, b.total) for b in bars),
        )

    def _update_detail_bars(self, bars: list[BarState]) -> None:
        """Push new counters into the mounted bar widgets (no remount, no flash)."""
        for b in bars:
            slug = _bar_slug(b.label)
            try:
                pb = self.detail.query_one(f"#pb-{slug}", ProgressBar)
                caption = self.detail.query_one(f"#pbl-{slug}", Static)
            except Exception:
                continue  # card not mounted yet; the next structural pass builds it
            if pb.progress != b.current:
                pb.progress = b.current
            caption.update(Text(_bar_caption(b), style="dim"))

    def _refresh_log(self) -> None:
        """The job log: what finished, newest first — the board's counterpart.

        This pane used to tail the *selected* job's box log. That was blank for
        99.7% of jobs (4 of 1240 ever carried log lines, none carried boxes), and
        it became unreachable the moment finished jobs started clearing
        themselves off the board: you cannot select a row that is not there. So
        it shows history instead — which is what a job log should have been.
        """
        rows = self.ledger.history(limit=200)
        lines = [_history_line(j) for j in rows]
        # Same rule as the card: clearing + rewriting an unchanged log every 3 s
        # flickers (and fights the user's scrollback). Only rewrite on change.
        sig = (len(lines), tuple(lines[:3]))
        if sig == self._log_sig:
            return
        self._log_sig = sig
        self.joblog.clear()
        if not lines:
            self.joblog.write("(nothing has finished yet)")
            return
        for line in lines:
            self.joblog.write(line)

    def _refresh_status(self) -> None:
        pg = "ok" if self.ledger.available() else "DOWN"
        vk = "ok" if valkey_up() else "down"
        holder = gpu_lease_holder()
        gpu = f"held by {holder}" if holder else "free"
        uncleared = sum(1 for j in self._jobs if j.is_terminal and j.cleared_at is None)
        unreg = sum(1 for j in self._jobs if j.is_unregistered)
        flt = _KIND_FILTERS[self._kind_filter] or "all"
        self.status.update(
            f" pg:{pg}  valkey:{vk} ({self._live})  gpu:{gpu}  "
            f"jobs:{len(self._jobs)}  uncleared:{uncleared}  unreg:{unreg}  filter:{flt}  "
            f"[r refresh · x clear · X clear-done · K term · p/P pause/resume · "
            f"enter card · f filter · g gpu · q quit]"
        )

    # -- event stream -------------------------------------------------------
    def _seed_stream(self) -> None:
        for ev in self.ledger.recent_events(limit=200):
            self._write_event_line(ev.type, ev.job_id, ev.payload, ts_age=fmt_age(ev.ts))
        self._stream_seeded = True

    def _write_event_line(
        self, etype: str, job_id: str, payload: dict, ts_age: str | None = None
    ) -> None:
        title = payload.get("title") or payload.get("label") or ""
        status = payload.get("status") or ""
        detail = f" {status}" if status else ""
        prefix = f"[{ts_age}] " if ts_age else ""
        self.stream.write(f"{prefix}{etype}  {job_id[:12]}{detail}  {str(title)[:50]}")

    # -- live listener ------------------------------------------------------
    def _start_listener(self) -> None:
        self._listener = threading.Thread(target=self._listen, daemon=True)
        self._listener.start()

    def _supervise_listener(self) -> None:
        if self._listener is None or not self._listener.is_alive():
            self._start_listener()

    def _listen(self) -> None:
        subscribe(
            on_event=lambda ev: self.call_from_thread(self._on_event, ev),
            stop=self._stop,
            on_status=lambda s: self.call_from_thread(self._set_live, s),
        )

    def _set_live(self, s: str) -> None:
        self._live = s

    def _on_event(self, ev: dict) -> None:
        etype = str(ev.get("type", ev.get("kind", "?")))
        job_id = str(ev.get("job_id", ""))
        self._write_event_line(etype, job_id, ev)
        # A live event means PG state likely changed — refresh promptly.
        self.refresh_all()

    # -- actions ------------------------------------------------------------
    def action_refresh(self) -> None:
        self.refresh_all()

    def on_data_table_row_highlighted(self, event: DataTable.RowHighlighted) -> None:
        job = self._current_job()
        if job is not None and job.job_id != self._detail_job:
            self._refresh_detail()
            self._refresh_log()

    def action_clear_job(self) -> None:
        job = self._current_job()
        if job is not None:
            self.ledger.clear_job(job.job_id)
            self.refresh_all()

    def action_clear_done(self) -> None:
        self.ledger.clear_all_done()
        self.refresh_all()

    def action_terminate(self) -> None:
        job = self._current_job()
        if job is not None:
            ok = self.ledger.send_control(job.job_id, "terminate")
            self.status.update(f" sent terminate to {job.job_id[:12]} (ok={ok})")

    def action_pause(self) -> None:
        job = self._current_job()
        if job is not None:
            self.ledger.send_control(job.job_id, "pause")

    def action_resume(self) -> None:
        job = self._current_job()
        if job is not None:
            self.ledger.send_control(job.job_id, "resume")

    def action_expand(self) -> None:
        job = self._current_job()
        if job is not None:
            self.push_screen(FullCardModal(self.ledger, job))

    def action_filter(self) -> None:
        self._kind_filter = (self._kind_filter + 1) % len(_KIND_FILTERS)
        self.refresh_all()

    def action_goto_gpu(self) -> None:
        for i, j in enumerate(self._jobs):
            if j.resources.get("gpu"):
                self.jobs.move_cursor(row=i)
                self._refresh_detail()
                self._refresh_log()
                return

    def action_quit_app(self) -> None:
        self._stop.set()
        self.exit()


def main(argv: list[str] | None = None) -> int:
    argv = argv if argv is not None else sys.argv[1:]
    if argv and argv[0] in ("--help", "-h"):
        print("labjobs-tui — the live job board over Postgres db `lab` + Valkey (ADR-077)")
        print("Panes: jobs · detail card · event stream · job log")
        print(
            "Keys: r refresh · x clear · X clear-done · K terminate · p/P pause/resume · "
            "enter card · f filter · g gpu · q quit"
        )
        print("Env: LABJOBS_PG_DSN, LAB_PG_DSN, LABJOBS_REDIS_URL, LAB_VALKEY_PASSWORD")
        return 0
    if argv and argv[0] == "--check":
        led = Ledger()
        pg_ok = led.available()
        print(f"postgres: reachable={pg_ok}")
        table_ok = led.table_present() if pg_ok else False
        print(f"labjob table: present={table_ok}")
        vk_ok = valkey_up()
        print(f"valkey: reachable={vk_ok}")
        return 0 if (pg_ok and table_ok) else 1
    try:
        LabjobsApp().run()
    except BaseException:
        # Textual restores the terminal's primary screen on exit, which WIPES an
        # unhandled traceback along with the app — the crash reads as "it just
        # randomly exited" and leaves nothing to diagnose (2026-07-15: a real
        # exit, no traceback anywhere, unreproducible). Persist it before the
        # frame unwinds, and re-print after the screen is back.
        _write_crash_log(traceback.format_exc())
        raise
    return 0


CRASH_LOG = Path(
    os.environ.get("LABJOBS_TUI_CRASH_LOG", "")
    or Path(os.environ.get("XDG_STATE_HOME", Path.home() / ".local/state")) / "labjobs-tui.crash"
)


def _write_crash_log(text: str) -> None:
    """Append a crash to ``CRASH_LOG``. Best-effort — never mask the real error."""
    with contextlib.suppress(Exception):
        CRASH_LOG.parent.mkdir(parents=True, exist_ok=True)
        with CRASH_LOG.open("a", encoding="utf-8") as fh:
            fh.write(f"\n===== labjobs-tui crash {datetime.now(UTC).isoformat()} =====\n{text}")
    with contextlib.suppress(Exception):
        sys.stderr.write(f"\nlabjobs-tui crashed — traceback saved to {CRASH_LOG}\n{text}\n")


if __name__ == "__main__":
    raise SystemExit(main())
