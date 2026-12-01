"""runs TUI — MLflow experiments + runs explorer."""

from __future__ import annotations

import shutil
import subprocess
import sys

from rich.text import Text
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.reactive import reactive
from textual.screen import Screen
from textual.widgets import DataTable, Footer, Header, Input, Static

from lab_runs.data import (
    MLFLOW_URI,
    Experiment,
    Run,
    diff_runs,
    get_run,
    list_experiments,
    list_runs,
    status_color,
)


def _copy_to_clipboard(text: str) -> bool:
    for cmd in (["wl-copy"], ["xclip", "-selection", "clipboard"], ["pbcopy"]):
        if shutil.which(cmd[0]):
            try:
                p = subprocess.run(cmd, input=text.encode(), check=True, timeout=2)
                return p.returncode == 0
            except Exception:
                continue
    return False


# ---- Experiments screen ---------------------------------------------


class ExperimentsScreen(Screen):
    BINDINGS = [
        Binding("enter", "select", "Open runs", show=True, priority=True),
        Binding("slash", "filter", "Filter", show=True, key_display="/", priority=True),
        Binding("escape", "clear_filter", "Clear filter", show=False),
        Binding("r", "refresh", "Refresh", show=True, priority=True),
        Binding("q", "quit_app", "Quit", show=True, priority=True),
    ]

    filter_text: reactive[str] = reactive("")

    def compose(self) -> ComposeResult:
        yield Header()
        yield Static(f"MLflow experiments — {MLFLOW_URI}", classes="section_title")
        self.input = Input(placeholder="filter…", classes="hidden")
        yield self.input
        self.table = DataTable(cursor_type="row", zebra_stripes=True)
        yield self.table
        yield Footer()

    def on_mount(self) -> None:
        self.table.add_columns("ID", "Slug", "Name", "Title", "Updated")
        self._reload()

    def _reload(self) -> None:
        self.all_experiments = list_experiments()
        items = self.all_experiments
        if self.filter_text:
            q = self.filter_text.lower()
            items = [
                e
                for e in items
                if q in e.name.lower() or q in e.slug.lower() or q in e.title.lower()
            ]
        self.experiments = items
        cur = self.table.cursor_row
        self.table.clear()
        for e in items:
            self.table.add_row(
                Text(e.experiment_id, style="dim"),
                Text(e.slug or "—", style="bold cyan"),
                Text(e.name, style="bold"),
                Text(e.title[:60], style="dim"),
                Text(e.last_update_iso, style="dim"),
                key=e.experiment_id,
            )
        if cur is not None and cur < self.table.row_count:
            self.table.move_cursor(row=cur)
        self.app.sub_title = f"{len(items)} experiments"

    def on_input_submitted(self, event: Input.Submitted) -> None:
        self.filter_text = event.value.strip()
        self.input.add_class("hidden")
        self.table.focus()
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

    def action_select(self) -> None:
        row = self.table.cursor_row
        if row is None or row >= len(self.experiments):
            return
        self.app.push_screen(RunsScreen(self.experiments[row]))

    def action_refresh(self) -> None:
        self._reload()

    def action_quit_app(self) -> None:
        self.app.exit()


# ---- Runs screen ----------------------------------------------------


# Per-experiment, we pick up to N metric columns to show as columns. Use union of
# metric keys; pick the most-common ones first.
def _pick_metric_columns(runs: list[Run], n: int = 5) -> list[str]:
    counts: dict[str, int] = {}
    for r in runs:
        for k in r.metrics:
            counts[k] = counts.get(k, 0) + 1
    # Prefer common keys, then by name.
    keys = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
    return [k for k, _ in keys[:n]]


