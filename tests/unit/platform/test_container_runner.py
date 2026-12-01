"""Unit tests for `lab.platform.container_runner`.

The integration tests (actually spinning up a container) live in
tests/integration/test_sandbox*.py — those run on a podman+gVisor box.
These unit tests cover the argv builder + the spec-driven flag logic.
"""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import pytest

from lab.platform.container_runner import (
    ContainerRunError,
    build_podman_cmd,
    dry_run_argv,
    run_script_in_container,
)
from lab.platform.container_spec import load_spec


def test_build_podman_cmd_basic_shape() -> None:
    spec = load_spec("conf/agents/text-only.yaml")
    argv = build_podman_cmd(spec, ["true"])
    assert argv[0] == "podman"
    assert argv[1] == "run"
    assert "--rm" in argv
    assert "--user" in argv
    assert "10001:10001" in argv


def test_build_podman_cmd_drops_caps() -> None:
    spec = load_spec("conf/agents/text-only.yaml")
    argv = build_podman_cmd(spec, ["true"])
    # ALL caps dropped
    assert "--cap-drop" in argv
    cap_idx = argv.index("--cap-drop")
    assert argv[cap_idx + 1] == "ALL"


def test_build_podman_cmd_memory_cap() -> None:
    spec = load_spec("conf/agents/text-only.yaml")
    argv = build_podman_cmd(spec, ["true"])
    assert "--memory=2048m" in argv
    assert "--pids-limit=64" in argv


def test_build_podman_cmd_network_deny_uses_internal_bridge() -> None:
    spec = load_spec("conf/agents/text-only.yaml")
    # text-only now joins lab-egress-internal for L3 containment.
    argv = build_podman_cmd(spec, ["true"])
    assert "--network" in argv
    net_idx = argv.index("--network")
    assert argv[net_idx + 1] == "lab-egress-internal"
    # Host allowlist entries are still added via --add-host.
    assert "--add-host" in argv


def test_build_podman_cmd_network_none_when_no_allowlist(tmp_path: Path) -> None:
    """A spec with default deny + no allowed_hosts gets --network none."""
    spec_yaml = """
apiVersion: lab/v1
kind: ContainerSpec
metadata:
  name: noweb
image:
  name: localhost/lab-agent-sandbox
  tag: "0.2"
network:
  default: deny
  allowed_hosts: []
"""
    p = tmp_path / "spec.yaml"
    p.write_text(spec_yaml)
    spec = load_spec(p)
    argv = build_podman_cmd(spec, ["true"])
    assert "--network" in argv
    net_idx = argv.index("--network")
    assert argv[net_idx + 1] == "none"


def test_build_podman_cmd_tmpfs_mount() -> None:
    spec = load_spec("conf/agents/text-only.yaml")
    argv = build_podman_cmd(spec, ["true"])
    # tmpfs at /workspace
    assert "--tmpfs" in argv
    # The argument after --tmpfs starts with /workspace
    tmpfs_args = [argv[i + 1] for i, a in enumerate(argv) if a == "--tmpfs"]
    workspace_args = [t for t in tmpfs_args if t.startswith("/workspace")]
    assert workspace_args, f"no /workspace tmpfs in {tmpfs_args}"


def _write_spec_with_tmpfs(tmp_path: Path, *, target: str, home: str, runtime: str) -> Path:
    spec_yaml = f"""
apiVersion: lab/v1
kind: ContainerSpec
metadata:
  name: tmpfs-under-home
image:
  name: localhost/lab-agent-sandbox
  tag: "0.2"
runtime:
  name: {runtime}
network:
  default: deny
  allowed_hosts: []
env:
  HOME: "{home}"
mounts:
  - type: tmpfs
    target: {target}
"""
    p = tmp_path / "spec.yaml"
    p.write_text(spec_yaml)
    return p


def test_tmpfs_under_image_home_rejected_on_gvisor(tmp_path: Path) -> None:
    """gVisor runsc fails StartRoot: EOF for a tmpfs under HOME — reject it at
    argv-build time with a clear, actionable message."""
    spec = load_spec(
        _write_spec_with_tmpfs(
            tmp_path, target="/home/agent/.cache", home="/home/agent", runtime="runsc"
        )
    )
    with pytest.raises(ValueError, match="StartRoot: EOF"):
        build_podman_cmd(spec, ["true"])


def test_tmpfs_exactly_at_home_rejected(tmp_path: Path) -> None:
    spec = load_spec(
        _write_spec_with_tmpfs(tmp_path, target="/home/agent", home="/home/agent", runtime="runsc")
    )
    with pytest.raises(ValueError, match="under the image HOME"):
        build_podman_cmd(spec, ["true"])


def test_tmpfs_respects_configured_home(tmp_path: Path) -> None:
    """The check honors a spec-configured HOME, not just the /home/agent default."""
    spec = load_spec(
        _write_spec_with_tmpfs(
            tmp_path, target="/home/custom/x", home="/home/custom", runtime="runsc"
        )
    )
    with pytest.raises(ValueError, match="under the image HOME"):
        build_podman_cmd(spec, ["true"])


def test_tmpfs_on_workspace_allowed_on_gvisor(tmp_path: Path) -> None:
    """The recommended pattern — tmpfs on /workspace — passes."""
    spec = load_spec(
        _write_spec_with_tmpfs(tmp_path, target="/workspace", home="/home/agent", runtime="runsc")
    )
    argv = build_podman_cmd(spec, ["true"])
    assert "--tmpfs" in argv


def test_tmpfs_under_home_allowed_on_runc(tmp_path: Path) -> None:
    """runc tolerates a tmpfs under HOME — the guard is gVisor-specific."""
    spec = load_spec(
        _write_spec_with_tmpfs(
            tmp_path, target="/home/agent/.cache", home="/home/agent", runtime="runc"
        )
    )
    argv = build_podman_cmd(spec, ["true"])
    assert "--tmpfs" in argv


