"""traj TUI — drill jobs → trials → trajectory steps."""

from __future__ import annotations

import sys

from rich.syntax import Syntax
from rich.text import Text
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.reactive import reactive
from textual.screen import Screen
from textual.widgets import DataTable, Footer, Header, Static

from traj.data import (
    Job,
    Step,
    Trajectory,
    Trial,
    list_jobs,
    list_trials,
    load_trajectory,
    source_color,
    status_color,
)


class JobsScreen(Screen):
    BINDINGS = [
        Binding("enter", "select", "Open trials", show=True, priority=True),
        Binding("r", "refresh", "Refresh", show=True, priority=True),
        Binding("q", "quit_app", "Quit", show=True, priority=True),
    ]

    def compose(self) -> ComposeResult:
        yield Header()
        yield Static("Harbor jobs (newest first)", classes="section_title")
        self.table = DataTable(cursor_type="row", zebra_stripes=True)
        yield self.table
        yield Footer()

    def on_mount(self) -> None:
        self.table.add_columns("Job", "Model", "Trials", "Pass", "Err", "Top Exception", "Finished")
        self._reload()

    def _reload(self) -> None:
        self.jobs: list[Job] = list_jobs()
        cur = self.table.cursor_row
        self.table.clear()
        for j in self.jobs:
            pr_pct = j.pass_rate * 100
            colour = "green" if pr_pct >= 50 else "yellow" if pr_pct >= 20 else "red"
            top_exc = ""
            if j.exception_stats:
                kind, n = max(j.exception_stats.items(), key=lambda kv: kv[1])
                top_exc = f"{kind} ×{n}"
            self.table.add_row(
                Text(j.name, style="bold"),
                Text(j.model or "—", style="dim"),
                Text(str(j.n_trials)),
                Text(f"{j.n_passed}/{j.n_trials} ({pr_pct:.0f}%)", style=colour),
                Text(str(j.n_errored), style="red" if j.n_errored else "dim"),
                Text(top_exc, style="red"),
                Text(j.finished or "—", style="dim"),
                key=j.name,
            )
        if cur is not None and cur < self.table.row_count:
            self.table.move_cursor(row=cur)

    def action_select(self) -> None:
        row = self.table.cursor_row
        if row is None or row >= len(self.jobs):
            return
        self.app.push_screen(TrialsScreen(self.jobs[row]))

    def action_refresh(self) -> None:
        self._reload()

    def action_quit_app(self) -> None:
        self.app.exit()


class TrialsScreen(Screen):
    BINDINGS = [
        Binding("enter", "select", "Open trajectory", show=True, priority=True),
        Binding("escape", "back", "Back", show=True, priority=True),
        Binding("r", "refresh", "Refresh", show=True, priority=True),
        Binding("q", "quit_app", "Quit", show=True, priority=True),
    ]

    def __init__(self, job: Job) -> None:
        super().__init__()
        self.job = job

    def compose(self) -> ComposeResult:
        yield Header()
        yield Static(self._title(), classes="section_title")
        self.table = DataTable(cursor_type="row", zebra_stripes=True)
        yield self.table
        yield Footer()

    def _title(self) -> Text:
        t = Text()
        t.append(f"Trials — {self.job.name}", style="bold")
        if self.job.model:
            t.append(f"  ({self.job.model})", style="dim")
        return t

    def on_mount(self) -> None:
        self.table.add_columns("Task", "Status", "Reward", "Steps", "Duration", "Exception")
        self._reload()

    def _reload(self) -> None:
        self.trials: list[Trial] = list_trials(self.job)
        cur = self.table.cursor_row
        self.table.clear()
        for t in self.trials:
            colour = status_color(t)
            reward = "—" if t.reward is None else f"{t.reward:.2f}"
            dur = f"{t.duration_s:.0f}s" if t.duration_s else "—"
            self.table.add_row(
                Text(t.task_name, style="bold"),
                Text(t.status, style=colour),
                Text(reward, style=colour),
                Text(str(t.n_steps) if t.has_trajectory else "—", style="dim"),
                Text(dur, style="dim"),
                Text(t.exception or "", style="red" if t.exception else "dim"),
                key=t.name,
            )
        if cur is not None and cur < self.table.row_count:
            self.table.move_cursor(row=cur)

    def action_select(self) -> None:
        row = self.table.cursor_row
        if row is None or row >= len(self.trials):
            return
        t = self.trials[row]
        if not t.has_trajectory:
            self.app.notify("no trajectory.json for this trial", severity="warning")
            return
        self.app.push_screen(TrajectoryScreen(t))

    def action_back(self) -> None:
        self.app.pop_screen()

    def action_refresh(self) -> None:
        self._reload()

    def action_quit_app(self) -> None:
        self.app.exit()


