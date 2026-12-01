"""Programmatic dispatch — lab-dispatch equivalent in Python.

A Python-side dispatch surface that scripts can call to queue follow-up
work without shelling out. Wraps ``pueue add`` with the same gate battery
as ``~/scripts/lab-dispatch`` so the discipline is enforced regardless of
where the dispatch originates. At parity with the bash wrapper, that battery
is:

- the ADR-039 containerization gate (agent surfaces MUST declare a spec);
- the labjobs visibility lint (``scripts/lint_labjobs_usage.py``);
- the experiment-persistence lint (``scripts/lint_exp_persistence.py``) — a
  sweep without ``ExpRun`` loses every cell on crash. The bash wrapper has
  always run this second lint; ``dispatch()`` did NOT until the 2026-07
  audit (ENG-1), so the "MUST use ExpRun" INVARIANT was silently unenforced
  on this programmatic surface.

Common pattern: an analyzer script processes a sweep's output, decides
a follow-up sweep is warranted, and queues it via
``dispatch(script_path, args=...)``. The follow-up is registered as a
single durable labjob (ADR-077 v2) at enqueue time — status ``queued``,
``links.pueue_task`` set — and the child process adopts it via the
injected ``LABJOBS_JOB_ID`` env var, so one card tracks the work from
queue to completion (the v1 pueue-mirror sidecar that minted a second
card is retired; ``labjobsd`` joins pueue state onto the registered job).
The follow-up is also held to the same persistence gate as any
hand-dispatched sweep.

Two surfaces:

- :func:`dispatch` — programmatic, returns the pueue task id.
- :func:`dispatch_bash` — for bash wrapper scripts (same gating).

Both honor the per-gate exempt markers (``LABJOBS_EXEMPT`` /
``EXP_PERSISTENCE_EXEMPT`` / ``LAB_GATES: exempt=...``) and run the same
lints as the bash ``lab-dispatch``. Both accept optional keyword-only card
fields (``title`` / ``kind`` / ``description`` / ``est_seconds`` /
``callback``) forwarded to the labjob registration; all default so every
existing caller keeps working. Registration is fail-soft — a down
Postgres/Valkey never breaks a dispatch.
"""

from __future__ import annotations

import ast
import logging
import os
import socket
import subprocess
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from lab.platform.labjobs._callbacks import CallbackSpec

logger = logging.getLogger(__name__)

from lab.core.settings import get_settings  # noqa: E402

REPO_ROOT = get_settings().code_root
LINT_SCRIPT = REPO_ROOT / "scripts" / "lint_labjobs_usage.py"
PERSIST_LINT = REPO_ROOT / "scripts" / "lint_exp_persistence.py"
PY = REPO_ROOT / ".venv" / "bin" / "python"
PUEUE = "pueue"

#: Env var routing every dispatch into a non-default pueue group. Unset in
#: production (dispatches land in the default group); the pytest suite sets it
#: to an isolated ``test`` group so test-fixture tasks — which fail by design
#: (trivial/missing scripts) — never pollute the default group's failure counts
#: that the sentinel + canary read. See ``tests/unit/platform/conftest.py``.
_PUEUE_GROUP_ENV = "LAB_DISPATCH_PUEUE_GROUP"

#: Test-only isolation switch (mirrors :data:`_PUEUE_GROUP_ENV`). When set — the
#: platform unit suite's autouse fixture sets it — the labjobs v2 registration in
#: :func:`dispatch` / :func:`dispatch_bash` is skipped so fixture dispatches (which
#: shell to the real pueue on this box) never write rows into the real ``labjob``
#: table. NEVER set in production: registration is always-on there.
_LABJOBS_SUPPRESS_ENV = "LAB_DISPATCH_SUPPRESS_LABJOBS"


def _pueue_group_args() -> list[str]:
    """``["--group", <g>]`` when :data:`_PUEUE_GROUP_ENV` is set, else ``[]``."""
    group = os.environ.get(_PUEUE_GROUP_ENV, "").strip()
    return ["--group", group] if group else []


