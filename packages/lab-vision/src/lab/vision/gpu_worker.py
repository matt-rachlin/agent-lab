"""Persistent GPU child-process manager for the zero-idle-VRAM sidecar.

The parent (uvicorn/FastAPI) MUST NEVER initialize CUDA. All GPU work runs in a
single persistent child process spawned with the ``spawn`` start method (never
``fork`` — forking a threaded uvicorn deadlocks the CUDA runtime). The child is
the only place torch/CUDA is touched: it constructs the existing ``VisionService``
(loaders + ``ModelPool``), warms the foundation loaders on CPU, then serves calls
over a pipe. When no request arrives for ``idle_timeout_sec`` the parent's
watchdog kills the child, and the OS reclaims the entire ~310 MiB CUDA/cuDNN/
cuBLAS context, so the sidecar process tree holds zero GPU VRAM while idle.
"""

from __future__ import annotations

import os
import signal
import threading
from collections.abc import Callable
from multiprocessing import get_context
from multiprocessing.connection import Connection
from time import monotonic
from types import FrameType
from typing import TYPE_CHECKING, Protocol, runtime_checkable

if TYPE_CHECKING:
    from lab.vision.service import VisionService

_DEFAULT_IDLE_TIMEOUT_SEC = 45.0
_DEFAULT_CALL_TIMEOUT_SEC = 300.0
_DEFAULT_STARTUP_TIMEOUT_SEC = 600.0
_WATCHDOG_INTERVAL_SEC = 2.0
_SHUTDOWN_JOIN_SEC = 5.0

_SHUTDOWN_METHOD = "__shutdown__"
_READY_SIGNAL = "ready"


class WorkerError(RuntimeError):
    """The GPU child failed, timed out, crashed, or returned an error reply."""


@runtime_checkable
class WorkerManager(Protocol):
    """The surface the FastAPI routes depend on: one method dispatch call."""

    def submit(self, method: str, payload: object) -> object: ...


class _ProcessLike(Protocol):
    def start(self) -> None: ...

    def is_alive(self) -> bool: ...

    def join(self, timeout: float | None = None) -> None: ...

    def terminate(self) -> None: ...

    def kill(self) -> None: ...


class _ContextLike(Protocol):
    def Pipe(self) -> tuple[Connection, Connection]: ...

    def Process(
        self,
        *,
        target: Callable[..., object],
        args: tuple[object, ...],
        name: str,
        daemon: bool,
    ) -> _ProcessLike: ...


WorkerTarget = Callable[[Connection, bool], None]
ServiceFactory = Callable[[], "VisionService"]


def _env_float(name: str, default: float) -> float:
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return default
    try:
        return float(raw)
    except ValueError:
        return default


def _worker_main(
    conn: Connection,
    preload: bool,
    service_factory: ServiceFactory | None = None,
) -> None:
    """Child entry point — the ONLY place CUDA is initialized.

    Constructs the existing ``VisionService`` (loaders + ``ModelPool``), optionally
    warms the foundation loaders on CPU, signals readiness, then serves calls until
    a shutdown message or SIGTERM. Returning from this function ends the process,
    which releases the whole CUDA context back to the OS. ``service_factory`` is a
    test seam; production leaves it ``None`` and builds the real ``VisionService``.
    """
    _install_child_signals()
    if service_factory is None:
        # Imported here, in the child, so the parent never pulls the torch closure.
        from lab.vision.service import VisionService

        service_factory = VisionService

    service = service_factory()
    if preload:
        # CPU-only warm of the always-on foundation loaders (no CUDA touched).
        service.preload()
    conn.send(_READY_SIGNAL)

    try:
        while True:
            method, payload = conn.recv()
            if method == _SHUTDOWN_METHOD:
                break
            try:
                result = getattr(service, method)(payload)
            except _CLIENT_ERRORS as exc:
                # Preserve the HTTP contract: validation errors must surface as
                # their original type so the route can map them to 422, not 500.
                conn.send(exc)
            except Exception as exc:  # never crash the serve loop
                conn.send(WorkerError(repr(exc)))
            else:
                conn.send(result)
    except (EOFError, SystemExit):
        # Parent pipe closed or SIGTERM raised SystemExit: exit cleanly so the
        # process teardown frees the CUDA context.
        pass
    finally:
        conn.close()


