"""Per-cell pool of long-lived MCP stdio servers.

Phase 6c shipped one MCP-server-spawn-per-call. That works for one or two
tool calls but adds ~150-250ms of init+teardown per call under gVisor — a
multi-turn agent makes that intolerable. `ToolPool` keeps one stdio server
process per `(sandbox, module)` pair, initialised once and reused for every
call within the lifetime of one cell.

Lifecycle:

    with ToolPool(sandbox) as pool:
        result = pool.invoke("lab.agent.tools.fs_read", "fs_read", {"path": "x"})

`stop()` is idempotent and runs from `__exit__`. We don't try to share pools
across cells in v0.1 — the sandbox itself is per-cell and the cleanup story
stays simple.
"""

from __future__ import annotations

import contextlib
import json
import queue
import subprocess
import threading
import time
from types import TracebackType
from typing import Any, Self

from lab.agent.sandbox import Sandbox
from lab.observability.log import get_logger
from lab.observability.tracing import current_span_attrs, span

log = get_logger(__name__)

#: Default per-response read budget (seconds). A tool call that produces no
#: JSON-RPC reply within this window raises :class:`ToolPoolTimeout` rather
#: than blocking the caller (and the pipe) forever.
DEFAULT_RECV_TIMEOUT_SEC = 120.0


class ToolPoolError(RuntimeError):
    """Raised when the pool itself fails (not when a tool call returns an error)."""


class ToolPoolTimeout(ToolPoolError):
    """Raised when a JSON-RPC response is not received within the read budget."""


