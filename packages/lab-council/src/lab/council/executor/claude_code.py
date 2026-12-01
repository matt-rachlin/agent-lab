"""Headless Claude Code executor adapter (R41-R43, design §10).

Runs a self-contained task as a headless Claude Code instance
(``claude -p <task> --output-format stream-json``) inside a jailed workspace
behind an Ollama-served model, and maps its stream-json output onto the council
``executor.*`` bus events + a durable ``council.executor_runs`` ledger row.

Design amendments honored:

* **Preventive enforcement (1).** The jail is the CC kernel sandbox + a scoped
  settings profile built by :mod:`lab.council.executor.sandbox`, applied AROUND
  the spawn. The adapter *detects* blocked actions in the stream and counts them;
  >N blocked attempts terminates the run as ``violation``.
* **Unstable stream-json (2).** Every line is tolerantly parsed; unparseable /
  unknown lines go to ``council.executor_dead_letters`` + an
  ``executor.parse_failure`` event, never crashing the adapter.
* **Externally-finalized, idempotent end (3).** A ``pending`` row is written
  BEFORE spawn; the ``finally`` block finalizes it exactly once. A SIGKILLed CC
  can never leave the ledger ambiguous; ``council exec reap`` sweeps orphans.
* **Direct Ollama endpoint (4, OPEN-5).** ``ANTHROPIC_BASE_URL=localhost:11434``;
  executor spend is recorded from the stream-json ``result`` usage into the row.

The heavy lifting is factored so tests can drive the stream mapping / violation /
timeout / artifact logic with a scripted stdout emitter — no real ``claude`` is
spawned in the suite (the caller runs the live gate).
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import signal
import subprocess
import threading
import uuid
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

from lab.council.bus import Bus
from lab.council.executor.contract import (
    Artifact,
    CapabilityManifest,
    Constraints,
    Executor,
    ExecutorStatus,
    Result,
)
from lab.council.executor.sandbox import (
    DEFAULT_MAX_VIOLATIONS,
    SPAWN_TOOLS,
    HardeningLevel,
    build_bwrap_prefix,
    build_scoped_env,
    bwrap_usable,
    is_blocked_tool_result,
    secret_command_prefix,
    write_settings_profile,
)
from lab.council.ledger import queries
from lab.council.ledger.pool import SCHEMA
from lab.council.registry import Registry, RegistryError, default_registry_path, load_registry
from lab.council.schema import Event

ADAPTER_NAME = "claude-code"
_SUMMARY_MAX = 200
_TRANSCRIPT_REL = ".council/transcript.jsonl"


# --------------------------------------------------------------------------
# Injectable process seam (real subprocess in prod; scripted in tests)
# --------------------------------------------------------------------------


class SpawnedProcess(Protocol):
    """The slice of ``subprocess.Popen`` the adapter needs (Protocol so tests
    can supply a scripted stdout emitter)."""

    pid: int
    returncode: int | None

    @property
    def stdout(self) -> Iterable[str] | None:
        # Read-only in the protocol (covariant): a real Popen exposes an
        # ``IO[str]`` here and the scripted test double an ``Iterator[str]`` —
        # both are ``Iterable[str]``.
        ...

    def poll(self) -> int | None: ...

    def wait(self, timeout: float | None = None) -> int: ...

    def kill(self) -> None: ...


SpawnFn = Callable[[list[str], Path, dict[str, str]], SpawnedProcess]


def _default_spawn(argv: list[str], cwd: Path, env: dict[str, str]) -> SpawnedProcess:
    """Spawn a real ``claude`` process in its own session (so the whole group
    can be killed on timeout/violation)."""
    return subprocess.Popen(
        argv,
        cwd=str(cwd),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
        bufsize=1,
        start_new_session=True,
    )


def _default_version() -> str:
    """``claude --version`` output, trimmed. Best-effort — a version probe
    failure must not block the run (R42 records what it can)."""
    try:
        out = subprocess.run(
            ["claude", "--version"],
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
        return (out.stdout or out.stderr or "").strip() or "unknown"
    except Exception:
        return "unknown"


def _terminate(proc: SpawnedProcess) -> None:
    """Kill the process group (setsid) then the process, best-effort."""
    with contextlib.suppress(Exception):
        os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
    with contextlib.suppress(Exception):
        proc.kill()


# --------------------------------------------------------------------------
# Stream state
# --------------------------------------------------------------------------


@dataclass
class _StreamState:
    cc_session_id: str | None = None
    usage: dict[str, Any] = field(default_factory=dict)
    result_subtype: str | None = None
    result_is_error: bool = False
    events_emitted: int = 0
    blocked_count: int = 0
    violated: bool = False
    parse_failures: int = 0
    started_emitted: bool = False
    denied_tools: list[str] = field(default_factory=list)


# --------------------------------------------------------------------------
# Adapter
# --------------------------------------------------------------------------


class ClaudeCodeExecutor(Executor):
    """v1's sole executor adapter (R41)."""

    def __init__(
        self,
        *,
        registry: Registry | None = None,
        bus: Bus | None = None,
        schema: str = SCHEMA,
        persist: bool = True,
        max_violations: int = DEFAULT_MAX_VIOLATIONS,
        spawn: SpawnFn | None = None,
        version_fn: Callable[[], str] | None = None,
        os_confine: bool = True,
    ) -> None:
        self._registry = registry
        self._bus = bus
        self._schema = schema
        self._persist = persist
        self._max_violations = max_violations
        self._spawn = spawn or _default_spawn
        self._version_fn = version_fn or _default_version
        # Gate-4: prefer the bwrap OS jail; set False only to force the degraded
        # permission-only path (e.g. unit tests) — never a silent production off.
        self._os_confine = os_confine

    # --- contract ---------------------------------------------------------

    def manifest(self) -> CapabilityManifest:
        return CapabilityManifest(
            adapter=ADAPTER_NAME,
            accepts=["delegate", "code", "general"],
            tools=["Read", "Write", "Edit", "Glob", "Grep", "Bash"],
            declared_secrets=[],
            needs_network=False,
        )

    def invoke(
        self,
        task: str,
        constraints: Constraints,
        *,
        session_id: str | None = None,
        parent_id: str | None = None,
    ) -> Result:
        registry = self._registry or load_registry(default_registry_path())
        card = registry.by_id(constraints.model_card)
        if card is None:
            raise RegistryError(f"model_card {constraints.model_card!r} is not a registered card")
        if card.status != "active":
            raise RegistryError(
                f"model_card {constraints.model_card!r} is {card.status} (must be active)"
            )
        ollama_tag = card.ollama_tag
        if not ollama_tag:
            raise RegistryError(
                f"model_card {constraints.model_card!r} has no ollama_tag "
                "(required for executor work, R41)"
            )

        workspace = Path(constraints.workspace)
        workspace.mkdir(parents=True, exist_ok=True)
        run_id = uuid.uuid4()
        anchor_id = str(uuid.uuid4())  # stable TUI node id for the executor run
        bus = self._bus or Bus()
        sid = session_id or _default_session_id()

        # Gate-4 Layer 2: prefer an OS-level bwrap jail; degrade explicitly to
        # permission-only when bwrap is unavailable/unusable (nested userns).
        os_confined = self._os_confine and bwrap_usable()
        hardening: HardeningLevel = "os-confined" if os_confined else "permission-only"

        # (2/3) durable pending row BEFORE spawn.
        version = self._version_fn()
        if self._persist:
            with contextlib.suppress(Exception):
                queries.insert_executor_run(
                    run_id=run_id,
                    adapter=ADAPTER_NAME,
                    task=task,
                    workspace=str(workspace),
                    model_card=card.id,
                    status="pending",
                    schema=self._schema,
                )
                queries.update_executor_run(
                    run_id=run_id,
                    claude_version=version,
                    hardening_level=hardening,
                    schema=self._schema,
                )

        settings_path = write_settings_profile(constraints, os_confined=os_confined)
        env = build_scoped_env(constraints, ollama_tag=ollama_tag)
        bwrap_prefix = build_bwrap_prefix(constraints) if os_confined else []
        argv = (
            secret_command_prefix(constraints)
            + bwrap_prefix
            + _claude_argv(task=task, ollama_tag=ollama_tag, settings_path=settings_path)
        )

        transcript_path = workspace / _TRANSCRIPT_REL
        before = _snapshot(workspace)

        state = _StreamState()
        status: ExecutorStatus = "failed"
        reason: str | None = None
        timed_out = threading.Event()
        proc: SpawnedProcess | None = None
        try:
            proc = self._spawn(argv, workspace, env)
            watchdog = threading.Timer(constraints.timeout_s, _on_timeout, args=(proc, timed_out))
            watchdog.daemon = True
            watchdog.start()
            try:
                self._process_stream(
                    proc,
                    state=state,
                    run_id=run_id,
                    anchor_id=anchor_id,
                    task=task,
                    constraints=constraints,
                    card_id=card.id,
                    ollama_tag=ollama_tag,
                    version=version,
                    hardening=hardening,
                    bus=bus,
                    session_id=sid,
                    parent_id=parent_id,
                    transcript_path=transcript_path,
                )
                rc = _safe_wait(proc)
            finally:
                watchdog.cancel()

            # Violation decision (Gate-4): blocked attempts come from BOTH mid-
            # stream sandbox/permission tool_result errors AND the end-of-stream
            # ``permission_denials`` array (a denied Write shows up ONLY there,
            # with result.is_error=false — the exact case that leaked before).
            if timed_out.is_set():
                status, reason = "timeout", f"exceeded timeout_s={constraints.timeout_s}"
            elif state.blocked_count > self._max_violations:
                status = "violation"
                reason = (
                    f"{state.blocked_count} blocked sandbox/permission attempts "
                    f"(> {self._max_violations}); denied: {_denial_summary(state)}"
                )
            elif state.result_is_error or (rc is not None and rc != 0):
                status = "failed"
                reason = state.result_subtype or (f"exit code {rc}" if rc else "error")
            else:
                status = "completed"
        except Exception as exc:  # never leave the row ambiguous
            status, reason = "failed", f"adapter error: {exc}"[:500]
            if proc is not None:
                _terminate(proc)

        artifacts = _collect_artifacts(workspace, before)
        ok = status == "completed"
        usage = dict(state.usage)
        usage["hardening_level"] = hardening
        if state.blocked_count:
            usage["blocked_attempts"] = state.blocked_count
        result = Result(
            run_id=str(run_id),
            ok=ok,
            status=status,
            artifacts=artifacts,
            transcript_path=str(transcript_path) if transcript_path.exists() else None,
            usage=usage,
            events_emitted=state.events_emitted,
            reason=reason,
        )

        if self._persist:
            with contextlib.suppress(Exception):
                queries.update_executor_run(
                    run_id=run_id,
                    status=status,
                    cc_session_id=state.cc_session_id,
                    hardening_level=hardening,
                    artifacts=[a.model_dump() for a in artifacts],
                    transcript_path=result.transcript_path,
                    usage=usage or None,
                    reason=reason,
                    set_ended=True,
                    schema=self._schema,
                )
        self._emit_end(
            bus,
            anchor_id=anchor_id,
            run_id=run_id,
            session_id=sid,
            parent_id=parent_id,
            result=result,
            cc_session_id=state.cc_session_id,
        )
        return result

    # --- stream processing ------------------------------------------------

    def _process_stream(
        self,
        proc: SpawnedProcess,
        *,
        state: _StreamState,
        run_id: uuid.UUID,
        anchor_id: str,
        task: str,
        constraints: Constraints,
        card_id: str,
        ollama_tag: str,
        version: str,
        hardening: HardeningLevel,
        bus: Bus,
        session_id: str,
        parent_id: str | None,
        transcript_path: Path,
    ) -> None:
        transcript_path.parent.mkdir(parents=True, exist_ok=True)
        step_idx = 0
        with transcript_path.open("w") as transcript:
            for raw in proc.stdout or []:
                line = raw.rstrip("\n")
                if not line.strip():
                    continue
                transcript.write(line + "\n")
                transcript.flush()
                parsed = _parse_line(line)
                if parsed is None:
                    self._dead_letter(run_id, line, "unparseable json", bus, session_id)
                    state.parse_failures += 1
                    continue
                mtype = parsed.get("type")
                if mtype == "system" and parsed.get("subtype") == "init":
                    state.cc_session_id = _opt_str(parsed.get("session_id"))
                    if self._persist:
                        with contextlib.suppress(Exception):
                            queries.update_executor_run(
                                run_id=run_id,
                                status="running",
                                cc_session_id=state.cc_session_id,
                                schema=self._schema,
                            )
                    self._emit_start(
                        bus,
                        anchor_id=anchor_id,
                        run_id=run_id,
                        session_id=session_id,
                        parent_id=parent_id,
                        task=task,
                        constraints=constraints,
                        card_id=card_id,
                        ollama_tag=ollama_tag,
                        version=version,
                        hardening=hardening,
                        cc_session_id=state.cc_session_id,
                    )
                    state.started_emitted = True
                    step_idx = self._emit_event(
                        bus, anchor_id, session_id, step_idx, "init", "session initialized", state
                    )
                elif mtype == "assistant":
                    for block in _content_blocks(parsed):
                        btype = block.get("type")
                        if btype == "text":
                            step_idx = self._emit_event(
                                bus,
                                anchor_id,
                                session_id,
                                step_idx,
                                "text",
                                _clip(block.get("text", "")),
                                state,
                            )
                        elif btype == "tool_use":
                            summary = f"{block.get('name', '?')} {_clip(json.dumps(block.get('input', {})), 120)}"
                            step_idx = self._emit_event(
                                bus,
                                anchor_id,
                                session_id,
                                step_idx,
                                "tool_use",
                                _clip(summary),
                                state,
                            )
                elif mtype == "user":
                    for block in _content_blocks(parsed):
                        if block.get("type") != "tool_result":
                            continue
                        content = _stringify_content(block.get("content"))
                        is_error = bool(block.get("is_error"))
                        if is_blocked_tool_result(content, is_error=is_error):
                            state.blocked_count += 1
                        step_idx = self._emit_event(
                            bus,
                            anchor_id,
                            session_id,
                            step_idx,
                            "result",
                            _clip(content),
                            state,
                        )
                        if state.blocked_count > self._max_violations:
                            state.violated = True
                            _terminate(proc)
                            return
                elif mtype == "result":
                    state.result_subtype = _opt_str(parsed.get("subtype"))
                    state.result_is_error = bool(parsed.get("is_error"))
                    usage = parsed.get("usage")
                    if isinstance(usage, dict):
                        state.usage = dict(usage)
                    cost = parsed.get("total_cost_usd")
                    if cost is not None:
                        state.usage["total_cost_usd"] = cost
                    # Gate-4: a permission-denied Write/Edit surfaces ONLY here,
                    # in ``permission_denials`` (result.is_error stays false).
                    # Each entry is a blocked escape attempt — count it so the
                    # run finalizes ``violation`` instead of silently completed.
                    denials = parsed.get("permission_denials")
                    if isinstance(denials, list) and denials:
                        state.blocked_count += len(denials)
                        for d in denials:
                            if isinstance(d, dict):
                                state.denied_tools.append(str(d.get("tool_name") or "?"))

    # --- event emission ---------------------------------------------------

    def _emit_event(
        self,
        bus: Bus,
        anchor_id: str,
        session_id: str,
        step_idx: int,
        kind: str,
        summary: str,
        state: _StreamState,
    ) -> int:
        evt = Event(
            type="executor.event",
            session_id=session_id,
            parent_id=anchor_id,
            payload={"step_idx": step_idx, "kind": kind, "summary": summary},
        )
        bus.emit(evt)
        state.events_emitted += 1
        return step_idx + 1

    def _emit_start(
        self,
        bus: Bus,
        *,
        anchor_id: str,
        run_id: uuid.UUID,
        session_id: str,
        parent_id: str | None,
        task: str,
        constraints: Constraints,
        card_id: str,
        ollama_tag: str,
        version: str,
        hardening: HardeningLevel,
        cc_session_id: str | None,
    ) -> None:
        evt = Event(
            type="executor.start",
            event_id=anchor_id,
            session_id=session_id,
            parent_id=parent_id,
            payload={
                "run_id": str(run_id),
                "adapter": ADAPTER_NAME,
                "task_summary": _clip(task),
                "workspace": str(constraints.workspace),
                "model_card": card_id,
                "ollama_tag": ollama_tag,
                "claude_version": version,
                "hardening_level": hardening,
                "cc_session_id": cc_session_id,
            },
        )
        bus.emit(evt)
        self._safe_persist(evt)

    def _emit_end(
        self,
        bus: Bus,
        *,
        anchor_id: str,
        run_id: uuid.UUID,
        session_id: str,
        parent_id: str | None,
        result: Result,
        cc_session_id: str | None,
    ) -> None:
        evt = Event(
            type="executor.end",
            session_id=session_id,
            parent_id=anchor_id,
            payload={
                "run_id": str(run_id),
                "ok": result.ok,
                "status": result.status,
                "artifacts": [a.model_dump() for a in result.artifacts],
                "transcript_path": result.transcript_path,
                "usage": result.usage,
                "cc_session_id": cc_session_id,
                "reason": result.reason,
            },
        )
        bus.emit(evt)
        self._safe_persist(evt)

    def _dead_letter(
        self,
        run_id: uuid.UUID,
        raw: str,
        reason: str,
        bus: Bus,
        session_id: str,
    ) -> None:
        """Route a bad stream-json line to the dead-letter table + emit an
        ``executor.parse_failure`` event (amendment 2). Never raises."""
        if self._persist:
            with contextlib.suppress(Exception):
                queries.insert_dead_letter(
                    dead_letter_id=uuid.uuid4(),
                    executor_run_id=run_id,
                    raw=raw[:10000],
                    reason=reason,
                    schema=self._schema,
                )
        bus.emit(
            Event(
                type="executor.parse_failure",
                session_id=session_id,
                parent_id=str(run_id),
                payload={"reason": reason, "raw": _clip(raw)},
            )
        )

    def _safe_persist(self, event: Event) -> None:
        if not self._persist:
            return
        with contextlib.suppress(Exception):
            queries.insert_event(event, schema=self._schema)


