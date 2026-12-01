"""``lab-container-run`` — CLI wrapper for running a script in a container.

Usage:

    python scripts/lab_container_run.py \\
        --spec conf/agents/text-only-litellm.yaml \\
        --script scripts/exp046_theorem_prover.py \\
        -- --n-tasks 6 --n-seeds 1

The bash-side ``lab-dispatch`` wrapper calls this when an experiment
script is declared with a CONTAINER_SPEC. Streams stdout/stderr to the
host so labjobs can capture progress.

Per ADR-039: this is the path through which every agent-bearing script
runs. Refuses to dispatch if the image digest doesn't match the
recorded pin.
"""

# LABJOBS_EXEMPT: thin CLI wrapper, child process logs its own labjob
# LAB_COMPLETION_EXEMPT: no LLM calls

from __future__ import annotations

import argparse
import os
import signal
import sys
import time
from pathlib import Path

from lab.platform.container_runner import (
    ContainerRunError,
    run_script_in_container,
)
from lab.platform.container_spec import ContainerSpec, load_spec

# SECURITY (2026-07-11 audit N-1; extended 2026-07-13 external audit SEC-2/ENG-6):
# crown-jewel host credentials that NO in-container code path needs, stripped
# from --env-from-file injection so a prompt-injected or misbehaving agent cannot
# read/exfiltrate them. The container reaches Postgres via pg_hba (the injected
# LAB_PG_DSN carries no password) and MinIO via the scoped LAB_S3_* key (==
# MINIO_SECRET, not root), so these root credentials are pure exfil surface.
#
# LITELLM_MASTER_KEY / LAB_LITELLM_KEY (2026-07-13): the external audit found the
# LiteLLM **admin master key** was being injected into every agent container
# (LAB_LITELLM_KEY expanded to ${LITELLM_MASTER_KEY}), so any in-container code
# execution could read it from os.environ and — paired with the then-open egress
# (SEC-1) — carry it off-box. That admin key can mint keys, read all spend, and
# reconfigure the proxy. The blocking prerequisite named in the old comment here
# ("provision a scoped experiment virtual key first") is now DONE: the
# `lab-agent-runtime` LiteLLM virtual key (non-admin, $5/day budget) is minted and
# verified — it performs inference and is refused (401) on /key/generate. Agent
# specs now inject THAT key as LAB_LITELLM_KEY; both master-key names are denied
# here so the admin credential can never re-enter a container by either spelling.
_ENV_DENYLIST = frozenset(
    {
        "PG_M_PASSWORD",
        "PGPASSWORD",
        "MINIO_ROOT_USER",
        "MINIO_ROOT_PASSWORD",
        "LITELLM_MASTER_KEY",
        "LAB_LITELLM_KEY",
        "COUNCIL_LITELLM_KEY",
        # Cloud-provider API keys are exfiltration surface inside an agent
        # container. The agent routes model calls through the scoped
        # LAB_LITELLM_KEY (lab-agent-runtime virtual key), so it never needs
        # these raw credentials.
        "OLLAMA_API_KEY",
        "OPENROUTER_API_KEY",
        "OPENAI_API_KEY",
        "ANTHROPIC_API_KEY",
        "GEMINI_API_KEY",
        "MISTRAL_API_KEY",
        "COHERE_API_KEY",
        "HF_TOKEN",
        "HUGGING_FACE_HUB_TOKEN",
    }
)

#: Host read-only snapshots (ADR-039). Some observable host state lives behind
#: a resource a userns-mapped, gVisor'd, non-root container categorically
#: cannot reach: pueue's unix socket (owned by uid 1000, mode 0700) and the
#: GPU device (no passthrough; gVisor would need nvproxy). Rather than grant
#: the sandbox socket/device access, we snapshot the read-only query on the
#: HOST before launch and bind-mount the output ro. A spec opts in by setting
#: the env var to the in-container target path; the body's tool reads that path
#: when the live binary is unavailable. The container gets ZERO new access.
_HOST_SNAPSHOTS: dict[str, list[str]] = {
    "LAB_PUEUE_SNAPSHOT": ["pueue", "status", "--json"],
    "LAB_GPU_SNAPSHOT": [
        "nvidia-smi",
        "--query-gpu=utilization.gpu,memory.used,memory.total,temperature.gpu",
        "--format=csv,noheader,nounits",
    ],
}