def _client_error_types() -> tuple[type[BaseException], ...]:
    from PIL import UnidentifiedImageError

    return (ValueError, UnidentifiedImageError)


# Resolved once at import (torch-free; PIL is already in the base closure).
_CLIENT_ERRORS = _client_error_types()


def _install_child_signals() -> None:
    # In a spawned child the worker owns the process's main thread and can install
    # a handler; under test the loop runs in a helper thread where signal.signal is
    # illegal, so skip it there (the OS still frees the CUDA context on terminate).
    if threading.current_thread() is not threading.main_thread():
        return

    def _graceful(_signum: int, _frame: FrameType | None) -> None:
        raise SystemExit(0)

    signal.signal(signal.SIGTERM, _graceful)


class GpuWorkerManager:
    """Owns one persistent GPU child; spawns lazily, evicts when idle.

    Thread-safe: ``submit`` serializes on a lock (single GPU, single child). A
    background watchdog evicts the child after ``idle_timeout_sec`` of inactivity;
    the next ``submit`` respawns it. The parent process never imports torch.
    """

    def __init__(
        self,
        *,
        idle_timeout_sec: float | None = None,
        call_timeout_sec: float | None = None,
        startup_timeout_sec: float | None = None,
        preload: bool = True,
        watchdog_interval_sec: float = _WATCHDOG_INTERVAL_SEC,
        context: _ContextLike | None = None,
        worker_target: WorkerTarget = _worker_main,
    ) -> None:
        self._idle_timeout = (
            idle_timeout_sec
            if idle_timeout_sec is not None
            else _env_float("LAB_VISION_IDLE_TIMEOUT_SEC", _DEFAULT_IDLE_TIMEOUT_SEC)
        )
        self._call_timeout = (
            call_timeout_sec
            if call_timeout_sec is not None
            else _env_float("LAB_VISION_CALL_TIMEOUT_SEC", _DEFAULT_CALL_TIMEOUT_SEC)
        )
        self._startup_timeout = (
            startup_timeout_sec
            if startup_timeout_sec is not None
            else _env_float("LAB_VISION_STARTUP_TIMEOUT_SEC", _DEFAULT_STARTUP_TIMEOUT_SEC)
        )
        self._preload = preload
        self._watchdog_interval = watchdog_interval_sec
        # Never fork: forking a threaded uvicorn deadlocks the CUDA runtime.
        self._ctx: _ContextLike = context if context is not None else get_context("spawn")  # pyright: ignore[reportAttributeAccessIssue]
        self._worker_target = worker_target
        self._lock = threading.Lock()
        self._child: _ProcessLike | None = None
        self._conn: Connection | None = None
        self._last_used = monotonic()
        self._stop = threading.Event()
        self._watchdog = threading.Thread(
            target=self._watchdog_loop, name="lab-vision-gpu-watchdog", daemon=True
        )
        self._watchdog.start()

    # -- public API ---------------------------------------------------------

    def submit(self, method: str, payload: object) -> object:
        """Forward ``(method, payload)`` to the child and return its reply.

        Spawns the child if it is not alive, blocks on the reply (up to the
        per-call timeout), and re-raises any exception the child reported. On a
        dead pipe or timeout the child is reaped and a ``WorkerError`` is raised;
        the next submit respawns a fresh child.
        """
        with self._lock:
            self._ensure_child_locked()
            conn = self._conn
            assert conn is not None  # ensured above or we raised
            self._last_used = monotonic()
            try:
                conn.send((method, payload))
            except (BrokenPipeError, OSError) as exc:
                self._reap_locked()
                raise WorkerError(f"GPU child pipe broke on send: {exc!r}") from exc

            if not conn.poll(self._call_timeout):
                self._reap_locked()
                raise WorkerError(
                    f"GPU child call {method!r} timed out after {self._call_timeout:g}s"
                )
            try:
                reply = conn.recv()
            except (EOFError, OSError) as exc:
                self._reap_locked()
                raise WorkerError(f"GPU child died during {method!r}: {exc!r}") from exc

            self._last_used = monotonic()
            if isinstance(reply, BaseException):
                raise reply
            return reply

    def shutdown(self) -> None:
        """Stop the watchdog and evict the child (idempotent)."""
        self._stop.set()
        with self._lock:
            self._shutdown_child_locked()

    def is_child_alive(self) -> bool:
        with self._lock:
            return self._child is not None and self._child.is_alive()

    # -- internals ----------------------------------------------------------

    def _ensure_child_locked(self) -> None:
        if self._child is not None and self._child.is_alive():
            return
        if self._child is not None:
            self._reap_locked()

        parent_conn, child_conn = self._ctx.Pipe()
        child = self._ctx.Process(
            target=self._worker_target,
            args=(child_conn, self._preload),
            name="lab-vision-gpu-worker",
            daemon=True,
        )
        child.start()
        child_conn.close()  # parent keeps only its end of the pipe
        self._child = child
        self._conn = parent_conn

        if not parent_conn.poll(self._startup_timeout):
            self._reap_locked()
            raise WorkerError(f"GPU child did not become ready within {self._startup_timeout:g}s")
        try:
            signal_value = parent_conn.recv()
        except (EOFError, OSError) as exc:
            self._reap_locked()
            raise WorkerError(f"GPU child crashed during startup: {exc!r}") from exc
        if signal_value != _READY_SIGNAL:
            self._reap_locked()
            raise WorkerError(f"GPU child sent unexpected startup signal: {signal_value!r}")
        self._last_used = monotonic()

    def _watchdog_loop(self) -> None:
        while not self._stop.wait(self._watchdog_interval):
            with self._lock:
                if self._child is None or not self._child.is_alive():
                    continue
                if monotonic() - self._last_used > self._idle_timeout:
                    self._shutdown_child_locked()

    def _shutdown_child_locked(self) -> None:
        """Graceful eviction: ask the child to exit, then escalate to kill."""
        child, conn = self._child, self._conn
        self._child = None
        self._conn = None
        if child is None:
            if conn is not None:
                conn.close()
            return
        try:
            if conn is not None and child.is_alive():
                conn.send((_SHUTDOWN_METHOD, None))
        except (BrokenPipeError, OSError):
            pass
        child.join(timeout=_SHUTDOWN_JOIN_SEC)
        if child.is_alive():
            child.terminate()
            child.join(timeout=_SHUTDOWN_JOIN_SEC)
        if child.is_alive():
            child.kill()
            child.join(timeout=_SHUTDOWN_JOIN_SEC)
        if conn is not None:
            conn.close()

    def _reap_locked(self) -> None:
        """Force-remove a dead or unresponsive child without a graceful message."""
        child, conn = self._child, self._conn
        self._child = None
        self._conn = None
        if conn is not None:
            conn.close()
        if child is None:
            return
        if child.is_alive():
            child.terminate()
            child.join(timeout=_SHUTDOWN_JOIN_SEC)
        if child.is_alive():
            child.kill()
            child.join(timeout=_SHUTDOWN_JOIN_SEC)


class InProcessWorkerManager:
    """A ``WorkerManager`` that dispatches directly to a ``VisionService``.

    Used by tests and any CPU-only deployment. It runs inference in the calling
    process, so it must never be used as the sidecar's GPU manager (that would
    initialize CUDA in the parent). Exceptions propagate unchanged.
    """

    def __init__(self, service: object) -> None:
        self._service = service

    def submit(self, method: str, payload: object) -> object:
        return getattr(self._service, method)(payload)

    def shutdown(self) -> None:
        return None
