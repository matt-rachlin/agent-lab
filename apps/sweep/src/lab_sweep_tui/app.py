"""sweep TUI — pick + dispatch lab sweeps."""

from __future__ import annotations

import sys

from rich.syntax import Syntax
from rich.text import Text
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.reactive import reactive
from textual.screen import ModalScreen
from textual.widgets import Button, DataTable, Footer, Header, Input, Static

from lab_sweep_tui.data import (
    SweepConfig,
    SweepStatus,
    cancel_running,
    dispatch,
    get_status,
    list_configs,
)

STATUS_REFRESH_S = 5.0


class ConfirmDispatchScreen(ModalScreen[tuple[bool, bool, bool] | None]):
    DEFAULT_CSS = """
    ConfirmDispatchScreen { align: center middle; }
    #dlg { padding: 1 2; border: round $accent; background: $panel; width: 70; }
    """

    def __init__(self, cfg: SweepConfig, dry_run: bool, enforce_prereg: bool) -> None:
        super().__init__()
        self.cfg = cfg
        self.dry_run = dry_run
        self.enforce_prereg = enforce_prereg

    def compose(self) -> ComposeResult:
        with Vertical(id="dlg"):
            yield Static(f"Dispatch sweep: {self.cfg.slug}", classes="section_title")
            yield Static(f"  config: {self.cfg.path.name}")
            yield Static(f"  models: {', '.join(self.cfg.models) or '—'}")
            yield Static(f"  seeds:  {self.cfg.seeds or '—'}")
            yield Static(f"  dry-run: {self.dry_run}    enforce-pre-reg: {self.enforce_prereg}")
            with Horizontal():
                yield Button("Dispatch", id="ok", variant="success")
                yield Button("Cancel", id="cancel")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "ok":
            self.dismiss((True, self.dry_run, self.enforce_prereg))
        else:
            self.dismiss(None)