class DispatchRefused(RuntimeError):
    """Raised when the labjobs lint refuses a script."""


# ── labjobs v2 registration (ADR-077 §6 chokepoint) ───────────────────────────
def _mint_job_id() -> str | None:
    """Mint a fresh labjob id (stdlib ULID). Fail-soft → ``None``."""
    try:
        from lab.platform.labjobs import _protocol as P

        return P.new_job_id()
    except Exception as exc:  # pragma: no cover — minting is pure stdlib
        logger.debug("labjobs: could not mint job id (%s)", exc)
        return None


def _labjob_kind_for(script_path: Path, override: str | None) -> str:
    """Kind heuristic: ``exp*.py`` → ``experiment``, else ``adhoc`` (overridable)."""
    if override:
        return override
    name = script_path.name
    if name.startswith("exp") and name.endswith(".py"):
        return "experiment"
    return "adhoc"


def _resolve_issuer() -> tuple[str | None, str | None]:
    """Resolve ``(issuer, issuer_session)`` from the dispatching session.

    Prefers ``$CREW_SELF_NAME``; else a cheap ``SELECT name FROM crew_session``
    keyed on ``$CLAUDE_CODE_SESSION_ID``; else a ``session:<id8>`` stand-in. Every
    branch is fail-soft — issuer resolution must never break a dispatch.
    """
    sid = os.environ.get("CLAUDE_CODE_SESSION_ID")
    if not sid:
        return None, None
    name = os.environ.get("CREW_SELF_NAME")
    if name:
        return name, sid
    try:
        from lab.core.pg_pool import pg_connection

        with pg_connection() as conn:
            row = conn.execute(
                "SELECT name FROM crew_session WHERE session_id = %s", (sid,)
            ).fetchone()
        if row and row[0]:
            return str(row[0]), sid
    except Exception as exc:
        logger.debug("labjobs: crew-name lookup skipped (%s)", exc)
    return f"session:{sid[:8]}", sid


def _register_labjob(
    *,
    script_path: Path,
    task_id: int,
    job_id: str,
    title: str | None,
    kind: str | None,
    description: str | None,
    est_seconds: int | None,
    callback: CallbackSpec | list[CallbackSpec] | None,
) -> None:
    """Register the dispatched work as a durable labjob (status ``queued``).

    Fail-soft: any store error (PG/Valkey down) is swallowed with a debug log so
    the dispatch still succeeds. The child process adopts this job via the
    injected ``LABJOBS_JOB_ID`` and drives it ``queued → running → terminal``.
    """
    if os.environ.get(_LABJOBS_SUPPRESS_ENV):
        return
    try:
        from lab.platform.labjobs import _callbacks, _protocol, _store
        from lab.platform.labjobs._live import Live

        issuer, issuer_session = _resolve_issuer()
        resolved_kind = _labjob_kind_for(script_path, kind)
        resolved_title = (title or script_path.name)[:80]
        cb = _callbacks.normalize(callback) if callback is not None else None
        links: dict[str, Any] = {"pueue_task": task_id}
        # ADR-077 §2 wants a description for kind != adhoc. Dispatch knows enough
        # to write a factual one; an unregistered/description-less job is worse
        # than a terse card. Callers pass `description=` for a better one.
        resolved_description = description or (
            None
            if resolved_kind == "adhoc"
            else f"Dispatched via lab.platform.dispatch: {script_path.name} "
            f"(pueue task {task_id}). No description supplied by the caller."
        )

        _store.submit_job(
            job_id=job_id,
            title=resolved_title,
            kind=resolved_kind,
            description=resolved_description,
            issuer=issuer,
            issuer_session=issuer_session,
            host=socket.gethostname(),
            status=_protocol.STATUS_QUEUED,
            links=links,
            est_seconds=est_seconds,
            callback=cb,
        )
        card = {
            "title": resolved_title,
            "kind": resolved_kind,
            "description": description,
            "issuer": issuer,
            "links": links,
            "est_seconds": est_seconds,
        }
        _store.append_event(job_id, _protocol.EVT_JOB_START, card)

        # Best-effort live card so the board shows the queued job immediately.
        live = Live()
        live.sadd(_protocol.KEY_JOBS_SET, job_id)
        live.hset(
            _protocol.KEY_JOB_HASH.format(job_id=job_id),
            {
                "label": resolved_title,
                "title": resolved_title,
                "kind": resolved_kind,
                "descr": description or "",
                "issuer": issuer or "",
                "status": _protocol.STATUS_QUEUED,
                "link_pueue_task": task_id,
            },
            ttl=_protocol.JOB_TTL_SECONDS,
        )
        live.publish(
            _protocol.CHANNEL_EVENTS,
            {
                "type": _protocol.EVT_JOB_START,
                "job_id": job_id,
                "label": resolved_title,
                "title": resolved_title,
                "kind": resolved_kind,
                "issuer": issuer,
                "links": links,
                "status": _protocol.STATUS_QUEUED,
            },
        )
    except Exception as exc:
        logger.debug("labjobs: registration skipped for task %s (fail-soft): %s", task_id, exc)


