"""paperq TUI — reading queue."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys

from rich.text import Text
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.reactive import reactive
from textual.screen import ModalScreen
from textual.widgets import Button, DataTable, Footer, Header, Input, Static

from papers.data import (
    PAPERS_DIR,
    STATUSES,
    Paper,
    cycle_status,
    list_papers,
    scaffold_paper,
    status_color,
)


class NewPaperScreen(ModalScreen[str | None]):
    DEFAULT_CSS = """
    NewPaperScreen { align: center middle; }
    #dlg { padding: 1 2; border: round $accent; background: $panel; width: 70; }
    """

    def compose(self) -> ComposeResult:
        with Vertical(id="dlg"):
            yield Static(
                "New paper — arxiv id, abs URL, or free-text title", classes="section_title"
            )
            self.input = Input(placeholder="2410.07194 or https://arxiv.org/abs/...")
            yield self.input
            with Horizontal():
                yield Button("Add", id="ok", variant="primary")
                yield Button("Cancel", id="cancel")

    def on_mount(self) -> None:
        self.input.focus()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        self.dismiss(self.input.value.strip() or None if event.button.id == "ok" else None)

    def on_input_submitted(self, event: Input.Submitted) -> None:
        self.dismiss(event.value.strip() or None)


class PapersApp(App):
    CSS = """
    Screen { layout: vertical; }
    .section_title { color: $accent; text-style: bold; padding: 0 1; }
    .status-bar { height: 1; padding: 0 1; background: $boost; }
    DataTable { height: 1fr; }
    Input.hidden { display: none; }
    """

    BINDINGS = [
        Binding("1", "filter_status('all')", "All", show=True, priority=True),
        Binding("2", "filter_status('queued')", "Queued", show=True, priority=True),
        Binding("3", "filter_status('reading')", "Reading", show=True, priority=True),
        Binding("4", "filter_status('done')", "Done", show=True, priority=True),
        Binding("slash", "filter", "Filter", show=True, key_display="/", priority=True),
        Binding("escape", "clear_filter", "Clear filter", show=False),
        Binding("n", "new", "New", show=True, priority=True),
        Binding("s", "cycle_status", "Cycle status", show=True, priority=True),
        Binding("e", "edit", "Edit", show=True, priority=True),
        Binding("o", "open_url", "Open URL", show=True, priority=True),
        Binding("r", "refresh", "Refresh", show=True, priority=True),
        Binding("q", "quit_app", "Quit", show=True, priority=True),
    ]

    status_filter: reactive[str] = reactive("all")
    filter_text: reactive[str] = reactive("")

    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        yield Static(self._bar(), id="bar", classes="status-bar")
        self.input = Input(placeholder="filter…", classes="hidden")
        yield self.input
        self.table = DataTable(cursor_type="row", zebra_stripes=True)
        yield self.table
        yield Footer()

    def on_mount(self) -> None:
        self.title = "paperq"
        self.sub_title = str(PAPERS_DIR)
        self.table.add_columns("Status", "Title", "arXiv", "Tags", "Updated")
        self._reload()

    def _bar(self) -> Text:
        labels = [("All", "all"), ("Queued", "queued"), ("Reading", "reading"), ("Done", "done")]
        t = Text()
        for i, (label, key) in enumerate(labels, start=1):
            sep = "  " if i > 1 else ""
            chosen = self.status_filter == key
            t.append(f"{sep}[{i}] {label}", style="bold reverse" if chosen else "dim")
        t.append(
            "    /=filter  n=new  s=cycle status  e=edit  o=open URL  r=refresh  q=quit",
            style="dim",
        )
        return t

    def _reload(self) -> None:
        all_items = list_papers()
        if self.status_filter != "all":
            all_items = [p for p in all_items if p.status == self.status_filter]
        if self.filter_text:
            q = self.filter_text.lower()
            all_items = [
                p
                for p in all_items
                if q in p.title.lower()
                or q in p.arxiv.lower()
                or any(q in t.lower() for t in p.tags)
            ]
        # Sort: reading first, then queued, then done, then skipped; recent first
        order = {"reading": 0, "queued": 1, "done": 2, "skipped": 3}
        all_items.sort(key=lambda p: (order.get(p.status, 9), p.last_updated), reverse=False)
        self.papers = all_items
        cur = self.table.cursor_row
        self.table.clear()
        for p in all_items:
            self.table.add_row(
                Text(p.status, style=status_color(p.status)),
                Text(p.title[:80], style="bold"),
                Text(p.arxiv or "—", style="cyan"),
                Text(", ".join(p.tags[:3]), style="magenta"),
                Text(p.last_updated or "—", style="dim"),
                key=str(p.path),
            )
        if not all_items:
            self.table.add_row(
                Text("(empty)", style="dim"),
                Text("Press 'n' to add a paper", style="dim"),
                Text(""),
                Text(""),
                Text(""),
            )
        if cur is not None and cur < self.table.row_count:
            self.table.move_cursor(row=cur)
        self.query_one("#bar", Static).update(self._bar())
        self.sub_title = f"{len(all_items)} papers in {PAPERS_DIR}"

    def _current(self) -> Paper | None:
        row = self.table.cursor_row
        if row is None or row >= len(self.papers):
            return None
        return self.papers[row]

    def on_input_submitted(self, event: Input.Submitted) -> None:
        self.filter_text = event.value.strip()
        self.input.add_class("hidden")
        self.table.focus()
        self._reload()

    # actions

    def action_filter_status(self, key: str) -> None:
        if key in ("all", *STATUSES):
            self.status_filter = key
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

    def action_new(self) -> None:
        def _on(value: str | None) -> None:
            if not value:
                return
            try:
                p = scaffold_paper(value)
                self.notify(f"created {p.path.name}")
                self._reload()
            except Exception as e:
                self.notify(f"failed: {e}", severity="error")

        self.push_screen(NewPaperScreen(), _on)

    def action_cycle_status(self) -> None:
        p = self._current()
        if not p:
            return
        new = cycle_status(p, direction=1)
        self.notify(f"{p.slug}: {new}")
        self._reload()

    def action_edit(self) -> None:
        p = self._current()
        if not p:
            return
        editor = os.environ.get("VISUAL") or os.environ.get("EDITOR") or "vi"
        with self.suspend():
            try:
                subprocess.run([editor, str(p.path)], check=False)
            except FileNotFoundError:
                self.notify(f"editor not found: {editor}", severity="error")
        self._reload()

    def action_open_url(self) -> None:
        p = self._current()
        if not p or not p.url:
            self.notify("no arxiv URL on this paper", severity="warning")
            return
        opener = "xdg-open" if shutil.which("xdg-open") else None
        if not opener:
            self.notify(f"URL: {p.url}  (no xdg-open)")
            return
        try:
            subprocess.Popen([opener, p.url], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            self.notify(f"opened {p.url}")
        except Exception as e:
            self.notify(f"open failed: {e}", severity="error")

    def action_refresh(self) -> None:
        self._reload()

    def action_quit_app(self) -> None:
        self.app.exit()


def main(argv: list[str] | None = None) -> int:
    argv = argv if argv is not None else sys.argv[1:]
    if argv and argv[0] in ("--help", "-h"):
        print("paperq — TUI reading queue for ~/lab/papers/")
        print(
            "Keys: 1-4 filter  /=text filter  n=new  s=cycle status  e=edit  o=open URL  r=refresh  q=quit"
        )
        return 0
    if argv and argv[0] == "--check":
        items = list_papers()
        print(f"papers dir: {PAPERS_DIR}  exists={PAPERS_DIR.exists()}")
        print(f"papers: {len(items)}")
        for p in items[:5]:
            print(f"  {p.status:8} {p.slug:40} arxiv={p.arxiv or '—':12} tags={p.tags}")
        return 0
    PapersApp().run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
