"""Unit tests for `lab.platform.dispatch`.

The programmatic dispatch surface must be at parity with the bash
``~/scripts/lab-dispatch``: ADR-039 containerization gate + labjobs lint +
experiment-persistence lint, each fail-closed. Tests verify:

- ENG-1: dispatch() refuses a sweep that passes labjobs but lacks ``ExpRun``.
- ENG-3: agent-surface detection catches aliased/renamed imports via AST.
- ENG-4: a lint that cannot run (broken interpreter) refuses, not allows.
- the existing labjobs / dispatch_bash / skip_lint behaviour still holds.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from lab.platform.dispatch import (
    LINT_SCRIPT,
    PERSIST_LINT,
    DispatchRefused,
    _detect_agent_surface,
    _detect_agent_surface_ast,
    _run_lint,
)

# A script that satisfies the labjobs gate (Job + bar + bar.update in a loop)
# but NOT the persistence gate (no ExpRun / record_cell) and is not an agent.
_LABJOBS_ONLY = (
    "from lab.platform.labjobs import Job\n"
    "job = Job('x')\n"
    "bar = job.bar(total=3)\n"
    "for i in range(3):\n"
    "    bar.update(1)\n"
)


def _write(tmp_path: Path, name: str, body: str) -> Path:
    p = tmp_path / name
    p.write_text(body, encoding="utf-8")
    return p


# ---------------------------------------------------------------------------
# _run_lint — real subprocess against the repo linters
# ---------------------------------------------------------------------------


def test_run_lint_passes_compliant_labjobs_script(tmp_path: Path) -> None:
    script = _write(tmp_path, "ok.py", _LABJOBS_ONLY)
    passed, _out = _run_lint(script, LINT_SCRIPT, "labjobs")
    assert passed is True


def test_run_lint_refuses_bad_script(tmp_path: Path) -> None:
    script = _write(tmp_path, "bad.py", "print('hello world')\n")
    passed, out = _run_lint(script, LINT_SCRIPT, "labjobs")
    assert passed is False
    assert "Job" in out or "labjobs" in out.lower()


def test_run_lint_fails_closed_on_broken_interpreter(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """ENG-4: an unrunnable lint interpreter must REFUSE, not wave through."""
    import lab.platform.dispatch as d

    monkeypatch.setattr(d, "PY", Path("/nonexistent/interpreter/python"))
    script = _write(tmp_path, "any.py", _LABJOBS_ONLY)
    with pytest.raises(DispatchRefused) as exc:
        d._run_lint(script, LINT_SCRIPT, "labjobs")
    assert "could not run" in str(exc.value)


# ---------------------------------------------------------------------------
# ENG-3 — AST agent-surface detection (alias/rename can't bypass ADR-039)
# ---------------------------------------------------------------------------


def test_ast_detects_aliased_agent_runtime_import() -> None:
    text = "from lab.platform import agent_runtime as rt\nrt.run_agent()\n"
    is_agent, reason = _detect_agent_surface_ast(text)
    assert is_agent is True
    assert reason


def test_ast_detects_aliased_dangerous_tool_import() -> None:
    text = "from lab.agent.tools import shell_exec as sh\n"
    is_agent, _ = _detect_agent_surface_ast(text)
    assert is_agent is True


def test_ast_detects_run_agent_call_without_literal_import() -> None:
    text = "import importlib\nrt = importlib.import_module('x')\nrun_agent(rt)\n"
    is_agent, _ = _detect_agent_surface_ast(text)
    assert is_agent is True


def test_ast_ignores_non_agent_script() -> None:
    is_agent, _ = _detect_agent_surface_ast("import os\nprint(os.getcwd())\n")
    assert is_agent is False


def test_detect_agent_surface_catches_alias_via_file(tmp_path: Path) -> None:
    """The public detector (lexical pre-filter + AST) catches the alias the
    substring check alone would miss — the exact ``lab.platform.agent_runtime``
    string is absent here."""
    script = _write(
        tmp_path,
        "alias_agent.py",
        "from lab.platform import agent_runtime as rt\n\n\ndef go():\n    rt.run_agent()\n",
    )
    assert "lab.platform.agent_runtime" not in script.read_text()
    is_agent, _ = _detect_agent_surface(script)
    assert is_agent is True


def test_dispatch_refuses_aliased_agent_without_spec(tmp_path: Path) -> None:
    """ENG-3 end to end: an aliased agent surface with no CONTAINER_SPEC is
    refused by the ADR-039 gate (fed by the AST detector)."""
    from lab.platform.dispatch import dispatch

    script = _write(
        tmp_path,
        "alias_agent.py",
        "from lab.platform import agent_runtime as rt\nrt.run_agent()\n",
    )
    with pytest.raises(DispatchRefused) as exc:
        dispatch(script)
    assert "ADR-039" in str(exc.value)


# ---------------------------------------------------------------------------
# ENG-1 — persistence gate is enforced by dispatch(), not just labjobs
# ---------------------------------------------------------------------------


def test_dispatch_refuses_sweep_missing_exprun(tmp_path: Path) -> None:
    """A script that passes the labjobs gate but lacks ExpRun must be refused
    by the persistence gate — the INVARIANT dispatch() previously skipped."""
    from lab.platform.dispatch import dispatch

    script = _write(tmp_path, "sweep.py", _LABJOBS_ONLY)
    # labjobs gate passes on this script; persistence gate must refuse it.
    lj_passed, _ = _run_lint(script, LINT_SCRIPT, "labjobs")
    assert lj_passed is True
    p_passed, _ = _run_lint(script, PERSIST_LINT, "persistence")
    assert p_passed is False
    with pytest.raises(DispatchRefused) as exc:
        dispatch(script)
    assert "persistence" in str(exc.value)


def test_dispatch_persistence_exempt_marker_allows(tmp_path: Path) -> None:
    """An analyzer carrying # EXP_PERSISTENCE_EXEMPT passes the persistence gate
    (the lint honors it internally) — it then proceeds past the gates."""
    from lab.platform.dispatch import dispatch

    body = "# EXP_PERSISTENCE_EXEMPT: sub-second analyzer\n" + _LABJOBS_ONLY
    script = _write(tmp_path, "analyzer.py", body)
    p_passed, _ = _run_lint(script, PERSIST_LINT, "persistence")
    assert p_passed is True
    try:
        dispatch(script)
    except DispatchRefused:
        pytest.fail("exempt analyzer should pass both gates")
    except Exception:
        # pueue not available in the test env — past the gates, which is the point.
        pass


# ---------------------------------------------------------------------------
# Existing behaviour — bad script / missing file / bash / skip_lint
# ---------------------------------------------------------------------------


def test_dispatch_refused_on_bad_script(tmp_path: Path) -> None:
    from lab.platform.dispatch import dispatch

    script = _write(tmp_path, "bad.py", "print('nothing useful')\n")
    with pytest.raises(DispatchRefused):
        dispatch(script)


def test_dispatch_refused_on_missing_file() -> None:
    from lab.platform.dispatch import dispatch

    with pytest.raises(FileNotFoundError):
        dispatch("/nonexistent/path/script.py")


def test_dispatch_bash_refused_without_labjobs_registration(tmp_path: Path) -> None:
    from lab.platform.dispatch import dispatch_bash

    script = _write(tmp_path, "noinit.sh", "#!/usr/bin/env bash\necho 'plain bash'\n")
    with pytest.raises(DispatchRefused) as exc_info:
        dispatch_bash(script)
    msg = str(exc_info.value).lower()
    assert "lj_submit" in msg or "exemption marker" in msg


def test_dispatch_bash_accepts_v2_lj_submit(tmp_path: Path) -> None:
    """The v2 bash API must not be refused (ADR-077).

    The gate greenlit only the DEPRECATED `js_job_start` alias, so a script
    written exactly as the runbook and the wire-labjobs skill teach was refused
    — docs and gate disagreeing. Regression guard for that.
    """
    from lab.platform.dispatch import dispatch_bash

    script = _write(
        tmp_path,
        "v2.sh",
        '#!/usr/bin/env bash\nsource ~/scripts/labjobs.sh\nlj_submit --title "x" --kind adhoc\n',
    )
    try:
        dispatch_bash(script)
    except DispatchRefused:
        pytest.fail("dispatch_bash refused the v2 lj_submit form")
    except Exception:
        pass  # pueue/registration failures are irrelevant to the gate under test


def test_dispatch_bash_accepts_exempt_marker(tmp_path: Path) -> None:
    from lab.platform.dispatch import dispatch_bash

    script = _write(
        tmp_path, "exempt.sh", "#!/usr/bin/env bash\n# LABJOBS_EXEMPT: vendored\necho hi\n"
    )
    try:
        dispatch_bash(script)
    except DispatchRefused:
        pytest.fail("dispatch_bash refused a script with LABJOBS_EXEMPT")
    except Exception:
        pass


def test_dispatch_skip_lint_bypasses_gate(tmp_path: Path) -> None:
    from lab.platform.dispatch import dispatch

    script = _write(tmp_path, "bad.py", "print('would normally fail lint')\n")
    try:
        dispatch(script, skip_lint=True)
    except DispatchRefused:
        pytest.fail("skip_lint should bypass the lint gate")
    except Exception:
        pass


# ---------------------------------------------------------------------------
# Test-debris isolation — dispatches route into an isolated pueue group
# ---------------------------------------------------------------------------


def test_dispatch_routes_to_isolated_group(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The autouse conftest fixture sets LAB_DISPATCH_PUEUE_GROUP=test so
    test-fixture pueue tasks never pollute the default group's failure counts.
    Capture the pueue argv to prove ``--group test`` is injected (no real
    daemon needed)."""
    import lab.platform.dispatch as d

    captured: dict[str, list[str]] = {}

    class _Res:
        returncode = 0
        stdout = "42"
        stderr = ""

    def fake_run(cmd: list[str], *a: object, **k: object) -> _Res:
        captured["cmd"] = cmd
        return _Res()

    monkeypatch.setattr(d.subprocess, "run", fake_run)
    script = _write(tmp_path, "ok.py", "print('would normally fail lint')\n")
    task_id = d.dispatch(script, skip_lint=True)
    assert task_id == 42
    cmd = captured["cmd"]
    assert "--group" in cmd
    assert cmd[cmd.index("--group") + 1] == "test"


