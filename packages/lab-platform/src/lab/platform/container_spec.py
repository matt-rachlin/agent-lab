"""Container spec loader + validator for ADR-039 agent isolation.

A container spec is a YAML file under ``conf/agents/`` that declares the
isolation envelope a script runs in:

- ``image`` — pinned container image (digest + tag)
- ``runtime`` — gVisor (runsc) or other isolation runtime
- ``user`` — non-root UID/GID inside the container
- ``network`` — default-deny + allowlist of egress hostnames
- ``mounts`` — tmpfs scratch + read-only bind mounts
- ``resources`` — memory / CPU / pids / wall-time caps
- ``capabilities`` — Linux capabilities (typically drop ALL)

Specs are loaded at dispatch time, validated against the schema, and
fed to :mod:`lab.platform.container_runner` which builds the actual
``podman`` argv.

This module is the single source of truth for what a spec looks like.
The dispatch gate (``lab.platform.dispatch._adr_039_gate``) requires
that the script declare ``# CONTAINER_SPEC: <path>`` and that the path
points to a parseable spec; we layer schema validation on top of that
basic existence check.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

import yaml

from lab.core.settings import get_settings

REPO_ROOT = get_settings().code_root


class ContainerSpecError(ValueError):
    """Raised when a container spec is malformed or invalid."""


@dataclass(frozen=True)
class Mount:
    type: Literal["tmpfs", "bind"]
    target: str
    source: str | None = None
    size_mb: int | None = None
    readonly: bool = False
    options: tuple[str, ...] = ()


@dataclass(frozen=True)
class Resources:
    memory_mb: int = 2048
    cpu_shares: int = 512
    pids_max: int = 64
    time_limit_sec: int = 300


@dataclass(frozen=True)
class ContainerSpec:
    """Validated container spec, ready to feed to container_runner."""

    name: str
    description: str
    image_ref: str  # "localhost/lab-agent-sandbox:0.2"
    image_digest: str | None
    runtime_name: str
    runtime_flags: tuple[str, ...]
    security_opts: tuple[str, ...]
    user: str
    workdir: str
    network_default: Literal["deny", "allow"]
    allowed_hosts: tuple[str, ...]
    mounts: tuple[Mount, ...]
    podman_network: str | None = None  # join this named podman network
    env: dict[str, str] = field(default_factory=dict)
    resources: Resources = field(default_factory=Resources)
    capabilities_drop: tuple[str, ...] = ("ALL",)
    capabilities_add: tuple[str, ...] = ()
    spec_path: Path | None = None  # for error messages

    def __post_init__(self) -> None:
        # ADR-052: a default-deny egress policy with an allowlist only enforces
        # containment when joined to an internal podman network. On the default
        # rootless bridge, `default: deny` is DNS-restricted, not L3-firewalled,
        # so general internet egress remains open. No-allowlist specs get
        # `--network none` and are fine.
        if self.network_default == "deny" and self.allowed_hosts and not self.podman_network:
            raise ContainerSpecError(
                f"{self.spec_path or self.name}: network.default=deny with an "
                "allowlist requires podman_network to be set to an internal "
                "network (e.g. lab-egress-internal)"
            )

    @property
    def image_pinned(self) -> str:
        """Return the image reference for podman to use.

        Pinning is enforced via :func:`verify_image_digest` which checks
        the local image's content-addressed ``.Id`` against the recorded
        sha. We use the tag form (not ``@sha256:...``) for podman run
        because locally-built images don't carry a manifest digest.
        """
        return self.image_ref


def _resolve_digest(digest_file_rel: str | None) -> str | None:
    """Read the pinned sha256 from ``conf/sandbox-image.sha``."""
    if not digest_file_rel:
        return None
    p = REPO_ROOT / digest_file_rel
    if not p.exists():
        return None
    return p.read_text(encoding="utf-8").strip()


def load_spec(path: str | Path) -> ContainerSpec:
    """Parse + validate a container spec YAML file.

    Raises :class:`ContainerSpecError` on any structural problem. The
    returned spec is immutable; pass it to container_runner.
    """
    p = Path(path)
    if not p.is_absolute():
        p = REPO_ROOT / p
    if not p.exists():
        raise ContainerSpecError(f"container spec not found: {p}")

    try:
        raw = yaml.safe_load(p.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise ContainerSpecError(f"YAML parse error in {p}: {exc}") from exc

    if not isinstance(raw, dict):
        raise ContainerSpecError(f"{p}: top-level must be a mapping")

    if raw.get("apiVersion") != "lab/v1":
        raise ContainerSpecError(f"{p}: unsupported apiVersion {raw.get('apiVersion')!r}")
    if raw.get("kind") != "ContainerSpec":
        raise ContainerSpecError(f"{p}: kind must be ContainerSpec")

    meta = raw.get("metadata") or {}
    if not isinstance(meta, dict) or not meta.get("name"):
        raise ContainerSpecError(f"{p}: metadata.name is required")

    img = raw.get("image") or {}
    if not isinstance(img, dict) or not img.get("name") or not img.get("tag"):
        raise ContainerSpecError(f"{p}: image.name + image.tag are required")
    image_ref = f"{img['name']}:{img['tag']}"
    digest = _resolve_digest(img.get("digest_file"))

    runtime = raw.get("runtime") or {}
    runtime_name = str(runtime.get("name") or "runsc")
    runtime_flags = tuple(runtime.get("flags") or [])
    security_opts = tuple(runtime.get("security_opts") or [])

    user = str(raw.get("user") or "10001:10001")
    workdir = str(raw.get("workdir") or "/workspace")

    network = raw.get("network") or {}
    raw_nd = str(network.get("default") or "deny")
    if raw_nd not in ("deny", "allow"):
        raise ContainerSpecError(f"{p}: network.default must be 'deny' or 'allow'")
    network_default: Literal["deny", "allow"] = "deny" if raw_nd == "deny" else "allow"
    allowed_hosts = tuple(network.get("allowed_hosts") or [])
    podman_network = network.get("podman_network") or None

    mounts_raw = raw.get("mounts") or []
    if not isinstance(mounts_raw, list):
        raise ContainerSpecError(f"{p}: mounts must be a list")
    mounts: list[Mount] = []
    for i, m in enumerate(mounts_raw):
        if not isinstance(m, dict):
            raise ContainerSpecError(f"{p}: mounts[{i}] must be a mapping")
        mtype = m.get("type")
        if mtype not in ("tmpfs", "bind"):
            raise ContainerSpecError(f"{p}: mounts[{i}].type must be tmpfs|bind")
        target = m.get("target")
        if not target:
            raise ContainerSpecError(f"{p}: mounts[{i}].target is required")
        mounts.append(
            Mount(
                type=mtype,
                target=str(target),
                source=str(m["source"]) if m.get("source") else None,
                size_mb=int(m["size_mb"]) if m.get("size_mb") is not None else None,
                readonly=bool(m.get("readonly", False)),
                options=tuple(m.get("options") or []),
            )
        )

    env = {str(k): str(v) for k, v in (raw.get("env") or {}).items()}

    res = raw.get("resources") or {}
    resources = Resources(
        memory_mb=int(res.get("memory_mb", 2048)),
        cpu_shares=int(res.get("cpu_shares", 512)),
        pids_max=int(res.get("pids_max", 64)),
        time_limit_sec=int(res.get("time_limit_sec", 300)),
    )

    caps = raw.get("capabilities") or {}
    return ContainerSpec(
        name=str(meta["name"]),
        description=str(meta.get("description", "")),
        image_ref=image_ref,
        image_digest=digest,
        runtime_name=runtime_name,
        runtime_flags=runtime_flags,
        security_opts=security_opts,
        user=user,
        workdir=workdir,
        network_default=network_default,
        allowed_hosts=allowed_hosts,
        podman_network=podman_network,
        mounts=tuple(mounts),
        env=env,
        resources=resources,
        capabilities_drop=tuple(caps.get("drop") or ["ALL"]),
        capabilities_add=tuple(caps.get("add") or []),
        spec_path=p,
    )


def verify_image_digest(spec: ContainerSpec) -> bool:
    """Verify that the image's pinned digest matches what podman has locally.

    Returns True if the digest is missing (no pinning configured) or
    matches the local image. Returns False if the local image's digest
    does not match the pinned value.
    """
    if not spec.image_digest:
        return True
    import subprocess

    try:
        # We pin to .Id (image layer hash), not .Digest (manifest digest).
        # .Id is the content-addressed image ID; .Digest is the registry
        # manifest hash which only exists if the image was pushed/pulled
        # from a registry. Locally-built images have no .Digest.
        result = subprocess.run(
            ["podman", "inspect", "--format", "{{.Id}}", spec.image_ref],
            check=False,
            capture_output=True,
            text=True,
            timeout=10,
        )
        if result.returncode != 0:
            return False
        local_id = result.stdout.strip()
        if local_id.startswith("sha256:"):
            local_id = local_id[7:]
        return local_id == spec.image_digest
    except Exception:
        return False


def _spec_hash(spec: ContainerSpec) -> str:
    """Stable hash of the spec content for audit + cache keys."""
    relevant = (
        spec.image_ref,
        spec.image_digest or "",
        spec.user,
        spec.workdir,
        spec.network_default,
        tuple(sorted(spec.allowed_hosts)),
        tuple((m.type, m.target, m.source or "", m.readonly) for m in spec.mounts),
        spec.resources.memory_mb,
        spec.resources.time_limit_sec,
    )
    h = hashlib.sha256(repr(relevant).encode("utf-8")).hexdigest()
    return h[:16]
