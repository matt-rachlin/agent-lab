"""FastAPI app factory + lifespan (design §4).

``build_app()`` wires: substrate facade → adapters → hub → indexer (tap) →
REST + WS + static frontend. ``heddle serve`` (cli) runs it under uvicorn on
:8180, tailnet/loopback bind only (never 0.0.0.0 — the substrate rule).
"""

from __future__ import annotations

import contextlib
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

from fastapi import FastAPI, WebSocket
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from lab.heddle.server.adapters.approvals import ApprovalsAdapter
from lab.heddle.server.adapters.crew import CrewAdapter
from lab.heddle.server.adapters.diffusion import DiffusionAdapter
from lab.heddle.server.adapters.files import FilesAdapter
from lab.heddle.server.adapters.labjobs import LabjobsAdapter
from lab.heddle.server.adapters.pg_cursors import PgCursorsAdapter
from lab.heddle.server.adapters.podman import PodmanAdapter
from lab.heddle.server.adapters.pueue import PueueAdapter
from lab.heddle.server.adapters.runs import RunsAdapter
from lab.heddle.server.hub import Hub
from lab.heddle.server.indexer import FleetIndexer
from lab.heddle.server.rest import Substrate, build_router
from lab.heddle.server.ws import ws_endpoint

from lab.core.settings import get_settings


def _frontend_dist() -> Path:
    """Built frontend bundle (apps/heddle `npm run build` output), from settings."""
    return get_settings().code_root / "apps" / "heddle" / "dist"


def build_app(*, frontend_dist: Path | None = None) -> FastAPI:
    substrate = Substrate()
    hub = Hub()
    indexer = FleetIndexer()
    hub.add_tap(indexer.ingest)

    for adapter in (
        RunsAdapter(),
        LabjobsAdapter(),
        CrewAdapter(),
        PueueAdapter(),
        PodmanAdapter(),
        PgCursorsAdapter(),
        FilesAdapter(),
        ApprovalsAdapter(),
        DiffusionAdapter(),
    ):
        hub.add_adapter(adapter)

    async def _fleet_snapshot(_topic: str) -> Any:
        return indexer.snapshot()

    hub.snapshot_providers["fleet"] = _fleet_snapshot

    async def _gallery_snapshot(_topic: str) -> Any:
        import asyncio

        from lab.heddle.server import labdiffusion

        return await asyncio.to_thread(labdiffusion.list_artifacts, limit=60)

    hub.snapshot_providers["gallery"] = _gallery_snapshot

    @contextlib.asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        indexer.seed_runs()
        await hub.start()
        try:
            yield
        finally:
            await hub.stop()

    app = FastAPI(title="heddle", lifespan=lifespan)
    app.include_router(build_router(substrate, hub, indexer))

    @app.websocket("/ws")
    async def ws(websocket: WebSocket) -> None:
        await ws_endpoint(websocket, hub)

    dist = frontend_dist if frontend_dist is not None else _frontend_dist()
    if dist.exists():
        app.mount("/assets", StaticFiles(directory=dist / "assets"), name="assets")

        @app.get("/{path:path}", include_in_schema=False)
        async def spa(path: str) -> FileResponse:
            candidate = dist / path
            if path and candidate.is_file():
                return FileResponse(candidate)
            return FileResponse(dist / "index.html")

    return app
