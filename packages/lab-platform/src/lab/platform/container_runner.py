"""Container runner — executes scripts inside a `lab.agent.sandbox.Sandbox`
configured per a ``ContainerSpec`` (ADR-039).

The dispatch gate (``lab.platform.dispatch._adr_039_gate``) validates that a
script declares a container spec; this module takes the spec + the script
path and actually runs the script inside a Podman + gVisor sandbox.

Two modes:

- :func:`run_script_in_container` — synchronous; blocks until exit. Returns a
  :class:`ScriptRunResult` (exit code, stdout, stderr, wall time).
- :func:`build_podman_cmd` — pure, returns the podman argv given a spec +
  script. Used by tests and dry-run paths.

Network allowlist is enforced via the same ``--add-host`` + ``--dns`` trick
as ``lab.agent.sandbox.Sandbox.network``: allowlisted hostnames are
host-resolved at start time and added to ``/etc/hosts`` inside the
container; DNS points at a no-listener loopback so anything not pre-resolved
fails to resolve at all. This is "DNS-restricted, not L3-firewalled" — see
the docstring in ``lab.agent.sandbox`` for caveats. Acceptable for v1.

Each script gets a fresh container; cleanup is idempotent (sandbox context
manager).
"""

from __future__ import annotations

import logging
import os
import shutil
import socket
import stat
import subprocess
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

from lab.core.settings import get_settings
from lab.platform.container_spec import ContainerSpec, load_spec, verify_image_digest

logger = logging.getLogger(__name__)

# Secret files that live inside the read-only repo bind mount and must NOT be
# readable from inside an agent container (2026-07-10 security review, finding
# 1: `.env` holds LITELLM_MASTER_KEY / PG password / MinIO creds). We overlay
# /dev/null on each, so a compromised in-container agent that opens the path
# gets EOF instead of the live secret. Defense-in-depth on top of `chmod 600`
# on the host file (a userns-mapped container uid could still map onto it).
_MASKED_REPO_FILES: tuple[str, ...] = (".env",)


class ContainerRunError(RuntimeError):
    """Raised when the container runner fails to start / execute a script."""


@dataclass
class ScriptRunResult:
    exit_code: int
    stdout: bytes
    stderr: bytes
    wall_seconds: float
    timed_out: bool
    container_id: str | None = None


_PODMAN_HOST_GATEWAY_NAMES = frozenset({"host.containers.internal", "host.docker.internal"})


def _resolve_hosts(
    hostnames: tuple[str, ...], *, podman_network: str | None = None
) -> list[tuple[str, str]]:
    """Resolve allowed hostnames at start time. Returns (name, ip) pairs.

    Hosts that fail to resolve are dropped with a warning — the container
    will simply not be able to reach them.

    Special cases:

    - ``host.containers.internal`` / ``host.docker.internal`` use podman's
      ``host-gateway`` magic that resolves at container start time to the
      host's bridge IP.
    - When ``podman_network`` is set, names like ``lab-litellm`` resolve
      via the bridge's internal DNS — we don't need to add them to
      ``/etc/hosts``. They're filtered out here.
    """
    out: list[tuple[str, str]] = []
    for name in hostnames:
        if name in _PODMAN_HOST_GATEWAY_NAMES:
            out.append((name, "host-gateway"))
            continue
        try:
            socket.inet_aton(name)
            out.append((name, name))
            continue
        except OSError:
            pass
        try:
            ip = socket.gethostbyname(name)
            out.append((name, ip))
        except OSError as exc:
            if podman_network:
                # On a podman network, container-name DNS is handled by
                # podman; skip silently — adding to /etc/hosts isn't needed.
                logger.debug(
                    "host allowlist: %s relies on podman network DNS (%s)",
                    name,
                    exc,
                )
            else:
                logger.warning("host allowlist: %s did not resolve (%s); skipping", name, exc)
    return out


