"""Unit tests for `lab.agent.sandbox` — purely command-builder shape checks.

These do NOT invoke podman. The cmd-builder is the only piece of the sandbox
worth pinning at the unit level; everything else has to be exercised against
a real container (see `tests/integration/test_sandbox.py`).
"""

from __future__ import annotations

import subprocess
from typing import Any

import pytest

from lab.agent import sandbox as sb_mod
from lab.agent.sandbox import Sandbox, SandboxError, _build_run_argv


def test_build_run_argv_minimum_required_flags() -> None:
    argv = _build_run_argv(
        image="lab-agent-sandbox:0.1",
        name="lab-sandbox-deadbeef",
        runtime="runsc",
        network="none",
        mem_limit="1g",
        cpu_limit=2.0,
        env=None,
    )
    # Process basics
    assert argv[:2] == ["podman", "run"]
    assert "--detach" in argv
    assert "--rm" in argv
    assert "lab-agent-sandbox:0.1" in argv
    assert argv[-2:] == ["sleep", "infinity"], "container must idle for exec"
    # Container name flag and value are adjacent
    name_idx = argv.index("--name")
    assert argv[name_idx + 1] == "lab-sandbox-deadbeef"


def test_build_run_argv_gvisor_flags_only_for_runsc() -> None:
    runsc_argv = _build_run_argv(
        image="img",
        name="n",
        runtime="runsc",
        network="none",
        mem_limit="1g",
        cpu_limit=2.0,
        env=None,
    )
    assert "--runtime=runsc" in runsc_argv
    assert "--security-opt=label=disable" in runsc_argv
    assert "--runtime-flag=ignore-cgroups" in runsc_argv

    crun_argv = _build_run_argv(
        image="img",
        name="n",
        runtime="crun",
        network="none",
        mem_limit="1g",
        cpu_limit=2.0,
        env=None,
    )
    assert "--runtime=crun" in crun_argv
    # The gVisor workarounds must NOT leak into other runtimes.
    assert "--security-opt=label=disable" not in crun_argv
    assert "--runtime-flag=ignore-cgroups" not in crun_argv


def test_build_run_argv_passes_limits() -> None:
    argv = _build_run_argv(
        image="img",
        name="n",
        runtime="runsc",
        network="none",
        mem_limit="512m",
        cpu_limit=0.5,
        env=None,
    )
    assert "--memory=512m" in argv
    assert "--cpus=0.5" in argv


def test_build_run_argv_env_passed_sorted() -> None:
    argv = _build_run_argv(
        image="img",
        name="n",
        runtime="runsc",
        network="none",
        mem_limit="1g",
        cpu_limit=2.0,
        env={"FOO": "bar", "BAZ": "qux"},
    )
    # Expect both env entries, sorted (BAZ before FOO).
    idx_baz = argv.index("BAZ=qux")
    idx_foo = argv.index("FOO=bar")
    assert idx_baz < idx_foo
    # And each is preceded by `--env`.
    assert argv[idx_baz - 1] == "--env"
    assert argv[idx_foo - 1] == "--env"


def test_build_run_argv_network_modes() -> None:
    for mode in ("none", "host"):
        argv = _build_run_argv(
            image="img",
            name="n",
            runtime="runsc",
            network=mode,
            mem_limit="1g",
            cpu_limit=2.0,
            env=None,
        )
        assert f"--network={mode}" in argv


def test_build_run_argv_hardening_flags_present() -> None:
    """pids-limit + cap-drop=ALL + no-new-privileges (security review #4)."""
    argv = _build_run_argv(
        image="img",
        name="n",
        runtime="runsc",
        network="none",
        mem_limit="1g",
        cpu_limit=2.0,
        env=None,
    )
    assert "--pids-limit=512" in argv
    assert "--cap-drop=ALL" in argv
    assert "--security-opt=no-new-privileges" in argv


def test_build_run_argv_pids_limit_overridable() -> None:
    argv = _build_run_argv(
        image="img",
        name="n",
        runtime="runsc",
        network="none",
        mem_limit="1g",
        cpu_limit=2.0,
        env=None,
        pids_limit=42,
    )
    assert "--pids-limit=42" in argv


def test_sandbox_rejects_invalid_network() -> None:
    with pytest.raises(ValueError, match="network must be"):
        Sandbox(network="public")  # type: ignore[arg-type]


def test_sandbox_host_network_refused_without_optin() -> None:
    """network='host' is a footgun (exposes all loopback services) — refused
    unless the caller explicitly opts in (security review #5)."""
    with pytest.raises(ValueError, match="allow_host_network"):
        Sandbox(network="host")


def test_sandbox_host_network_allowed_with_optin() -> None:
    sb = Sandbox(network="host", allow_host_network=True)
    assert sb._network_arg == "host"


def test_sandbox_list_network_uses_bridge_with_allow_list() -> None:
    """List-mode joins the default bridge and stores the allow-list for /etc/hosts."""

    sb = Sandbox(network=["example.com"])
    assert sb._network_arg == "podman"
    assert sb._allowed_hosts == ["example.com"]


def test_sandbox_empty_list_network_falls_back_to_none() -> None:
    """An empty allow-list is unambiguously "no network", not "open bridge"."""

    sb = Sandbox(network=[])
    assert sb._network_arg == "none"
    assert sb._allowed_hosts == []


def test_sandbox_default_network_is_none() -> None:
    sb = Sandbox()
    assert sb._network_arg == "none"
    assert sb._allowed_hosts == []


