"""council TUI — live model-council observability (13th lab TUI, R35-R38).

Four panes (design §11):

1. **Live stream** — tail of ``council:events``, newest at bottom, colour-coded
   by event family (consult green, agent blue, executor magenta, errors red).
2. **Orchestration tree** — grouped by ``session_id``, nested by ``parent_id``
   (session → agents → consults). Seeded from ``council.events`` history (last
   24 h) on startup, extended live.
3. **Per-model aggregates** — calls / tokens / cost / p50 latency from
   ``council.consultations``, two rows per model (today / this week). Polled
   every 30 s, bumped on a live ``consult.end``.
4. **Outcome ledger** — hit-rate per model × tag (the §5 corrected query).

The app embeds the collector (Part B): a background thread subscribes to the
bus, marshals each event onto the UI thread, and best-effort persists
``agent.*`` events into ``council.events`` (advisory-locked so it doesn't
double-write with a standalone ``council collector``).
"""

from __future__ import annotations

import contextlib
import sys
import threading

from rich.text import Text
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.widgets import DataTable, Footer, Header, RichLog, Static, Tree

from council_tui.data import Ledger, Persister, TreeModel, fmt_ts, subscribe
from council_tui.events import Event, style_for

AGG_POLL_S = 30.0
STREAM_MAX_LINES = 500