def _validate_tmpfs_targets(spec: ContainerSpec) -> None:
    """Reject a spec whose tmpfs target sits under the image HOME on gVisor.

    gVisor's ``runsc`` refuses to start (``StartRoot: EOF``) when a tmpfs is
    mounted at or under the image's ``$HOME`` (default ``/home/agent``, where
    the lab-experiment image pip-user-installs). The failure surfaces as an
    opaque container-start error, not a mount error — so we validate at
    argv-build time and point the author at the working pattern: put ephemeral
    scratch on ``/workspace`` and set ``XDG_CACHE_HOME`` there. Only enforced
    for the gVisor runtime; ``runc`` tolerates a tmpfs under HOME.
    """
    if spec.runtime_name != "runsc":
        return
    home = (spec.env.get("HOME") or "/home/agent").rstrip("/")
    for m in spec.mounts:
        if m.type != "tmpfs":
            continue
        target = m.target.rstrip("/")
        if target == home or target.startswith(home + "/"):
            raise ValueError(
                f"{spec.spec_path or spec.name}: tmpfs target {m.target!r} is at or under "
                f"the image HOME {home!r}. gVisor runsc fails to start with 'StartRoot: EOF' "
                "for a tmpfs under HOME. Mount ephemeral scratch under /workspace and point "
                "XDG_CACHE_HOME there instead."
            )


def build_podman_cmd(
    spec: ContainerSpec,
    cmd: list[str],
    *,
    name: str | None = None,
    extra_binds: list[tuple[Path, str, bool]] | None = None,
) -> list[str]:
    """Build the ``podman run`` argv for a one-shot script execution.

    ``extra_binds`` lets the caller add per-invocation mounts (e.g. the
    sweep output dir as a bind-mount) that aren't part of the spec.
    Each entry is (host_path, container_path, readonly).

    Raises :class:`ValueError` if a tmpfs target sits under the image HOME on
    gVisor (see :func:`_validate_tmpfs_targets`).
    """
    _validate_tmpfs_targets(spec)
    argv: list[str] = ["podman", "run", "--rm"]
    if name:
        argv += ["--name", name]
    # Runtime.
    argv += [f"--runtime={spec.runtime_name}"]
    for flag in spec.runtime_flags:
        argv += [f"--runtime-flag={flag}"]
    for opt in spec.security_opts:
        argv += ["--security-opt", opt]
    # Identity + workdir.
    argv += ["--user", spec.user, "--workdir", spec.workdir]
    # Network.
    if spec.network_default == "deny" and not spec.allowed_hosts:
        argv += ["--network", "none"]
    elif spec.podman_network:
        # Join the named podman network. Resolves other containers on
        # the bridge by their container name (podman's DNS handles it).
        argv += ["--network", spec.podman_network]
        for name_, ip in _resolve_hosts(spec.allowed_hosts, podman_network=spec.podman_network):
            if ip == "host-gateway":
                argv += ["--add-host", f"{name_}:host-gateway"]
            else:
                argv += ["--add-host", f"{name_}:{ip}"]
    else:
        # Allowlist mode: stay on default rootless bridge, point DNS at a
        # loopback no-listener, --add-host each resolved allowlist entry.
        argv += ["--dns", "127.0.0.1"]
        for name_, ip in _resolve_hosts(spec.allowed_hosts):
            argv += ["--add-host", f"{name_}:{ip}"]
    # Drop all caps; add only what spec asks for.
    for cap in spec.capabilities_drop:
        argv += ["--cap-drop", cap]
    for cap in spec.capabilities_add:
        argv += ["--cap-add", cap]
    # Resources.
    argv += [
        f"--memory={spec.resources.memory_mb}m",
        f"--cpu-shares={spec.resources.cpu_shares}",
        f"--pids-limit={spec.resources.pids_max}",
    ]
    # Mounts from the spec.
    for m in spec.mounts:
        if m.type == "tmpfs":
            opts = list(m.options)
            if m.size_mb:
                opts.append(f"size={m.size_mb}m")
            opt_str = ",".join(opts) if opts else ""
            tmpfs_arg = f"{m.target}"
            if opt_str:
                tmpfs_arg += f":{opt_str}"
            argv += ["--tmpfs", tmpfs_arg]
        elif m.type == "bind":
            if not m.source:
                raise ContainerRunError(f"bind mount missing source: {m.target}")
            # Always append ',z' so podman relabels for SELinux. Without it,
            # the container's process can see the file but the SELinux
            # context blocks reads even when standard perms allow.
            bind_opts = "ro,z" if m.readonly else "rw,z"
            bind = f"{m.source}:{m.target}:{bind_opts}"
            argv += ["-v", bind]
    # Mask secret files that live inside a read-only repo bind mount. Emitted
    # AFTER the repo bind so podman overlays them (later -v wins on a nested
    # path). See `_MASKED_REPO_FILES`.
    # Compare RESOLVED paths (Codex container_runner.py:190): a symlinked or
    # otherwise-equivalent code-root mount used to slip past the string compare,
    # silently skipping the .env mask — a security miss. resolve() normalizes both.
    try:
        code_root = Path(get_settings().code_root).resolve()
    except OSError:
        code_root = Path(get_settings().code_root)
    for m in spec.mounts:
        if m.type != "bind" or not m.source:
            continue
        try:
            source_resolved = Path(m.source).resolve()
        except OSError:
            source_resolved = Path(m.source)
        if source_resolved != code_root:
            continue
        base = m.target.rstrip("/")
        for secret_name in _MASKED_REPO_FILES:
            argv += ["-v", f"/dev/null:{base}/{secret_name}:ro"]
    # Extra binds (per-invocation).
    for host_path, ctr_path, ro in extra_binds or []:
        bind_opts = "ro,z" if ro else "rw,z"
        bind = f"{host_path}:{ctr_path}:{bind_opts}"
        argv += ["-v", bind]
    # Env.
    for k, v in spec.env.items():
        argv += ["-e", f"{k}={v}"]
    # ADR-039 enforcement marker (single chokepoint): every containerized run
    # gets it, so run_agent's runtime self-check permits its tool surface. A
    # tool-exposed agent that runs WITHOUT going through this builder has no
    # marker and run_agent refuses it. Emitted LAST so it wins over any spec.env
    # value (podman takes the last -e for a duplicate key).
    argv += ["-e", "LAB_AGENT_CONTAINERIZED=1"]
    # Image — prefer pinned digest if available.
    argv.append(spec.image_pinned)
    # Command.
    argv += cmd
    return argv


