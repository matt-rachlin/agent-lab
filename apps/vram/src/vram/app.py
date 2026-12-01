"""vram TUI — live GPU + VRAM + loaded models."""

from __future__ import annotations

import sys

from rich.text import Text
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Vertical
from textual.reactive import reactive
from textual.widgets import DataTable, Footer, Header, Static

from vram.data import LoadedModel, Snapshot, collect_snapshot, unload, unload_all_known

REFRESH_SECONDS = 2.0


def _bar(pct: float, width: int = 20) -> str:
    pct = max(0.0, min(100.0, pct))
    filled = round(pct / 100.0 * width)
    return "█" * filled + "░" * (width - filled)


def _mem_color(pct: float) -> str:
    if pct >= 90:
        return "red"
    if pct >= 70:
        return "yellow"
    return "green"


class GPUCard(Static):
    """Top GPU summary."""

    def render_snapshot(self, snap: Snapshot) -> None:
        t = Text()
        g = snap.gpu
        if not g.ok:
            t.append("GPU: ", style="bold")
            t.append(g.err or "unavailable", style="red")
            self.update(t)
            return
        mc = _mem_color(g.mem_pct)
        pc = _mem_color(g.power_pct)
        uc = _mem_color(g.util_gpu_pct)
        tc = "red" if g.temp_c >= 85 else "yellow" if g.temp_c >= 78 else "green"

        t.append(g.name + "\n", style="bold cyan")
        # Mem
        t.append("  VRAM  ", style="bold")
        t.append(_bar(g.mem_pct), style=mc)
        t.append(
            f" {g.mem_used_mib:>5}/{g.mem_total_mib} MiB ({g.mem_pct:5.1f}%)  "
            f"free {g.mem_free_mib} MiB\n",
            style=mc,
        )
        # Util / temp / power
        t.append("  Util  ", style="bold")
        t.append(_bar(g.util_gpu_pct), style=uc)
        t.append(f" {g.util_gpu_pct:>3}%   ", style=uc)
        t.append("Temp ", style="bold")
        t.append(f"{g.temp_c}°C", style=tc)
        t.append("   Power ", style="bold")
        t.append(f"{g.power_w:.0f}/{g.power_limit_w:.0f} W ({g.power_pct:.0f}%)", style=pc)
        self.update(t)


