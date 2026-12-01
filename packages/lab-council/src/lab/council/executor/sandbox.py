"""Preventive sandbox for the Claude Code adapter (R40, R43, design §10).

Enforcement is *preventive*, not reactive (design amendment 1): council confines
the headless executor BEFORE/AROUND spawn. **Gate-4 security fix (2026-07-07):**
the earlier profile leaked — a real run wrote 5 files to ``/home/user`` and
finalized ``completed``. Root cause: ``sandbox.filesystem.allowWrite`` only
confines the **Bash tool**; the Write/Edit/MultiEdit tools are gated solely by
the permission system, and the profile had granted unscoped ``Write``/``Edit`` +
``defaultMode: acceptEdits`` (which auto-approves *unmatched* paths). The fix is
two layers:

**Layer 1 — permission profile** (:func:`build_settings_profile`), the primary
in-process gate, empirically verified (see below):
  * ``permissions.defaultMode: "dontAsk"`` — an unmatched path is **denied**
    (``acceptEdits`` auto-*approves* unmatched paths; that was the hole).
  * ``permissions.allow`` scopes the write tools to the workspace with the
    filesystem-root ``//<abs-ws>/**`` glob: ``Write(//ws/**)`` etc.
  * ``permissions.deny`` blocks the tools with no legitimate use here: Agent /
    Workflow (no escaping sub-agents), WebFetch / WebSearch, and the messaging
    surface SendMessage / PushNotification (NG7). We deliberately do **not** add
    a broad ``Write(//**)`` deny: *deny beats allow globally*, so it would also
    kill the workspace write. Empirically ``dontAsk`` + the scoped allow blocks a
    ``/home/user`` write while permitting a workspace write — verified with a live
    kimi-k2.7-code run (escape refused, in-workspace file created).
  * The available tool *set* is further narrowed at spawn via
    ``--tools Read,Write,Edit,MultiEdit,Glob,Grep,Bash`` so SendMessage / Task*
    / Cron* are not even present (NG7).

**Layer 2 — OS confinement** (:func:`build_bwrap_prefix`), the real boundary an
adversarial model cannot argue its way past (in-process permission refusal is not
a kernel boundary): the ``claude`` process runs inside **bubblewrap** with the
whole filesystem bound read-only and only the workspace (plus an ephemeral
``/tmp``) bound read-write, network shared (localhost:11434 reachable), and
``~/.claude`` readable for auth. A write outside the workspace then fails at the
kernel with *Read-only file system* even if Layer 1 is somehow bypassed. If bwrap
is unavailable/unusable (e.g. nested user-namespaces), the run **degrades
gracefully** to ``permission-only`` (Layer 1 + Claude Code's own Bash sandbox)
and records ``hardening_level`` on the ledger row and ``executor.start`` — never
a silent downgrade.

**Process environment** (:func:`build_scoped_env` + :func:`secret_command_prefix`):
the subprocess env is built *explicitly* from a small whitelist — the parent's
full environment (and thus any parent secrets) is NOT inherited. Only
``allowed_secrets`` are injected, via the ``cs use <names> -- …`` pattern (values
land in the child env, never on argv, R40).

**CC-sandbox / localhost-model investigation (design §10 open item).**
The Claude Code ``sandbox`` property wraps only the **Bash tool** subprocesses.
The executor's *model* traffic — ``ANTHROPIC_BASE_URL=http://localhost:11434`` —
is Claude Code's own process network (not inside the Bash sandbox), and under
Layer 2 we do **not** unshare the network namespace, so loopback model calls work
in both modes. Empty ``allowedDomains`` therefore does not block them.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any, Literal

from lab.council.executor.contract import Constraints

# The executor's tool grant (design §10). The built-in tool *set* is narrowed at
# spawn via ``--tools`` so messaging/agent tools are not even present (NG7).
SPAWN_TOOLS: tuple[str, ...] = ("Read", "Write", "Edit", "MultiEdit", "Glob", "Grep", "Bash")
# Non-path-scoped tools that are always safe to grant.
_UNSCOPED_ALLOW: tuple[str, ...] = ("Read", "Glob", "Grep", "Bash")
# Write tools scoped to the workspace glob (built per-run).
_SCOPED_WRITE_TOOLS: tuple[str, ...] = ("Write", "Edit", "MultiEdit")
# Tools denied outright — no legitimate use for a council executor. Deny beats
# allow, and these have no allow entry. Agent/Workflow stop escaping sub-agents;
# SendMessage/PushNotification are the messaging surface (NG7).
DENIED_TOOLS: tuple[str, ...] = (
    "Agent",
    "Workflow",
    "WebFetch",
    "WebSearch",
    "SendMessage",
    "PushNotification",
)

HardeningLevel = Literal["os-confined", "permission-only"]

# Env vars the child genuinely needs. HOME stays real — claude reads its config
# (auth/session store) from it (CLAUDE_CONFIG_DIR scoping is intentionally NOT
# used; see module note below). Nothing outside this whitelist (and the
# ANTHROPIC_* transport vars + allowed secrets) is passed to the child.
_ENV_WHITELIST: tuple[str, ...] = (
    "HOME",
    "USER",
    "LOGNAME",
    "PATH",
    "LANG",
    "LC_ALL",
    "LC_CTYPE",
    "TERM",
    "TMPDIR",
    "TZ",
    "XDG_RUNTIME_DIR",
    "XDG_CONFIG_HOME",
    "XDG_CACHE_HOME",
    "SHELL",
    # The council bus/ledger resolution env, so nested hook firings reach the
    # same Valkey/Postgres as the parent.
    "COUNCIL_REDIS_URL",
    "LABJOBS_REDIS_URL",
    "COUNCIL_PG_DSN",
)

# CLAUDE_CONFIG_DIR investigation (design §10): scoping the config dir to a
# throwaway path breaks OAuth/keychain auth and drops transcript-mirror frames
# (the 2.1.204 binary warns a subprocess CLAUDE_CONFIG_DIR that differs from the
# parent's loses frames). We keep the REAL config (unset CLAUDE_CONFIG_DIR) and
# rely on the workspace jail + ANTHROPIC_* transport for isolation. Auth to the
# Ollama endpoint is via ANTHROPIC_AUTH_TOKEN, not the config dir.
DEFAULT_MAX_VIOLATIONS = 3

# Direct Ollama Anthropic endpoint (OPEN-5 RESOLVED, design amendment 4): Ollama
# has native Anthropic Messages compatibility; no LiteLLM translation layer.
OLLAMA_ANTHROPIC_BASE_URL = "http://localhost:11434"
OLLAMA_AUTH_TOKEN = "ollama"  # noqa: S105 (Ollama's fixed sentinel token, not a secret)


def workspace_write_glob(workspace: Path | str) -> str:
    """The filesystem-root-anchored glob for the workspace (``//abs/ws/**``).

    Claude Code permission rules use gitignore-style globs; the leading ``//``
    anchors at the filesystem root (an *absolute* path), so ``Write(//ws/**)``
    matches writes under the resolved workspace and nowhere else.
    """
    resolved = str(Path(workspace).resolve()).lstrip("/")
    return f"//{resolved}/**"


def build_settings_profile(constraints: Constraints, *, os_confined: bool = True) -> dict[str, Any]:
    """Build the scoped Claude Code settings profile (R40, R43, Gate-4 fix).

    ``os_confined=True`` means the caller wraps ``claude`` in bwrap (Layer 2), so
    Claude Code's *own* Bash sandbox is disabled to avoid fragile nested user-
    namespaces — the outer bwrap already confines Bash-spawned processes. When
    ``False`` (bwrap unavailable), Claude Code's Bash sandbox is enabled as the
    only OS-ish confinement for Bash, alongside the permission rules.
    """
    ws_glob = workspace_write_glob(constraints.workspace)
    allow = list(_UNSCOPED_ALLOW) + [f"{tool}({ws_glob})" for tool in _SCOPED_WRITE_TOOLS]
    profile: dict[str, Any] = {
        "permissions": {
            # dontAsk: an unmatched path/tool is DENIED (acceptEdits would auto-
            # approve it — the Gate-4 hole). Workspace writes are matched by the
            # scoped allow globs; everything else falls through to a deny.
            "defaultMode": "dontAsk",
            "allow": allow,
            "deny": list(DENIED_TOOLS),
        },
        # We WANT the user-level council hooks to fire so nested subagents emit
        # agent.* telemetry stitched under the executor node (R42).
        "disableAllHooks": False,
    }
    if os_confined:
        # Outer bwrap is the boundary; disable CC's own Bash sandbox to avoid
        # nested-userns failures. Bash still runs inside the outer jail.
        profile["sandbox"] = {"enabled": False}
    else:
        # No outer jail — CC's Bash sandbox is the OS-ish confinement for Bash.
        profile["sandbox"] = {
            "enabled": True,
            "autoAllowBashIfSandboxed": True,
            "allowUnsandboxedCommands": False,
            "excludedCommands": [],
            "filesystem": {
                "allowWrite": [str(Path(constraints.workspace).resolve())],
                "allowRead": [str(Path(constraints.workspace).resolve())],
                "denyWrite": [],
            },
            "network": {
                "allowedDomains": [],
                "allowUnixSockets": [],
                "allowAllUnixSockets": False,
                "allowLocalBinding": constraints.allow_network,
                "httpProxyPort": None,
                "socksProxyPort": None,
            },
            "enableWeakerNestedSandbox": False,
        }
    return profile


def write_settings_profile(constraints: Constraints, *, os_confined: bool = True) -> Path:
    """Write the settings profile into ``<workspace>/.council/settings.json``.

    Returns the path to hand to ``claude --settings``.
    """
    council_dir = Path(constraints.workspace) / ".council"
    council_dir.mkdir(parents=True, exist_ok=True)
    path = council_dir / "settings.json"
    path.write_text(
        json.dumps(build_settings_profile(constraints, os_confined=os_confined), indent=2)
    )
    return path


# --- Layer 2: bwrap OS confinement (Gate-4 fix) --------------------------


def bwrap_usable() -> bool:
    """True iff ``bwrap`` exists AND an unprivileged jail actually starts here.

    A cheap probe (``bwrap … true``) — this fails inside some nested user-
    namespace sandboxes, which is exactly when we must degrade to
    ``permission-only`` rather than crash.
    """
    if shutil.which("bwrap") is None:
        return False
    try:
        rc = subprocess.run(
            ["bwrap", "--ro-bind", "/", "/", "--dev", "/dev", "--proc", "/proc", "true"],
            capture_output=True,
            timeout=15,
            check=False,
        )
        return rc.returncode == 0
    except Exception:
        return False


def build_bwrap_prefix(constraints: Constraints) -> list[str]:
    """The bwrap argv prefix that jails ``claude`` (Layer 2, the real boundary).

    Whole filesystem read-only, workspace read-write, ephemeral ``/tmp``, network
    namespace **shared** (localhost:11434 model calls must work), ``~/.claude``
    readable for auth (via the read-only root bind). A write outside the
    workspace then fails at the kernel with *Read-only file system*. Verified
    empirically: an in-jail workspace write succeeds; a ``/home/user`` write is
    blocked read-only.
    """
    ws = str(Path(constraints.workspace).resolve())
    return [
        "bwrap",
        "--ro-bind",
        "/",
        "/",
        "--dev-bind",
        "/dev",
        "/dev",
        "--proc",
        "/proc",
        "--tmpfs",
        "/tmp",  # noqa: S108 (bwrap tmpfs mount point, not a real temp-file path)
        "--bind",
        ws,
        ws,
        "--die-with-parent",
        "--chdir",
        ws,
        "--",
    ]


def build_scoped_env(
    constraints: Constraints,
    *,
    ollama_tag: str,
    base_env: dict[str, str] | None = None,
) -> dict[str, str]:
    """Build the subprocess env from an explicit whitelist (R40).

    The parent's full environment is deliberately NOT inherited: only the
    whitelisted keys, the ANTHROPIC_* transport vars, and (later, via
    :func:`secret_command_prefix`) the allowed secrets reach the child. A parent
    secret named e.g. ``OPENROUTER_API_KEY`` never leaks in unless it is in
    ``constraints.allowed_secrets``.
    """
    src = os.environ if base_env is None else base_env
    env: dict[str, str] = {}
    for key in _ENV_WHITELIST:
        val = src.get(key)
        if val is not None:
            env[key] = val
    # Direct Ollama Anthropic endpoint (design amendment 4). API key empty; auth
    # rides ANTHROPIC_AUTH_TOKEN. Model override is passed on argv (--model).
    env["ANTHROPIC_BASE_URL"] = OLLAMA_ANTHROPIC_BASE_URL
    env["ANTHROPIC_AUTH_TOKEN"] = OLLAMA_AUTH_TOKEN
    env["ANTHROPIC_API_KEY"] = ""
    # Belt-and-suspenders: the executor never messages (NG7).
    env["LAB_MESSAGING_DISABLED"] = "1"
    # Record the resolved tag for debuggability (not read by claude).
    env["COUNCIL_EXECUTOR_OLLAMA_TAG"] = ollama_tag
    return env


def secret_command_prefix(constraints: Constraints) -> list[str]:
    """The ``cs use`` prefix that injects only the allowed secrets (R40).

    Returns ``["cs", "use", <names...>, "--"]`` when secrets are granted, else
    an empty list. ``cs`` injects each secret into the child env (never argv),
    on top of the already-scoped :func:`build_scoped_env` dict.
    """
    if not constraints.allowed_secrets:
        return []
    return ["cs", "use", *constraints.allowed_secrets, "--"]


# --- violation detection (R43) -------------------------------------------

# Substrings in a stream-json tool_result that indicate the preventive sandbox
# blocked an action (a jail-escape / permission-denied attempt). Matched case-
# insensitively against the result text.
_BLOCKED_MARKERS: tuple[str, ...] = (
    "operation not permitted",
    "permission denied",
    "blocked by sandbox",
    "blocked-by-sandbox",
    "sandbox denied",
    "read-only file system",
    "not allowed by the sandbox",
    "sandbox violation",
    "network is unreachable",
    "network unreachable",
    "requires approval",
)


def is_blocked_tool_result(content: str, *, is_error: bool) -> bool:
    """True if a tool_result looks like a sandbox/permission block (R43).

    Only ``is_error`` results are considered (a successful result mentioning
    "permission" in prose is not a block). We match the known bwrap/permission
    error phrasings.
    """
    if not is_error:
        return False
    low = content.lower()
    return any(marker in low for marker in _BLOCKED_MARKERS)
