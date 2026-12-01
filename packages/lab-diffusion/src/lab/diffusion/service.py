"""Minimal UDS generation service — submit / poll / fetch (ADR-073 §1).

The backbone ADR wants the local diffusers substrate "exposed as a small
``handler.py``-contract HTTP/UDS service behind labjobs + pueue, so bursting a job
to HF Endpoints later is a config change, not a rewrite." This is that service: a
stdlib ``http.server`` bound to an **AF_UNIX** socket (never a TCP port — no
inbound exposure) exposing the three Backend-protocol calls as endpoints:

* ``POST /submit``          body = GenerationRequest JSON → JobHandle JSON
* ``GET  /poll?job_id=…``   → JobHandle JSON
* ``GET  /fetch?job_id=…``  → GenerationResult JSON (409 if not yet terminal)
* ``GET  /artifact?sha=…``  → the raw artifact bytes (404 unknown, 400 bad sha)
* ``GET  /health``          → ``{"status": "ok"}``

``/artifact`` exists so the **containerized** body can read the pixels it just
generated (the VLM critic must base64 the image) without a bind mount of the host
artifact store. That mount cannot work by DAC: the store is 0750 / files 0640
owned by uid 1000, the body runs as uid 10001, and ``ArtifactStore.store_bytes``
writes under the host umask — so images generated *mid-loop* would be born
unreadable to the container even after a one-time chmod. Serving the bytes over
the socket the container already has keeps the host store owner-only and removes
a whole bind mount from the agent's filesystem surface.

Each ``/submit`` spawns a **fresh worker process** (``python -m
lab.diffusion.worker`` in ``.venv-diffusion``) so every job honours ADR-076
process-per-job (provable VRAM release). The service itself holds no model.

The service logic (:class:`DiffusionService`) is transport-free and unit-testable
CPU-only: inject a fake ``runner`` to drive the job state machine without spawning
real workers. :func:`serve_uds` adds the AF_UNIX HTTP transport, wrapped in a
labjobs :class:`Job` for TUI visibility.
"""

from __future__ import annotations

import json
import logging
import os
import re
import socket
import subprocess
import sys
import threading
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from lab.diffusion.request import GenerationRequest, JobState
from lab.diffusion.worker import RESULT_PREFIX

__all__ = [
    "DEFAULT_SOCKET_MODE",
    "DEFAULT_SOCKET_PATH",
    "DiffusionService",
    "JobRecord",
    "serve_uds",
]

_log = logging.getLogger("lab.diffusion.service")

#: Default UDS path (under the runtime dir; never a TCP port).
DEFAULT_SOCKET_PATH = (
    Path(
        os.environ.get("XDG_RUNTIME_DIR", "/tmp")  # noqa: S108 - fallback only
    )
    / "lab-diffusion.sock"
)

#: A 64-hex sha256 content address — the ONLY shape /artifact will resolve.
_SHA_RE = re.compile(r"^[0-9a-f]{64}$")

#: Artifact types /artifact may serve (the content-addressed store's layout).
_ALLOWED_MODALITIES = frozenset({"image", "video", "audio", "mesh"})
_ALLOWED_EXTS = frozenset({"png", "jpg", "webp", "mp4", "wav", "flac", "glb"})

#: Default socket mode: owner-only. The container path overrides this to 0o666 via
#: ``--socket-mode`` / ``LAB_DIFFUSION_SOCKET_MODE`` — see :func:`serve_uds`.
DEFAULT_SOCKET_MODE = 0o600

#: The runtime venv python that runs a worker (torch present). Overridable via env.
WORKER_PYTHON = (
    Path(os.environ.get("LAB_DIFFUSION_VENV", "/data/lab/code/.venv-diffusion")) / "bin" / "python"
)

# A runner takes (request, job_id) and drives the job to a terminal state by
# calling back into the service (set_running / complete / fail).
Runner = Callable[["DiffusionService", GenerationRequest, str], None]


