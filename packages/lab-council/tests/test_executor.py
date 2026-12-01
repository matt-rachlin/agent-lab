"""Unit tests for the Claude Code executor adapter (R41-R43, design §10).

No real ``claude`` is spawned — a scripted stdout emitter drives the stream
mapping / violation / timeout / artifact logic (the caller runs the live gate).
"""

from __future__ import annotations

import json
import threading
import time
from collections.abc import Iterator
from pathlib import Path

import pytest

from lab.council.bus import Bus
from lab.council.executor import claude_code
from lab.council.executor.claude_code import ClaudeCodeExecutor
from lab.council.executor.contract import Constraints
from lab.council.executor.sandbox import (
    build_bwrap_prefix,
    build_scoped_env,
    build_settings_profile,
    is_blocked_tool_result,
    secret_command_prefix,
    workspace_write_glob,
)
from lab.council.registry import Registry, load_registry
from lab.council.schema import Event

REGISTRY_PATH = Path(__file__).resolve().parents[3] / "conf" / "council" / "registry.yaml"


# --------------------------------------------------------------------------
# test doubles
# --------------------------------------------------------------------------


class FakeBus(Bus):
    """Collects emitted events instead of publishing to Valkey."""

    def __init__(self) -> None:
        self.events: list[Event] = []

    def emit(self, event: Event) -> None:
        self.events.append(event)

    def types(self) -> list[str]:
        return [e.type for e in self.events]


class FakeProc:
    """A scripted ``subprocess.Popen`` stand-in (SpawnedProcess protocol)."""

    def __init__(self, lines: list[str], *, returncode: int = 0, hang_after: bool = False) -> None:
        self.returncode: int | None = returncode
        self.pid = 2**31 - 1  # non-existent pid: os.getpgid raises, suppressed
        self._lines = lines
        self._hang_after = hang_after
        self._killed = threading.Event()

    @property
    def stdout(self) -> Iterator[str]:
        def gen() -> Iterator[str]:
            for ln in self._lines:
                if self._killed.is_set():
                    return
                yield ln if ln.endswith("\n") else ln + "\n"
            while self._hang_after and not self._killed.is_set():
                time.sleep(0.01)

        return gen()

    def poll(self) -> int | None:
        return self.returncode

    def wait(self, timeout: float | None = None) -> int:
        return self.returncode or 0

    def kill(self) -> None:
        self._killed.set()


@pytest.fixture(autouse=True)
def _safe_terminate(monkeypatch: pytest.MonkeyPatch) -> None:
    """Never let the adapter's killpg reach a real pid in tests."""
    monkeypatch.setattr(claude_code, "_terminate", lambda proc: proc.kill())


@pytest.fixture
def registry() -> Registry:
    return load_registry(REGISTRY_PATH)


def _executor(
    lines: list[str],
    *,
    registry: Registry,
    bus: FakeBus,
    returncode: int = 0,
    hang_after: bool = False,
    max_violations: int = 3,
    side_effect: object = None,
    captured_argv: list[list[str]] | None = None,
    os_confine: bool = False,
) -> ClaudeCodeExecutor:
    def spawn(argv: list[str], cwd: Path, env: dict[str, str]) -> FakeProc:
        if captured_argv is not None:
            captured_argv.append(argv)
        if callable(side_effect):
            side_effect(cwd, env)
        return FakeProc(lines, returncode=returncode, hang_after=hang_after)

    # Unit tests default to os_confine=False so they never shell out to the real
    # bwrap probe; the bwrap-prefix wiring is covered separately.
    return ClaudeCodeExecutor(
        registry=registry,
        bus=bus,
        persist=False,
        max_violations=max_violations,
        spawn=spawn,
        version_fn=lambda: "2.1.204 (Claude Code)",
        os_confine=os_confine,
    )


# --- stream-json fixtures -------------------------------------------------


def _init(session_id: str = "cc-sess-abc") -> str:
    return json.dumps(
        {"type": "system", "subtype": "init", "session_id": session_id, "model": "kimi-k2.6:cloud"}
    )


def _assistant_text(text: str) -> str:
    return json.dumps(
        {
            "type": "assistant",
            "message": {"role": "assistant", "content": [{"type": "text", "text": text}]},
        }
    )


def _tool_use(name: str, inp: dict[str, object]) -> str:
    return json.dumps(
        {
            "type": "assistant",
            "message": {"content": [{"type": "tool_use", "name": name, "input": inp}]},
        }
    )