# ADR-039: agents MUST always be containerized. The dispatch gate
# refuses any script that wires tools to a model (via run_agent or by
# importing tool MCP servers that exec arbitrary code) unless the
# script declares a `# CONTAINER_SPEC: conf/agents/<spec>.yaml` marker
# AND the spec file exists.
_AGENT_RUNTIME_IMPORT = "lab.platform.agent_runtime"
_RUN_AGENT_CALL = "run_agent("
_DANGEROUS_TOOLS = (
    "lab.agent.tools.shell_exec",
    "lab.agent.tools.python_eval",
    "lab.agent.tools.fs_write",
)
_CONTAINER_SPEC_MARKER = "# CONTAINER_SPEC:"


def _detect_agent_surface_ast(text: str) -> tuple[bool, str]:
    """AST-based agent-surface detection (ENG-3).

    The lexical substring check (:func:`_detect_agent_surface`) is fast but
    defeated by simple indirection — an aliased import
    (``from lab.platform import agent_runtime as rt``), a renamed tool import
    (``from lab.agent.tools import shell_exec as sh``), or a ``run_agent``
    reference reached via a non-literal spelling — because none of those
    contain the exact substrings. This walks the parse tree so a rename/alias
    can't bypass the ADR-039 gate.

    Returns (is_agent, reason). On a syntax error we return ``(False, "")``:
    the file can't run as-is, and the caller's other gates / the runtime
    ``_enforce_containerization`` backstop still apply.
    """
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return False, ""
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                name = alias.name
                if name.startswith(_AGENT_RUNTIME_IMPORT):
                    return True, f"imports {name} (AST)"
                for tool in _DANGEROUS_TOOLS:
                    if name.startswith(tool):
                        return True, f"imports {name} (arbitrary-exec tool, AST)"
        elif isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            # Reconstruct each imported symbol's fully-qualified dotted path so
            # `from lab.platform import agent_runtime` and
            # `from lab.platform.agent_runtime import run_agent` both resolve.
            candidates = [mod, *(f"{mod}.{a.name}" if mod else a.name for a in node.names)]
            for cand in candidates:
                if cand.startswith(_AGENT_RUNTIME_IMPORT):
                    return True, f"imports {cand} (AST)"
                for tool in _DANGEROUS_TOOLS:
                    if cand.startswith(tool):
                        return True, f"imports {cand} (arbitrary-exec tool, AST)"
        elif isinstance(node, ast.Call):
            func = node.func
            if isinstance(func, ast.Name) and func.id == "run_agent":
                return True, "calls run_agent(...) (AST)"
            if isinstance(func, ast.Attribute) and func.attr == "run_agent":
                return True, "calls .run_agent(...) (AST)"
    return False, ""