def test_pueue_group_args_empty_in_production(monkeypatch: pytest.MonkeyPatch) -> None:
    """With the env var unset (production default), no ``--group`` is added —
    dispatches land in the default group as before."""
    import lab.platform.dispatch as d

    monkeypatch.delenv(d._PUEUE_GROUP_ENV, raising=False)
    assert d._pueue_group_args() == []


# ---------------------------------------------------------------------------
# labjobs v2 registration chokepoint (ADR-077 §6)
# ---------------------------------------------------------------------------


def test_labjob_kind_heuristic() -> None:
    """exp*.py → experiment; anything else → adhoc; override wins."""
    from lab.platform.dispatch import _labjob_kind_for

    assert _labjob_kind_for(Path("exp099_fault_sweep.py"), None) == "experiment"
    assert _labjob_kind_for(Path("analyze_results.py"), None) == "adhoc"
    assert _labjob_kind_for(Path("run.sh"), None) == "adhoc"
    assert _labjob_kind_for(Path("exp099_fault_sweep.py"), "pipeline") == "pipeline"


def test_dispatch_injects_labjobs_job_id_and_registers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """dispatch() injects ``env LABJOBS_JOB_ID=<id>`` into the pueue task's env
    wrapper and forwards the card fields + resolved task id to registration."""
    import lab.platform.dispatch as d

    captured: dict[str, list[str]] = {}
    reg: dict[str, object] = {}

    class _Res:
        returncode = 0
        stdout = "7"
        stderr = ""

    def fake_run(cmd: list[str], *a: object, **k: object) -> _Res:
        captured["cmd"] = cmd
        return _Res()

    def fake_register(**kw: object) -> None:
        reg.update(kw)

    monkeypatch.setattr(d.subprocess, "run", fake_run)
    monkeypatch.setattr(d, "_register_labjob", fake_register)

    script = _write(tmp_path, "exp099_x.py", "print('x')\n")
    tid = d.dispatch(script, skip_lint=True, title="My Sweep", est_seconds=120)
    assert tid == 7

    cmd = captured["cmd"]
    assert "env" in cmd
    env_tokens = [c for c in cmd if str(c).startswith("LABJOBS_JOB_ID=")]
    assert len(env_tokens) == 1
    injected_id = env_tokens[0].split("=", 1)[1]
    assert injected_id  # a real ULID

    assert reg["task_id"] == 7
    assert reg["job_id"] == injected_id
    assert reg["title"] == "My Sweep"
    assert reg["est_seconds"] == 120
    # kind not overridden at the call site — resolved inside _register_labjob.
    assert reg["kind"] is None


