"""models TUI — browse + manage the lab model registry."""

from __future__ import annotations

import sys
from typing import cast

from rich.text import Text
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.reactive import reactive
from textual.screen import ModalScreen
from textual.widgets import Button, DataTable, Footer, Header, Input, Static

from lab_models.data import (
    Model,
    Source,
    collect_all,
    delete,
    pull,
    toggle_pin,
)

SOURCES: list[tuple[str, Source | None]] = [
    ("All", None),
    ("Ollama", "ollama"),
    ("llama-swap", "llama-swap"),
    ("HF cache", "hf-cache"),
    ("local-gguf", "local-gguf"),
    ("lab-ft", "lab-ft"),
]

SOURCE_STYLE = {
    "ollama": "cyan",
    "llama-swap": "magenta",
    "hf-cache": "yellow",
    "local-gguf": "green",
    "lab-ft": "bold red",
}


class ConfirmScreen(ModalScreen[bool]):
    DEFAULT_CSS = """
    ConfirmScreen { align: center middle; }
    #dlg { padding: 1 2; border: round $error; background: $panel; width: 60; }
    """

    def __init__(self, message: str) -> None:
        super().__init__()
        self.message = message

    def compose(self) -> ComposeResult:
        with Vertical(id="dlg"):
            yield Static(self.message)
            with Horizontal():
                yield Button("Delete", id="yes", variant="error")
                yield Button("Cancel", id="no", variant="primary")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        self.dismiss(event.button.id == "yes")


class PullScreen(ModalScreen[str | None]):
    DEFAULT_CSS = """
    PullScreen { align: center middle; }
    #dlg { padding: 1 2; border: round $accent; background: $panel; width: 70; }
    """

    def compose(self) -> ComposeResult:
        with Vertical(id="dlg"):
            yield Static("Ollama pull — model:tag (e.g. qwen3:4b)")
            self.input = Input(placeholder="model:tag")
            yield self.input
            with Horizontal():
                yield Button("Pull", id="ok", variant="primary")
                yield Button("Cancel", id="cancel")

    def on_mount(self) -> None:
        self.input.focus()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "ok":
            self.dismiss(self.input.value.strip() or None)
        else:
            self.dismiss(None)

    def on_input_submitted(self, event: Input.Submitted) -> None:
        self.dismiss(event.value.strip() or None)