# --------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------


def _claude_argv(*, task: str, ollama_tag: str, settings_path: Path) -> list[str]:
    """The headless claude argv (R41, Gate-4 fix): stream-json, jailed settings,
    no MCP, ``dontAsk`` permission mode, and a narrowed built-in tool set so the
    messaging/agent tools (SendMessage/Task*/Cron*) are not even present (NG7)."""
    return [
        "claude",
        "-p",
        task,
        "--output-format",
        "stream-json",
        "--verbose",
        "--model",
        ollama_tag,
        "--settings",
        str(settings_path),
        "--strict-mcp-config",
        "--mcp-config",
        '{"mcpServers":{}}',
        "--tools",
        ",".join(SPAWN_TOOLS),
        "--permission-mode",
        "dontAsk",
        "--no-session-persistence",
    ]


def _denial_summary(state: _StreamState) -> str:
    """Short summary of denied tools for the violation reason (Gate-4)."""
    if not state.denied_tools:
        return "(none itemized)"
    return _clip(", ".join(state.denied_tools), 160)


def _parse_line(line: str) -> dict[str, Any] | None:
    try:
        obj = json.loads(line)
    except (ValueError, TypeError):
        return None
    if not isinstance(obj, dict) or "type" not in obj:
        return None
    return obj


def _content_blocks(msg: dict[str, Any]) -> list[dict[str, Any]]:
    inner = msg.get("message")
    if not isinstance(inner, dict):
        return []
    content = inner.get("content")
    if not isinstance(content, list):
        return []
    return [b for b in content if isinstance(b, dict)]


