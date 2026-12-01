"""today TUI — compose the daily log with live suggestion sidebar."""

from __future__ import annotations

import sys
from datetime import date

from rich.text import Text
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.reactive import reactive
from textual.widgets import (
    DataTable,
    Footer,
    Header,
    Static,
    TabbedContent,
    TabPane,
    TextArea,
)

from today.log import SECTIONS, LogFile, load, save
from today.suggestions import Suggestion, SuggestionBundle, collect

SECTION_LABELS = list(SECTIONS)


class TodayApp(App):
    CSS = """
    Screen { layout: vertical; }
    #body { height: 1fr; }
    #editor { width: 60%; border-right: solid $accent; }
    #side   { width: 40%; padding: 0 1; }
    .section_title { color: $accent; text-style: bold; padding: 0 1; height: 1; }
    .subtitle { color: $secondary; padding: 0 1; }
    TextArea { height: 1fr; }
    DataTable { height: 1fr; }
    .save-status { padding: 0 1; color: $secondary; height: 1; }
    """

    BINDINGS = [
        Binding("ctrl+s", "save", "Save", show=True, priority=True),
        Binding("ctrl+r", "refresh_suggestions", "Refresh", show=True, priority=True),
        Binding("ctrl+n", "next_section", "Next section", show=True, priority=True),
        Binding("ctrl+p", "prev_section", "Prev section", show=True, priority=True),
        Binding("ctrl+i", "insert_selected", "Insert →", show=True, priority=True),
        Binding("ctrl+q", "quit_app", "Quit", show=True, priority=True),
    ]

    dirty: reactive[bool] = reactive(False)
    active_section: reactive[int] = reactive(0)

    def __init__(self, target_date: date | None = None) -> None:
        super().__init__()
        self.target_date = target_date or date.today()
        self.log_file: LogFile = load(self.target_date)
        self.suggestions: SuggestionBundle = SuggestionBundle()

    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        with Horizontal(id="body"):
            with Vertical(id="editor"):
                yield Static(self._editor_title(), id="editor_title", classes="section_title")
                self.tabs = TabbedContent()
                with self.tabs:
                    self.text_areas: dict[str, TextArea] = {}
                    for s in SECTIONS:
                        with TabPane(s, id=f"pane-{s.replace(' ', '_')}"):
                            ta = TextArea.code_editor(
                                self.log_file.sections.get(s, ""),
                                language="markdown",
                                show_line_numbers=False,
                                id=f"ta-{s.replace(' ', '_')}",
                            )
                            self.text_areas[s] = ta
                            yield ta
                yield Static("", id="save_status", classes="save-status")
            with Vertical(id="side"):
                yield Static("Suggestions (Ctrl+I to insert)", classes="section_title")
                self.tabs_side = TabbedContent()
                with self.tabs_side:
                    with TabPane("Commits", id="t-commits"):
                        self.commits_table = DataTable(cursor_type="row", zebra_stripes=True)
                        yield self.commits_table
                    with TabPane("MLflow", id="t-runs"):
                        self.runs_table = DataTable(cursor_type="row", zebra_stripes=True)
                        yield self.runs_table
                    with TabPane("Touched", id="t-touched"):
                        self.touched_table = DataTable(cursor_type="row", zebra_stripes=True)
                        yield self.touched_table
        yield Footer()

    def _editor_title(self) -> Text:
        t = Text()
        t.append(f"Daily log — {self.target_date.isoformat()}  ", style="bold")
        t.append(("(new)" if self.log_file.is_new else f"({self.log_file.path.name})"), style="dim")
        return t

    def on_mount(self) -> None:
        self.title = "today"
        self.sub_title = self.target_date.isoformat()
        self.commits_table.add_columns("SHA", "Subject")
        self.runs_table.add_columns("Experiment", "Run", "Status")
        self.touched_table.add_columns("Kind", "Slug", "File")
        self._refresh_suggestions()
        self._update_save_status()

    # --- suggestions -------------------------------------------------

    def _refresh_suggestions(self) -> None:
        self.suggestions = collect(self.target_date)
        self._populate_table(
            self.commits_table, self.suggestions.commits, lambda s: _split_commit(s.text)
        )
        self._populate_table(
            self.runs_table,
            self.suggestions.runs,
            lambda s: _split_run(s.text),
        )
        self._populate_table(
            self.touched_table,
            self.suggestions.touched,
            lambda s: _split_touched(s.text),
        )
        self.sub_title = (
            f"{self.target_date.isoformat()}  "
            f"commits={len(self.suggestions.commits)}  "
            f"runs={len(self.suggestions.runs)}  "
            f"touched={len(self.suggestions.touched)}"
        )

    def _populate_table(self, table: DataTable, items: list[Suggestion], split_fn) -> None:
        table.clear()
        if not items:
            for _ in table.columns:
                pass
            # add a placeholder
            n_cols = len(table.columns)
            placeholder = [Text("(none today)", style="dim")] + [
                Text("") for _ in range(n_cols - 1)
            ]
            table.add_row(*placeholder)
            return
        for i, item in enumerate(items):
            cells = split_fn(item)
            table.add_row(*cells, key=str(i))

    # --- editor / actions ------------------------------------------

    def on_tabbed_content_tab_activated(self, event: TabbedContent.TabActivated) -> None:
        # Track which editor tab is active
        if event.tabbed_content is self.tabs:
            for i, s in enumerate(SECTIONS):
                if event.pane.id == f"pane-{s.replace(' ', '_')}":
                    self.active_section = i
                    break

    def on_text_area_changed(self, event: TextArea.Changed) -> None:
        if event.text_area in self.text_areas.values():
            self.dirty = True
            self._update_save_status()

    def _update_save_status(self) -> None:
        st = self.query_one("#save_status", Static)
        if self.dirty:
            st.update(Text("● unsaved (Ctrl+S to save)", style="bold yellow"))
        elif self.log_file.is_new:
            st.update(Text("○ new file — saved on first Ctrl+S", style="dim"))
        else:
            st.update(Text("● saved", style="green"))

    def _current_section(self) -> str:
        return SECTIONS[self.active_section]

    def action_next_section(self) -> None:
        n = (self.active_section + 1) % len(SECTIONS)
        self.tabs.active = f"pane-{SECTIONS[n].replace(' ', '_')}"

    def action_prev_section(self) -> None:
        n = (self.active_section - 1) % len(SECTIONS)
        self.tabs.active = f"pane-{SECTIONS[n].replace(' ', '_')}"

    def action_save(self) -> None:
        for s, ta in self.text_areas.items():
            self.log_file.sections[s] = ta.text
        try:
            save(self.log_file, today=self.target_date)
            self.dirty = False
            self.notify(f"saved {self.log_file.path}")
        except OSError as e:
            self.notify(f"save failed: {e}", severity="error")
        self._update_save_status()

    def action_refresh_suggestions(self) -> None:
        self._refresh_suggestions()
        self.notify("suggestions refreshed")

    def action_insert_selected(self) -> None:
        # Look at the active side tab table
        active_pane = self.tabs_side.active
        if active_pane == "t-commits":
            table = self.commits_table
            items = self.suggestions.commits
        elif active_pane == "t-runs":
            table = self.runs_table
            items = self.suggestions.runs
        else:
            table = self.touched_table
            items = self.suggestions.touched
        row = table.cursor_row
        if row is None or row >= len(items):
            self.notify("no suggestion selected", severity="warning")
            return
        bullet = items[row].bullet
        section = self._current_section()
        ta = self.text_areas[section]
        cur = ta.text.rstrip()
        new = (cur + "\n" + bullet) if cur else bullet
        ta.load_text(new)
        self.dirty = True
        self._update_save_status()
        self.notify(f"inserted into '{section}'")

    def action_quit_app(self) -> None:
        if self.dirty:
            self.notify(
                "unsaved changes! Ctrl+S to save, Ctrl+Q again to discard", severity="warning"
            )
            self.dirty = False  # second press exits
            return
        self.app.exit()


