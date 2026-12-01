"""expctl TUI — browse experiments, findings, ADRs."""

from __future__ import annotations

import os
import subprocess
import sys
from typing import cast

from rich.markdown import Markdown
from rich.text import Text
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.reactive import reactive
from textual.widgets import DataTable, Footer, Header, Input, Static

from expctl.data import Item, Kind, latest_log, list_items, read_markdown, status_color

CATEGORIES: list[tuple[Kind, str]] = [
    ("exp", "Experiments"),
    ("finding", "Findings"),
    ("adr", "ADRs"),
]


class Preview(Static):
    """Right-pane markdown preview."""

    def render_markdown(self, md: str) -> None:
        self.update(Markdown(md))


class ExpctlApp(App):
    CSS = """
    Screen { layout: vertical; }
    #body { height: 1fr; }
    #left { width: 64; min-width: 48; border-right: solid $accent; }
    #right { padding: 0 1; }
    DataTable { height: 1fr; }
    Input.hidden { display: none; }
    .category-bar { height: 1; padding: 0 1; background: $boost; }
    """

    BINDINGS = [
        Binding("1", "switch('exp')", "Experiments", show=True, priority=True),
        Binding("2", "switch('finding')", "Findings", show=True, priority=True),
        Binding("3", "switch('adr')", "ADRs", show=True, priority=True),
        Binding("slash", "filter", "Filter", show=True, key_display="/", priority=True),
        Binding("escape", "clear_filter", "Clear filter", show=False),
        Binding("e", "edit", "Edit", show=True, priority=True),
        Binding("l", "open_log", "Daily log", show=True, priority=True),
        Binding("r", "refresh", "Refresh", show=True, priority=True),
        Binding("q", "quit", "Quit", show=True, priority=True),
        Binding("ctrl+c", "quit", "Quit", show=False),
    ]

    kind: reactive[Kind] = reactive(cast(Kind, "exp"))
    filter_text: reactive[str] = reactive("")
    items: reactive[list[Item]] = reactive(list, layout=True)
    selected_slug: reactive[str | None] = reactive(None)

    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        yield Static(self._cat_bar(), id="cats", classes="category-bar")
        with Horizontal(id="body"):
            with Vertical(id="left"):
                self.input = Input(placeholder="filter…", classes="hidden")
                yield self.input
                self.table: DataTable = DataTable(cursor_type="row", zebra_stripes=True)
                yield self.table
            with Vertical(id="right"):
                self.preview = Preview(id="preview")
                yield self.preview
        yield Footer()

    def on_mount(self) -> None:
        self.title = "expctl"
        self.sub_title = "lab experiments / findings / ADRs"
        self._reload()

    # --- helpers -----------------------------------------------------

    def _cat_bar(self) -> Text:
        t = Text()
        for i, (k, label) in enumerate(CATEGORIES):
            sep = "  " if i else ""
            if k == self.kind:
                t.append(f"{sep}[{i + 1}] {label}", style="bold reverse")
            else:
                t.append(f"{sep} {i + 1}  {label}", style="dim")
        t.append("    /=filter  e=edit  l=log  r=refresh  q=quit", style="dim")
        return t

    def _reload(self) -> None:
        all_items = list_items(self.kind)
        if self.filter_text:
            q = self.filter_text.lower()
            all_items = [
                i
                for i in all_items
                if q in i.slug.lower()
                or q in i.title.lower()
                or any(q in t.lower() for t in i.tags)
            ]
        self.items = all_items
        self._populate_table()
        self.query_one("#cats", Static).update(self._cat_bar())

    def _populate_table(self) -> None:
        self.table.clear(columns=True)
        if self.kind == "exp":
            self.table.add_columns("Slug", "Status", "Pre-reg", "Title")
        elif self.kind == "finding":
            self.table.add_columns("Slug", "Imp", "Tags", "Title")
        else:
            self.table.add_columns("Slug", "Status", "Updated", "Title")

        for item in self.items:
            colour = status_color(item)
            slug_t = Text(item.slug, style=f"bold {colour}")
            title_t = Text(item.title)
            row_key = str(item.path)
            if item.kind == "exp":
                preg = "✓" if item.pre_registered else "·"
                preg_t = Text(preg, style="green" if item.pre_registered else "dim")
                status_t = Text(item.status or "—", style=colour)
                self.table.add_row(slug_t, status_t, preg_t, title_t, key=row_key)
            elif item.kind == "finding":
                imp_style = "bold magenta" if item.importance >= 7 else "dim"
                imp_t = Text(str(item.importance) if item.importance else "—", style=imp_style)
                tags_t = Text(", ".join(item.tags[:3]), style="cyan")
                self.table.add_row(slug_t, imp_t, tags_t, title_t, key=row_key)
            else:
                status_t = Text(item.status or "—", style=colour)
                upd_t = Text(item.last_updated or "—", style="dim")
                self.table.add_row(slug_t, status_t, upd_t, title_t, key=row_key)

        if self.items:
            self.table.move_cursor(row=0)
            self._update_preview(self.items[0])

    def _update_preview(self, item: Item) -> None:
        self.selected_slug = item.slug
        md = read_markdown(item)
        self.preview.render_markdown(md)
        rel = (
            item.path.relative_to("/data/lab/code")
            if str(item.path).startswith("/data/lab/code/")
            else item.path
        )
        self.sub_title = f"{item.slug}  ·  {rel}"

    def _current_item(self) -> Item | None:
        row = self.table.cursor_row
        if row is None or row >= len(self.items):
            return None
        return self.items[row]

    # --- events / actions --------------------------------------------

    def on_data_table_row_highlighted(self, event: DataTable.RowHighlighted) -> None:
        item = self._current_item()
        if item:
            self._update_preview(item)

    def on_input_submitted(self, event: Input.Submitted) -> None:
        self.filter_text = event.value.strip()
        self.input.add_class("hidden")
        self.table.focus()
        self._reload()

    def action_switch(self, kind: str) -> None:
        if kind in ("exp", "finding", "adr"):
            self.kind = cast(Kind, kind)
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

    def action_edit(self) -> None:
        item = self._current_item()
        if not item:
            return
        editor = os.environ.get("VISUAL") or os.environ.get("EDITOR") or "vi"
        with self.suspend():
            try:
                subprocess.run([editor, str(item.path)], check=False)
            except FileNotFoundError:
                self.notify(f"editor not found: {editor}", severity="error")
        self._reload()

    def action_open_log(self) -> None:
        p = latest_log()
        if not p:
            self.notify("no daily log found", severity="warning")
            return
        editor = os.environ.get("VISUAL") or os.environ.get("EDITOR") or "vi"
        with self.suspend():
            try:
                subprocess.run([editor, str(p)], check=False)
            except FileNotFoundError:
                self.notify(f"editor not found: {editor}", severity="error")

    def action_refresh(self) -> None:
        self._reload()


def main(argv: list[str] | None = None) -> int:
    argv = argv if argv is not None else sys.argv[1:]
    if argv and argv[0] in ("--help", "-h"):
        print("expctl — TUI for lab experiments, findings, ADRs")
        print("Keys: 1/2/3 switch  /=filter  e=edit  l=daily-log  r=refresh  q=quit")
        return 0
    if argv and argv[0] == "--check":
        from expctl import data

        exp = data.list_items("exp")
        find = data.list_items("finding")
        adr = data.list_items("adr")
        print(f"exp={len(exp)} finding={len(find)} adr={len(adr)}")
        for kind, items in [("exp", exp[:3]), ("finding", find[:3]), ("adr", adr[:3])]:
            for it in items:
                print(f"  {kind:8} {it.slug:12} {it.status:12} {it.title[:60]}")
        return 0
    ExpctlApp().run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