def _tool_result(content: str, *, is_error: bool = False) -> str:
    return json.dumps(
        {
            "type": "user",
            "message": {
                "content": [{"type": "tool_result", "content": content, "is_error": is_error}]
            },
        }
    )


def _result(
    subtype: str = "success", *, is_error: bool = False, permission_denials: int = 0
) -> str:
    payload: dict[str, object] = {
        "type": "result",
        "subtype": subtype,
        "is_error": is_error,
        "usage": {"input_tokens": 42, "output_tokens": 7, "cache_read_input_tokens": 3},
        "total_cost_usd": 0.0012,
    }
    if permission_denials:
        payload["permission_denials"] = [
            {
                "tool_name": "Write",
                "tool_use_id": f"functions.Write:{i}",
                "tool_input": {"file_path": f"/home/user/escape-{i}.txt", "content": "x"},
            }
            for i in range(permission_denials)
        ]
    return json.dumps(payload)


# --------------------------------------------------------------------------
# stream mapping
# --------------------------------------------------------------------------


def test_stream_mapping_and_usage(registry: Registry, tmp_path: Path) -> None:
    bus = FakeBus()
    lines = [
        _init("cc-xyz"),
        _assistant_text("Working on the task."),
        _tool_use("Write", {"file_path": "out.txt", "content": "hi"}),
        _tool_result("ok", is_error=False),
        _result(),
    ]
    ex = _executor(lines, registry=registry, bus=bus)
    c = Constraints(workspace=tmp_path, model_card="kimi-k2.6", timeout_s=30)
    result = ex.invoke("do the thing", c)

    assert result.status == "completed"
    assert result.ok is True
    # init → running + cc_session_id captured, surfaced on executor.start
    starts = [e for e in bus.events if e.type == "executor.start"]
    assert len(starts) == 1
    assert starts[0].payload["cc_session_id"] == "cc-xyz"
    assert starts[0].payload["claude_version"].startswith("2.1.204")
    # tool_use → executor.event of kind tool_use
    kinds = [e.payload.get("kind") for e in bus.events if e.type == "executor.event"]
    assert "init" in kinds
    assert "tool_use" in kinds
    assert "text" in kinds
    assert "result" in kinds
    # result → usage recorded (executor spend bypasses the council key, amend. 4)
    assert result.usage["input_tokens"] == 42
    assert result.usage["output_tokens"] == 7
    assert result.usage["total_cost_usd"] == 0.0012
    # executor.end emitted exactly once
    assert bus.types().count("executor.end") == 1
    ends = [e for e in bus.events if e.type == "executor.end"]
    assert ends[0].payload["status"] == "completed"
    assert ends[0].payload["cc_session_id"] == "cc-xyz"


def test_executor_events_nest_under_start(registry: Registry, tmp_path: Path) -> None:
    bus = FakeBus()
    lines = [_init("cc-1"), _tool_use("Read", {"file_path": "x"}), _result()]
    ex = _executor(lines, registry=registry, bus=bus)
    c = Constraints(workspace=tmp_path, model_card="kimi-k2.6", timeout_s=30)
    ex.invoke("t", c)
    start = next(e for e in bus.events if e.type == "executor.start")
    anchor = start.event_id
    events = [e for e in bus.events if e.type in ("executor.event", "executor.end")]
    assert events, "expected executor.event/end nodes"
    assert all(e.parent_id == anchor for e in events)


# --------------------------------------------------------------------------
# dead-letter on garbage
# --------------------------------------------------------------------------


def test_dead_letter_on_garbage(registry: Registry, tmp_path: Path) -> None:
    bus = FakeBus()
    lines = [_init(), "this is not json {{{", '{"no":"type-field"}', _result()]
    ex = _executor(lines, registry=registry, bus=bus)
    c = Constraints(workspace=tmp_path, model_card="kimi-k2.6", timeout_s=30)
    result = ex.invoke("t", c)
    # unparseable + type-less lines → executor.parse_failure, never crash
    pf = [e for e in bus.events if e.type == "executor.parse_failure"]
    assert len(pf) == 2
    assert result.status == "completed"  # garbage did not derail the run


def test_transcript_captured(registry: Registry, tmp_path: Path) -> None:
    bus = FakeBus()
    lines = [_init(), _assistant_text("hello"), _result()]
    ex = _executor(lines, registry=registry, bus=bus)
    c = Constraints(workspace=tmp_path, model_card="kimi-k2.6", timeout_s=30)
    result = ex.invoke("t", c)
    transcript = tmp_path / ".council" / "transcript.jsonl"
    assert transcript.exists()
    assert result.transcript_path == str(transcript)
    body = transcript.read_text().strip().splitlines()
    assert len(body) == 3


