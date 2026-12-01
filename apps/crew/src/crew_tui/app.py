"""crew TUI — view and manage the cross-session coordination fabric.

Four panes + a substrate status bar:

1. **Crew roster** — who is here (name / role / status / branch / gpu / activity).
2. **Claims** — what each session is writing; rows on a collided resource are red.
3. **Live event stream** — tail of ``crew:events`` (joins, status, claims, messages).
4. **Messages** — recent inbox traffic.

Management keys: ``e`` evict the selected session, ``x`` release the selected
claim, ``b`` broadcast a message, ``g`` toggle gone sessions, ``r`` refresh,
``q`` quit. Postgres is the source of truth (polled); Valkey drives live updates
and degrades silently when down (the status bar shows which).
"""

from __future__ import annotations

import sys
import threading

from rich.text import Text
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.screen import ModalScreen
from textual.widgets import DataTable, Footer, Header, Input, RichLog, Static

from crew_tui.data import Ledger, fmt_age, gpu_lease_holder, subscribe, valkey_up

POLL_S = 3.0
STREAM_MAX_LINES = 500

_STATUS_STYLE = {"busy": "yellow", "idle": "green", "waiting-input": "magenta", "gone": "dim"}
_EVENT_STYLE = {
    "session.join": "green",
    "session.leave": "dim",
    "session.status": "cyan",
    "claim.add": "blue",
    "claim.collision": "bold red",
    "claim.release": "dim blue",
    "message.new": "magenta",
}


class BroadcastModal(ModalScreen[str]):
    """A one-line input to broadcast a message to the whole crew."""

    BINDINGS = [Binding("escape", "cancel", "Cancel")]

    def compose(self) -> ComposeResult:
        yield Static("Broadcast to crew (Enter to send, Esc to cancel):")
        yield Input(placeholder="message…", id="broadcast_input")

    def on_input_submitted(self, event: Input.Submitted) -> None:
        self.dismiss(event.value)

    def action_cancel(self) -> None:
        self.dismiss("")