def test_register_labjob_calls_store_with_card(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """_register_labjob writes the queued row via _store.submit_job with the
    kind heuristic + links.pueue_task, and is fully mocked off PG/Valkey."""
    import lab.platform.dispatch as d
    from lab.platform.labjobs import _live as live_mod
    from lab.platform.labjobs import _store

    monkeypatch.delenv(d._LABJOBS_SUPPRESS_ENV, raising=False)  # enable registration
    monkeypatch.setattr(d, "_resolve_issuer", lambda: ("nova-otter", "sid-123"))

    calls: dict[str, dict[str, object]] = {}

    def fake_submit(**kw: object) -> None:
        calls["submit"] = kw

    monkeypatch.setattr(_store, "submit_job", fake_submit)
    monkeypatch.setattr(_store, "append_event", lambda *a, **k: None)

    class _FakeLive:
        def sadd(self, *a: object, **k: object) -> None: ...
        def hset(self, *a: object, **k: object) -> None: ...
        def publish(self, *a: object, **k: object) -> None: ...

    monkeypatch.setattr(live_mod, "Live", _FakeLive)

    d._register_labjob(
        script_path=Path("scripts/exp099_x.py"),
        task_id=9,
        job_id="J1",
        title=None,
        kind=None,
        description="a sweep",
        est_seconds=None,
        callback=None,
    )

    submit = calls["submit"]
    assert submit["job_id"] == "J1"
    assert submit["kind"] == "experiment"
    assert submit["title"] == "exp099_x.py"
    assert submit["status"] == "queued"
    assert submit["links"] == {"pueue_task": 9}
    assert submit["issuer"] == "nova-otter"
    assert submit["issuer_session"] == "sid-123"


def test_register_labjob_suppressed_in_test_env(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The autouse conftest sets the suppress env; registration is a no-op then
    (fixture dispatches never touch the real labjob table)."""
    import lab.platform.dispatch as d
    from lab.platform.labjobs import _store

    monkeypatch.setenv(d._LABJOBS_SUPPRESS_ENV, "1")
    called = {"n": 0}

    def fake_submit(**kw: object) -> None:
        called["n"] += 1

    monkeypatch.setattr(_store, "submit_job", fake_submit)
    d._register_labjob(
        script_path=Path("scripts/exp099_x.py"),
        task_id=1,
        job_id="J",
        title=None,
        kind=None,
        description=None,
        est_seconds=None,
        callback=None,
    )
    assert called["n"] == 0


def test_register_labjob_failsoft_on_store_error(monkeypatch: pytest.MonkeyPatch) -> None:
    """A PG/Valkey error during registration must be swallowed — dispatch cannot
    fail because the registry is down."""
    import lab.platform.dispatch as d
    from lab.platform.labjobs import _store

    monkeypatch.delenv(d._LABJOBS_SUPPRESS_ENV, raising=False)
    monkeypatch.setattr(d, "_resolve_issuer", lambda: (None, None))

    def boom(**kw: object) -> None:
        raise RuntimeError("Postgres unavailable")

    monkeypatch.setattr(_store, "submit_job", boom)
    # Must not raise.
    d._register_labjob(
        script_path=Path("scripts/exp099_x.py"),
        task_id=3,
        job_id="J",
        title=None,
        kind=None,
        description=None,
        est_seconds=None,
        callback=None,
    )