class SweepApp(App):
    CSS = """
    Screen { layout: vertical; }
    #top { height: 5; padding: 0 1; border: round $accent; }
    #body { height: 1fr; }
    #list_pane { width: 50%; border-right: solid $accent; }
    #preview_pane { width: 50%; padding: 0 1; }
    .section_title { color: $accent; text-style: bold; padding: 0 1; }
    .subtitle { color: $secondary; padding: 0 1; }
    DataTable { height: 1fr; }
    Input.hidden { display: none; }
    """

    BINDINGS = [
        Binding("slash", "filter", "Filter", show=True, key_display="/", priority=True),
        Binding("escape", "clear_filter", "Clear filter", show=False),
        Binding("d", "toggle_dry", "Toggle dry-run", show=True, priority=True),
        Binding("p", "toggle_prereg", "Toggle pre-reg", show=True, priority=True),
        Binding("R", "dispatch", "Dispatch", show=True, priority=True),
        Binding("c", "cancel", "Cancel running", show=True, priority=True),
        Binding("r", "refresh", "Refresh", show=True, priority=True),
        Binding("q", "quit_app", "Quit", show=True, priority=True),
    ]

    filter_text: reactive[str] = reactive("")
    dry_run: reactive[bool] = reactive(False)
    enforce_prereg: reactive[bool] = reactive(False)

    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        self.status_box = Static("", id="top")
        yield self.status_box
        with Horizontal(id="body"):
            with Vertical(id="list_pane"):
                yield Static("Sweep configs (conf/sweep/)", classes="section_title")
                self.input = Input(placeholder="filter…", classes="hidden")
                yield self.input
                self.table = DataTable(cursor_type="row", zebra_stripes=True)
                yield self.table
            with Vertical(id="preview_pane"):
                yield Static("Preview", classes="section_title")
                self.preview = Static("")
                yield self.preview
        yield Footer()

    def on_mount(self) -> None:
        self.title = "sweep"
        self.sub_title = "lab sweep dispatch"
        self.table.add_columns("Slug", "Suite", "Models", "Seeds", "Conc")
        self._reload_configs()
        self._refresh_status()
        self.set_interval(STATUS_REFRESH_S, self._refresh_status)
        if self.configs:
            self._show_preview(self.configs[0])

    def _reload_configs(self) -> None:
        self.all_configs = list_configs()
        items = self.all_configs
        if self.filter_text:
            q = self.filter_text.lower()
            items = [
                c
                for c in items
                if q in c.slug.lower()
                or q in c.path.stem.lower()
                or q in c.suite.lower()
                or any(q in m.lower() for m in c.models)
            ]
        self.configs = items
        cur = self.table.cursor_row
        self.table.clear()
        for c in items:
            self.table.add_row(
                Text(c.slug, style="bold cyan"),
                Text(c.suite or "—", style="dim"),
                Text(
                    ", ".join(c.models[:3]) + (" …" if len(c.models) > 3 else ""), style="magenta"
                ),
                Text(str(len(c.seeds)) if c.seeds else "—", style="dim"),
                Text(str(c.max_concurrency), style="dim"),
                key=str(c.path),
            )
        if cur is not None and cur < self.table.row_count:
            self.table.move_cursor(row=cur)
        self.sub_title = f"{len(items)} configs"

    def _show_preview(self, cfg: SweepConfig) -> None:
        try:
            text = cfg.path.read_text()
        except OSError as e:
            self.preview.update(Text(f"read failed: {e}", style="red"))
            return
        # cap preview length
        if len(text) > 6000:
            text = text[:6000] + "\n… (truncated)"
        self.preview.update(
            Syntax(text, "yaml", theme="ansi_dark", line_numbers=True, word_wrap=False)
        )

    def _refresh_status(self) -> None:
        st: SweepStatus = get_status()
        t = Text()
        if st.running:
            t.append("Running sweeps:\n", style="bold yellow")
            for r in st.running:
                t.append(f"  • {r.slug}  (pid {r.pid})\n", style="yellow")
        else:
            t.append("No sweeps running\n", style="dim")
        if st.gpu_lease:
            t.append(f"GPU lease: {st.gpu_lease[:160]}\n", style="cyan")
        t.append(
            f"\ndry-run={'ON' if self.dry_run else 'off'}    "
            f"enforce-pre-reg={'ON' if self.enforce_prereg else 'off'}",
            style="dim",
        )
        self.status_box.update(t)

    def _current(self) -> SweepConfig | None:
        row = self.table.cursor_row
        if row is None or row >= len(self.configs):
            return None
        return self.configs[row]

    # events

    def on_data_table_row_highlighted(self, event: DataTable.RowHighlighted) -> None:
        cfg = self._current()
        if cfg:
            self._show_preview(cfg)

    def on_input_submitted(self, event: Input.Submitted) -> None:
        self.filter_text = event.value.strip()
        self.input.add_class("hidden")
        self.table.focus()
        self._reload_configs()

    # actions

    def action_filter(self) -> None:
        self.input.value = self.filter_text
        self.input.remove_class("hidden")
        self.input.focus()

    def action_clear_filter(self) -> None:
        if self.filter_text:
            self.filter_text = ""
            self.input.value = ""
            self.input.add_class("hidden")
            self.table.focus()
            self._reload_configs()

    def action_toggle_dry(self) -> None:
        self.dry_run = not self.dry_run
        self._refresh_status()

    def action_toggle_prereg(self) -> None:
        self.enforce_prereg = not self.enforce_prereg
        self._refresh_status()

    def action_dispatch(self) -> None:
        cfg = self._current()
        if not cfg:
            return

        def _on(result):
            if not result:
                return
            ok, dry, prereg = result
            if not ok:
                return
            success, msg = dispatch(cfg, dry_run=dry, enforce_pre_reg=prereg)
            self.notify(msg, severity="information" if success else "error")
            self._refresh_status()

        self.push_screen(ConfirmDispatchScreen(cfg, self.dry_run, self.enforce_prereg), _on)

    def action_cancel(self) -> None:
        ok, msg = cancel_running()
        self.notify(msg, severity="information" if ok else "error")
        self._refresh_status()

    def action_refresh(self) -> None:
        self._reload_configs()
        self._refresh_status()

    def action_quit_app(self) -> None:
        self.app.exit()


def main(argv: list[str] | None = None) -> int:
    argv = argv if argv is not None else sys.argv[1:]
    if argv and argv[0] in ("--help", "-h"):
        print("sweep — TUI for browsing + dispatching lab sweeps")
        print(
            "Keys: /=filter  d=toggle dry-run  p=toggle pre-reg  R=dispatch  c=cancel  r=refresh  q=quit"
        )
        return 0
    if argv and argv[0] == "--check":
        cs = list_configs()
        st = get_status()
        print(f"configs: {len(cs)}")
        for c in cs[:5]:
            print(
                f"  {c.slug:35} suite={c.suite or '—'}  models={len(c.models)} seeds={len(c.seeds)}"
            )
        print(f"\nrunning: {len(st.running)}")
        for r in st.running:
            print(f"  {r.slug} pid={r.pid}")
        if st.gpu_lease:
            print(f"gpu lease: {st.gpu_lease[:120]}")
        return 0
    SweepApp().run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
