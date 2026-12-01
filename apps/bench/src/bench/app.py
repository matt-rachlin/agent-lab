"""bench TUI — score matrix + scoreboard tier view."""

from __future__ import annotations

import sys

from rich.text import Text
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.widgets import DataTable, Footer, Header, TabbedContent, TabPane

from bench.data import (
    Matrix,
    fetch_matrix,
    list_experiments,
    score_color,
    scoreboard_rows,
    tier_color,
)

TOP_N = 12
RUNS_PER_EXP = 200


class BenchApp(App):
    CSS = """
    Screen { layout: vertical; }
    .section_title { color: $accent; text-style: bold; padding: 0 1; }
    DataTable { height: 1fr; }
    """

    BINDINGS = [
        Binding("r", "refresh", "Refresh", show=True, priority=True),
        Binding("q", "quit_app", "Quit", show=True, priority=True),
    ]

    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        self.tabs = TabbedContent()
        with self.tabs:
            with TabPane("Matrix (model × experiment)", id="t-matrix"):
                self.matrix_table = DataTable(zebra_stripes=True)
                yield self.matrix_table
            with TabPane("Scoreboard (ADR-009 tiers)", id="t-scoreboard"):
                self.scoreboard_table = DataTable(zebra_stripes=True)
                yield self.scoreboard_table
        yield Footer()

    def on_mount(self) -> None:
        self.title = "bench"
        self.sub_title = "scoreboard"
        self._refresh()

    def _refresh(self) -> None:
        self.sub_title = "loading…"
        self.refresh()
        m: Matrix = fetch_matrix(top_n_experiments=TOP_N, runs_per_exp=RUNS_PER_EXP)
        self._populate_matrix(m)
        self._populate_scoreboard(m)
        self.sub_title = f"top {len(m.experiments)} experiments × {len(m.models)} models"

    def _populate_matrix(self, m: Matrix) -> None:
        self.matrix_table.clear(columns=True)
        cols = ["Model"]
        for e in m.experiments:
            cols.append(e.slug[:20])
        self.matrix_table.add_columns(*cols)
        for model in m.models:
            row: list[Text] = [Text(model, style="bold cyan")]
            for e in m.experiments:
                cell = m.cell(e.slug, model)
                if cell.n_runs == 0:
                    row.append(Text("—", style="dim"))
                    continue
                s = cell.mean_score
                pr = cell.pass_rate
                txt = f"{s:.2f}" if s is not None else "—"
                if pr is not None and pr != s:
                    txt += f"\np{pr:.2f}/n{cell.n_runs}"
                else:
                    txt += f"\n n={cell.n_runs}"
                row.append(Text(txt, style=score_color(s)))
            self.matrix_table.add_row(*row, height=2)
        if not m.models:
            self.matrix_table.add_row(Text("(no runs found in top experiments)", style="dim"))

    def _populate_scoreboard(self, m: Matrix) -> None:
        self.scoreboard_table.clear(columns=True)
        self.scoreboard_table.add_columns("Slug", "Tier", "Status", "Summary")
        exps = list_experiments()
        rows = scoreboard_rows(exps)
        for slug, tier, status, summary in rows:
            self.scoreboard_table.add_row(
                Text(slug, style="bold cyan"),
                Text(tier, style="magenta"),
                Text(status, style=tier_color(status)),
                Text(summary, style="dim"),
            )
        if not rows:
            self.scoreboard_table.add_row(
                Text("(no scoreboard.* tags found on any experiment)", style="dim"),
                Text(""),
                Text(""),
                Text(""),
            )

    def action_refresh(self) -> None:
        self._refresh()

    def action_quit_app(self) -> None:
        self.app.exit()


def main(argv: list[str] | None = None) -> int:
    argv = argv if argv is not None else sys.argv[1:]
    if argv and argv[0] in ("--help", "-h"):
        print("bench — TUI benchmark scoreboard")
        print("Keys: r=refresh  q=quit  (tab to switch view)")
        return 0
    if argv and argv[0] == "--check":
        m = fetch_matrix(top_n_experiments=TOP_N, runs_per_exp=RUNS_PER_EXP)
        print(
            f"experiments: {len(m.experiments)}  models: {len(m.models)}  cells filled: {len(m.cells)}"
        )
        for e in m.experiments[:5]:
            print(f"  {e.slug:25} {e.title[:60]}")
        print("\nmodel summary:")
        for model in m.models:
            ns = sum(m.cell(e.slug, model).n_runs for e in m.experiments)
            scores = [
                m.cell(e.slug, model).mean_score
                for e in m.experiments
                if m.cell(e.slug, model).mean_score is not None
            ]
            avg = sum(scores) / len(scores) if scores else 0.0
            print(f"  {model:25} runs={ns:>4}  avg_score={avg:.3f}")
        sb = scoreboard_rows(list_experiments())
        print(f"\nscoreboard rows: {len(sb)}")
        for slug, tier, status, summary in sb[:5]:
            print(f"  {slug:25} {tier:35} {status:12} {summary[:60]}")
        return 0
    BenchApp().run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