def _split_commit(text: str) -> list[Text]:
    parts = text.split("  ", 1)
    sha = parts[0]
    subject = parts[1] if len(parts) > 1 else ""
    return [Text(sha, style="cyan"), Text(subject)]


def _split_run(text: str) -> list[Text]:
    parts = text.split("  ")
    return [
        Text(parts[0] if parts else "", style="bold"),
        Text(parts[1] if len(parts) > 1 else "", style="dim"),
        Text(" ".join(parts[2:]) if len(parts) > 2 else ""),
    ]


def _split_touched(text: str) -> list[Text]:
    parts = text.split("  ")
    return [
        Text(parts[0] if parts else "", style="magenta"),
        Text(parts[1] if len(parts) > 1 else "", style="bold"),
        Text(" ".join(parts[2:]) if len(parts) > 2 else "", style="dim"),
    ]


def main(argv: list[str] | None = None) -> int:
    argv = argv if argv is not None else sys.argv[1:]
    target = date.today()
    if argv and argv[0] in ("--help", "-h"):
        print("today — TUI daily log composer")
        print("  Args: optional YYYY-MM-DD to edit a different day")
        print(
            "Keys: Ctrl+S=save  Ctrl+I=insert suggestion  Ctrl+N/P=next/prev section  Ctrl+R=refresh  Ctrl+Q=quit"
        )
        return 0
    if argv and argv[0] == "--check":
        log = load(target)
        sug = collect(target)
        print(f"date={target.isoformat()}  log_path={log.path}  is_new={log.is_new}")
        print(
            f"sections present: {sum(1 for s in SECTIONS if log.sections.get(s))}/{len(SECTIONS)}"
        )
        print(
            f"suggestions: commits={len(sug.commits)} mlflow_runs={len(sug.runs)} touched={len(sug.touched)}"
        )
        for s in sug.commits[:3]:
            print(f"  commit: {s.text}")
        for s in sug.runs[:3]:
            print(f"  run:    {s.text}")
        for s in sug.touched[:3]:
            print(f"  touch:  {s.text}")
        return 0
    if argv:
        try:
            target = date.fromisoformat(argv[0])
        except ValueError:
            print(f"bad date: {argv[0]}", file=sys.stderr)
            return 2
    TodayApp(target_date=target).run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