class TrajectoryScreen(Screen):
    BINDINGS = [
        Binding("escape", "back", "Back", show=True, priority=True),
        Binding("j", "next_step", "Next", show=True, priority=True),
        Binding("k", "prev_step", "Prev", show=True, priority=True),
        Binding("q", "quit_app", "Quit", show=True, priority=True),
    ]

    selected_idx: reactive[int] = reactive(0)

    def __init__(self, trial: Trial) -> None:
        super().__init__()
        self.trial = trial
        self.trajectory: Trajectory | None = None

    def compose(self) -> ComposeResult:
        yield Header()
        yield Static(self._title(), classes="section_title")
        with Horizontal():
            with Vertical(id="steps_pane"):
                self.steps_table = DataTable(cursor_type="row", zebra_stripes=True)
                yield self.steps_table
            with Vertical(id="content_pane"):
                self.content = Static(id="step_content", expand=True)
                yield self.content
        yield Footer()

    def _title(self) -> Text:
        t = Text()
        t.append(f"{self.trial.task_name}", style="bold")
        t.append(f"  reward={self.trial.reward}  steps={self.trial.n_steps}", style="dim")
        return t

    def on_mount(self) -> None:
        self.steps_table.add_columns("#", "Source", "Time", "Preview")
        self.trajectory = load_trajectory(self.trial)
        if self.trajectory.err:
            self.content.update(Text(f"Failed: {self.trajectory.err}", style="red"))
            return
        for s in self.trajectory.steps:
            ts = (s.timestamp.split("T")[-1] or s.timestamp)[:8]
            self.steps_table.add_row(
                Text(str(s.step_id), style="dim"),
                Text(s.source, style=source_color(s.source)),
                Text(ts, style="dim"),
                Text(s.headline(120)),
                key=str(s.step_id),
            )
        if self.trajectory.steps:
            self._show(0)

    def on_data_table_row_highlighted(self, event: DataTable.RowHighlighted) -> None:
        row = self.steps_table.cursor_row
        if row is not None:
            self._show(row)

    def _show(self, idx: int) -> None:
        tr = self.trajectory
        if not tr or idx >= len(tr.steps):
            return
        self.selected_idx = idx
        step: Step = tr.steps[idx]
        lexer = "json" if step.message.lstrip().startswith(("{", "[")) else None
        if lexer:
            self.content.update(
                Syntax(step.message, lexer, theme="ansi_dark", line_numbers=False, word_wrap=True)
            )
        else:
            t = Text()
            t.append(f"[{step.step_id}] {step.source} @ {step.timestamp}\n", style="bold")
            t.append(step.message)
            self.content.update(t)

    def action_next_step(self) -> None:
        if self.trajectory and self.selected_idx < len(self.trajectory.steps) - 1:
            self.steps_table.move_cursor(row=self.selected_idx + 1)

    def action_prev_step(self) -> None:
        if self.selected_idx > 0:
            self.steps_table.move_cursor(row=self.selected_idx - 1)

    def action_back(self) -> None:
        self.app.pop_screen()

    def action_quit_app(self) -> None:
        self.app.exit()


class TrajApp(App):
    CSS = """
    Screen { layout: vertical; }
    #steps_pane { width: 60%; border-right: solid $accent; }
    #content_pane { width: 40%; padding: 0 1; }
    .section_title { color: $accent; text-style: bold; padding: 0 1; }
    DataTable { height: 1fr; }
    """

    def on_mount(self) -> None:
        self.title = "traj"
        self.sub_title = "agent trajectory audit"
        self.push_screen(JobsScreen())


def main(argv: list[str] | None = None) -> int:
    argv = argv if argv is not None else sys.argv[1:]
    if argv and argv[0] in ("--help", "-h"):
        print("traj — TUI for agent trajectories from harbor-jobs")
        print("Keys: Enter=drill in  Esc=back  r=refresh  j/k=next/prev step  q=quit")
        return 0
    if argv and argv[0] == "--check":
        jobs = list_jobs()
        print(f"jobs: {len(jobs)}")
        for j in jobs:
            print(
                f"  {j.name:30} {j.model or '—':25} "
                f"trials={j.n_trials} pass={j.n_passed} err={j.n_errored}"
            )
        if jobs:
            j0 = jobs[0]
            print(f"\ntrials in {j0.name}:")
            for t in list_trials(j0)[:5]:
                print(f"  {t.task_name:35} {t.status:25} reward={t.reward}  steps={t.n_steps}")
        return 0
    TrajApp().run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