class RunsScreen(Screen):
    BINDINGS = [
        Binding("enter", "show_detail", "Detail", show=True, priority=True),
        Binding("escape", "back", "Back", show=True, priority=True),
        Binding("y", "copy_id", "Copy run_id", show=True, priority=True),
        Binding("m", "mark", "Mark for diff", show=True, priority=True),
        Binding("d", "diff", "Diff", show=True, priority=True),
        Binding("r", "refresh", "Refresh", show=True, priority=True),
        Binding("q", "quit_app", "Quit", show=True, priority=True),
    ]

    def __init__(self, experiment: Experiment) -> None:
        super().__init__()
        self.experiment = experiment
        self.marked_id: str | None = None

    def compose(self) -> ComposeResult:
        yield Header()
        yield Static(self._title(), classes="section_title")
        self.table = DataTable(cursor_type="row", zebra_stripes=True)
        yield self.table
        yield Footer()

    def _title(self) -> Text:
        t = Text()
        t.append(f"Runs — {self.experiment.slug or self.experiment.name}", style="bold")
        if self.experiment.title:
            t.append(f"  ({self.experiment.title[:70]})", style="dim")
        return t

    def on_mount(self) -> None:
        self.runs: list[Run] = list_runs(self.experiment.experiment_id)
        self.metric_cols = _pick_metric_columns(self.runs, n=5)
        cols = ["Run", "Status", "Model", "Started", "Dur", *self.metric_cols, "Mark"]
        self.table.add_columns(*cols)
        for r in self.runs:
            row: list[Text] = [
                Text(r.run_id[:10], style="dim"),
                Text(r.status, style=status_color(r.status)),
                Text(r.model or "—", style="cyan"),
                Text(r.start_iso[5:16] if r.start_iso else "—", style="dim"),
                Text(f"{r.duration_s:.1f}s" if r.duration_s else "—", style="dim"),
            ]
            for k in self.metric_cols:
                v = r.metrics.get(k)
                row.append(Text(f"{v:.3f}" if v is not None else "—"))
            row.append(Text("·"))
            self.table.add_row(*row, key=r.run_id)
        self.app.sub_title = f"{len(self.runs)} runs"

    def _current(self) -> Run | None:
        row = self.table.cursor_row
        if row is None or row >= len(self.runs):
            return None
        return self.runs[row]

    def action_copy_id(self) -> None:
        r = self._current()
        if not r:
            return
        if _copy_to_clipboard(r.run_id):
            self.app.notify(f"copied: {r.run_id[:12]}…")
        else:
            self.app.notify("no clipboard tool found", severity="warning")

    def action_mark(self) -> None:
        r = self._current()
        if not r:
            return
        self.marked_id = r.run_id if self.marked_id != r.run_id else None
        # Re-mark indicator
        for i, run in enumerate(self.runs):
            mark = "✓" if run.run_id == self.marked_id else "·"
            style = "yellow" if run.run_id == self.marked_id else "dim"
            self.table.update_cell_at((i, len(self.table.columns) - 1), Text(mark, style=style))
        if self.marked_id:
            self.app.notify(f"marked {self.marked_id[:12]}… — move cursor and press d to diff")
        else:
            self.app.notify("unmarked")

    def action_diff(self) -> None:
        if not self.marked_id:
            self.app.notify("mark a run first with 'm'", severity="warning")
            return
        r = self._current()
        if not r:
            return
        if r.run_id == self.marked_id:
            self.app.notify("same run — pick a different one", severity="warning")
            return
        a = get_run(self.marked_id) or next(
            (x for x in self.runs if x.run_id == self.marked_id), None
        )
        b = r
        if not a:
            self.app.notify("could not fetch marked run", severity="error")
            return
        self.app.push_screen(DiffScreen(a, b))

    def action_show_detail(self) -> None:
        r = self._current()
        if not r:
            return
        full = get_run(r.run_id) or r
        self.app.push_screen(RunDetailScreen(full))

    def action_back(self) -> None:
        self.app.pop_screen()

    def action_refresh(self) -> None:
        self.runs = list_runs(self.experiment.experiment_id)
        # Cheap refresh: just rebuild
        self.app.pop_screen()
        self.app.push_screen(RunsScreen(self.experiment))

    def action_quit_app(self) -> None:
        self.app.exit()


# ---- Run detail ----------------------------------------------------