@dataclass(slots=True)
class JobRecord:
    """Server-side state for one submitted job."""

    job_id: str
    status: JobState
    request: GenerationRequest
    result: dict[str, Any] | None = None
    error: str | None = None

    def handle_dict(self) -> dict[str, Any]:
        return {"job_id": self.job_id, "backend": "diffusers_local", "status": self.status.value}


def _subprocess_runner(service: DiffusionService, request: GenerationRequest, job_id: str) -> None:
    """Default runner: spawn a fresh worker process (ADR-076 process-per-job).

    Parses the worker's ``RESULT:`` stdout line into the terminal result. A worker
    crash / non-zero exit marks the job failed with the captured stderr tail.
    """
    service.set_running(job_id)
    env = dict(os.environ)
    # Carry the parent's import path so the worker resolves lab.* from the same tree.
    env["PYTHONPATH"] = os.pathsep.join(p for p in sys.path if p)
    cmd = [
        str(WORKER_PYTHON),
        "-m",
        "lab.diffusion.worker",
        "--request-json",
        request.model_dump_json(),
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, env=env, check=False)
    except OSError as exc:
        service.fail(job_id, f"worker spawn failed: {exc}")
        return
    result = _parse_worker_result(proc.stdout)
    if result is not None and result.get("status") == JobState.SUCCEEDED.value:
        service.complete(job_id, result)
    elif result is not None:
        service.fail(job_id, result.get("error") or "worker reported failure", result)
    else:
        tail = (proc.stderr or "").strip()[-500:]
        service.fail(job_id, f"worker produced no result (exit {proc.returncode}): {tail}")


def _parse_worker_result(stdout: str) -> dict[str, Any] | None:
    for line in reversed(stdout.splitlines()):
        if line.startswith(RESULT_PREFIX):
            try:
                parsed: dict[str, Any] = json.loads(line[len(RESULT_PREFIX) :])
            except json.JSONDecodeError:
                return None
            return parsed
    return None


class DiffusionService:
    """Transport-free job registry + state machine (unit-testable CPU-only)."""

    def __init__(self, runner: Runner | None = None, *, store_root: Path | None = None) -> None:
        self._runner: Runner = runner or _subprocess_runner
        self._jobs: dict[str, JobRecord] = {}
        self._lock = threading.Lock()
        #: Artifact store root for /artifact; None → settings-resolved default.
        self._store_root = store_root

    # ── Backend-protocol surface ─────────────────────────────────────────────
    def submit(self, request: GenerationRequest) -> dict[str, Any]:
        """Register a job and start its runner in a background thread (non-blocking)."""
        job_id = uuid.uuid4().hex
        record = JobRecord(job_id=job_id, status=JobState.QUEUED, request=request)
        with self._lock:
            self._jobs[job_id] = record
        thread = threading.Thread(target=self._runner, args=(self, request, job_id), daemon=True)
        thread.start()
        return record.handle_dict()

    def poll(self, job_id: str) -> dict[str, Any]:
        return self._require(job_id).handle_dict()

    def fetch(self, job_id: str) -> dict[str, Any]:
        record = self._require(job_id)
        if record.status not in (JobState.SUCCEEDED, JobState.FAILED):
            raise _NotTerminal(job_id)
        if record.result is not None:
            return record.result
        return {"job_id": job_id, "status": record.status.value, "error": record.error}

    def artifact_bytes(self, sha: str, modality: str = "image", ext: str = "png") -> bytes:
        """Return the content-addressed artifact's raw bytes.

        Only a well-formed 64-hex sha256 and a known modality/ext are accepted:
        the sha is interpolated into a filesystem path, so anything else (``..``,
        a slash, an absolute path) would be a traversal primitive handed to an
        untrusted container. Validation is why this is not a plain static-file
        route.
        """
        if not _SHA_RE.match(sha):
            raise _BadArtifactRef(f"not a sha256 content address: {sha!r}")
        if modality not in _ALLOWED_MODALITIES or ext not in _ALLOWED_EXTS:
            raise _BadArtifactRef(f"unsupported artifact type: {modality}/{ext}")
        from lab.diffusion.artifacts import ArtifactStore

        path = ArtifactStore(root=self._store_root).path_for(sha, modality, ext)
        try:
            return path.read_bytes()
        except OSError as exc:
            raise _UnknownArtifact(f"no artifact {sha} ({modality}/{ext}): {exc}") from exc

    # ── runner callbacks ─────────────────────────────────────────────────────
    def set_running(self, job_id: str) -> None:
        self._set_status(job_id, JobState.RUNNING)

    def complete(self, job_id: str, result: dict[str, Any]) -> None:
        with self._lock:
            rec = self._jobs.get(job_id)
            if rec is not None:
                rec.status = JobState.SUCCEEDED
                rec.result = result

    def fail(self, job_id: str, error: str, result: dict[str, Any] | None = None) -> None:
        with self._lock:
            rec = self._jobs.get(job_id)
            if rec is not None:
                rec.status = JobState.FAILED
                rec.error = error
                rec.result = result

    # ── internals ────────────────────────────────────────────────────────────
    def _set_status(self, job_id: str, status: JobState) -> None:
        with self._lock:
            rec = self._jobs.get(job_id)
            if rec is not None:
                rec.status = status

    def _require(self, job_id: str) -> JobRecord:
        with self._lock:
            rec = self._jobs.get(job_id)
        if rec is None:
            raise _UnknownJob(job_id)
        return rec


