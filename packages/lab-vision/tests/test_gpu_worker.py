"""Unit tests for the persistent GPU child manager and its worker loop.

These tests never touch CUDA. The real ``_worker_main`` loop is exercised over a
real pipe with a fake service, and the ``GpuWorkerManager`` lifecycle (lazy spawn,
idle eviction, respawn, per-call timeout, error surfacing) is driven through a
thread-backed fake multiprocessing context so no interpreter is actually spawned.
"""

from __future__ import annotations

import multiprocessing as mp
import os
import threading
import time
from collections.abc import Callable
from functools import partial
from multiprocessing.connection import Connection
from typing import cast

import pytest
from lab.vision.gpu_worker import (
    GpuWorkerManager,
    InProcessWorkerManager,
    ServiceFactory,
    WorkerError,
    _worker_main,
)


def _factory(service: _FakeService) -> ServiceFactory:
    """Cast a fake service into the nominal ServiceFactory type for _worker_main."""
    return cast(ServiceFactory, lambda: service)


# --------------------------------------------------------------------------- #
# Fake service + thread-backed multiprocessing context                        #
# --------------------------------------------------------------------------- #


class _FakeService:
    """Stands in for VisionService; records calls and can raise on demand."""

    def __init__(self) -> None:
        self.preloaded = False
        self.calls: list[tuple[str, object]] = []

    def preload(self) -> None:
        self.preloaded = True

    def detect(self, payload: object) -> str:
        self.calls.append(("detect", payload))
        return f"detected:{payload}"

    def bad_input(self, payload: object) -> str:
        raise ValueError("bad image")

    def explode(self, payload: object) -> str:
        raise RuntimeError("cuda blew up")


class _ThreadProcess:
    """A ``Process``-like object that runs the target in a daemon thread.

    The child connection fd is duplicated so the manager's ``child_conn.close()``
    (which closes the shared in-process fd) does not break the worker thread.
    ``terminate``/``kill`` cannot stop a thread; the manager only relies on them
    after it has already abandoned the child, and the fakes exit cooperatively.
    """

    def __init__(self, target: Callable[..., object], args: tuple[object, ...]) -> None:
        conn = args[0]
        assert isinstance(conn, Connection)
        dup = Connection(os.dup(conn.fileno()))
        self._thread = threading.Thread(
            target=target, args=(dup, *args[1:]), name="fake-gpu-worker", daemon=True
        )

    def start(self) -> None:
        self._thread.start()

    def is_alive(self) -> bool:
        return self._thread.is_alive()

    def join(self, timeout: float | None = None) -> None:
        self._thread.join(timeout)

    def terminate(self) -> None:
        return None

    def kill(self) -> None:
        return None


class _FakeContext:
    def Pipe(self) -> tuple[Connection, Connection]:
        return mp.Pipe()

    def Process(
        self,
        *,
        target: Callable[..., object],
        args: tuple[object, ...],
        name: str,
        daemon: bool,
    ) -> _ThreadProcess:
        return _ThreadProcess(target, args)


def _echo_worker(conn: Connection, preload: bool) -> None:
    """Minimal worker: announce ready, echo method:payload, exit on shutdown."""
    conn.send("ready")
    try:
        while True:
            method, payload = conn.recv()
            if method == "__shutdown__":
                break
            conn.send(f"{method}:{payload}")
    except EOFError:
        pass
    finally:
        conn.close()


def _hang_worker(release: threading.Event, conn: Connection, preload: bool) -> None:
    """Worker that receives a call and never replies until released."""
    conn.send("ready")
    conn.recv()
    release.wait(timeout=10.0)
    conn.close()


# --------------------------------------------------------------------------- #
# The real _worker_main loop over a real pipe                                  #
# --------------------------------------------------------------------------- #


def _run_worker_thread(child: Connection, preload: bool, service: _FakeService) -> threading.Thread:
    thread = threading.Thread(
        target=partial(_worker_main, service_factory=_factory(service)),
        args=(child, preload),
        daemon=True,
    )
    thread.start()
    return thread


def test_worker_main_ready_dispatch_and_shutdown() -> None:
    parent, child = mp.Pipe()
    service = _FakeService()
    thread = _run_worker_thread(child, True, service)
    try:
        assert parent.recv() == "ready"
        parent.send(("detect", "img-1"))
        assert parent.recv() == "detected:img-1"
        assert service.calls == [("detect", "img-1")]
        parent.send(("__shutdown__", None))
    finally:
        thread.join(timeout=5.0)
    assert service.preloaded is True
    assert thread.is_alive() is False


