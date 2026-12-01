"""files adapter — live ExpRun trace tails via filesystem watch.

``analysis/EXP-*/trace-*.jsonl`` is fsync'd per cell (the ExpRun invariant),
making it the highest-value live sweep-progress signal on the box. Events are
POST_HOC fidelity (persisted trace reads, spec §3.8). The EXP-030b shadow
fence is enforced here as a hard denylist (spec §6.7).
"""

from __future__ import annotations

import asyncio
import contextlib
import re
import time
from collections.abc import Callable
from pathlib import Path

from lab.heddle.server.adapters.base import PollingAdapter
from lab.heddle.server.envelope import Fidelity, HeddleEvent, Source

#: Never read below these roots, ever (EXP-030b shadow execution invariant).
DENYLIST = ("/data/lab/exp030b/shadow",)

_TRACE_RE = re.compile(r"analysis/(?P<exp>[^/]+)/trace-[^/]+\.jsonl$")
#: Per-file emit rate limit.
_MIN_INTERVAL_S = 1.0


class FilesAdapter(PollingAdapter):
    """Watch analysis/ trace files; emit per-cell progress deltas."""

    name = "files"
    interval_s = 60.0  # freshness heartbeat only; the watcher is push-shaped

    def __init__(self, root: str | None = None) -> None:
        super().__init__()
        if root is None:
            from lab.core.settings import get_settings

            self._root = get_settings().code_root / "analysis"
        else:
            self._root = Path(root)
        self._watch_task: asyncio.Task[None] | None = None
        self._last_emit_per_file: dict[str, float] = {}
        self._sizes: dict[str, int] = {}

    async def start(self, emit: Callable[[HeddleEvent], None]) -> None:
        await super().start(emit)
        self._watch_task = asyncio.create_task(self._watch(), name="heddle-adapter-files-watch")

    async def stop(self) -> None:
        if self._watch_task is not None:
            self._watch_task.cancel()
            # Suppress CancelledError and any error the task died with — we're
            # shutting down and only want to join it.
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await self._watch_task
        await super().stop()

    def poll(self) -> list[HeddleEvent]:
        # Heartbeat: the watch task is the real feed; poll just proves the root
        # exists AND that the watcher is still alive — otherwise the feed would
        # report "live" long after the tailing task had silently died.
        if not self._root.exists():
            raise FileNotFoundError(self._root)
        t = self._watch_task
        if t is not None and t.done() and not t.cancelled():
            exc = t.exception()
            if exc is not None:
                raise RuntimeError(f"trace-watch task died: {exc}")
        return []

    async def _watch(self) -> None:
        from watchfiles import awatch

        if not self._root.exists():
            return
        try:
            async for changes in awatch(self._root, recursive=True, step=500):
                now = time.monotonic()
                for _change, raw_path in changes:
                    if any(raw_path.startswith(d) for d in DENYLIST):
                        continue
                    m = _TRACE_RE.search(raw_path)
                    if m is None:
                        continue
                    if now - self._last_emit_per_file.get(raw_path, 0.0) < _MIN_INTERVAL_S:
                        continue
                    self._last_emit_per_file[raw_path] = now
                    self.emit(self._progress_event(raw_path, m.group("exp")))
                self.mark_ok(live=True)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            # Record the failure and let the task end errored so poll() surfaces
            # it — never die silently while the heartbeat still reads "live".
            self.mark_error(exc)
            raise

    def _progress_event(self, raw_path: str, exp_dir: str) -> HeddleEvent:
        p = Path(raw_path)
        try:
            size = p.stat().st_size
        except OSError:
            size = 0
        grew = size - self._sizes.get(raw_path, size)
        self._sizes[raw_path] = size
        return HeddleEvent(
            source=Source.FILES,
            entity=f"exp:{exp_dir}",
            type="files.trace.append",
            fidelity=Fidelity.POST_HOC,
            payload={"path": raw_path, "size": size, "delta_bytes": grew},
        )
