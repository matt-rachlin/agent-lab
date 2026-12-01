"""Unit tests for `lab.platform.container_spec`."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from lab.platform.container_spec import (
    ContainerSpecError,
    load_spec,
)


def _write_spec(tmp_path: Path, body: dict) -> Path:
    p = tmp_path / "spec.yaml"
    p.write_text(yaml.safe_dump(body), encoding="utf-8")
    return p


def _minimal_body() -> dict:
    return {
        "apiVersion": "lab/v1",
        "kind": "ContainerSpec",
        "metadata": {"name": "test"},
        "image": {"name": "test-image", "tag": "1.0"},
    }


def test_load_minimal_spec(tmp_path: Path) -> None:
    p = _write_spec(tmp_path, _minimal_body())
    spec = load_spec(p)
    assert spec.name == "test"
    assert spec.image_ref == "test-image:1.0"
    assert spec.user == "10001:10001"
    assert spec.network_default == "deny"
    assert spec.mounts == ()


def test_load_rejects_wrong_apiversion(tmp_path: Path) -> None:
    body = _minimal_body()
    body["apiVersion"] = "lab/v9"
    p = _write_spec(tmp_path, body)
    with pytest.raises(ContainerSpecError, match="apiVersion"):
        load_spec(p)


def test_load_rejects_wrong_kind(tmp_path: Path) -> None:
    body = _minimal_body()
    body["kind"] = "Pod"
    p = _write_spec(tmp_path, body)
    with pytest.raises(ContainerSpecError, match="kind"):
        load_spec(p)


def test_load_requires_name(tmp_path: Path) -> None:
    body = _minimal_body()
    body["metadata"] = {}
    p = _write_spec(tmp_path, body)
    with pytest.raises(ContainerSpecError, match=r"metadata\.name"):
        load_spec(p)


def test_load_requires_image(tmp_path: Path) -> None:
    body = _minimal_body()
    del body["image"]
    p = _write_spec(tmp_path, body)
    with pytest.raises(ContainerSpecError, match="image"):
        load_spec(p)


def test_load_parses_mounts(tmp_path: Path) -> None:
    body = _minimal_body()
    body["mounts"] = [
        {"type": "tmpfs", "target": "/workspace", "size_mb": 100, "options": ["noexec"]},
        {"type": "bind", "source": "/host/x", "target": "/ctr/x", "readonly": True},
    ]
    p = _write_spec(tmp_path, body)
    spec = load_spec(p)
    assert len(spec.mounts) == 2
    assert spec.mounts[0].type == "tmpfs"
    assert spec.mounts[0].size_mb == 100
    assert spec.mounts[1].type == "bind"
    assert spec.mounts[1].readonly is True


def test_load_rejects_invalid_mount_type(tmp_path: Path) -> None:
    body = _minimal_body()
    body["mounts"] = [{"type": "rofs", "target": "/x"}]
    p = _write_spec(tmp_path, body)
    with pytest.raises(ContainerSpecError, match=r"tmpfs\|bind"):
        load_spec(p)


def test_load_parses_resources(tmp_path: Path) -> None:
    body = _minimal_body()
    body["resources"] = {"memory_mb": 8192, "time_limit_sec": 7200}
    p = _write_spec(tmp_path, body)
    spec = load_spec(p)
    assert spec.resources.memory_mb == 8192
    assert spec.resources.time_limit_sec == 7200


def test_load_rejects_invalid_network_default(tmp_path: Path) -> None:
    body = _minimal_body()
    body["network"] = {"default": "open"}
    p = _write_spec(tmp_path, body)
    with pytest.raises(ContainerSpecError, match=r"network\.default"):
        load_spec(p)


def test_load_parses_allowed_hosts(tmp_path: Path) -> None:
    body = _minimal_body()
    body["network"] = {
        "default": "deny",
        "podman_network": "lab-egress-internal",
        "allowed_hosts": ["a.com", "127.0.0.1"],
    }
    p = _write_spec(tmp_path, body)
    spec = load_spec(p)
    assert spec.allowed_hosts == ("a.com", "127.0.0.1")
    assert spec.podman_network == "lab-egress-internal"


def test_load_rejects_deny_allowlist_without_internal_network(tmp_path: Path) -> None:
    body = _minimal_body()
    body["network"] = {"default": "deny", "allowed_hosts": ["a.com"]}
    p = _write_spec(tmp_path, body)
    with pytest.raises(ContainerSpecError, match="podman_network"):
        load_spec(p)


def test_load_real_text_only_spec() -> None:
    """The actual text-only.yaml ships and loads cleanly."""
    spec = load_spec("conf/agents/text-only.yaml")
    assert spec.name == "text-only"
    assert spec.runtime_name == "runsc"
    assert spec.user == "10001:10001"


def test_load_real_with_lean_spec() -> None:
    """with-lean.yaml has the extra bind mounts."""
    spec = load_spec("conf/agents/with-lean.yaml")
    assert spec.name == "with-lean"
    bind_targets = [m.target for m in spec.mounts if m.type == "bind"]
    assert "/opt/elan" in bind_targets
    # /home/user/db/kb is mounted at /db/kb (parent of mathlib4).
    assert "/db/kb" in bind_targets


def test_image_pinned_is_image_ref() -> None:
    """image_pinned returns the ref form (locally built; not @sha256)."""
    spec = load_spec("conf/agents/text-only.yaml")
    assert ":" in spec.image_pinned
    assert "@sha256" not in spec.image_pinned


def test_missing_file_raises() -> None:
    with pytest.raises(ContainerSpecError, match="not found"):
        load_spec("/nonexistent/spec.yaml")