def test_worker_main_passes_through_client_error_type() -> None:
    parent, child = mp.Pipe()
    service = _FakeService()
    thread = _run_worker_thread(child, False, service)
    try:
        assert parent.recv() == "ready"
        parent.send(("bad_input", "x"))
        reply = parent.recv()
        assert isinstance(reply, ValueError)
        assert str(reply) == "bad image"
        parent.send(("__shutdown__", None))
    finally:
        thread.join(timeout=5.0)


def test_worker_main_wraps_generic_exception_as_worker_error() -> None:
    parent, child = mp.Pipe()
    service = _FakeService()
    thread = _run_worker_thread(child, False, service)
    try:
        assert parent.recv() == "ready"
        parent.send(("explode", "x"))
        reply = parent.recv()
        assert isinstance(reply, WorkerError)
        assert "cuda blew up" in str(reply)
        # The loop survives the error and still serves the next call.
        parent.send(("detect", "after-error"))
        assert parent.recv() == "detected:after-error"
        parent.send(("__shutdown__", None))
    finally:
        thread.join(timeout=5.0)


# --------------------------------------------------------------------------- #
# GpuWorkerManager lifecycle via the thread-backed fake context               #
# --------------------------------------------------------------------------- #


def _manager(**kwargs: object) -> GpuWorkerManager:
    defaults: dict[str, object] = {
        "idle_timeout_sec": 100.0,
        "call_timeout_sec": 5.0,
        "startup_timeout_sec": 5.0,
        "preload": False,
        "watchdog_interval_sec": 0.02,
        "context": _FakeContext(),
        "worker_target": _echo_worker,
    }
    defaults.update(kwargs)
    return GpuWorkerManager(**defaults)  # type: ignore[arg-type]


def test_manager_spawns_lazily_and_proxies_a_call() -> None:
    manager = _manager()
    try:
        assert manager.is_child_alive() is False
        assert manager.submit("detect", "img") == "detect:img"
        assert manager.is_child_alive() is True
    finally:
        manager.shutdown()


def test_manager_evicts_after_idle_then_respawns() -> None:
    manager = _manager(idle_timeout_sec=0.15, watchdog_interval_sec=0.02)
    try:
        assert manager.submit("detect", "a") == "detect:a"
        assert manager.is_child_alive() is True
        # Wait past the idle window; the watchdog must evict the child.
        deadline = time.monotonic() + 3.0
        while manager.is_child_alive() and time.monotonic() < deadline:
            time.sleep(0.02)
        assert manager.is_child_alive() is False
        # The next submit respawns a fresh child transparently.
        assert manager.submit("detect", "b") == "detect:b"
        assert manager.is_child_alive() is True
    finally:
        manager.shutdown()


def test_manager_surfaces_worker_error_from_real_loop() -> None:
    service = _FakeService()
    target = partial(_worker_main, service_factory=_factory(service))
    manager = _manager(worker_target=target)
    try:
        with pytest.raises(WorkerError, match="cuda blew up"):
            manager.submit("explode", "x")
        # Child stays alive after a handled error; a good call still works.
        assert manager.submit("detect", "ok") == "detected:ok"
    finally:
        manager.shutdown()


def test_manager_reraises_client_error_type_from_real_loop() -> None:
    service = _FakeService()
    target = partial(_worker_main, service_factory=_factory(service))
    manager = _manager(worker_target=target)
    try:
        with pytest.raises(ValueError, match="bad image"):
            manager.submit("bad_input", "x")
    finally:
        manager.shutdown()


def test_manager_times_out_a_hung_child() -> None:
    release = threading.Event()
    target = partial(_hang_worker, release)
    manager = _manager(call_timeout_sec=0.2, worker_target=target)
    try:
        with pytest.raises(WorkerError, match="timed out"):
            manager.submit("detect", "x")
        assert manager.is_child_alive() is False
    finally:
        release.set()
        manager.shutdown()


def test_manager_shutdown_is_idempotent() -> None:
    manager = _manager()
    manager.submit("detect", "x")
    manager.shutdown()
    manager.shutdown()
    assert manager.is_child_alive() is False


# --------------------------------------------------------------------------- #
# InProcessWorkerManager                                                       #
# --------------------------------------------------------------------------- #


def test_in_process_manager_dispatches_and_propagates_errors() -> None:
    service = _FakeService()
    manager = InProcessWorkerManager(service)
    assert manager.submit("detect", "img") == "detected:img"
    with pytest.raises(ValueError, match="bad image"):
        manager.submit("bad_input", "x")
    manager.shutdown()
