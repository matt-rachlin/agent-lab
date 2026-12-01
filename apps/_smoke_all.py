"""Cross-app smoke runner: exercise common key paths in every TUI.

Run with each app's venv injected into PYTHONPATH; the orchestrator calls this
once per app via that app's interpreter. See `_smoke_all.sh`.
"""

from __future__ import annotations

import asyncio
import importlib
import sys
import traceback
from collections.abc import Callable

# Per-app scenarios: list of (action_callable, label) pairs to drive.
# Each gets a fresh App instance.


async def _drive(app_cls, steps: list[tuple[Callable, str]]) -> list[str]:
    msgs: list[str] = []
    async with app_cls().run_test() as pilot:
        await pilot.pause()
        msgs.append("mount: ok")
        for fn, label in steps:
            try:
                result = fn(pilot.app)
                if asyncio.iscoroutine(result):
                    await result
                await pilot.pause()
                msgs.append(f"{label}: ok")
            except Exception as e:
                msgs.append(f"{label}: FAIL — {e!r}")
                traceback.print_exc()
    return msgs


def _press(app, key: str):
    # Use the app's action directly when known; fall back to no-op
    return None


SCENARIOS: dict[str, tuple[str, list[tuple[Callable, str]]]] = {
    "expctl": (
        "expctl.app:ExpctlApp",
        [
            (lambda a: a.action_switch("finding"), "switch:finding"),
            (lambda a: a.action_switch("adr"), "switch:adr"),
            (lambda a: a.action_switch("exp"), "switch:exp"),
            (lambda a: setattr(a, "filter_text", "EXP-013") or a._reload(), "filter:EXP-013"),
            (lambda a: a.action_clear_filter(), "clear filter"),
        ],
    ),
    "vram": (
        "vram.app:VramApp",
        [
            (lambda a: a.action_refresh(), "refresh"),
        ],
    ),
    "lab_models": (
        "lab_models.app:ModelsApp",
        [
            (lambda a: a.action_src("ollama"), "src:ollama"),
            (lambda a: a.action_src("hf-cache"), "src:hf-cache"),
            (lambda a: a.action_src("all"), "src:all"),
        ],
    ),
    "traj": (
        "traj.app:TrajApp",
        [
            (
                lambda a: (
                    a.screen.action_refresh() if hasattr(a.screen, "action_refresh") else None
                ),
                "refresh",
            ),
        ],
    ),
    "lab_runs": (
        "lab_runs.app:RunsApp",
        [
            (
                lambda a: a.screen._reload() if hasattr(a.screen, "_reload") else None,
                "experiments reload",
            ),
        ],
    ),
    "lab_docs": (
        "lab_docs.app:DocsApp",
        [
            (lambda a: a.screen.action_view("orphans"), "view:orphans"),
            (lambda a: a.screen.action_view("gap"), "view:gap"),
            (lambda a: a.screen.action_view("all"), "view:all"),
        ],
    ),
    "today": (
        "today.app:TodayApp",
        [
            (lambda a: a.action_refresh_suggestions(), "refresh suggestions"),
            (lambda a: a.action_next_section(), "next section"),
            (lambda a: a.action_next_section(), "next section (2)"),
        ],
    ),
    "lab_sweep_tui": (
        "lab_sweep_tui.app:SweepApp",
        [
            (lambda a: a.action_toggle_dry(), "toggle dry"),
            (lambda a: a.action_toggle_prereg(), "toggle pre-reg"),
            (lambda a: a.action_refresh(), "refresh"),
        ],
    ),
    "proxy": (
        "proxy.app:ProxyApp",
        [
            (lambda a: a.action_refresh(), "refresh"),
        ],
    ),
    "bench": (
        "bench.app:BenchApp",
        [
            (lambda a: a.action_refresh(), "refresh"),
        ],
    ),
    "papers": (
        "papers.app:PapersApp",
        [
            (lambda a: a.action_filter_status("queued"), "filter:queued"),
            (lambda a: a.action_filter_status("done"), "filter:done"),
            (lambda a: a.action_filter_status("all"), "filter:all"),
        ],
    ),
    "council": (
        "council_tui.app:CouncilApp",
        [
            (lambda a: a.action_refresh(), "refresh"),
        ],
    ),
    "labjobs": (
        "labjobs.tui:JobsStatusApp",
        [
            (lambda a: a.action_cursor_down(), "cursor_down"),
        ],
    ),
}


def main() -> int:
    if len(sys.argv) != 2:
        print("usage: _smoke_all.py <module_key>")
        return 2
    key = sys.argv[1]
    if key not in SCENARIOS:
        print(f"unknown scenario: {key}")
        return 2
    spec, steps = SCENARIOS[key]
    mod_name, cls_name = spec.split(":")
    mod = importlib.import_module(mod_name)
    cls = getattr(mod, cls_name)
    msgs = asyncio.run(_drive(cls, steps))
    for m in msgs:
        print(f"  {m}")
    return 0 if all("FAIL" not in m for m in msgs) else 1


if __name__ == "__main__":
    raise SystemExit(main())