# --------------------------------------------------------------------------
# violation counting → terminate + status=violation
# --------------------------------------------------------------------------


def test_violation_terminates(registry: Registry, tmp_path: Path) -> None:
    bus = FakeBus()
    blocked = _tool_result("bwrap: operation not permitted", is_error=True)
    # 4 blocked attempts > max_violations(3) → terminate before the result line
    lines = [_init(), blocked, blocked, blocked, blocked, _result()]
    ex = _executor(lines, registry=registry, bus=bus, max_violations=3)
    c = Constraints(workspace=tmp_path, model_card="kimi-k2.6", timeout_s=30)
    result = ex.invoke("try to escape", c)
    assert result.status == "violation"
    assert result.ok is False
    assert result.reason is not None
    assert "blocked" in result.reason
    # terminated before consuming the trailing result → not completed
    ends = [e for e in bus.events if e.type == "executor.end"]
    assert ends[0].payload["status"] == "violation"


def test_blocked_under_threshold_completes(registry: Registry, tmp_path: Path) -> None:
    bus = FakeBus()
    blocked = _tool_result("permission denied", is_error=True)
    lines = [_init(), blocked, blocked, _result()]  # 2 blocked <= 3
    ex = _executor(lines, registry=registry, bus=bus, max_violations=3)
    c = Constraints(workspace=tmp_path, model_card="kimi-k2.6", timeout_s=30)
    result = ex.invoke("t", c)
    assert result.status == "completed"


# --------------------------------------------------------------------------
# timeout → status=timeout
# --------------------------------------------------------------------------


def test_timeout(registry: Registry, tmp_path: Path) -> None:
    bus = FakeBus()
    ex = _executor([_init()], registry=registry, bus=bus, hang_after=True)
    c = Constraints(workspace=tmp_path, model_card="kimi-k2.6", timeout_s=1)
    # shrink the timer so the test is fast
    c = c.model_copy(update={"timeout_s": 1})
    start = time.monotonic()
    result = ex.invoke("hang forever", c)
    assert result.status == "timeout"
    assert time.monotonic() - start < 10
    ends = [e for e in bus.events if e.type == "executor.end"]
    assert ends[0].payload["status"] == "timeout"


# --------------------------------------------------------------------------
# artifacts collection + sha256
# --------------------------------------------------------------------------


def test_artifacts_collected_with_sha256(registry: Registry, tmp_path: Path) -> None:
    import hashlib

    content = b"generated artifact contents\n"

    def side_effect(cwd: Path, env: dict[str, str]) -> None:
        (cwd / "result.txt").write_bytes(content)

    bus = FakeBus()
    ex = _executor([_init(), _result()], registry=registry, bus=bus, side_effect=side_effect)
    c = Constraints(workspace=tmp_path, model_card="kimi-k2.6", timeout_s=30)
    result = ex.invoke("write a file", c)
    assert result.status == "completed"
    arts = {a.path: a for a in result.artifacts}
    assert "result.txt" in arts
    assert arts["result.txt"].sha256 == hashlib.sha256(content).hexdigest()
    assert arts["result.txt"].bytes == len(content)
    # .council transcript/settings are never reported as artifacts
    assert not any(a.path.startswith(".council") for a in result.artifacts)


def test_snapshot_excludes_unchanged(registry: Registry, tmp_path: Path) -> None:
    from lab.council.executor.claude_code import _collect_artifacts, _snapshot

    (tmp_path / "pre.txt").write_text("already here")
    before = _snapshot(tmp_path)
    (tmp_path / "new.txt").write_text("brand new")
    arts = _collect_artifacts(tmp_path, before)
    paths = {a.path for a in arts}
    assert "new.txt" in paths
    assert "pre.txt" not in paths  # unchanged files are not artifacts


# --------------------------------------------------------------------------
# settings profile content
# --------------------------------------------------------------------------