def _detect_agent_surface(script_path: Path) -> tuple[bool, str]:
    """Detect whether the script wires tools to a model.

    Returns (is_agent, reason). ``is_agent=True`` means ADR-039 applies:
    the script must declare a container spec or dispatch is refused.

    Two layers (ENG-3): a fast lexical substring pre-filter for the common
    direct spellings, then an AST pass (:func:`_detect_agent_surface_ast`)
    that catches aliased/renamed imports the substring check misses.
    """
    try:
        text = script_path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return False, ""
    if _RUN_AGENT_CALL in text:
        return True, f"calls {_RUN_AGENT_CALL.rstrip('(')} (lab.platform.agent_runtime)"
    if _AGENT_RUNTIME_IMPORT in text:
        return True, f"imports {_AGENT_RUNTIME_IMPORT}"
    for tool in _DANGEROUS_TOOLS:
        if tool in text:
            return True, f"imports {tool} (arbitrary-exec tool)"
    return _detect_agent_surface_ast(text)


def _check_container_spec(script_path: Path) -> tuple[bool, str]:
    """Return (declared, spec_path_or_reason).

    ``declared=True`` only when:
    1. The script has a ``# CONTAINER_SPEC: <path>`` marker
    2. The referenced file exists
    """
    try:
        text = script_path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return False, "could not read script"
    for line in text.splitlines():
        if _CONTAINER_SPEC_MARKER in line:
            spec_str = line.split(_CONTAINER_SPEC_MARKER, 1)[1].strip()
            spec_path = REPO_ROOT / spec_str
            if not spec_path.exists():
                return False, f"declared {spec_str} but file does not exist"
            return True, spec_str
    return False, "no '# CONTAINER_SPEC: <path>' marker"


def _adr_039_gate(script_path: Path) -> None:
    """Enforce ADR-039: any script that wires tools to a model must
    declare a container spec. Raises DispatchRefused otherwise."""
    is_agent, reason = _detect_agent_surface(script_path)
    if not is_agent:
        return
    declared, detail = _check_container_spec(script_path)
    if not declared:
        raise DispatchRefused(
            f"ADR-039 violation: {script_path}\n"
            f"  Agent surface detected: {reason}\n"
            f"  Container spec: {detail}\n"
            "  Per ADR-039 (agents MUST always be containerized), the script must\n"
            "  declare '# CONTAINER_SPEC: conf/agents/<spec>.yaml' and the file\n"
            "  must exist. No exceptions. See docs/adr/ADR-039-*.md."
        )