class ModelsApp(App):
    CSS = """
    Screen { layout: vertical; }
    .source-bar { height: 1; padding: 0 1; background: $boost; }
    #body { height: 1fr; }
    Input.hidden { display: none; }
    DataTable { height: 1fr; }
    """

    BINDINGS = [
        Binding("1", "src('all')", "All", show=True, priority=True),
        Binding("2", "src('ollama')", "Ollama", show=True, priority=True),
        Binding("3", "src('llama-swap')", "llama-swap", show=True, priority=True),
        Binding("4", "src('hf-cache')", "HF", show=True, priority=True),
        Binding("5", "src('local-gguf')", "gguf", show=True, priority=True),
        Binding("6", "src('lab-ft')", "ft", show=True, priority=True),
        Binding("slash", "filter", "Filter", show=True, key_display="/", priority=True),
        Binding("escape", "clear_filter", "Clear filter", show=False),
        Binding("p", "pin", "Pin", show=True, priority=True),
        Binding("P", "pull", "Pull (ollama)", show=True, priority=True),
        Binding("d", "delete", "Delete", show=True, priority=True),
        Binding("r", "refresh", "Refresh", show=True, priority=True),
        Binding("q", "quit", "Quit", show=True, priority=True),
        Binding("ctrl+c", "quit", "Quit", show=False),
    ]

    source_filter: reactive[Source | None] = reactive(None)
    filter_text: reactive[str] = reactive("")
    items: reactive[list[Model]] = reactive(list, layout=True)

    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        yield Static(self._bar(), id="bar", classes="source-bar")
        with Vertical(id="body"):
            self.input = Input(placeholder="filter…", classes="hidden")
            yield self.input
            self.table = DataTable(cursor_type="row", zebra_stripes=True)
            yield self.table
        yield Footer()

    def on_mount(self) -> None:
        self.title = "models"
        self.sub_title = "lab model registry"
        self.table.add_columns(
            "Source", "Name", "Size", "Quant", "Family / Notes", "Modified", "Pin"
        )
        self._reload()

    def _bar(self) -> Text:
        t = Text()
        for i, (label, src) in enumerate(SOURCES, start=1):
            sep = "  " if i > 1 else ""
            chosen = (self.source_filter == src) or (self.source_filter is None and src is None)
            t.append(f"{sep}[{i}] {label}", style="bold reverse" if chosen else "dim")
        t.append("    /=filter  p=pin  P=pull  d=delete  r=refresh  q=quit", style="dim")
        return t

    def _reload(self) -> None:
        all_items = collect_all()
        if self.source_filter is not None:
            all_items = [m for m in all_items if m.source == self.source_filter]
        if self.filter_text:
            q = self.filter_text.lower()
            all_items = [
                m
                for m in all_items
                if q in m.name.lower() or q in m.family.lower() or q in m.quant.lower()
            ]
        self.items = all_items
        self._populate()
        self.query_one("#bar", Static).update(self._bar())
        self.sub_title = f"{len(self.items)} models"

    def _populate(self) -> None:
        cur = self.table.cursor_row
        self.table.clear()
        for i, m in enumerate(self.items):
            src_style = SOURCE_STYLE.get(m.source, "white")
            size_str = f"{m.size_gib:6.2f} GiB" if m.size_bytes else "—"
            size_style = "yellow" if m.size_gib > 10 else "white"
            name_style = "bold yellow" if m.pinned else "bold"
            self.table.add_row(
                Text(m.source, style=src_style),
                Text(m.name, style=name_style),
                Text(size_str, style=size_style),
                Text(m.quant or "—", style="dim"),
                Text((m.family or "")[:50], style="dim"),
                Text(m.modified or "—", style="dim"),
                Text("★" if m.pinned else "·", style="yellow" if m.pinned else "dim"),
                key=f"{m.source}:{m.name}:{i}",
            )
        if cur is not None and cur < self.table.row_count:
            self.table.move_cursor(row=cur)

    def _current(self) -> Model | None:
        row = self.table.cursor_row
        if row is None or row >= len(self.items):
            return None
        return self.items[row]

    # --- actions ----------------------------------------------------

    def action_src(self, name: str) -> None:
        if name == "all":
            self.source_filter = None
        else:
            self.source_filter = cast(Source, name)
        self._reload()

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
            self._reload()

    def on_input_submitted(self, event: Input.Submitted) -> None:
        self.filter_text = event.value.strip()
        self.input.add_class("hidden")
        self.table.focus()
        self._reload()

    def action_pin(self) -> None:
        m = self._current()
        if not m:
            return
        now_pinned = toggle_pin(m.name)
        self.notify(("★ pinned " if now_pinned else "· unpinned ") + m.name)
        self._reload()

    def action_delete(self) -> None:
        m = self._current()
        if not m:
            return
        msg = f"Delete {m.source}:{m.name}?\n"
        if m.size_bytes:
            msg += f"Size: {m.size_gib:.2f} GiB\n"
        if m.path:
            msg += f"Path: {m.path}"

        def _on(result: bool | None) -> None:
            if result:
                ok, info = delete(m)
                self.notify(info, severity="information" if ok else "error")
                self._reload()

        self.push_screen(ConfirmScreen(msg), _on)

    def action_pull(self) -> None:
        def _on(name: str | None) -> None:
            if not name:
                return
            self.notify(f"pulling {name} (may take minutes)…")
            ok, info = pull(name)
            self.notify(info, severity="information" if ok else "error")
            self._reload()

        self.push_screen(PullScreen(), _on)

    def action_refresh(self) -> None:
        self._reload()


def main(argv: list[str] | None = None) -> int:
    argv = argv if argv is not None else sys.argv[1:]
    if argv and argv[0] in ("--help", "-h"):
        print("models — TUI for the lab model registry")
        print(
            "Keys: 1-6 source filter  /=filter  p=pin  P=pull (ollama)  d=delete  r=refresh  q=quit"
        )
        return 0
    if argv and argv[0] == "--check":
        items = collect_all()
        by_src: dict[str, int] = {}
        total_gib = 0.0
        for m in items:
            by_src[m.source] = by_src.get(m.source, 0) + 1
            total_gib += m.size_gib
        print(f"total models: {len(items)}  total size: {total_gib:.1f} GiB")
        for src, n in sorted(by_src.items()):
            print(f"  {src:12} {n}")
        print("\ntop 5 by size:")
        for m in items[:5]:
            print(f"  {m.source:10} {m.name:40} {m.size_gib:6.2f} GiB  {m.quant}")
        return 0
    ModelsApp().run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