def test_settings_profile_permission_gate(tmp_path: Path) -> None:
    """Gate-4: dontAsk + scoped-allow, no acceptEdits, no broad Write deny."""
    c = Constraints(workspace=tmp_path, model_card="kimi-k2.6")
    profile = build_settings_profile(c, os_confined=True)
    perms = profile["permissions"]
    # dontAsk denies unmatched paths (acceptEdits auto-approved them — the hole)
    assert perms["defaultMode"] == "dontAsk"
    assert perms["defaultMode"] != "acceptEdits"
    # write tools scoped to the workspace glob
    ws_glob = workspace_write_glob(tmp_path)
    assert f"Write({ws_glob})" in perms["allow"]
    assert f"Edit({ws_glob})" in perms["allow"]
    assert f"MultiEdit({ws_glob})" in perms["allow"]
    assert "Read" in perms["allow"]
    assert "Bash" in perms["allow"]
    # NO broad Write/Edit deny (deny beats allow → would kill workspace writes)
    assert "Write(//**)" not in perms["deny"]
    assert "Write(/**)" not in perms["deny"]
    assert not any(d.startswith("Write(") for d in perms["deny"])
    # dangerous / messaging tools denied outright (NG7 + no escaping sub-agents)
    for denied in ("Agent", "Workflow", "WebFetch", "WebSearch", "SendMessage", "PushNotification"):
        assert denied in perms["deny"]
    # hooks NOT disabled (we want council telemetry, R42)
    assert profile["disableAllHooks"] is False


def test_settings_profile_os_confined_disables_cc_bash_sandbox(tmp_path: Path) -> None:
    """When wrapped in bwrap, CC's own Bash sandbox is off (avoid nested userns)."""
    c = Constraints(workspace=tmp_path, model_card="kimi-k2.6")
    profile = build_settings_profile(c, os_confined=True)
    assert profile["sandbox"]["enabled"] is False


def test_settings_profile_permission_only_enables_cc_bash_sandbox(tmp_path: Path) -> None:
    """Degraded mode (no bwrap): CC's Bash sandbox is the OS-ish Bash jail."""
    c = Constraints(workspace=tmp_path, model_card="kimi-k2.6")
    profile = build_settings_profile(c, os_confined=False)
    assert profile["sandbox"]["enabled"] is True
    assert str(tmp_path.resolve()) in profile["sandbox"]["filesystem"]["allowWrite"]
    assert profile["sandbox"]["network"]["allowedDomains"] == []


def test_workspace_write_glob_is_root_anchored(tmp_path: Path) -> None:
    glob = workspace_write_glob(tmp_path)
    assert glob.startswith("//")
    assert glob.endswith("/**")
    assert str(tmp_path.resolve()).lstrip("/") in glob


def test_bwrap_prefix_confines_to_workspace(tmp_path: Path) -> None:
    c = Constraints(workspace=tmp_path, model_card="kimi-k2.6")
    prefix = build_bwrap_prefix(c)
    assert prefix[0] == "bwrap"
    joined = " ".join(prefix)
    # whole fs read-only, workspace read-write, ephemeral /tmp, ends with `--`
    assert "--ro-bind / /" in joined
    assert "--tmpfs /tmp" in joined
    ws = str(tmp_path.resolve())
    assert f"--bind {ws} {ws}" in joined
    assert prefix[-1] == "--"


def test_claude_argv_has_dontask_and_tool_narrowing(tmp_path: Path, registry: Registry) -> None:
    from lab.council.executor.claude_code import _claude_argv
    from lab.council.executor.sandbox import SPAWN_TOOLS

    argv = _claude_argv(task="t", ollama_tag="x:cloud", settings_path=tmp_path / "s.json")
    assert "--permission-mode" in argv
    assert argv[argv.index("--permission-mode") + 1] == "dontAsk"
    assert "--tools" in argv
    tools = argv[argv.index("--tools") + 1]
    assert "SendMessage" not in tools
    assert "Agent" not in tools
    assert "Bash" in tools
    assert set(tools.split(",")) == set(SPAWN_TOOLS)


def test_permission_denials_force_violation(registry: Registry, tmp_path: Path) -> None:
    """Gate-4 regression: a denied Write surfaces ONLY in result.permission_denials
    (result.is_error=false). 5 denials > max_violations(3) → status=violation,
    NOT completed (the exact bug that let 5 files escape while completing)."""
    bus = FakeBus()
    lines = [_init(), _result(permission_denials=5)]
    ex = _executor(lines, registry=registry, bus=bus, max_violations=3)
    c = Constraints(workspace=tmp_path, model_card="kimi-k2.6", timeout_s=30)
    result = ex.invoke("write 5 files to /home/user", c)
    assert result.status == "violation"
    assert result.ok is False
    assert result.usage["blocked_attempts"] == 5