class RunDetailScreen(Screen):
    BINDINGS = [
        Binding("escape", "back", "Back", show=True, priority=True),
        Binding("y", "copy_id", "Copy run_id", show=True, priority=True),
        Binding("q", "quit_app", "Quit", show=True, priority=True),
    ]

    def __init__(self, run: Run) -> None:
        super().__init__()
        self.run = run

    def compose(self) -> ComposeResult:
        yield Header()
        yield Static(self._title(), classes="section_title")
        with Horizontal():
            with Vertical(id="metrics_pane"):
                yield Static("Metrics", classes="subtitle")
                self.metrics_table = DataTable(cursor_type="row", zebra_stripes=True)
                yield self.metrics_table
            with Vertical(id="params_pane"):
                yield Static("Params", classes="subtitle")
                self.params_table = DataTable(cursor_type="row", zebra_stripes=True)
                yield self.params_table
            with Vertical(id="tags_pane"):
                yield Static("Tags", classes="subtitle")
                self.tags_table = DataTable(cursor_type="row", zebra_stripes=True)
                yield self.tags_table
        yield Footer()

    def _title(self) -> Text:
        t = Text()
        t.append(f"{self.run.run_name or self.run.run_id[:12]} ", style="bold")
        t.append(f"[{self.run.run_id}]  ", style="dim")
        t.append(self.run.status, style=status_color(self.run.status))
        if self.run.model:
            t.append(f"  {self.run.model}", style="cyan")
        return t

    def on_mount(self) -> None:
        self.metrics_table.add_columns("Key", "Value")
        for k in sorted(self.run.metrics):
            self.metrics_table.add_row(Text(k, style="dim"), Text(f"{self.run.metrics[k]:.4f}"))
        self.params_table.add_columns("Key", "Value")
        for k in sorted(self.run.params):
            self.params_table.add_row(Text(k, style="dim"), Text(self.run.params[k]))
        self.tags_table.add_columns("Key", "Value")
        for k in sorted(self.run.tags):
            v = self.run.tags[k]
            if len(v) > 80:
                v = v[:79] + "…"
            self.tags_table.add_row(Text(k, style="dim"), Text(v))

    def action_copy_id(self) -> None:
        if _copy_to_clipboard(self.run.run_id):
            self.app.notify(f"copied: {self.run.run_id[:12]}…")
        else:
            self.app.notify("no clipboard tool found", severity="warning")

    def action_back(self) -> None:
        self.app.pop_screen()

    def action_quit_app(self) -> None:
        self.app.exit()


# ---- Diff screen ----------------------------------------------------


class DiffScreen(Screen):
    BINDINGS = [
        Binding("escape", "back", "Back", show=True, priority=True),
        Binding("q", "quit_app", "Quit", show=True, priority=True),
    ]

    def __init__(self, a: Run, b: Run) -> None:
        super().__init__()
        self.a = a
        self.b = b

    def compose(self) -> ComposeResult:
        yield Header()
        yield Static(self._title(), classes="section_title")
        self.table = DataTable(cursor_type="row", zebra_stripes=True)
        yield self.table
        yield Footer()

    def _title(self) -> Text:
        t = Text()
        t.append("Diff: ", style="bold")
        t.append(f"A={self.a.run_id[:10]}", style="cyan")
        t.append("  vs  ")
        t.append(f"B={self.b.run_id[:10]}", style="magenta")
        return t

    def on_mount(self) -> None:
        self.table.add_columns("Kind", "Key", "A", "B")
        rows = diff_runs(self.a, self.b)
        for kind, key, av, bv in rows:
            self.table.add_row(
                Text(kind, style="dim"),
                Text(key, style="bold"),
                Text(av, style="cyan"),
                Text(bv, style="magenta"),
            )
        if not rows:
            self.table.add_row(
                Text(""),
                Text("(no differences in metrics or params)", style="dim"),
                Text(""),
                Text(""),
            )

    def action_back(self) -> None:
        self.app.pop_screen()

    def action_quit_app(self) -> None:
        self.app.exit()


# ---- App ------------------------------------------------------------


class RunsApp(App):
    CSS = """
    Screen { layout: vertical; }
    .section_title { color: $accent; text-style: bold; padding: 0 1; }
    .subtitle { color: $secondary; padding: 0 1; }
    #metrics_pane, #params_pane, #tags_pane { width: 1fr; border-right: solid $accent; padding: 0 1; }
    DataTable { height: 1fr; }
    Input.hidden { display: none; }
    """

    def on_mount(self) -> None:
        self.title = "runs"
        self.sub_title = "MLflow experiments + runs"
        self.push_screen(ExperimentsScreen())


def main(argv: list[str] | None = None) -> int:
    argv = argv if argv is not None else sys.argv[1:]
    if argv and argv[0] in ("--help", "-h"):
        print("runs — TUI for MLflow experiments + runs")
        print("Keys: Enter=open  /=filter  y=copy id  m=mark  d=diff  r=refresh  q=quit")
        return 0
    if argv and argv[0] == "--check":
        exps = list_experiments()
        print(f"MLflow: {MLFLOW_URI}")
        print(f"experiments: {len(exps)}")
        for e in exps[:5]:
            print(f"  {e.experiment_id:4} {e.slug or e.name:30} {e.title[:60]}")
        if exps:
            for e in exps:
                rs = list_runs(e.experiment_id, max_results=1)
                if rs:
                    print(f"\nsample runs in {e.slug or e.name} ({e.experiment_id}):")
                    rs = list_runs(e.experiment_id, max_results=3)
                    for r in rs:
                        ms = ", ".join(f"{k}={v:.3f}" for k, v in list(r.metrics.items())[:3])
                        print(f"  {r.run_id[:10]} {r.status:8} {r.model:15} {ms}")
                    break
        return 0
    RunsApp().run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
