"""docs TUI — doc graph browser + verify/touch actions."""

from __future__ import annotations

import sys
from typing import cast

from rich.text import Text
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.reactive import reactive
from textual.screen import Screen
from textual.widgets import DataTable, Footer, Header, Input, Static

from lab_docs.data import (
    GAP_DAYS,
    Doc,
    View,
    edit,
    get_incoming_deps,
    get_outgoing_deps,
    list_docs,
    parse_errors,
    status_color,
    summary_counts,
    touch,
    verify,
)

VIEWS: list[tuple[str, View]] = [
    ("All", "all"),
    ("Orphans", "orphans"),
    ("Gap (>30d)", "gap"),
    ("Lint errors", "errors"),
]


class LinksScreen(Screen):
    BINDINGS = [
        Binding("escape", "back", "Back", show=True, priority=True),
        Binding("q", "quit_app", "Quit", show=True, priority=True),
    ]

    def __init__(self, doc: Doc) -> None:
        super().__init__()
        self.doc = doc

    def compose(self) -> ComposeResult:
        yield Header()
        yield Static(self._title(), classes="section_title")
        with Horizontal():
            with Vertical(id="out_pane"):
                yield Static("Outgoing (depends_on)", classes="subtitle")
                self.out_table = DataTable(cursor_type="row", zebra_stripes=True)
                yield self.out_table
            with Vertical(id="in_pane"):
                yield Static("Incoming (referrers)", classes="subtitle")
                self.in_table = DataTable(cursor_type="row", zebra_stripes=True)
                yield self.in_table
        yield Footer()

    def _title(self) -> Text:
        t = Text()
        t.append(f"Links — {self.doc.doc_id}", style="bold")
        t.append(f"  ({self.doc.zone}/{self.doc.kind})", style="dim")
        return t

    def on_mount(self) -> None:
        self.out_table.add_columns("Kind", "Target")
        self.in_table.add_columns("From", "Kind")
        for link in get_outgoing_deps(self.doc.doc_id):
            self.out_table.add_row(
                Text(link.dep_kind, style="dim"),
                Text(link.dep_target, style="cyan"),
            )
        for link in get_incoming_deps(self.doc.doc_id):
            self.in_table.add_row(
                Text(link.doc_id, style="cyan"),
                Text(link.dep_kind, style="dim"),
            )
        if not self.out_table.row_count:
            self.out_table.add_row(Text(""), Text("(none)", style="dim"))
        if not self.in_table.row_count:
            self.in_table.add_row(Text(""), Text("(none)", style="dim"))

    def action_back(self) -> None:
        self.app.pop_screen()

    def action_quit_app(self) -> None:
        self.app.exit()