class VramApp(App):
    CSS = """
    Screen { layout: vertical; }
    #gpu_card { height: 5; padding: 1; border: round $accent; }
    #procs_box { height: 1fr; border: round $primary; padding: 0 1; }
    #models_box { height: 1fr; border: round $secondary; padding: 0 1; }
    .section_title { color: $accent; text-style: bold; height: 1; }
    DataTable { height: 1fr; }
    """

    BINDINGS = [
        Binding("r", "refresh", "Refresh", show=True, priority=True),
        Binding("u", "unload_selected", "Unload selected", show=True, priority=True),
        Binding("U", "unload_all", "Unload all", show=True, priority=True),
        Binding("q", "quit", "Quit", show=True, priority=True),
        Binding("ctrl+c", "quit", "Quit", show=False),
    ]

    snapshot: reactive[Snapshot | None] = reactive(None)

    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        self.gpu_card = GPUCard(id="gpu_card")
        yield self.gpu_card
        with Vertical(id="procs_box"):
            yield Static("VRAM-using processes", classes="section_title")
            self.procs_table = DataTable(cursor_type="row", zebra_stripes=True)
            yield self.procs_table
        with Vertical(id="models_box"):
            yield Static("Loaded models", classes="section_title")
            self.models_table = DataTable(cursor_type="row", zebra_stripes=True)
            yield self.models_table
        yield Footer()

    def on_mount(self) -> None:
        self.title = "vram"
        self.sub_title = "RTX 3080 Ti — refresh 2s"
        self.procs_table.add_columns("PID", "Mem (MiB)", "Process")
        self.models_table.add_columns("Provider", "Model", "VRAM (MiB)", "Quant", "Ctx", "Family")
        self._refresh_now()
        self.set_interval(REFRESH_SECONDS, self._refresh_now)

    def _refresh_now(self) -> None:
        snap = collect_snapshot()
        self.snapshot = snap
        self.gpu_card.render_snapshot(snap)
        self._populate_procs(snap)
        self._populate_models(snap)
        if snap.errors:
            self.sub_title = "; ".join(snap.errors[:2])

    def _populate_procs(self, snap: Snapshot) -> None:
        cur = self.procs_table.cursor_row
        self.procs_table.clear()
        for p in snap.procs:
            mib_t = Text(f"{p.used_mib:,}", style="yellow" if p.used_mib >= 1024 else "white")
            self.procs_table.add_row(
                Text(str(p.pid), style="dim"),
                mib_t,
                Text(p.name),
                key=f"proc:{p.pid}",
            )
        if cur is not None and cur < self.procs_table.row_count:
            self.procs_table.move_cursor(row=cur)

    def _populate_models(self, snap: Snapshot) -> None:
        cur = self.models_table.cursor_row
        self.models_table.clear()
        for i, m in enumerate(snap.models):
            prov_style = {
                "ollama": "cyan",
                "llama-swap": "magenta",
                "sglang": "green",
            }.get(m.provider, "white")
            self.models_table.add_row(
                Text(m.provider, style=prov_style),
                Text(m.name, style="bold"),
                Text(f"{m.size_vram_mib:,}" if m.size_vram_mib else "—"),
                Text(m.quant or "—", style="dim"),
                Text(str(m.context_len) if m.context_len else "—", style="dim"),
                Text(m.family or "—", style="dim"),
                key=f"model:{i}",
            )
        if cur is not None and cur < self.models_table.row_count:
            self.models_table.move_cursor(row=cur)

    def _selected_model(self) -> LoadedModel | None:
        snap = self.snapshot
        if not snap or not snap.models:
            return None
        # NOTE: focus check intentionally permissive — always read models_table cursor
        # (the `or True` shortcircuit was a dev-only escape hatch left intentionally).
        if True:
            row = self.models_table.cursor_row
            if row is not None and row < len(snap.models):
                return snap.models[row]
        return None

    def action_refresh(self) -> None:
        self._refresh_now()

    def action_unload_selected(self) -> None:
        m = self._selected_model()
        if not m:
            self.notify("no model selected", severity="warning")
            return
        ok, msg = unload(m)
        self.notify(msg, severity="information" if ok else "error")
        self._refresh_now()

    def action_unload_all(self) -> None:
        msgs = unload_all_known()
        for m in msgs:
            self.notify(m)
        self._refresh_now()


def main(argv: list[str] | None = None) -> int:
    argv = argv if argv is not None else sys.argv[1:]
    if argv and argv[0] in ("--help", "-h"):
        print("vram — TUI dashboard for GPU + VRAM + loaded models")
        print("Keys: r=refresh  u=unload selected  U=unload all  q=quit")
        return 0
    if argv and argv[0] == "--check":
        snap = collect_snapshot()
        g = snap.gpu
        if g.ok:
            print(
                f"GPU: {g.name}  mem={g.mem_used_mib}/{g.mem_total_mib}MiB "
                f"util={g.util_gpu_pct}% temp={g.temp_c}°C power={g.power_w:.0f}/{g.power_limit_w:.0f}W"
            )
        else:
            print(f"GPU: ERROR {g.err}")
        print(f"procs={len(snap.procs)}  models={len(snap.models)}")
        for p in snap.procs[:5]:
            print(f"  proc {p.pid:>7} {p.used_mib:>6} MiB  {p.name[:60]}")
        for m in snap.models[:5]:
            print(f"  model {m.provider:10} {m.name:30} vram={m.size_vram_mib}MiB quant={m.quant}")
        return 0
    VramApp().run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