class _UnknownJob(KeyError):
    pass


class _NotTerminal(RuntimeError):
    pass


class _BadArtifactRef(ValueError):
    """The /artifact ref is not a valid content address (→ 400, never a path read)."""


class _UnknownArtifact(KeyError):
    """No such artifact in the store (→ 404)."""


# ── AF_UNIX HTTP transport ───────────────────────────────────────────────────
class _UnixHTTPServer(HTTPServer):
    """HTTPServer bound to an AF_UNIX socket instead of a TCP port."""

    address_family = socket.AF_UNIX

    def __init__(
        self, socket_path: str, handler: type[BaseHTTPRequestHandler], service: DiffusionService
    ) -> None:
        self.service = service
        # server_address is the socket path (str) for AF_UNIX, not a (host, port).
        super().__init__(socket_path, handler)  # type: ignore[arg-type]

    def server_bind(self) -> None:
        # http.server calls getfqdn on server_address for AF_INET; skip that path.
        socket_path = str(self.server_address)
        if Path(socket_path).exists():
            Path(socket_path).unlink()
        self.socket.bind(socket_path)
        self.server_name = "lab-diffusion"
        self.server_port = 0


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    @property
    def _service(self) -> DiffusionService:
        svc: DiffusionService = self.server.service  # type: ignore[attr-defined]
        return svc

    def log_message(self, format: str, *args: Any) -> None:  # stdlib override name
        # quiet the default stderr spam; route to the module logger at debug.
        _log.debug("uds %s", format % args)

    def _send(self, code: int, payload: dict[str, Any]) -> None:
        body = json.dumps(payload).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _send_bytes(self, code: int, payload: bytes) -> None:
        self.send_response(code)
        self.send_header("Content-Type", "application/octet-stream")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        params = parse_qs(parsed.query)
        job_id = (params.get("job_id") or [""])[0]
        if parsed.path == "/health":
            self._send(200, {"status": "ok"})
            return
        try:
            if parsed.path == "/poll":
                self._send(200, self._service.poll(job_id))
            elif parsed.path == "/fetch":
                self._send(200, self._service.fetch(job_id))
            elif parsed.path == "/artifact":
                self._send_bytes(
                    200,
                    self._service.artifact_bytes(
                        (params.get("sha") or [""])[0],
                        (params.get("modality") or ["image"])[0],
                        (params.get("ext") or ["png"])[0],
                    ),
                )
            else:
                self._send(404, {"error": "not found"})
        except _UnknownJob:
            self._send(404, {"error": f"unknown job {job_id!r}"})
        except _NotTerminal:
            self._send(409, {"error": f"job {job_id!r} not terminal"})
        except _BadArtifactRef as exc:
            self._send(400, {"error": str(exc)})
        except _UnknownArtifact as exc:
            self._send(404, {"error": str(exc)})

    def do_POST(self) -> None:
        if urlparse(self.path).path != "/submit":
            self._send(404, {"error": "not found"})
            return
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length).decode("utf-8")
        try:
            request = GenerationRequest.model_validate_json(raw)
        except Exception as exc:  # invalid request → 400
            self._send(400, {"error": f"invalid GenerationRequest: {exc}"})
            return
        self._send(202, self._service.submit(request))