#: File-copy snapshots (ADR-039). Same rationale as _HOST_SNAPSHOTS but for a
#: host FILE the container cannot read directly — here the doc-graph SQLite,
#: which is mode 0640 owned by uid 1000, so a userns-mapped container uid gets
#: EACCES on a direct bind. We copy a point-in-time snapshot to a
#: world-readable temp and bind it ro (no host chmod, no ownership mutation).
#: env var (in-container target path) -> host source file.
_HOST_FILE_SNAPSHOTS: dict[str, Path] = {
    "LAB_DOCS_DB": Path.home() / "db" / "m" / "docs.db",
}


def _prepare_host_snapshots(spec: ContainerSpec, tmpdir: Path) -> list[tuple[Path, str, bool]]:
    """Produce opted-in host snapshots and return read-only extra binds.

    Two kinds, both opted-in by the spec setting the env var to an in-container
    target path:

    - command snapshots (pueue / GPU): run a fixed read-only command on the
      host and capture stdout. The command is NOT user-supplied. A file is
      always written (empty on failure) so the in-container tool reads a
      deterministic path and reports a precise "snapshot empty" diagnostic.
    - file-copy snapshots (docs.db): copy a point-in-time snapshot of an
      unreadable host file to a world-readable temp.

    All outputs are world-readable temps bind-mounted ro; the container gets no
    new socket/device access and the host files are neither chmod'd nor chown'd.
    """
    import shutil
    import subprocess

    binds: list[tuple[Path, str, bool]] = []
    for env_key, argv in _HOST_SNAPSHOTS.items():
        target = spec.env.get(env_key)
        if not target:
            continue
        exe = shutil.which(argv[0]) or str(Path.home() / ".local" / "bin" / argv[0])
        content = ""
        try:
            proc = subprocess.run(
                [exe, *argv[1:]],
                capture_output=True,
                text=True,
                timeout=15,
                check=False,
            )
            if proc.returncode == 0:
                content = proc.stdout
            else:
                print(
                    f"lab-container-run: host snapshot {env_key} ({argv[0]}) "
                    f"exit {proc.returncode}: {proc.stderr.strip()[:160]}",
                    file=sys.stderr,
                )
        except (OSError, subprocess.SubprocessError) as exc:
            print(f"lab-container-run: host snapshot {env_key} failed: {exc}", file=sys.stderr)
        host_file = tmpdir / Path(target).name
        host_file.write_text(content, encoding="utf-8")
        host_file.chmod(0o644)
        binds.append((host_file, target, True))

    for env_key, source in _HOST_FILE_SNAPSHOTS.items():
        target = spec.env.get(env_key)
        if not target:
            continue
        host_file = tmpdir / Path(target).name
        if source.exists():
            try:
                shutil.copy2(source, host_file)
                host_file.chmod(0o644)
            except OSError as exc:
                print(
                    f"lab-container-run: file snapshot {env_key} ({source}) failed: {exc}",
                    file=sys.stderr,
                )
                continue
            binds.append((host_file, target, True))
        else:
            print(
                f"lab-container-run: file snapshot {env_key} source missing: {source}",
                file=sys.stderr,
            )
    return binds


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--spec", required=True, help="conf/agents/<spec>.yaml")
    p.add_argument("--script", required=True, help="path to script to run inside container")
    p.add_argument(
        "--bind",
        action="append",
        default=[],
        help="extra bind mounts: host_path:container_path[:ro]",
    )
    p.add_argument("--dry-run", action="store_true", help="print podman argv and exit")
    p.add_argument(
        "--env-from-file",
        action="append",
        default=[],
        help=(
            ".env-style file (KEY=VAL per line) whose vars are passed to the "
            "container. Use for secrets (LAB_LITELLM_KEY etc). Multiple OK."
        ),
    )
    p.add_argument(
        "--env-from-host",
        action="append",
        default=[],
        help="Forward a host env var by name into the container (multiple OK).",
    )
    p.add_argument(
        "--env",
        action="append",
        default=[],
        help="Inject KEY=VALUE into the container (multiple OK; last wins).",
    )
    p.add_argument("rest", nargs=argparse.REMAINDER, help="passed to script as argv after --")
    args = p.parse_args(argv)

    # Deterministic container name when pueue task ID is available; allows
    # labjobsd's pueue-join subsystem to stop the orphan container if pueue
    # kills the wrapper (ADR-077 §5; this was the v1 lab_pueue_mirror's job).
    pueue_task_id = os.environ.get("PUEUE_TASK_ID", "")
    container_name = (
        f"lab-pueue-{pueue_task_id}"
        if pueue_task_id and pueue_task_id.isdigit()
        else f"lab-container-{int(time.time())}-{os.getpid()}"
    )
    _active_container: str | None = None

    try:
        spec = load_spec(args.spec)
    except Exception as exc:
        print(f"lab-container-run: failed to load spec {args.spec}: {exc}", file=sys.stderr)
        return 2

    # EGRESS FAIL-CLOSED GATE (F3/F4) — runs for BOTH dry-run and real dispatch,
    # BEFORE the dry-run argv is even built. Refuses a spec that would get open
    # egress (network.default=allow) or a deny+allowlist whose podman_network is
    # not verifiably internal:true (a routable bridge = a direct off-box route
    # HTTPS_PROXY cannot contain). See lab.platform.egress_policy.
    from lab.platform.egress_policy import EgressPolicyError, assert_spec_egress_enforced

    try:
        assert_spec_egress_enforced(spec, live_verify=True)
    except EgressPolicyError as exc:
        print(f"lab-container-run: REFUSING dispatch — {exc}", file=sys.stderr)
        return 2

    extra_binds: list[tuple[Path, str, bool]] = []
    for raw in args.bind:
        parts = raw.split(":")
        if len(parts) < 2 or len(parts) > 3:
            print(f"--bind: malformed {raw!r} (use host:ctr[:ro])", file=sys.stderr)
            return 2
        host = Path(parts[0])
        ctr = parts[1]
        ro = len(parts) == 3 and parts[2] == "ro"
        extra_binds.append((host, ctr, ro))

    script = Path(args.script)
    # Strip leading '--' from rest if present.
    rest = args.rest[1:] if args.rest and args.rest[0] == "--" else args.rest

    if args.dry_run:
        from lab.platform.container_runner import build_podman_cmd

        suffix = script.suffix.lower()
        interp = (
            ["python3", "/workspace/script.py"]
            if suffix == ".py"
            else ["bash", "/workspace/script.sh"]
        )
        argv2 = build_podman_cmd(spec, interp + rest, extra_binds=extra_binds)
        print(" ".join(argv2))
        return 0

    # Collect env from --env-from-file + --env-from-host.
    import re

    extra_env: dict[str, str] = {}
    _var_re = re.compile(r"\$\{([A-Z_][A-Z0-9_]*)\}|\$([A-Z_][A-Z0-9_]*)")

    def _expand(v: str, scope: dict[str, str]) -> str:
        """Expand ${VAR} / $VAR using already-parsed entries in this file
        + the host environment as fallback. Not recursive (one pass)."""

        def sub(m: re.Match[str]) -> str:
            name = m.group(1) or m.group(2)
            return scope.get(name, os.environ.get(name, m.group(0)))

        return _var_re.sub(sub, v)

    for env_file in args.env_from_file:
        ep = Path(env_file)
        if not ep.exists():
            print(f"--env-from-file: {env_file} not found", file=sys.stderr)
            return 2
        for line in ep.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, _, v = line.partition("=")
            v = v.strip()
            # Strip surrounding quotes.
            if len(v) >= 2 and ((v[0] == v[-1] == '"') or (v[0] == v[-1] == "'")):
                v = v[1:-1]
            # Expand ${VAR} references using already-parsed extra_env + host env.
            v = _expand(v, extra_env)
            extra_env[k.strip()] = v
    for name in args.env_from_host:
        if name in os.environ:
            extra_env[name] = os.environ[name]

    # labjobs adoption (ADR-077 §6): dispatch registers the card and exports the
    # id into the wrapper's env; forward it so the in-container ExpRun/Job.adopt()
    # picks up the same card instead of minting a second one.
    for name in ("LABJOBS_JOB_ID", "JOBS_STATUS_JOB_ID"):
        if name in os.environ and name not in extra_env:
            extra_env[name] = os.environ[name]

    # Explicit --env KEY=VALUE injections (highest precedence before spec env).
    for raw in args.env:
        if "=" not in raw:
            print(f"--env: malformed {raw!r} (use KEY=VALUE)", file=sys.stderr)
            return 2
        k, _, v = raw.partition("=")
        extra_env[k.strip()] = v

    # SECURITY (audit N-1): strip crown-jewel host credentials after expansion
    # (so any legitimate ${VAR} expansion has already resolved) but before
    # injection. Explicit --env-from-host of a denied name still wins by intent.
    _explicit_host = set(args.env_from_host)
    _stripped = sorted(k for k in extra_env if k in _ENV_DENYLIST and k not in _explicit_host)
    for _k in _stripped:
        del extra_env[_k]
    if _stripped:
        print(
            "lab-container-run: stripped crown-jewel env from container: " + ", ".join(_stripped),
            file=sys.stderr,
        )

    # SCOPED LiteLLM key (2026-07-13, external audit SEC-2/ENG-6). The admin
    # master key is now denied above, but the agent still needs to call the proxy.
    # Inject the NON-ADMIN `lab-agent-runtime` virtual key (budgeted; refused 401
    # on /key/generate) as LAB_LITELLM_KEY. Same value-injection rationale as the
    # lab-valkey password below: the 0600 host secret is unreadable to the
    # userns-mapped container uid, so it is passed as a value, not a _FILE.
    # Sourced from LAB_AGENT_LITELLM_KEY (host env / `cs` secret store), falling
    # back to a file path for headless dispatch. An explicit --env-from-host of
    # LAB_LITELLM_KEY still wins by intent (see _explicit_host above).
    if "LAB_LITELLM_KEY" not in extra_env:
        _scoped = os.environ.get("LAB_AGENT_LITELLM_KEY", "").strip()
        if not _scoped:
            _scoped_file = Path(
                os.environ.get("LAB_AGENT_LITELLM_KEY_FILE", "/data/lab/services/litellm-agent-key")
            )
            try:
                _scoped = _scoped_file.read_text(encoding="utf-8").strip()
            except OSError:
                _scoped = ""
        if _scoped:
            extra_env["LAB_LITELLM_KEY"] = _scoped
        else:
            print(
                "lab-container-run: WARNING — no scoped LiteLLM key found "
                "(LAB_AGENT_LITELLM_KEY or /data/lab/services/litellm-agent-key); "
                "the agent will have NO model access. The admin master key is "
                "deliberately never injected (audit SEC-2).",
                file=sys.stderr,
            )

    # lab-valkey AUTH (SECURITY #3, cutover 2026-07-10): inject the lab-valkey
    # password at dispatch so in-container labjobs clients can AUTH to
    # redis://lab-valkey:6379 (the spec's LABJOBS_REDIS_URL). The client is
    # host-scoped — it never sends AUTH to localhost — so this is inert for
    # host-valkey URLs. Injected as a VALUE (not _FILE) because the 0600 host
    # secret is unreadable by the userns-mapped container uid. An explicit
    # LAB_VALKEY_PASSWORD from --env-from-file/--env-from-host wins.
    if "LAB_VALKEY_PASSWORD" not in extra_env:
        valkey_pw_file = Path(
            os.environ.get("LAB_VALKEY_PASSWORD_FILE", "/data/lab/services/valkey-password")
        )
        try:
            valkey_pw = valkey_pw_file.read_text(encoding="utf-8").strip()
        except OSError:
            valkey_pw = ""
        if valkey_pw:
            extra_env["LAB_VALKEY_PASSWORD"] = valkey_pw

    # PER-AGENT EGRESS ALLOWLIST (Wave 4, roadmap §54). The fail-closed F3/F4
    # gate already ran up-front (assert_spec_egress_enforced, before dry-run).
    from lab.platform.egress_policy import (
        EgressPolicyError,
        policy_from_spec,
        proxy_env,
        resolve_agent_credential,
    )

    # If this spec declares off-box egress hosts, route its outbound web traffic
    # through the lab-web-egress PER-AGENT proxy. The container joins
    # lab-egress-internal (no direct route off-box), so HTTPS_PROXY to the agent's
    # own authenticated proxy URL makes the proxy the ONLY way out — and it
    # enforces THIS agent's allowlist and audits every request. The proxy USER is
    # the spec name (not secret); the SECRET is DISTINCT PER AGENT
    # (resolve_agent_credential: env LAB_EGRESS_PROXY_SECRET_<AGENT> or the 0600
    # tokens file minted by scripts/gen_egress_proxy_passwd.py). A single shared
    # token is never used — that would let agent A re-auth as agent B (F1).
    try:
        _egress_policy = policy_from_spec(spec, live_verify=True)
    except EgressPolicyError:
        _egress_policy = None
    if _egress_policy is not None and _egress_policy.external_hosts:
        _cred = resolve_agent_credential(_egress_policy.agent_id)
        if _cred:
            for _k, _v in proxy_env(_egress_policy, _cred).items():
                # Don't clobber an explicit proxy env the caller already set.
                extra_env.setdefault(_k, _v)
        else:
            print(
                "lab-container-run: spec declares off-box egress hosts "
                f"{list(_egress_policy.external_hosts)} but no per-agent proxy secret is "
                f"provisioned for {_egress_policy.agent_id!r} "
                "(LAB_EGRESS_PROXY_SECRET_<AGENT> / agent-tokens.json) — the internal network "
                "denies ALL off-box egress, so those hosts are UNREACHABLE (fail-closed). "
                "Run scripts/gen_egress_proxy_passwd.py to mint one.",
                file=sys.stderr,
            )

    # SCOPED Postgres role (2026-07-13, N-1): if the caller supplied the scoped
    # experiment-role password, rewrite LAB_PG_DSN so the in-container code
    # connects as lab_agent_runtime (least-privilege) instead of the superuser.
    # The literal password is intentionally never committed; it lives in cs.
    _pg_password = extra_env.get("LAB_AGENT_RUNTIME_PG_PASSWORD", "").strip()
    if _pg_password and "LAB_PG_DSN" in spec.env:
        _dsn = spec.env["LAB_PG_DSN"]
        # Only rewrite when the DSN already names the scoped user without a password.
        for _prefix in ("postgresql://lab_agent_runtime@", "postgres://lab_agent_runtime@"):
            if _dsn.startswith(_prefix):
                # Write the password-embedded DSN back into spec.env, NOT extra_env:
                # run_script_in_container drops any extra_env key that also exists in
                # spec.env ("spec env wins on conflicts"), so an extra_env["LAB_PG_DSN"]
                # would be filtered out and the passwordless spec DSN emitted instead —
                # the container then hits `fe_sendauth: no password supplied` →
                # PoolTimeout, agent never runs (EXP-072 dispatch-gate, 2026-07-14).
                spec.env["LAB_PG_DSN"] = _dsn.replace(
                    "lab_agent_runtime@", f"lab_agent_runtime:{_pg_password}@", 1
                )
                break

    def _stop_container() -> None:
        """Best-effort stop the running container; idempotent."""
        if not _active_container:
            return
        try:
            subprocess.run(
                ["podman", "stop", "--time", "30", _active_container],
                check=False,
                capture_output=True,
                timeout=45,
            )
        except Exception as exc:
            print(f"lab-container-run: cleanup stop failed: {exc}", file=sys.stderr)

    def _on_signal(signum: int, _frame: object) -> None:
        print(
            f"lab-container-run: received signal {signum}, stopping container {_active_container}",
            file=sys.stderr,
        )
        _stop_container()
        sys.exit(128 + signum)

    signal.signal(signal.SIGTERM, _on_signal)
    signal.signal(signal.SIGINT, _on_signal)

    # Host read-only snapshots (pueue / GPU) — produced on the host, bind-mounted
    # ro. See _HOST_SNAPSHOTS. Only for the real run (dry-run stays side-effect
    # free). Cleaned up after the container exits.
    import shutil as _shutil
    import tempfile as _tempfile

    snapshot_tmp = Path(_tempfile.mkdtemp(prefix="lab-container-snap-"))
    snapshot_tmp.chmod(0o755)
    try:
        extra_binds.extend(_prepare_host_snapshots(spec, snapshot_tmp))
        _active_container = container_name
        try:
            result = run_script_in_container(
                spec,
                script,
                args=rest,
                extra_binds=extra_binds,
                extra_env=extra_env,
                name=container_name,
            )
        finally:
            _active_container = None
        # run_script_in_container catches TimeoutExpired internally and returns
        # exit_code 124, but killing the outer podman wrapper may leave the
        # container running. Force-stop it when we see a timeout.
        if result.timed_out:
            print(
                "lab-container-run: timeout detected, stopping container",
                file=sys.stderr,
            )
            _stop_container()
    except ContainerRunError as exc:
        print(f"lab-container-run: {exc}", file=sys.stderr)
        return 2
    finally:
        _shutil.rmtree(snapshot_tmp, ignore_errors=True)

    sys.stdout.buffer.write(result.stdout)
    sys.stdout.buffer.flush()
    sys.stderr.buffer.write(result.stderr)
    sys.stderr.buffer.flush()
    if result.timed_out:
        print(f"\nlab-container-run: TIMEOUT after {result.wall_seconds:.0f}s", file=sys.stderr)

    # Post-run: make container-written outputs (uid 534288 via user-ns map)
    # readable by the host user. Container default umask leaves files at
    # 0600; without this, plain `cat` / Python `open()` from host hits
    # PermissionError. `podman unshare` gives us root-in-namespace so we
    # can chmod files we don't own. Discovered 2026-06-22 when the
    # EXP-046c smoke output was unreadable from the host after the
    # container exited cleanly.
    import contextlib
    import subprocess

    analysis_dir = Path("/data/lab/code/analysis")
    if analysis_dir.exists():
        with contextlib.suppress(subprocess.TimeoutExpired, FileNotFoundError):
            subprocess.run(
                [
                    "podman",
                    "unshare",
                    "find",
                    str(analysis_dir),
                    "-type",
                    "f",
                    "!",
                    "-perm",
                    "/o=r",
                    "-exec",
                    "chmod",
                    "o+r",
                    "{}",
                    "+",
                ],
                check=False,
                capture_output=True,
                timeout=30,
            )

    return result.exit_code


if __name__ == "__main__":
    raise SystemExit(main())