class DocsScreen(Screen):
    BINDINGS = [
        Binding("1", "view('all')", "All", show=True, priority=True),
        Binding("2", "view('orphans')", "Orphans", show=True, priority=True),
        Binding("3", "view('gap')", "Gap", show=True, priority=True),
        Binding("4", "view('errors')", "Lint", show=True, priority=True),
        Binding("slash", "filter", "Filter", show=True, key_display="/", priority=True),
        Binding("escape", "clear_filter", "Clear filter", show=False),
        Binding("v", "verify", "Verify", show=True, priority=True),
        Binding("t", "touch", "Touch", show=True, priority=True),
        Binding("e", "edit", "Edit", show=True, priority=True),
        Binding("l", "links", "Links", show=True, priority=True),
        Binding("r", "refresh", "Refresh", show=True, priority=True),
        Binding("q", "quit_app", "Quit", show=True, priority=True),
    ]

    view: reactive[View] = reactive(cast(View, "all"))
    filter_text: reactive[str] = reactive("")
    counts: reactive[dict[str, int]] = reactive(dict)

    def compose(self) -> ComposeResult:
        yield Header()
        yield Static(self._bar(), id="bar", classes="section_title")
        self.input = Input(placeholder="filter…", classes="hidden")
        yield self.input
        self.table = DataTable(cursor_type="row", zebra_stripes=True)
        yield self.table
        yield Footer()

    def _bar(self) -> Text:
        t = Text()
        c = self.counts or {}
        for i, (label, v) in enumerate(VIEWS, start=1):
            chosen = v == self.view
            count = c.get(v if v != "all" else "total", 0)
            label_with_count = f"{label} ({count})"
            sep = "  " if i > 1 else ""
            t.append(
                f"{sep}[{i}] {label_with_count}",
                style="bold reverse" if chosen else "dim",
            )
        t.append("    /=filter  v=verify  t=touch  e=edit  l=links  r=refresh", style="dim")
        return t

    def on_mount(self) -> None:
        self.table.add_columns(
            "Doc ID", "Zone", "Kind", "Status", "Title", "Verified", "Updated", "In/Out"
        )
        self._reload()

    def _reload(self) -> None:
        self.counts = summary_counts()
        all_docs = list_docs()
        if self.view == "orphans":
            items = [d for d in all_docs if d.is_orphan]
        elif self.view == "gap":
            items = [d for d in all_docs if d.is_gap]
        elif self.view == "errors":
            errs = {p for p, _, _ in parse_errors()}
            items = [d for d in all_docs if d.path in errs]
            # also include any pure-parse-error paths not in docs (rare)
        else:
            items = list(all_docs)
        if self.filter_text:
            q = self.filter_text.lower()
            items = [
                d
                for d in items
                if q in d.doc_id.lower()
                or q in d.title.lower()
                or q in d.zone.lower()
                or q in d.kind.lower()
                or any(q in t.lower() for t in d.tags)
            ]
        self.docs = items
        cur = self.table.cursor_row
        self.table.clear()
        for d in items:
            verif_style = "green" if d.last_verified and not d.is_gap else "yellow"
            verif_text = d.last_verified or "—"
            days = d.days_since_verify
            if days is not None and days > GAP_DAYS:
                verif_text = f"{d.last_verified} ({days}d)"
                verif_style = "red"
            self.table.add_row(
                Text(d.doc_id, style="bold cyan"),
                Text(d.zone, style="dim"),
                Text(d.kind, style="magenta"),
                Text(d.status, style=status_color(d.status)),
                Text((d.title or "")[:60]),
                Text(verif_text, style=verif_style),
                Text(d.last_updated or "—", style="dim"),
                Text(f"{d.n_deps_in}/{d.n_deps_out}", style="dim"),
                key=d.doc_id,
            )
        if cur is not None and cur < self.table.row_count:
            self.table.move_cursor(row=cur)
        self.query_one("#bar", Static).update(self._bar())
        self.app.sub_title = f"{len(items)} of {self.counts.get('total', 0)} docs"

    def _current(self) -> Doc | None:
        row = self.table.cursor_row
        if row is None or row >= len(self.docs):
            return None
        return self.docs[row]

    # actions

    def action_view(self, name: str) -> None:
        if name in ("all", "orphans", "gap", "errors"):
            self.view = cast(View, name)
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

    def action_verify(self) -> None:
        d = self._current()
        if not d:
            return
        ok, msg = verify(d.doc_id)
        self.app.notify(msg, severity="information" if ok else "error")
        self._reload()

    def action_touch(self) -> None:
        d = self._current()
        if not d:
            return
        ok, msg = touch(d.doc_id)
        self.app.notify(msg, severity="information" if ok else "error")
        self._reload()

    def action_edit(self) -> None:
        d = self._current()
        if not d:
            return
        with self.app.suspend():
            ok, msg = edit(d)
        if not ok:
            self.app.notify(msg, severity="error")
        self._reload()

    def action_links(self) -> None:
        d = self._current()
        if not d:
            return
        self.app.push_screen(LinksScreen(d))

    def action_refresh(self) -> None:
        self._reload()

    def action_quit_app(self) -> None:
        self.app.exit()


class DocsApp(App):
    CSS = """
    Screen { layout: vertical; }
    .section_title { color: $accent; text-style: bold; padding: 0 1; }
    .subtitle { color: $secondary; padding: 0 1; }
    #out_pane, #in_pane { width: 1fr; border-right: solid $accent; padding: 0 1; }
    DataTable { height: 1fr; }
    Input.hidden { display: none; }
    """

    def on_mount(self) -> None:
        self.title = "docs"
        self.sub_title = "doc graph"
        self.push_screen(DocsScreen())


def main(argv: list[str] | None = None) -> int:
    argv = argv if argv is not None else sys.argv[1:]
    if argv and argv[0] in ("--help", "-h"):
        print("docs — TUI for the doc graph")
        print(
            "Keys: 1-4 view (all/orphans/gap/errors)  /=filter  "
            "v=verify  t=touch  e=edit  l=links  r=refresh  q=quit"
        )
        return 0
    if argv and argv[0] == "--check":
        c = summary_counts()
        print(
            f"docs.db: {c['total']} docs  orphans={c['orphans']}  gap={c['gap']}  errors={c['errors']}"
        )
        items = list_docs()
        print("\ntop gap docs:")
        for d in sorted(items, key=lambda x: x.days_since_verify or -1, reverse=True)[:5]:
            ds = d.days_since_verify
            print(f"  {d.doc_id:40} {d.zone:8} {d.kind:10} {ds or '—'}d")
        return 0
    DocsApp().run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