def test_build_podman_cmd_bind_mount() -> None:
    spec = load_spec("conf/agents/with-lean.yaml")
    argv = build_podman_cmd(spec, ["true"])
    # Has bind to /opt/elan
    binds = [argv[i + 1] for i, a in enumerate(argv) if a == "-v"]
    elan_bind = [b for b in binds if "/opt/elan" in b]
    assert elan_bind
    # Read-only
    # `:ro,z` since the container_runner appends SELinux relabel flag.
    assert elan_bind[0].endswith(":ro,z")


def test_build_podman_cmd_extra_binds(tmp_path: Path) -> None:
    spec = load_spec("conf/agents/text-only.yaml")
    argv = build_podman_cmd(
        spec,
        ["true"],
        extra_binds=[(tmp_path, "/data/output", False)],
    )
    binds = [argv[i + 1] for i, a in enumerate(argv) if a == "-v"]
    output_bind = [b for b in binds if "/data/output" in b]
    assert output_bind
    assert not output_bind[0].endswith(":ro")


def test_build_podman_cmd_env_vars() -> None:
    spec = load_spec("conf/agents/with-lean.yaml")
    argv = build_podman_cmd(spec, ["true"])
    # PATH env var declared in spec
    e_idx = [i for i, a in enumerate(argv) if a == "-e"]
    env_vals = [argv[i + 1] for i in e_idx]
    path_env = [v for v in env_vals if v.startswith("PATH=")]
    assert path_env


def test_build_podman_cmd_runtime_is_runsc() -> None:
    spec = load_spec("conf/agents/text-only.yaml")
    argv = build_podman_cmd(spec, ["true"])
    assert "--runtime=runsc" in argv
    assert "--runtime-flag=ignore-cgroups" in argv


def test_build_podman_cmd_security_opts() -> None:
    spec = load_spec("conf/agents/text-only.yaml")
    argv = build_podman_cmd(spec, ["true"])
    sec_opts = [argv[i + 1] for i, a in enumerate(argv) if a == "--security-opt"]
    assert "no-new-privileges" in sec_opts


def test_build_podman_cmd_masks_dotenv_in_repo_mount(monkeypatch: pytest.MonkeyPatch) -> None:
    """A repo bind mount must have /lab/code/.env masked with /dev/null.

    2026-07-10 security review finding 1: the read-only repo bind mount
    exposes `.env` (LITELLM_MASTER_KEY, PG password, MinIO creds) inside the
    agent container. The builder overlays /dev/null on it.
    """
    # The mask fires only when the repo bind's source == settings.code_root.
    # Pin code_root to the spec's static mount source so this is hermetic on any
    # runner — CI sets LAB_CODE_ROOT to its checkout path, which otherwise makes
    # the mask silently not apply and this assertion fail (audit N-9).
    from lab.core.settings import Settings

    monkeypatch.setattr(
        "lab.platform.container_runner.get_settings",
        lambda: Settings(code_root=Path("/data/lab/code")),
    )
    spec = load_spec("conf/agents/text-only-litellm-with-lab.yaml")
    # Sanity: this spec really does bind the code root read-only.
    assert any(
        m.type == "bind" and m.source == "/data/lab/code" and m.target == "/lab/code"
        for m in spec.mounts
    )
    argv = build_podman_cmd(spec, ["true"])
    binds = [argv[i + 1] for i, a in enumerate(argv) if a == "-v"]
    assert "/dev/null:/lab/code/.env:ro" in binds
    # The mask must come AFTER the repo bind mount so podman overlays it.
    repo_idx = next(i for i, b in enumerate(binds) if b.startswith("/data/lab/code:/lab/code:"))
    mask_idx = binds.index("/dev/null:/lab/code/.env:ro")
    assert mask_idx > repo_idx


def test_build_podman_cmd_no_env_mask_without_repo_mount() -> None:
    """A spec that does not bind the code root gets no .env mask."""
    spec = load_spec("conf/agents/text-only.yaml")
    argv = build_podman_cmd(spec, ["true"])
    binds = [argv[i + 1] for i, a in enumerate(argv) if a == "-v"]
    assert not any(b.startswith("/dev/null:") and b.endswith("/.env:ro") for b in binds)


def test_dry_run_argv() -> None:
    argv = dry_run_argv("conf/agents/text-only.yaml", ["echo", "hi"])
    assert argv[0] == "podman"
    assert argv[-2:] == ["echo", "hi"]


def test_run_script_rejects_missing_file(tmp_path: Path) -> None:
    spec = load_spec("conf/agents/text-only.yaml")
    missing = tmp_path / "nonexistent.py"
    with pytest.raises(ContainerRunError, match="not found"):
        run_script_in_container(spec, missing)


def test_run_script_rejects_unsupported_suffix(tmp_path: Path) -> None:
    spec = load_spec("conf/agents/text-only.yaml")
    script = tmp_path / "x.rs"
    script.write_text("// rust")
    with (
        patch("lab.platform.container_runner.verify_image_digest", return_value=True),
        pytest.raises(ContainerRunError, match="unsupported script type"),
    ):
        run_script_in_container(spec, script)


def test_run_script_rejects_digest_mismatch(tmp_path: Path) -> None:
    spec = load_spec("conf/agents/text-only.yaml")
    script = tmp_path / "x.py"
    script.write_text("print('hi')")
    with (
        patch("lab.platform.container_runner.verify_image_digest", return_value=False),
        pytest.raises(ContainerRunError, match="image digest mismatch"),
    ):
        run_script_in_container(spec, script)
