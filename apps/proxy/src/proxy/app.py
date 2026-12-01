"""proxy TUI — live llama-swap + litellm state."""

from __future__ import annotations

import sys

from rich.text import Text
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.widgets import DataTable, Footer, Header, RichLog, Static

from proxy.data import ProxySnapshot, ServiceStatus, collect

REFRESH_S = 3.0
LOG_LINES = 50


class ProxyApp(App):
    CSS = """
    Screen { layout: vertical; }
    #status_row { height: 7; }
    .status_card { width: 50%; padding: 0 1; border: round $accent; margin: 0 1; }
    #middle { height: 1fr; }
    #models_pane { width: 60%; border-right: solid $accent; }
    #counters_pane { width: 40%; padding: 0 1; }
    #log_pane { height: 16; border: round $accent; padding: 0 1; }
    .section_title { color: $accent; text-style: bold; padding: 0 1; }
    DataTable { height: 1fr; }
    RichLog { background: $boost; }
    """

    BINDINGS = [
        Binding("r", "refresh", "Refresh", show=True, priority=True),
        Binding("q", "quit_app", "Quit", show=True, priority=True),
    ]

    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        with Horizontal(id="status_row"):
            self.swap_card = Static("", classes="status_card")
            yield self.swap_card
            self.litellm_card = Static("", classes="status_card")
            yield self.litellm_card
        with Horizontal(id="middle"):
            with Vertical(id="models_pane"):
                yield Static("Models", classes="section_title")
                self.models_table = DataTable(cursor_type="row", zebra_stripes=True)
                yield self.models_table
            with Vertical(id="counters_pane"):
                yield Static("Recent request counters", classes="section_title")
                self.counters = Static("")
                yield self.counters
        self.logs = RichLog(id="log_pane", max_lines=200, highlight=True, markup=False)
        yield self.logs
        yield Footer()

    def on_mount(self) -> None:
        self.title = "proxy"
        self.sub_title = "llama-swap + litellm"
        self.models_table.add_columns("Provider", "Model", "State", "Description")
        self._refresh_now()
        self.set_interval(REFRESH_S, self._refresh_now)

    def _service_card(self, s: ServiceStatus) -> Text:
        t = Text()
        t.append(f"{s.name}", style="bold")
        t.append("  ")
        t.append("UP" if s.ok else "DOWN", style="green" if s.ok else "red")
        t.append(f"   {s.base}\n", style="dim")
        if s.version:
            t.append(f"  version: {s.version}\n", style="dim")
        t.append(f"  models: {s.n_models}")
        if s.n_loaded:
            t.append(f"   loaded: {s.n_loaded}", style="yellow")
        if s.detail:
            t.append(f"\n  detail: {s.detail}", style="red")
        return t

    def _refresh_now(self) -> None:
        snap: ProxySnapshot = collect(log_lines_each=LOG_LINES)
        self.swap_card.update(self._service_card(snap.llama_swap))
        self.litellm_card.update(self._service_card(snap.litellm))

        cur = self.models_table.cursor_row
        self.models_table.clear()
        for m in snap.models:
            prov_style = "magenta" if m.provider == "llama-swap" else "cyan"
            state_style = {
                "running": "green",
                "idle": "dim",
                "declared": "dim",
            }.get(m.state, "white")
            self.models_table.add_row(
                Text(m.provider, style=prov_style),
                Text(m.model_id, style="bold"),
                Text(m.state, style=state_style),
                Text(m.description, style="dim"),
            )
        if cur is not None and cur < self.models_table.row_count:
            self.models_table.move_cursor(row=cur)

        # Counters
        t = Text()
        if not snap.counters:
            t.append("(no parseable request lines)", style="dim")
        else:
            for key in sorted(snap.counters):
                t.append(f"{key:38} {snap.counters[key]:>4}\n")
        self.counters.update(t)

        # Logs — re-fill (cheap; ~100 lines)
        self.logs.clear()
        for ln in snap.logs[-LOG_LINES * 2 :]:
            color = "magenta" if ln.source == "llama-swap" else "cyan"
            self.logs.write(Text(f"[{ln.source}] ", style=color) + Text(ln.text[:300]))

    def action_refresh(self) -> None:
        self._refresh_now()

    def action_quit_app(self) -> None:
        self.app.exit()


def main(argv: list[str] | None = None) -> int:
    argv = argv if argv is not None else sys.argv[1:]
    if argv and argv[0] in ("--help", "-h"):
        print("proxy — TUI for llama-swap + litellm live state")
        print("Keys: r=refresh  q=quit")
        return 0
    if argv and argv[0] == "--check":
        snap = collect()
        print(
            f"llama-swap: ok={snap.llama_swap.ok} version={snap.llama_swap.version} models={snap.llama_swap.n_models} loaded={snap.llama_swap.n_loaded}"
        )
        print(
            f"litellm:    ok={snap.litellm.ok} models={snap.litellm.n_models}  detail={snap.litellm.detail}"
        )
        print(f"recent log lines: {len(snap.logs)}")
        for k in sorted(snap.counters):
            print(f"  {k:36} {snap.counters[k]}")
        return 0
    ProxyApp().run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