class _PooledServer:
    """One long-lived MCP stdio server process inside the sandbox.

    Owns the `podman exec` subprocess, the JSON-RPC framing state, and a
    lock so callers can't interleave concurrent calls on the same stdio
    pipe. We speak the JSON-RPC wire format directly (one JSON message per
    line) — same approach as `_drive_mcp_session_sync` in
    `inspect_bridge/tools.py`, but split out so the init handshake happens
    once.
    """

    __slots__ = (
        "_initialised",
        "_lock",
        "_next_id",
        "_proc",
        "_reader",
        "_recv_q",
        "_recv_timeout",
        "_start_lock",
        "module",
        "sandbox",
    )

    def __init__(
        self,
        sandbox: Sandbox,
        module: str,
        *,
        recv_timeout: float = DEFAULT_RECV_TIMEOUT_SEC,
    ) -> None:
        self.sandbox = sandbox
        self.module = module
        self._proc: subprocess.Popen[bytes] | None = None
        # `_lock` serialises whole request/response round-trips on the pipe;
        # `_start_lock` serialises spawn + init so two threads racing through
        # `ToolPool._get_or_spawn` (which starts outside the pool mutex) can't
        # double-spawn the `podman exec` or interleave the init handshake.
        self._lock = threading.Lock()
        self._start_lock = threading.Lock()
        self._next_id = 1
        self._initialised = False
        self._recv_timeout = recv_timeout
        # Filled in by `start()`: a background reader drains stdout line-by-line
        # onto `_recv_q` so `_recv_response` can apply a timeout (blocking
        # readline can't) and match ids without losing interleaved messages.
        self._reader: threading.Thread | None = None
        self._recv_q: queue.Queue[bytes | None] = queue.Queue()

    def start(self) -> None:
        """Spawn the MCP server inside the sandbox + run the init handshake.

        Idempotent AND thread-safe: concurrent callers serialise on
        `_start_lock`, and a second call once initialised is a no-op. Raises
        `ToolPoolError` if the server can't be reached.
        """

        with self._start_lock:
            if self._initialised:
                return
            argv = [
                "podman",
                "exec",
                "--interactive",
                self.sandbox.container_name,
                "python3",
                "-m",
                self.module,
            ]
            try:
                self._proc = subprocess.Popen(
                    argv,
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                )
            except OSError as exc:
                raise ToolPoolError(f"failed to spawn {self.module}: {exc}") from exc
            self._recv_q = queue.Queue()
            self._reader = threading.Thread(
                target=self._reader_loop,
                args=(self._proc, self._recv_q),
                name=f"tool-pool-reader:{self.module}",
                daemon=True,
            )
            self._reader.start()
            try:
                self._do_initialize()
            except Exception:
                self._terminate_proc()
                raise
            self._initialised = True

    def _reader_loop(self, proc: subprocess.Popen[bytes], q: queue.Queue[bytes | None]) -> None:
        """Drain the server's stdout onto `q`; push `None` on EOF.

        Runs in its own daemon thread so `_recv_response` can honour a timeout
        (a bare `readline()` blocks forever) and so buffered read-ahead can't
        strand a response that arrived while we weren't looking.
        """

        stdout = proc.stdout
        if stdout is None:
            q.put(None)
            return
        try:
            while True:
                line = stdout.readline()
                if not line:
                    break
                q.put(line)
        except Exception as exc:  # pragma: no cover - defensive; pipe teardown races
            log.debug("tool_pool_reader_error", module=self.module, error=str(exc))
        finally:
            q.put(None)

    def _do_initialize(self) -> None:
        # 1. initialize → expect response
        init_id = self._claim_id()
        self._send(
            {
                "jsonrpc": "2.0",
                "id": init_id,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2025-06-18",
                    "capabilities": {},
                    "clientInfo": {"name": "lab-tool-pool", "version": "0.1"},
                },
            }
        )
        self._recv_response(init_id)
        # 2. initialised notification (no response)
        self._send({"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}})

    def invoke(self, tool_name: str, arguments: dict[str, Any]) -> Any:
        """Call `tool_name` with `arguments`; return parsed result.

        Returns the structured content (if present) or the joined text
        content parsed as JSON when possible, raw string otherwise — same
        contract as `_drive_mcp_session_sync` for back-compat with the
        per-call path.
        """

        if not self._initialised:
            self.start()
        with self._lock:
            return self._call_locked(tool_name, arguments)

    def _call_locked(self, tool_name: str, arguments: dict[str, Any]) -> Any:
        req_id = self._claim_id()
        self._send(
            {
                "jsonrpc": "2.0",
                "id": req_id,
                "method": "tools/call",
                "params": {"name": tool_name, "arguments": arguments},
            }
        )
        response = self._recv_response(req_id)
        if "error" in response:
            raise RuntimeError(str(response["error"]))
        result = response.get("result", {})
        if result.get("isError"):
            text_chunks = [
                c.get("text", "") for c in result.get("content", []) if c.get("type") == "text"
            ]
            raise RuntimeError("; ".join(text_chunks) or "tool execution failed")
        if "structuredContent" in result:
            return result["structuredContent"]
        text_chunks = [
            c.get("text", "") for c in result.get("content", []) if c.get("type") == "text"
        ]
        joined = "\n".join(text_chunks)
        try:
            return json.loads(joined)
        except json.JSONDecodeError:
            return joined

    def is_alive(self) -> bool:
        """Cheap liveness probe — `False` if the subprocess has exited."""

        if self._proc is None:
            return False
        return self._proc.poll() is None

    def stop(self) -> None:
        """Tear down the subprocess. Idempotent; safe in `__exit__`."""

        self._terminate_proc()
        self._initialised = False

    def _terminate_proc(self) -> None:
        proc = self._proc
        reader = self._reader
        self._proc = None
        self._reader = None
        if proc is None:
            if reader is not None:
                reader.join(timeout=2)
            return
        with contextlib.suppress(Exception):
            if proc.stdin is not None and not proc.stdin.closed:
                proc.stdin.close()
        try:
            proc.wait(timeout=2)
        except subprocess.TimeoutExpired:
            with contextlib.suppress(Exception):
                proc.kill()
            with contextlib.suppress(Exception):
                proc.wait(timeout=2)
        # The reader exits once stdout hits EOF (which follows the process
        # dying / stdin closing). Join so a torn-down server leaves no thread.
        if reader is not None:
            reader.join(timeout=2)

    def _claim_id(self) -> int:
        self._next_id += 1
        return self._next_id

    def _send(self, payload: dict[str, Any]) -> None:
        proc = self._proc
        if proc is None or proc.stdin is None:
            raise ToolPoolError(f"{self.module}: no stdin to write to")
        data = (json.dumps(payload) + "\n").encode("utf-8")
        try:
            proc.stdin.write(data)
            proc.stdin.flush()
        except (BrokenPipeError, OSError) as exc:
            raise ToolPoolError(f"{self.module}: write failed: {exc}") from exc

    def _recv_response(self, expected_id: int) -> dict[str, Any]:
        """Read JSON-RPC messages until the reply matching `expected_id`.

        Applies `self._recv_timeout` as an overall deadline (raising
        :class:`ToolPoolTimeout` on expiry), discards/logs server-initiated
        notifications (a `method` with no `id`), and skips stale responses
        whose `id` doesn't match — so a slow or chatty server can't desync
        the request/response pairing on the shared pipe.
        """

        deadline = time.monotonic() + self._recv_timeout
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise ToolPoolTimeout(
                    f"{self.module}: no response to id={expected_id} within "
                    f"{self._recv_timeout:.1f}s"
                )
            try:
                line = self._recv_q.get(timeout=remaining)
            except queue.Empty:
                raise ToolPoolTimeout(
                    f"{self.module}: no response to id={expected_id} within "
                    f"{self._recv_timeout:.1f}s"
                ) from None
            if line is None:
                raise ToolPoolError(
                    f"{self.module}: server closed stdout unexpectedly: {self._read_stderr()}"
                )
            try:
                msg = json.loads(line.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                log.warning("tool_pool_bad_line", module=self.module, error=str(exc))
                continue
            if not isinstance(msg, dict):
                log.warning("tool_pool_non_object_message", module=self.module)
                continue
            if "method" in msg and "id" not in msg:
                # Server-initiated notification (e.g. logging/progress) — not a
                # reply to any request; log at debug and keep reading.
                log.debug(
                    "tool_pool_notification",
                    module=self.module,
                    method=msg.get("method"),
                )
                continue
            if msg.get("id") != expected_id:
                log.warning(
                    "tool_pool_id_mismatch",
                    module=self.module,
                    expected=expected_id,
                    got=msg.get("id"),
                )
                continue
            return msg

    def _read_stderr(self) -> str:
        proc = self._proc
        if proc is None or proc.stderr is None:
            return ""
        with contextlib.suppress(Exception):
            return (proc.stderr.read() or b"").decode(errors="replace")
        return ""


class ToolPool:
    """Per-cell pool of MCP servers, keyed by (sandbox, module).

    Thread-safe at the call level (each pooled server has its own lock);
    pool-level lookup is also guarded so concurrent `invoke()` from two
    threads in the same cell behaves correctly. Restarts a server on the
    next `invoke` if `is_alive()` returns False — covers crashes/oom kills.
    """

    def __init__(self, sandbox: Sandbox, *, recv_timeout: float = DEFAULT_RECV_TIMEOUT_SEC) -> None:
        self.sandbox = sandbox
        self._recv_timeout = recv_timeout
        self._servers: dict[str, _PooledServer] = {}
        self._mutex = threading.Lock()

    # ------------------------------------------------------------------
    # public API
    # ------------------------------------------------------------------

    def invoke(self, module: str, tool_name: str, arguments: dict[str, Any]) -> Any:
        """Call `tool_name` on the pooled `module`, spawning if needed."""

        with span(
            "tool_call",
            **{"tool.name": tool_name, "tool.module": module},
        ):
            t0 = time.monotonic()
            try:
                server = self._get_or_spawn(module)
                if not server.is_alive():
                    # The previous server crashed (stderr message landed in
                    # the log at start of `_recv`). Drop it, spawn fresh,
                    # retry the call once. If the fresh server also
                    # crashes, surface that error up the stack — don't loop
                    # forever.
                    log.warning(
                        "tool_pool_server_restart",
                        tool=tool_name,
                        module=module,
                    )
                    self._discard(module)
                    server = self._get_or_spawn(module)
                result = server.invoke(tool_name, arguments)
                latency_ms = int((time.monotonic() - t0) * 1000)
                current_span_attrs(**{"tool.latency_ms": latency_ms})
                log.debug(
                    "tool_call_done",
                    tool=tool_name,
                    module=module,
                    latency_ms=latency_ms,
                )
                return result
            except Exception as exc:
                latency_ms = int((time.monotonic() - t0) * 1000)
                current_span_attrs(
                    **{
                        "tool.latency_ms": latency_ms,
                        "tool.error": str(exc),
                    }
                )
                log.warning(
                    "tool_call_failed",
                    tool=tool_name,
                    module=module,
                    latency_ms=latency_ms,
                    error=str(exc),
                )
                raise

    def stop(self) -> None:
        """Tear down every pooled server. Idempotent."""

        with self._mutex:
            servers = list(self._servers.values())
            self._servers.clear()
        for server in servers:
            server.stop()

    # ------------------------------------------------------------------
    # context manager
    # ------------------------------------------------------------------

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.stop()

    # ------------------------------------------------------------------
    # introspection helpers (used by tests)
    # ------------------------------------------------------------------

    def active_modules(self) -> list[str]:
        with self._mutex:
            return sorted(self._servers)

    # ------------------------------------------------------------------
    # internals
    # ------------------------------------------------------------------

    def _get_or_spawn(self, module: str) -> _PooledServer:
        with self._mutex:
            server = self._servers.get(module)
            if server is None:
                server = _PooledServer(self.sandbox, module, recv_timeout=self._recv_timeout)
                self._servers[module] = server
        # Start outside the mutex so a slow init handshake on one module
        # doesn't block invocations on another module.
        server.start()
        return server

    def _discard(self, module: str) -> None:
        with self._mutex:
            server = self._servers.pop(module, None)
        if server is not None:
            server.stop()


__all__ = ["ToolPool", "ToolPoolError", "ToolPoolTimeout"]