def run_script_in_container(
    spec: ContainerSpec,
    script_path: Path,
    *,
    args: list[str] | None = None,
    capture_output: bool = True,
    extra_binds: list[tuple[Path, str, bool]] | None = None,
    extra_env: dict[str, str] | None = None,
    name: str | None = None,
) -> ScriptRunResult:
    """Run ``script_path`` inside a fresh container per ``spec``.

    The script is staged in a tempdir with world-readable perms then
    bind-mounted read-only into the container at ``/workspace/script.py``
    (or ``.sh``). Bind-mount semantics preserve host UID/GID, so the host
    file must be a+r for the container's non-root uid to read it.

    ``name`` is used as the podman container name. When omitted a unique
    name is generated. The returned :class:`ScriptRunResult.container_id`
    carries the name so callers can stop or inspect the container.

    Raises :class:`ContainerRunError` on setup failures; script exit
    code is returned in the result.
    """
    container_name = name or f"lab-container-{int(time.monotonic() * 1000)}-{os.getpid()}"

    if not script_path.exists():
        raise ContainerRunError(f"script not found: {script_path}")
    if not verify_image_digest(spec):
        raise ContainerRunError(
            f"image digest mismatch for {spec.image_ref} — refusing to run. "
            f"Expected sha256:{spec.image_digest}; rebuild or update conf/sandbox-image.sha."
        )
    # Egress deny-primitive must be REAL (F3): a deny+allowlist spec whose
    # podman_network is a routable bridge would get a direct off-box route. Verify
    # internal:true (live `podman network inspect`) before launch; fail closed.
    # `--network none` (deny + no allowlist) and this being a known-internal net
    # cost no subprocess. This covers direct callers (heddle serve) that don't go
    # through lab_container_run's dispatch gate.
    from lab.platform.egress_policy import EgressPolicyError, assert_spec_egress_enforced

    try:
        assert_spec_egress_enforced(spec, live_verify=True)
    except EgressPolicyError as exc:
        raise ContainerRunError(str(exc)) from exc

    # Pick interpreter. If the spec mounts /data/lab/code at /lab/code,
    # mount the script at its canonical /lab/code/scripts/<name> path so
    # the script's `Path(__file__).resolve().parent.parent` REPO_ROOT
    # computation gives /lab/code (not /). Otherwise fall back to a
    # generic /workspace/script.<ext>.
    suffix = script_path.suffix.lower()
    if suffix not in (".py", ".sh"):
        raise ContainerRunError(f"unsupported script type: {suffix} (only .py and .sh)")

    has_lab_code_mount = any(m.type == "bind" and m.target == "/lab/code" for m in spec.mounts)
    if has_lab_code_mount and script_path.parent.name == "scripts":
        # Hide the script at its real location so __file__ resolves to
        # /lab/code/scripts/<name>.<ext> inside the container.
        container_script_path = f"/lab/code/scripts/{script_path.name}"
    else:
        container_script_path = f"/workspace/script{suffix}"

    if suffix == ".py":
        interpreter = ["python3", container_script_path]
    else:
        interpreter = ["bash", container_script_path]
    cmd = interpreter + (args or [])

    # Stage the script in a tempdir with world-readable perms so the
    # non-root container user can actually open it.
    staging_dir = Path(tempfile.mkdtemp(prefix="lab-container-stage-"))
    try:
        staged = staging_dir / f"script{suffix}"
        staged.write_bytes(script_path.read_bytes())
        staged.chmod(stat.S_IRUSR | stat.S_IRGRP | stat.S_IROTH | stat.S_IXUSR)
        # ALSO make the staging dir traversable.
        staging_dir.chmod(0o755)

        binds = list(extra_binds or [])
        binds.append((staged, container_script_path, True))

        # Filter extra_env so spec.env wins on conflicts. The spec is the
        # authoritative declaration of where services live (e.g.
        # LAB_LITELLM_URL=http://lab-litellm:4000 inside the container,
        # not localhost which is meaningless from the container's POV).
        effective_extra_env = {k: v for k, v in (extra_env or {}).items() if k not in spec.env}

        argv = build_podman_cmd(spec, cmd, extra_binds=binds, name=container_name)
        # Inject extra env vars before the image arg.
        if effective_extra_env:
            img_idx = next(
                (i for i, a in enumerate(argv) if a == spec.image_pinned),
                None,
            )
            if img_idx is not None:
                env_args: list[str] = []
                for k, v in effective_extra_env.items():
                    env_args += ["-e", f"{k}={v}"]
                argv[img_idx:img_idx] = env_args
        logger.info("container-run: %s", " ".join(argv))

        t0 = time.monotonic()
        timed_out = False
        try:
            proc = subprocess.run(
                argv,
                check=False,
                capture_output=capture_output,
                timeout=spec.resources.time_limit_sec,
            )
            stdout = proc.stdout or b""
            stderr = proc.stderr or b""
            exit_code = proc.returncode
        except subprocess.TimeoutExpired as exc:
            timed_out = True
            stdout = exc.stdout or b""
            stderr = exc.stderr or b""
            exit_code = 124
    finally:
        shutil.rmtree(staging_dir, ignore_errors=True)
    wall = time.monotonic() - t0
    return ScriptRunResult(
        exit_code=exit_code,
        stdout=stdout,
        stderr=stderr,
        wall_seconds=wall,
        timed_out=timed_out,
        container_id=container_name,
    )


def dry_run_argv(spec_path: str | Path, cmd: list[str] | None = None) -> list[str]:
    """Return the podman argv that would be invoked. For tests + introspection."""
    spec = load_spec(spec_path)
    return build_podman_cmd(spec, cmd or ["true"])