def _run_lint(script_path: Path, lint_script: Path, gate: str) -> tuple[bool, str]:
    """Run one gate lint subprocess against ``script_path``.

    Returns (passed, combined_output). ``passed`` is True ONLY when the lint
    process actually ran and exited 0.

    FAILS CLOSED (ENG-4): if the lint can't be executed at all — the venv
    interpreter is missing/unrunnable, the launch fails, or the 30s timeout
    trips — this raises :class:`DispatchRefused` instead of returning True.
    The prior implementation swallowed every exception and returned
    ``(True, ...)`` ("allowing dispatch"), so an environmental hiccup (the box
    has repeatedly hit ``.venv`` perm/interp breakage) silently disabled the
    gate and dispatched the script unchecked. A gate that cannot prove PASS
    must refuse, not wave through.
    """
    try:
        result = subprocess.run(
            [str(PY), str(lint_script), str(script_path)],
            check=False,
            capture_output=True,
            text=True,
            timeout=30,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise DispatchRefused(
            f"{gate} lint could not run for {script_path} ({exc!r}). Refusing "
            "dispatch (fail-closed): a broken lint environment must not silently "
            "disable the gate. Fix the lint interpreter "
            f"({PY}) or pass skip_lint=True to bypass explicitly (audited)."
        ) from exc
    output = (result.stderr or "") + (result.stdout or "")
    return result.returncode == 0, output


def dispatch(
    script: str | Path,
    *,
    args: list[str] | None = None,
    skip_lint: bool = False,
    label: str | None = None,
    title: str | None = None,
    kind: str | None = None,
    description: str | None = None,
    est_seconds: int | None = None,
    callback: CallbackSpec | list[CallbackSpec] | None = None,
) -> int:
    """Queue ``script`` via pueue with the labjobs lint gate.

    Returns the pueue task id. Raises :class:`DispatchRefused` if the
    lint fails and ``skip_lint`` is False and the script does not have
    the ``# LABJOBS_EXEMPT`` marker.

    ``args`` are passed to the script as positional argv. ``label`` is a
    short human-readable label for the pueue task.

    The dispatched work is registered as a durable labjob (ADR-077 v2) at
    enqueue time and ``LABJOBS_JOB_ID`` is injected into the pueue task's env so
    the child adopts it. The card fields default from the script (kind heuristic
    ``exp*.py`` → ``experiment``; title from ``label``/filename) and can be
    overridden via the keyword-only ``title`` / ``kind`` / ``description`` /
    ``est_seconds`` / ``callback`` args. Registration is fail-soft — a down
    Postgres/Valkey never breaks the dispatch.
    """
    script_path = Path(script).resolve()
    if not script_path.exists():
        raise FileNotFoundError(f"dispatch: script not found: {script_path}")

    # ADR-039 gate is NOT skippable — runs even when skip_lint=True.
    _adr_039_gate(script_path)

    if not skip_lint:
        # Run BOTH the labjobs and experiment-persistence gates, at parity with
        # ~/scripts/lab-dispatch (ENG-1: dispatch() previously ran only the
        # labjobs lint, so the ExpRun INVARIANT was unenforced here). Each lint
        # honors its own per-gate exempt markers internally
        # (LABJOBS_EXEMPT / EXP_PERSISTENCE_EXEMPT / LAB_GATES: exempt=...), so a
        # marked analyzer still passes. _run_lint fails closed on a broken lint
        # environment (ENG-4).
        for lint_script, gate in ((LINT_SCRIPT, "labjobs"), (PERSIST_LINT, "persistence")):
            passed, lint_out = _run_lint(script_path, lint_script, gate)
            if not passed:
                raise DispatchRefused(f"{gate} lint refused dispatch of {script_path}:\n{lint_out}")

    pueue_cmd = [PUEUE, "add", "--print-task-id", *_pueue_group_args()]
    if label:
        pueue_cmd += ["--label", label]

    is_agent, _reason = _detect_agent_surface(script_path)
    if is_agent and str(script_path).endswith(".py"):
        # ADR-039: route the agent script THROUGH the container, at parity with
        # the bash `lab-dispatch` wrapper. Before the 2026-07-09 audit this path
        # ran the script bare after passing the gate — the gate said "must be
        # containerized" but dispatch() never containerized it. The gate above
        # already guaranteed a valid CONTAINER_SPEC, so declared is True here.
        _declared, spec_str = _check_container_spec(script_path)
        runner = REPO_ROOT / "scripts" / "lab_container_run.py"
        cmd = [str(PY), str(runner), "--spec", spec_str, "--script", str(script_path)]
        env_file = REPO_ROOT / ".env"
        if env_file.exists():
            cmd += ["--env-from-file", str(env_file)]
        cmd += ["--", *(args or [])]
    elif str(script_path).endswith(".py"):
        cmd = [str(PY), str(script_path)] + (args or [])
    else:
        cmd = [str(script_path)] + (args or [])

    # Inject LABJOBS_JOB_ID into the task's env wrapper so the child process
    # adopts the job the dispatch is about to register (one card, queue→done).
    job_id = _mint_job_id()
    if job_id is not None:
        cmd = ["env", f"LABJOBS_JOB_ID={job_id}", *cmd]
    pueue_cmd += cmd

    result = subprocess.run(pueue_cmd, check=False, capture_output=True, text=True, timeout=30)
    if result.returncode != 0:
        raise RuntimeError(f"pueue add failed (rc={result.returncode}): {result.stderr.strip()}")
    out = result.stdout.strip()
    try:
        task_id = int(out.splitlines()[-1])
    except (ValueError, IndexError) as exc:
        raise RuntimeError(f"pueue add returned unparseable id: {out!r}") from exc

    if job_id is not None:
        _register_labjob(
            script_path=script_path,
            task_id=task_id,
            job_id=job_id,
            title=title or label,
            kind=kind,
            description=description,
            est_seconds=est_seconds,
            callback=callback,
        )
    return task_id


def dispatch_bash(
    script: str | Path,
    *,
    skip_lint: bool = False,
    label: str | None = None,
    title: str | None = None,
    kind: str | None = None,
    description: str | None = None,
    est_seconds: int | None = None,
    callback: CallbackSpec | list[CallbackSpec] | None = None,
) -> int:
    """Bash equivalent of :func:`dispatch`. The script gets greenlit if it calls
    ``lj_submit`` (the v2 bash labjobs API) — or its deprecated ``js_job_start``
    alias — or carries an exemption marker; otherwise refused (matches
    lab-dispatch --bash mode).

    As with :func:`dispatch`, the work is registered as a durable labjob and
    ``LABJOBS_JOB_ID`` is injected so a v2 bash client (``lj_*``) adopts it. The
    same keyword-only card overrides apply; registration is fail-soft."""
    script_path = Path(script).resolve()
    if not script_path.exists():
        raise FileNotFoundError(f"dispatch_bash: script not found: {script_path}")

    # ADR-039 gate also applies to bash dispatches — a bash wrapper that
    # then invokes a python agent script is still an agent dispatch.
    _adr_039_gate(script_path)

    if not skip_lint:
        text = script_path.read_text(encoding="utf-8", errors="ignore")
        # ADR-077: `lj_submit` is the v2 entry point; `js_job_start` is a
        # deprecated alias kept for the migration window. Accepting only the
        # alias refused scripts written exactly as the runbook/skill teach.
        exempt = "LABJOBS_EXEMPT" in text or "LAB_GATES:" in text
        if not exempt and "lj_submit" not in text and "js_job_start" not in text:
            raise DispatchRefused(
                f"bash script {script_path} lacks an 'lj_submit' call and an "
                "exemption marker. Add `source ~/scripts/labjobs.sh; "
                'lj_submit --title "<title>" --kind <kind>; '
                "lj_install_default_traps` or set --skip-lint."
            )

    pueue_cmd = [PUEUE, "add", "--print-task-id", *_pueue_group_args()]
    if label:
        pueue_cmd += ["--label", label]
    job_id = _mint_job_id()
    if job_id is not None:
        pueue_cmd += ["env", f"LABJOBS_JOB_ID={job_id}", str(script_path)]
    else:
        pueue_cmd.append(str(script_path))

    result = subprocess.run(pueue_cmd, check=False, capture_output=True, text=True, timeout=30)
    if result.returncode != 0:
        raise RuntimeError(f"pueue add failed (rc={result.returncode}): {result.stderr.strip()}")
    out = result.stdout.strip()
    try:
        task_id = int(out.splitlines()[-1])
    except (ValueError, IndexError) as exc:
        raise RuntimeError(f"pueue add returned unparseable id: {out!r}") from exc

    if job_id is not None:
        _register_labjob(
            script_path=script_path,
            task_id=task_id,
            job_id=job_id,
            title=title or label,
            kind=kind,
            description=description,
            est_seconds=est_seconds,
            callback=callback,
        )
    return task_id


def main(argv: list[str] | None = None) -> int:
    """CLI shim — `python -m lab.platform.dispatch <script> [args...]`."""
    argv = argv if argv is not None else sys.argv[1:]
    if not argv or argv[0] in ("-h", "--help"):
        print("Usage: python -m lab.platform.dispatch <script> [args...]")
        return 2
    try:
        task_id = dispatch(argv[0], args=argv[1:])
    except (DispatchRefused, FileNotFoundError, RuntimeError) as exc:
        print(f"dispatch refused: {exc}", file=sys.stderr)
        return 1
    print(task_id)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