class CrewApp(App):
    CSS = """
    Screen { layout: vertical; }
    #top { height: 1fr; }
    #roster_pane { width: 60%; border-right: solid $accent; }
    #claims_pane { width: 40%; }
    #bottom { height: 1fr; }
    #stream_pane { width: 55%; border-right: solid $accent; }
    #msg_pane { width: 45%; }
    .section_title { color: $accent; text-style: bold; padding: 0 1; }
    RichLog { background: $boost; }
    DataTable { height: 1fr; }
    #status { height: 1; color: $text-muted; }
    """

    BINDINGS = [
        Binding("r", "refresh", "Refresh", show=True),
        Binding("e", "evict", "Evict session", show=True),
        Binding("x", "release", "Release claim", show=True),
        Binding("b", "broadcast", "Broadcast", show=True),
        Binding("g", "toggle_gone", "Toggle gone", show=True),
        Binding("q", "quit_app", "Quit", show=True, priority=True),
    ]

    def __init__(self, ledger: Ledger | None = None) -> None:
        super().__init__()
        self.ledger = ledger or Ledger()
        self._stop = threading.Event()
        self._listener: threading.Thread | None = None
        self._include_gone = False
        self._session_ids: list[str] = []
        self._claim_ids: list[int] = []
        self._live = "starting"

    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        with Horizontal(id="top"):
            with Vertical(id="roster_pane"):
                yield Static("Crew roster (who is here)", classes="section_title")
                self.roster = DataTable(cursor_type="row", zebra_stripes=True)
                yield self.roster
            with Vertical(id="claims_pane"):
                yield Static("Claims (red = collision)", classes="section_title")
                self.claims = DataTable(cursor_type="row", zebra_stripes=True)
                yield self.claims
        with Horizontal(id="bottom"):
            with Vertical(id="stream_pane"):
                yield Static("Live event stream", classes="section_title")
                self.stream = RichLog(max_lines=STREAM_MAX_LINES, highlight=False, markup=False)
                yield self.stream
            with Vertical(id="msg_pane"):
                yield Static("Messages", classes="section_title")
                self.messages = RichLog(max_lines=200, highlight=False, markup=False)
                yield self.messages
        self.status = Static("", id="status")
        yield self.status
        yield Footer()

    def on_mount(self) -> None:
        self.title = "crew"
        self.sub_title = "cross-session coordination"
        self.roster.add_columns("name", "role", "status", "branch", "gpu", "activity", "seen")
        self.claims.add_columns("resource", "owner", "mode", "age")
        self.refresh_all()
        self.set_interval(POLL_S, self.refresh_all)
        self._start_listener()
        self.set_interval(5.0, self._supervise_listener)

    # -- refresh ------------------------------------------------------------
    def refresh_all(self) -> None:
        self._refresh_roster()
        self._refresh_claims()
        self._refresh_messages()
        self._refresh_status()

    def _refresh_roster(self) -> None:
        row = self.roster.cursor_row
        self.roster.clear()
        self._session_ids = []
        for s in self.ledger.sessions(include_gone=self._include_gone):
            style = _STATUS_STYLE.get(s.status, "")
            self.roster.add_row(
                s.name,
                s.role or "-",
                Text(s.status, style=style),
                s.branch or "-",
                "●" if s.gpu_holder else "",
                (s.activity or "-")[:40],
                fmt_age(s.last_seen),
            )
            self._session_ids.append(s.session_id)
        if self._session_ids:
            self.roster.move_cursor(row=min(row, len(self._session_ids) - 1))

    def _refresh_claims(self) -> None:
        row = self.claims.cursor_row
        self.claims.clear()
        self._claim_ids = []
        collided = self.ledger.collision_resources()
        for c in self.ledger.claims():
            hot = c.resource in collided
            cell = Text(c.resource[:44], style="bold red" if hot else "")
            self.claims.add_row(cell, c.owner, c.mode, fmt_age(c.created_at))
            self._claim_ids.append(c.id)
        if self._claim_ids:
            self.claims.move_cursor(row=min(row, len(self._claim_ids) - 1))

    def _refresh_messages(self) -> None:
        self.messages.clear()
        for m in reversed(self.ledger.messages(limit=30)):
            scope = "all" if m.broadcast else (m.to_name or f"@{m.to_role}" or "?")
            unread = "" if m.read_at else " *"
            self.messages.write(
                f"[{fmt_age(m.created_at)}] {m.from_name or '?'} → {scope}{unread}: {m.body[:80]}"
            )

    def _refresh_status(self) -> None:
        pg = "ok" if self.ledger.available() else "DOWN"
        vk = "ok" if valkey_up() else "down"
        holder = gpu_lease_holder()
        gpu = f"held by {holder}" if holder else "free"
        n = len(self._session_ids)
        self.status.update(
            f" pg:{pg}  valkey:{vk} ({self._live})  gpu:{gpu}  "
            f"sessions:{n}  claims:{len(self._claim_ids)}  "
            f"[keys: r refresh · e evict · x release · b broadcast · g gone · q quit]"
        )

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
        kind = str(ev.get("kind", "?"))
        style = _EVENT_STYLE.get(kind, "white")
        sid = ev.get("session_id") or ""
        payload = ev.get("payload") or {}
        detail = " ".join(f"{k}={v}" for k, v in payload.items() if v is not None)
        self.stream.write(Text(f"{kind}  {str(sid)[:8]}  {detail}", style=style))
        # A live event means state changed — refresh the tables promptly.
        self.refresh_all()

    # -- actions ------------------------------------------------------------
    def action_refresh(self) -> None:
        self.refresh_all()

    def action_toggle_gone(self) -> None:
        self._include_gone = not self._include_gone
        self._refresh_roster()

    def action_evict(self) -> None:
        row = self.roster.cursor_row
        if 0 <= row < len(self._session_ids):
            self.ledger.evict(self._session_ids[row])
            self.refresh_all()

    def action_release(self) -> None:
        row = self.claims.cursor_row
        if 0 <= row < len(self._claim_ids):
            self.ledger.release_claim(self._claim_ids[row])
            self.refresh_all()

    def action_broadcast(self) -> None:
        def _send(text: str | None) -> None:
            if text:
                self.ledger.send_broadcast(text)
                self.refresh_all()

        self.push_screen(BroadcastModal(), _send)

    def action_quit_app(self) -> None:
        self._stop.set()
        self.exit()


def main(argv: list[str] | None = None) -> int:
    argv = argv if argv is not None else sys.argv[1:]
    if argv and argv[0] in ("--help", "-h"):
        print("crew — TUI to view/manage cross-session coordination (ADR-069)")
        print("Panes: roster · claims · live stream · messages")
        print("Keys: r refresh · e evict · x release · b broadcast · g gone · q quit")
        print("Env: CREW_PG_DSN, CREW_REDIS_URL")
        return 0
    if argv and argv[0] == "--check":
        led = Ledger()
        ok = led.available()
        print(f"postgres: available={ok}")
        if ok:
            print(f"  sessions: {len(led.sessions(include_gone=True))}")
            print(f"  claims:   {len(led.claims())}")
            print(f"  messages: {len(led.messages())}")
        print(f"valkey: up={valkey_up()}")
        return 0
    CrewApp().run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