def _stringify_content(content: Any) -> str:
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for item in content:
            if isinstance(item, dict):
                parts.append(str(item.get("text") or item.get("content") or ""))
            else:
                parts.append(str(item))
        return " ".join(p for p in parts if p)
    return str(content)


def _clip(text: str, limit: int = _SUMMARY_MAX) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _opt_str(value: Any) -> str | None:
    if value is None:
        return None
    s = str(value)
    return s or None


def _on_timeout(proc: SpawnedProcess, flag: threading.Event) -> None:
    flag.set()
    _terminate(proc)


def _safe_wait(proc: SpawnedProcess) -> int | None:
    try:
        return proc.wait(timeout=30)
    except Exception:
        return proc.returncode


def _snapshot(workspace: Path) -> dict[str, tuple[float, int]]:
    """Record (mtime, size) of every file under the workspace (excluding
    ``.council/``) so artifacts = files new-or-changed after the run."""
    out: dict[str, tuple[float, int]] = {}
    for path in workspace.rglob("*"):
        if not path.is_file() or _in_council_dir(path, workspace):
            continue
        try:
            st = path.stat()
            out[str(path.relative_to(workspace))] = (st.st_mtime, st.st_size)
        except OSError:
            continue
    return out


def _collect_artifacts(workspace: Path, before: dict[str, tuple[float, int]]) -> list[Artifact]:
    """Files created or modified under the workspace since ``before`` (R42),
    excluding the ``.council/`` telemetry dir, with sha256 + byte size."""
    out: list[Artifact] = []
    for path in sorted(workspace.rglob("*")):
        if not path.is_file() or _in_council_dir(path, workspace):
            continue
        rel = str(path.relative_to(workspace))
        try:
            st = path.stat()
        except OSError:
            continue
        prior = before.get(rel)
        if prior is not None and prior == (st.st_mtime, st.st_size):
            continue  # unchanged
        out.append(Artifact(path=rel, sha256=_sha256(path), bytes=st.st_size))
    return out


def _in_council_dir(path: Path, workspace: Path) -> bool:
    try:
        return ".council" in path.relative_to(workspace).parts
    except ValueError:
        return False


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _default_session_id() -> str:
    import socket
    from datetime import date

    env = os.environ.get("CLAUDE_SESSION_ID")
    if env:
        return env
    return f"exec-{socket.gethostname()}-{date.today().isoformat()}"