class CouncilApp(App):
    CSS = """
    Screen { layout: vertical; }
    #top { height: 1fr; }
    #stream_pane { width: 55%; border-right: solid $accent; }
    #tree_pane { width: 45%; }
    #bottom { height: 1fr; }
    #agg_pane { width: 55%; border-right: solid $accent; }
    #hits_pane { width: 45%; }
    .section_title { color: $accent; text-style: bold; padding: 0 1; }
    RichLog { background: $boost; }
    DataTable { height: 1fr; }
    Tree { height: 1fr; }
    #status { height: 1; color: $text-muted; }
    """

    BINDINGS = [
        Binding("r", "refresh", "Refresh", show=True, priority=True),
        Binding("q", "quit_app", "Quit", show=True, priority=True),
    ]

    def __init__(self, ledger: Ledger | None = None) -> None:
        super().__init__()
        self.ledger = ledger or Ledger()
        self.tree_model = TreeModel()
        self._persister = Persister()
        self._stop = threading.Event()
        self._listener: threading.Thread | None = None
        self._seen_sessions: set[str] = set()

    # -- layout ------------------------------------------------------------

    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        with Horizontal(id="top"):
            with Vertical(id="stream_pane"):
                yield Static("Live event stream", classes="section_title")
                self.stream = RichLog(max_lines=STREAM_MAX_LINES, highlight=False, markup=False)
                yield self.stream
            with Vertical(id="tree_pane"):
                yield Static(
                    "Orchestration tree (session → agents → consults)", classes="section_title"
                )
                self.orch_tree: Tree[str] = Tree("sessions")
                self.orch_tree.show_root = False
                yield self.orch_tree
        with Horizontal(id="bottom"):
            with Vertical(id="agg_pane"):
                yield Static("Per-model aggregates (today / week)", classes="section_title")
                self.agg_table = DataTable(cursor_type="row", zebra_stripes=True)
                yield self.agg_table
            with Vertical(id="hits_pane"):
                yield Static("Outcome ledger — hit-rate per model × tag", classes="section_title")
                self.hits_table = DataTable(cursor_type="row", zebra_stripes=True)
                yield self.hits_table
        self.status = Static("", id="status")
        yield self.status
        yield Footer()

    def on_mount(self) -> None:
        self.title = "council"
        self.sub_title = "model-council observability"
        self.agg_table.add_columns("model", "win", "calls", "tok in", "tok out", "cost $", "p50 ms")
        self.hits_table.add_columns("model", "tag", "hit-rate", "n")
        # Seed the tree from Postgres history (last 24h).
        self._seed_tree()
        self._refresh_aggregates()
        self.set_interval(AGG_POLL_S, self._refresh_aggregates)
        self._start_listener()
        self.set_interval(5.0, self._supervise_listener)

    # -- history seed ------------------------------------------------------

    def _seed_tree(self) -> None:
        history = self.ledger.recent_events(hours=24)
        self.tree_model.add_history(history)
        self._rebuild_tree()

    # -- live listener -----------------------------------------------------

    def _start_listener(self) -> None:
        self._persister.start()
        self._listener = threading.Thread(target=self._listen, daemon=True)
        self._listener.start()
        lock = (
            "persisting"
            if self._persister.holds_lock
            else "read-only (another collector owns writes)"
        )
        self._set_status(f"listening · collector: {lock}")

    def _supervise_listener(self) -> None:
        alive = self._listener is not None and self._listener.is_alive()
        if not alive and not self._stop.is_set():
            self._start_listener()

    def _listen(self) -> None:
        subscribe(self._on_event_threadsafe, self._stop, on_status=self._status_threadsafe)

    def _on_event_threadsafe(self, ev: Event) -> None:
        # Persist off the UI thread (I/O), then marshal the UI update.
        self._persister.persist(ev)
        with contextlib.suppress(Exception):
            self.call_from_thread(self._handle_event, ev)

    def _status_threadsafe(self, msg: str) -> None:
        with contextlib.suppress(Exception):
            self.call_from_thread(self._set_status, f"bus: {msg}")

    # -- UI updates (main thread) -----------------------------------------

    def _handle_event(self, ev: Event) -> None:
        self._append_stream(ev)
        self.tree_model.add(ev)
        # Cheap: only rebuild the tree when a new session appears or on refresh;
        # otherwise append incrementally would need node bookkeeping — a full
        # rebuild on each event is fine at council's event rate.
        self._rebuild_tree()
        if ev.type in ("consult.end", "lab.agent.consult"):
            self._refresh_aggregates()

    def _append_stream(self, ev: Event) -> None:
        style = "red" if ev.is_error else style_for(ev.type)
        line = Text()
        line.append(f"{fmt_ts(ev.ts)} ", style="dim")
        line.append(f"{ev.type:<16}", style=style)
        sid = ev.session_id or "-"
        line.append(f" {sid[:18]:<18} ", style="dim")
        line.append(ev.summary())
        self.stream.write(line)

    def _rebuild_tree(self) -> None:
        tree = self.orch_tree
        tree.clear()
        model = self.tree_model
        for sid in sorted(model.sessions):
            session = model.sessions[sid]
            branch = tree.root.add(f"session {sid}", expand=True)
            for child_id in session.children:
                self._add_tree_node(branch, child_id)

    def _add_tree_node(self, parent, node_id: str) -> None:
        node = self.tree_model.nodes.get(node_id)
        if node is None:
            return
        if node.children:
            branch = parent.add(node.label, expand=True)
            for child_id in node.children:
                self._add_tree_node(branch, child_id)
        else:
            parent.add_leaf(node.label)

    def _refresh_aggregates(self) -> None:
        aggs = self.ledger.per_model_aggregates()
        cur = self.agg_table.cursor_row
        self.agg_table.clear()
        for a in aggs:
            self.agg_table.add_row(
                a.model_id,
                a.window,
                str(a.calls),
                str(a.tokens_in),
                str(a.tokens_out),
                f"{a.cost_usd:.4f}",
                str(a.p50_latency_ms if a.p50_latency_ms is not None else "-"),
            )
        if cur is not None and cur < self.agg_table.row_count:
            self.agg_table.move_cursor(row=cur)

        hits = self.ledger.hit_rates()
        self.hits_table.clear()
        for h in hits:
            rate = f"{h.hit_rate * 100:.0f}%" if h.hit_rate is not None else "-"
            style = None
            if h.hit_rate is not None:
                style = "green" if h.hit_rate >= 0.5 else "yellow"
            self.hits_table.add_row(
                h.model_id,
                h.tag or "-",
                Text(rate, style=style) if style else rate,
                str(h.n_marked),
            )

    def _set_status(self, text: str) -> None:
        with contextlib.suppress(Exception):
            self.status.update(text)

    # -- actions -----------------------------------------------------------

    def action_refresh(self) -> None:
        self._refresh_aggregates()
        self._seed_tree()

    def action_quit_app(self) -> None:
        self._stop.set()
        self.app.exit()

    def on_unmount(self) -> None:
        self._stop.set()
        self._persister.close()


def main(argv: list[str] | None = None) -> int:
    argv = argv if argv is not None else sys.argv[1:]
    if argv and argv[0] in ("--help", "-h"):
        print("council — TUI for live model-council observability (R35-R38)")
        print("Panes: live stream · orchestration tree · per-model aggregates · outcome ledger")
        print("Keys: r=refresh  q=quit")
        print("Env: COUNCIL_PG_DSN, COUNCIL_REDIS_URL")
        return 0
    if argv and argv[0] == "--check":
        led = Ledger()
        print(f"postgres: available={led.available()}")
        if led.available():
            print(f"  recent events (24h): {len(led.recent_events())}")
            print(f"  per-model agg rows:  {len(led.per_model_aggregates())}")
            print(f"  hit-rate rows:       {len(led.hit_rates())}")
        return 0
    CouncilApp().run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
