"""`lab data` — external benchmark downloads (Phase 17.5)."""

from __future__ import annotations

import typer
from rich.table import Table

from lab.cli._common import console
from lab.tasks.registry import register_tasks

# ---------------------------------------------------------------------------
# data — external benchmark downloads (Phase 17.5)
# ---------------------------------------------------------------------------

data_app = typer.Typer(help="External benchmark data: download + register tasks")


@data_app.command("add-benchmark")
def data_add_benchmark(
    name: str = typer.Argument(..., help="Benchmark slug (e.g. 'bfcl-v3')"),
    categories: list[str] = typer.Option(
        [],
        "--category",
        help="Restrict to named categories (repeatable; default: all supported)",
    ),
    limit_per_category: int | None = typer.Option(
        None,
        "--limit-per-category",
        help="Cap examples per category (smallest id first; default: full)",
    ),
    dry_run: bool = typer.Option(
        False, "--dry-run", help="Load and report counts but do not register to the DB"
    ),
) -> None:
    """Download + register an external benchmark as a lab task suite.

    Currently supported:

    * ``bfcl-v3`` — Berkeley Function Calling Leaderboard v3 (Python AST
      categories: simple, multiple, parallel, parallel_multiple).
    * ``tau2-bench`` — Sierra τ²-bench (loads the vendored domain tasks into
      a registerable suite; multi-turn dual-control *execution* is a
      deferred runner lane — rows carry the τ² bookkeeping for it).
    * ``harbor`` — Terminal-Bench corpus (loads the vendored task dirs into a
      registerable suite; *execution* is via the Harbor CLI +
      ``lab.agent.harbor_adapter.LabReactAgent``, not ``lab sweep run``).
    """

    if name in {"bfcl-v3", "bfcl"}:
        from lab.eval.external.bfcl import DEFAULT_CATEGORIES, load_bfcl_tasks

        cats = categories if categories else list(DEFAULT_CATEGORIES)
        unknown = [c for c in cats if c not in DEFAULT_CATEGORIES]
        if unknown:
            console.print(
                f"[red]error[/] unknown BFCL categor{'ies' if len(unknown) > 1 else 'y'}: "
                f"{', '.join(unknown)} (known: {', '.join(DEFAULT_CATEGORIES)})"
            )
            raise typer.Exit(code=2)
        console.print(
            f"[bold]bfcl-v3[/] loading {len(cats)} categor{'ies' if len(cats) > 1 else 'y'}: {', '.join(cats)}"
        )
        tasks = load_bfcl_tasks(cats, limit_per_category=limit_per_category)
        by_cat: dict[str, int] = {}
        for t in tasks:
            by_cat[t.category or "?"] = by_cat.get(t.category or "?", 0) + 1
        table = Table("Category", "Count")
        for cat in cats:
            table.add_row(cat, str(by_cat.get(cat, 0)))
        console.print(table)
        console.print(f"[green]loaded[/] {len(tasks)} task(s)")
        if dry_run:
            console.print("[yellow]dry-run[/] — skipping DB write")
            return
        n = register_tasks(tasks)
        console.print(f"[green]registered[/] {n} task(s) into suite 'bfcl-v3-ast'")
        return

    if name in {"tau2-bench", "tau2"}:
        from lab.eval.external.tau2 import DEFAULT_DOMAINS, load_tau2_tasks
        from lab.eval.external.tau2 import SUITE_NAME as TAU2_SUITE

        doms = categories if categories else list(DEFAULT_DOMAINS)
        console.print(f"[bold]tau2-bench[/] loading {len(doms)} domain(s): {', '.join(doms)}")
        try:
            tasks = load_tau2_tasks(doms, limit_per_domain=limit_per_category)
        except FileNotFoundError as exc:
            console.print(f"[red]error[/] {exc}")
            raise typer.Exit(code=2) from exc
        by_dom: dict[str, int] = {}
        for t in tasks:
            by_dom[t.category or "?"] = by_dom.get(t.category or "?", 0) + 1
        table = Table("Domain", "Count")
        for dom in doms:
            table.add_row(dom, str(by_dom.get(dom, 0)))
        console.print(table)
        console.print(f"[green]loaded[/] {len(tasks)} task(s)")
        console.print(
            "[yellow]note[/] τ²-bench execution (user-simulator + reward) is a "
            "deferred runner lane; registration makes the suite selectable now."
        )
        if dry_run:
            console.print("[yellow]dry-run[/] — skipping DB write")
            return
        n = register_tasks(tasks)
        console.print(f"[green]registered[/] {n} task(s) into suite {TAU2_SUITE!r}")
        return

    if name in {"harbor", "terminal-bench"}:
        from lab.eval.external.harbor_suite import SUITE_NAME as HARBOR_SUITE
        from lab.eval.external.harbor_suite import load_harbor_tasks

        console.print("[bold]harbor[/] loading Terminal-Bench task corpus")
        try:
            tasks = load_harbor_tasks(limit=limit_per_category)
        except FileNotFoundError as exc:
            console.print(f"[red]error[/] {exc}")
            raise typer.Exit(code=2) from exc
        console.print(f"[green]loaded[/] {len(tasks)} task(s)")
        console.print(
            "[yellow]note[/] Harbor execution runs via the Harbor CLI + "
            "LabReactAgent, not `lab sweep run`; registration makes the suite "
            "selectable as a cohort manifest."
        )
        if dry_run:
            console.print("[yellow]dry-run[/] — skipping DB write")
            return
        n = register_tasks(tasks)
        console.print(f"[green]registered[/] {n} task(s) into suite {HARBOR_SUITE!r}")
        return

    console.print(f"[red]unknown benchmark[/] {name!r}; known: bfcl-v3, tau2-bench, harbor")
    raise typer.Exit(code=2)