def test_build_run_argv_add_hosts_and_dns() -> None:
    argv = _build_run_argv(
        image="img",
        name="n",
        runtime="runsc",
        network="podman",
        mem_limit="1g",
        cpu_limit=2.0,
        env=None,
        add_hosts=[("example.com", "1.2.3.4"), ("b.example", "5.6.7.8")],
        dns_servers=["127.0.0.1"],
    )
    assert "--add-host=example.com:1.2.3.4" in argv
    assert "--add-host=b.example:5.6.7.8" in argv
    assert "--dns=127.0.0.1" in argv


def test_sandbox_unique_container_names() -> None:
    a = Sandbox()
    b = Sandbox()
    assert a.container_name != b.container_name
    assert a.container_name.startswith("lab-sandbox-")


def test_build_run_argv_kb_mount_added_when_set() -> None:
    """kb_query needs read-only access to the host KB root inside the sandbox."""
    from pathlib import Path

    argv = _build_run_argv(
        image="img",
        name="n",
        runtime="runsc",
        network="none",
        mem_limit="1g",
        cpu_limit=2.0,
        env=None,
        kb_root_mount=Path("/home/user/db/kb"),
    )
    assert "-v=/home/user/db/kb:/kb:ro" in argv


def test_build_run_argv_no_kb_mount_by_default() -> None:
    argv = _build_run_argv(
        image="img",
        name="n",
        runtime="runsc",
        network="none",
        mem_limit="1g",
        cpu_limit=2.0,
        env=None,
    )
    assert not any(arg.startswith("-v=") for arg in argv)


def test_sandbox_accepts_kb_root_mount_as_path() -> None:
    from pathlib import Path

    sb = Sandbox(kb_root_mount=Path("/some/kb"))
    assert sb.kb_root_mount == Path("/some/kb")
    assert sb.kb_mount_target == "/kb"


class _FakeCompleted:
    def __init__(self, stdout: bytes = b"", stderr: bytes = b"", returncode: int = 0) -> None:
        self.stdout = stdout
        self.stderr = stderr
        self.returncode = returncode


def test_exec_wraps_command_with_pidfile_tracker(monkeypatch: pytest.MonkeyPatch) -> None:
    """exec() must record the exec'd pid to a file so timeout-kill is exact."""

    recorded: list[list[str]] = []

    def fake_run(argv: list[str], **kwargs: Any) -> _FakeCompleted:
        recorded.append(argv)
        return _FakeCompleted(stdout=b"out")

    monkeypatch.setattr(sb_mod.subprocess, "run", fake_run)
    sb = Sandbox()
    sb._started = True
    sb.exec(["python3", "worker.py"])

    argv = recorded[0]
    # Wrapper: sh -c '<record pid>; exec "$@"' sh <pidfile> python3 worker.py
    assert "sh" in argv
    assert "-c" in argv
    assert 'exec "$@"' in argv[argv.index("-c") + 1]
    assert any(a.startswith("/tmp/lab-exec-") and a.endswith(".pid") for a in argv)
    assert argv[-2:] == ["python3", "worker.py"]
    # The over-broad pkill approach must be gone.
    assert "pkill" not in argv


def test_exec_timeout_kills_exact_pid_not_pkill(monkeypatch: pytest.MonkeyPatch) -> None:
    """On timeout we kill the tracked pid, never `pkill -f <binary>`."""

    calls: list[list[str]] = []

    def fake_run(argv: list[str], **kwargs: Any) -> _FakeCompleted:
        calls.append(argv)
        if "exec" in argv and "python3" in argv:
            raise subprocess.TimeoutExpired(cmd=argv, timeout=1)
        return _FakeCompleted()

    monkeypatch.setattr(sb_mod.subprocess, "run", fake_run)
    sb = Sandbox()
    sb._started = True
    res = sb.exec(["python3", "spin.py"], timeout=1)

    assert res.timed_out is True
    assert res.exit_code == 124
    # A kill command must have been issued, targeting the pidfile, not pkill.
    kill_calls = [c for c in calls if "kill -9" in " ".join(c)]
    assert kill_calls, "expected a kill -9 of the tracked pid"
    assert not any("pkill" in " ".join(c) for c in calls)
    assert any("/tmp/lab-exec-" in a for c in kill_calls for a in c)


def test_start_timeout_removes_leaked_container(monkeypatch: pytest.MonkeyPatch) -> None:
    """A `podman run` timeout must force-remove the (possibly created) container."""

    calls: list[list[str]] = []

    def fake_run(argv: list[str], **kwargs: Any) -> _FakeCompleted:
        calls.append(argv)
        if argv[:2] == ["podman", "run"]:
            raise subprocess.TimeoutExpired(cmd=argv, timeout=60)
        return _FakeCompleted()

    monkeypatch.setattr(sb_mod.subprocess, "run", fake_run)
    sb = Sandbox()
    with pytest.raises(SandboxError, match="timed out"):
        sb.start()

    rm_calls = [c for c in calls if c[:3] == ["podman", "rm", "-f"]]
    assert rm_calls, "expected a force-remove of the leaked container"
    assert sb.container_name in rm_calls[0]


def test_start_nonzero_exit_removes_container(monkeypatch: pytest.MonkeyPatch) -> None:
    """A non-zero `podman run` also force-removes any half-created container."""

    calls: list[list[str]] = []

    def fake_run(argv: list[str], **kwargs: Any) -> _FakeCompleted:
        calls.append(argv)
        if argv[:2] == ["podman", "run"]:
            return _FakeCompleted(stderr=b"boom", returncode=125)
        return _FakeCompleted()

    monkeypatch.setattr(sb_mod.subprocess, "run", fake_run)
    sb = Sandbox()
    with pytest.raises(SandboxError, match="podman run failed"):
        sb.start()

    assert any(c[:3] == ["podman", "rm", "-f"] for c in calls)