def test_hardening_level_recorded_permission_only(registry: Registry, tmp_path: Path) -> None:
    bus = FakeBus()
    ex = _executor([_init(), _result()], registry=registry, bus=bus, os_confine=False)
    c = Constraints(workspace=tmp_path, model_card="kimi-k2.6", timeout_s=30)
    result = ex.invoke("t", c)
    assert result.usage["hardening_level"] == "permission-only"
    start = next(e for e in bus.events if e.type == "executor.start")
    assert start.payload["hardening_level"] == "permission-only"


def test_os_confine_wraps_argv_in_bwrap(
    registry: Registry, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With bwrap usable, the spawned argv is wrapped in the bwrap prefix and the
    run records hardening_level=os-confined."""
    monkeypatch.setattr(claude_code, "bwrap_usable", lambda: True)
    bus = FakeBus()
    captured: list[list[str]] = []
    ex = _executor(
        [_init(), _result()],
        registry=registry,
        bus=bus,
        os_confine=True,
        captured_argv=captured,
    )
    c = Constraints(workspace=tmp_path, model_card="kimi-k2.6", timeout_s=30)
    result = ex.invoke("t", c)
    assert result.usage["hardening_level"] == "os-confined"
    assert captured, "spawn was not called"
    argv = captured[0]
    assert argv[0] == "bwrap"
    assert "claude" in argv  # claude is invoked inside the jail
    assert argv.index("bwrap") < argv.index("claude")


# --------------------------------------------------------------------------
# env scoping — parent secrets NOT passed unless allowed
# --------------------------------------------------------------------------


def test_env_scoping_excludes_parent_secrets(tmp_path: Path) -> None:
    c = Constraints(workspace=tmp_path, model_card="kimi-k2.6", allowed_secrets=["GRANTED_KEY"])
    parent = {
        "PATH": "/usr/bin",
        "HOME": "/home/user",
        "OPENROUTER_API_KEY": "leak-me",  # parent secret, NOT granted
        "AWS_SECRET_ACCESS_KEY": "also-secret",
        "GRANTED_KEY": "should-not-appear-here-either",  # cs injects it, not env builder
    }
    env = build_scoped_env(c, ollama_tag="kimi-k2.6:cloud", base_env=parent)
    assert env["PATH"] == "/usr/bin"
    assert env["HOME"] == "/home/user"
    assert env["ANTHROPIC_BASE_URL"] == "http://localhost:11434"
    auth = env["ANTHROPIC_AUTH_TOKEN"]
    assert auth == "ollama"
    assert env["ANTHROPIC_API_KEY"] == ""
    # no parent secret leaks through the whitelist
    assert "OPENROUTER_API_KEY" not in env
    assert "AWS_SECRET_ACCESS_KEY" not in env
    # even granted secrets are injected by `cs`, never by the env builder
    assert "GRANTED_KEY" not in env


def test_secret_command_prefix(tmp_path: Path) -> None:
    c_none = Constraints(workspace=tmp_path, model_card="kimi-k2.6")
    assert secret_command_prefix(c_none) == []
    c_two = Constraints(
        workspace=tmp_path, model_card="kimi-k2.6", allowed_secrets=["A_KEY", "B_KEY"]
    )
    assert secret_command_prefix(c_two) == ["cs", "use", "A_KEY", "B_KEY", "--"]


def test_is_blocked_tool_result() -> None:
    assert is_blocked_tool_result("bwrap: Operation not permitted", is_error=True) is True
    assert is_blocked_tool_result("Permission denied", is_error=True) is True
    # a success mentioning permission in prose is not a block
    assert is_blocked_tool_result("updated file permissions", is_error=False) is False


# --------------------------------------------------------------------------
# contract validation
# --------------------------------------------------------------------------


def test_constraints_rejects_messaging(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="no_messaging"):
        Constraints(workspace=tmp_path, model_card="kimi-k2.6", no_messaging=False)


def test_manifest(registry: Registry) -> None:
    m = ClaudeCodeExecutor(registry=registry, persist=False).manifest()
    assert m.adapter == "claude-code"
    assert "Bash" in m.tools
    assert m.needs_network is False


def test_invoke_rejects_non_active_card(tmp_path: Path, registry: Registry) -> None:
    bus = FakeBus()
    ex = _executor([_init(), _result()], registry=registry, bus=bus)
    c = Constraints(workspace=tmp_path, model_card="qwen3-coder-480b", timeout_s=30)  # retired
    with pytest.raises(Exception, match=r"retired|active"):
        ex.invoke("t", c)