def serve_uds(
    socket_path: str | Path = DEFAULT_SOCKET_PATH,
    *,
    service: DiffusionService | None = None,
    socket_mode: int = DEFAULT_SOCKET_MODE,
) -> None:
    """Serve the diffusion service over an AF_UNIX socket, labjobs-wrapped.

    Blocks until interrupted. Each job spawns a fresh worker process (ADR-076
    process-per-job).

    Args:
        socket_mode: filesystem mode for the socket. Defaults to ``0o600``
            (owner-only). **The container path needs ``0o666``**: the
            media_generator body (conf/agents/diffusion-tools.yaml) runs as uid
            10001 in a userns where the host owner (uid 1000) appears as uid 0,
            so an owner-only socket is ``EACCES`` on connect — the bind mount
            lands but the client cannot talk to it (observed 2026-07-15, the
            first time this service was ever started).

            Widening the socket does NOT widen access: the socket's parent dir
            is ``$XDG_RUNTIME_DIR`` (``/run/user/1000``, mode 0700), so no other
            host user can traverse to it whatever its mode. The container only
            reaches it because podman — running as uid 1000, which *can*
            traverse — bind-mounts the socket into the container's own /run.
            The 0700 dir is the real fence; the socket mode is not load-bearing
            for host isolation, only for the container's ability to connect.
    """
    svc = service or DiffusionService()
    path = str(socket_path)
    server = _UnixHTTPServer(path, _Handler, svc)
    os.chmod(path, socket_mode)

    job = _make_job(
        f"lab-diffusion UDS service @ {path}",
        "service",
        f"Serve the diffusion generation API over the owner-only AF_UNIX socket at {path}, "
        "spawning a fresh worker process per job (ADR-076). Blocks until interrupted.",
    )
    with job:
        job.log(f"listening on unix://{path}")
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            job.log("shutting down")
        finally:
            server.server_close()
            if Path(path).exists():
                Path(path).unlink()


def _make_job(title: str, kind: str, description: str):  # type: ignore[no-untyped-def]
    try:
        from lab.platform.labjobs import Job

        return Job.submit(title=title, kind=kind, description=description)
    except Exception:  # pragma: no cover - platform absent
        return _StubJob(title)


@dataclass(slots=True)
class _StubJob:
    label: str
    _bars: dict[str, Any] = field(default_factory=dict)

    def __enter__(self) -> _StubJob:
        return self

    def __exit__(self, *_exc: object) -> None:
        return None

    def log(self, *_a: object, **_k: object) -> None: ...


def main(argv: list[str] | None = None) -> int:
    import argparse

    ap = argparse.ArgumentParser(description="lab-diffusion UDS generation service.")
    ap.add_argument("--socket", default=str(DEFAULT_SOCKET_PATH), help="AF_UNIX socket path.")
    ap.add_argument(
        "--socket-mode",
        default=os.environ.get("LAB_DIFFUSION_SOCKET_MODE", oct(DEFAULT_SOCKET_MODE)),
        help=(
            "Octal socket mode (default 0o600, owner-only). Use 0666 to let a "
            "userns-mapped container uid connect over the bind-mounted socket; the "
            "0700 $XDG_RUNTIME_DIR parent remains the host-side fence."
        ),
    )
    args = ap.parse_args(argv)
    serve_uds(args.socket, socket_mode=int(str(args.socket_mode), 8))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
