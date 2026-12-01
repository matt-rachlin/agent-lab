"""Fleet kill switch — enumeration, real escalation, idempotency, audit, CLI.

Everything runs offline. The Heddle store is a :class:`~lab.heddle.runs.worker.ListSink`
(the same protocol the Postgres ``EventStore`` satisfies); labjobs, the container
killer, the pid signal, and the command bus are recording fakes. What is therefore
NOT exercised here is a live ``podman`` process or a real kernel ``SIGKILL`` — those
are the two thin injected seams. Their *construction* is asserted directly
(:func:`~lab.heddle.runs.killswitch.podman_kill_command`, the recorded container name
+ SIGKILL signal number), and :class:`SubprocessContainerKiller` is a documented
``subprocess.run`` wrapper, so the enumerate → escalate → reconcile → audit
orchestration is covered end-to-end on the real code path.

Load-bearing proofs:

- **fleet kill terminates every live target**: three live runs (one with a
  container, one with a local pid, one linked to a labjobs job that carries the
  container) are all reached by the forceful layer AND flipped to ``errored`` in the
  log, with who/when/why recorded.
- **the container gotcha**: a run marked terminal in the log but whose orphan
  container is still live is STILL ``podman kill``-ed — the log-append is idempotent,
  the container kill is not skipped.
- **idempotent re-fire**: a second trigger appends no new terminal fact and errors on
  nothing.
- **audit**: the reconciling ``RunErrored`` carries ``kill_switch``/``actor``/
  ``reason``/``at``, and labjobs terminate is called with the same reason/actor.
"""

from __future__ import annotations

import signal

import pytest
from lab.heddle.runs.bus import Bus
from lab.heddle.runs.commands import CommandKind, drain_commands
from lab.heddle.runs.events import Event, EventType
from lab.heddle.runs.killswitch import (
    KillReport,
    KillSwitch,
    KillTarget,
    LabjobRun,
    podman_kill_command,
    register,
)
from lab.heddle.runs.store import RunStatus, project
from lab.heddle.runs.worker import ListSink
from typer.testing import CliRunner

# --------------------------------------------------------------------------- #
# Recording fakes for the injected seams
# --------------------------------------------------------------------------- #


class FakeContainerKiller:
    """Records every ``podman kill`` and reports success (or a preset failure)."""

    def __init__(self, *, fail: set[str] | None = None) -> None:
        self.killed: list[tuple[str, str]] = []
        self.fail = fail or set()

    def kill(self, container: str, *, signal_name: str = "KILL") -> tuple[bool, str]:
        self.killed.append((container, signal_name))
        if container in self.fail:
            return False, "boom"
        return True, "podman kill ok"


class FakePidKiller:
    """Records every ``os.kill``-shaped call."""

    def __init__(self) -> None:
        self.signals: list[tuple[int, int]] = []

    def __call__(self, pid: int, sig: int) -> None:
        self.signals.append((pid, sig))


class FakeLabjobs:
    """In-memory :class:`LabjobsGateway` — a fixed live set + a terminate ledger."""

    def __init__(self, jobs: list[LabjobRun] | None = None) -> None:
        self.jobs = jobs or []
        self.terminated: list[tuple[str, str, str]] = []  # (job_id, reason, actor)

    def running(self) -> list[LabjobRun]:
        return list(self.jobs)

    def terminate(self, job_id: str, *, reason: str, actor: str) -> tuple[bool, str]:
        self.terminated.append((job_id, reason, actor))
        return True, "terminated"


@pytest.fixture
def bus(fake_bus_client: object):  # type: ignore[no-untyped-def]
    return Bus(client=fake_bus_client)  # type: ignore[arg-type]


def _start(
    sink: ListSink,
    run_id: str,
    *,
    agent: str = "deployer",
    container: str | None = None,
    pid: int | None = None,
    host: str | None = None,
    asb_digest: str | None = None,
) -> None:
    payload: dict[str, object] = {"agent": agent, "goal": "g"}
    if container is not None:
        payload["container"] = container
    if pid is not None:
        payload["pid"] = pid
    if host is not None:
        payload["host"] = host
    if asb_digest is not None:
        payload["asb_digest"] = asb_digest
    sink.append_event(Event.new(run_id, EventType.RUN_STARTED, "orchestrator", payload))


# --------------------------------------------------------------------------- #
# Pure construction — the argv/signal the forceful layer builds
# --------------------------------------------------------------------------- #


def test_podman_kill_command_is_sigkill() -> None:
    assert podman_kill_command("agent-run-1") == [
        "podman",
        "kill",
        "--signal",
        "KILL",
        "agent-run-1",
    ]
    assert podman_kill_command("c", signal_name="TERM")[3] == "TERM"


# --------------------------------------------------------------------------- #
# Enumeration
# --------------------------------------------------------------------------- #


def test_enumerate_merges_labjobs_container_onto_heddle_run(bus) -> None:  # type: ignore[no-untyped-def]
    sink = ListSink()
    _start(sink, "run-A")  # heddle run with no container handle of its own
    labjobs = FakeLabjobs(
        [
            LabjobRun(
                job_id="J1",
                kind="deployment",
                title="t",
                pid=222,
                container="cntr-A",
                run_id="run-A",
            )
        ]
    )
    ks = KillSwitch(sink, bus=bus, labjobs=labjobs)
    targets = {t.key: t for t in ks.enumerate()}
    assert set(targets) == {"run-A"}
    t = targets["run-A"]
    assert t.container == "cntr-A"  # merged from labjobs
    assert t.pid == 222
    assert t.labjobs_job_id == "J1"
    assert t.registry == "heddle+labjobs"


def test_enumerate_skips_terminal_runs(bus) -> None:  # type: ignore[no-untyped-def]
    sink = ListSink()
    _start(sink, "done")
    sink.append_event(Event.new("done", EventType.RUN_FINISHED, "worker:w", {"result": "ok"}))
    _start(sink, "live")
    ks = KillSwitch(sink, bus=bus, labjobs=FakeLabjobs())
    keys = {t.key for t in ks.enumerate()}
    assert keys == {"live"}


def test_deployed_only_filters_to_asb_digest_runs(bus) -> None:  # type: ignore[no-untyped-def]
    sink = ListSink()
    _start(sink, "adhoc")
    _start(sink, "deployed", asb_digest="sha256:abc")
    ks = KillSwitch(sink, bus=bus, labjobs=FakeLabjobs())
    assert {t.key for t in ks.enumerate(deployed_only=True)} == {"deployed"}
    assert {t.key for t in ks.enumerate(deployed_only=False)} == {"adhoc", "deployed"}


def test_labjobs_only_target_stands_alone(bus) -> None:  # type: ignore[no-untyped-def]
    sink = ListSink()
    labjobs = FakeLabjobs([LabjobRun(job_id="J9", kind="deployment", title="t", container="loose")])
    ks = KillSwitch(sink, bus=bus, labjobs=labjobs)
    targets = ks.enumerate()
    assert len(targets) == 1
    assert targets[0].labjobs_job_id == "J9"
    assert targets[0].run_id == ""


# --------------------------------------------------------------------------- #
# The fleet kill — every live target reached for real + audited
# --------------------------------------------------------------------------- #


def test_fleet_kill_terminates_and_audits_every_target(bus) -> None:  # type: ignore[no-untyped-def]
    sink = ListSink()
    _start(sink, "run-container", container="cntr-1")
    _start(sink, "run-pid", pid=4242, host="localhost")
    _start(sink, "run-linked")  # container arrives via labjobs
    labjobs = FakeLabjobs(
        [
            LabjobRun(
                job_id="J1", kind="deployment", title="t", container="cntr-3", run_id="run-linked"
            )
        ]
    )
    killer = FakeContainerKiller()
    pidk = FakePidKiller()
    ks = KillSwitch(sink, bus=bus, labjobs=labjobs, container_killer=killer, pid_killer=pidk)

    report = ks.trigger(reason="prod incident 5", actor="matt")

    # All three targets enumerated + stopped.
    assert report.target_count == 3
    assert report.stopped_count == 3
    assert report.error_count == 0

    # Forceful layer actually reached the two containers + the local pid.
    assert {c for c, _ in killer.killed} == {"cntr-1", "cntr-3"}
    assert killer.killed[0][1] == "KILL"
    assert pidk.signals == [(4242, int(signal.SIGKILL))]

    # labjobs terminate was invoked with the same who/why.
    assert labjobs.terminated == [("J1", "prod incident 5", "matt")]

    # Every run flipped to errored in the log, with an auditable payload.
    for rid in ("run-container", "run-pid", "run-linked"):
        state = project(sink.replay(rid))
        assert state.status is RunStatus.ERRORED
        errored = [e for e in sink.replay(rid) if e.type is EventType.RUN_ERRORED][-1]
        assert errored.source == "controller"
        assert errored.payload["kill_switch"] is True
        assert errored.payload["actor"] == "matt"
        assert errored.payload["reason"] == "prod incident 5"
        assert "at" in errored.payload

    # And a cooperative interrupt hit the command stream for each run.
    for rid in ("run-container", "run-pid", "run-linked"):
        cmds = [c for _, c in drain_commands(bus, rid)]
        assert any(c.kind is CommandKind.INTERRUPT for c in cmds)


def test_orphan_container_killed_even_when_run_already_terminal(bus) -> None:  # type: ignore[no-untyped-def]
    """The pueue-kill-doesn't-kill-the-container gotcha, precisely.

    The run is already ``errored`` in the log (a `pueue kill` marked the job failed)
    but its container is still burning. The kill switch must NOT skip the container
    just because the log says terminal — it reaches the orphan anyway.
    """
    sink = ListSink()
    _start(sink, "wedged")
    sink.append_event(
        Event.new("wedged", EventType.RUN_ERRORED, "controller", {"error": "pueue kill"})
    )
    # A labjobs job still live, carrying the orphan container, linked to the run.
    labjobs = FakeLabjobs(
        [LabjobRun(job_id="J1", kind="deployment", title="t", container="orphan", run_id="wedged")]
    )
    killer = FakeContainerKiller()
    ks = KillSwitch(sink, bus=bus, labjobs=labjobs, container_killer=killer)

    report = ks.trigger(reason="orphan sweep", actor="janitor")

    # The orphan container was killed for real...
    assert ("orphan", "KILL") in killer.killed
    # ...and the log was NOT double-appended (idempotent reconcile).
    errored = [e for e in sink.replay("wedged") if e.type is EventType.RUN_ERRORED]
    assert len(errored) == 1
    outcome = report.outcomes[0]
    assert any("already errored" in a for a in outcome.actions)
    assert outcome.stopped is True  # container reached => stopped


def test_idempotent_second_fire_appends_nothing_new(bus) -> None:  # type: ignore[no-untyped-def]
    sink = ListSink()
    _start(sink, "run-1", container="c1")
    ks = KillSwitch(sink, bus=bus, labjobs=FakeLabjobs(), container_killer=FakeContainerKiller())

    ks.trigger(reason="first", actor="a")
    n_after_first = len(sink.replay("run-1"))
    report2 = ks.trigger(reason="second", actor="a")

    # Run is terminal now => not re-enumerated, no new events.
    assert report2.target_count == 0
    assert len(sink.replay("run-1")) == n_after_first


def test_container_kill_failure_marks_target_not_stopped(bus) -> None:  # type: ignore[no-untyped-def]
    sink = ListSink()
    _start(sink, "run-1", container="c1")
    killer = FakeContainerKiller(fail={"c1"})
    ks = KillSwitch(sink, bus=bus, labjobs=FakeLabjobs(), container_killer=killer)
    report = ks.trigger(reason="x", actor="a")
    o = report.outcomes[0]
    assert o.stopped is False  # a partial stop is loud, never silent
    assert o.errors
    assert report.error_count == 1


def test_remote_pid_not_signalled_locally(bus) -> None:  # type: ignore[no-untyped-def]
    sink = ListSink()
    _start(sink, "remote-run", pid=99, host="gpuw-laptop")
    pidk = FakePidKiller()
    ks = KillSwitch(sink, bus=bus, labjobs=FakeLabjobs(), pid_killer=pidk)
    report = ks.trigger(reason="x", actor="a")
    assert pidk.signals == []  # never SIGKILL a pid on another host
    assert any("remote" in a for a in report.outcomes[0].actions)


def test_dry_run_touches_nothing(bus) -> None:  # type: ignore[no-untyped-def]
    sink = ListSink()
    _start(sink, "run-1", container="c1", pid=7, host="localhost")
    killer = FakeContainerKiller()
    pidk = FakePidKiller()
    ks = KillSwitch(sink, bus=bus, labjobs=FakeLabjobs(), container_killer=killer, pid_killer=pidk)

    report = ks.trigger(reason="drill", actor="a", dry_run=True)

    assert report.dry_run is True
    assert killer.killed == []
    assert pidk.signals == []
    assert [e for e in sink.replay("run-1") if e.type is EventType.RUN_ERRORED] == []
    assert any("PLAN" in a for a in report.outcomes[0].actions)


# --------------------------------------------------------------------------- #
# Real ContainerKiller argv (no podman spawned — construction proof)
# --------------------------------------------------------------------------- #


def test_subprocess_container_killer_builds_and_runs_podman(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    import lab.heddle.runs.killswitch as mod

    calls: list[list[str]] = []

    class _Proc:
        returncode = 0
        stderr = ""

    def _fake_run(cmd, **kw):  # type: ignore[no-untyped-def]
        calls.append(cmd)
        return _Proc()

    monkeypatch.setattr("lab.heddle.runs.killswitch.subprocess.run", _fake_run)
    ok, _detail = mod.SubprocessContainerKiller().kill("cntr-x")
    assert ok is True
    assert calls == [["podman", "kill", "--signal", "KILL", "cntr-x"]]


def test_subprocess_container_killer_treats_missing_container_as_success(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    import lab.heddle.runs.killswitch as mod

    class _Proc:
        returncode = 125
        stderr = "Error: no such container: cntr-x"

    monkeypatch.setattr("lab.heddle.runs.killswitch.subprocess.run", lambda *a, **k: _Proc())
    ok, detail = mod.SubprocessContainerKiller().kill("cntr-x")
    assert ok is True
    assert "already gone" in detail


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #


def test_cli_list_and_fire(monkeypatch, fake_bus_client) -> None:  # type: ignore[no-untyped-def]
    import typer

    sink = ListSink()
    _start(sink, "run-1", container="c1")
    labjobs = FakeLabjobs()
    killer = FakeContainerKiller()

    # Point the CLI's production seams at our offline store + fakes.
    monkeypatch.setattr("lab.heddle.runs.killswitch._open_store", lambda: sink)
    monkeypatch.setattr(
        "lab.heddle.runs.killswitch.Bus", lambda *a, **k: Bus(client=fake_bus_client)
    )
    monkeypatch.setattr("lab.heddle.runs.killswitch.DefaultLabjobs", lambda: labjobs)
    monkeypatch.setattr(
        "lab.heddle.runs.killswitch.SubprocessContainerKiller", lambda *a, **k: killer
    )

    app = typer.Typer()
    register(app)
    runner = CliRunner()

    res_list = runner.invoke(app, ["kill-switch", "list"])
    assert res_list.exit_code == 0
    assert "run-1" in res_list.output

    res_fire = runner.invoke(app, ["kill-switch", "fire", "--reason", "cli test", "--yes"])
    assert res_fire.exit_code == 0
    assert "FIRED" in res_fire.output
    assert ("c1", "KILL") in killer.killed
    assert project(sink.replay("run-1")).status is RunStatus.ERRORED


def test_report_as_dict_is_json_serializable(bus) -> None:  # type: ignore[no-untyped-def]
    import json

    sink = ListSink()
    _start(sink, "run-1", container="c1")
    ks = KillSwitch(sink, bus=bus, labjobs=FakeLabjobs(), container_killer=FakeContainerKiller())
    report: KillReport = ks.trigger(reason="r", actor="a")
    blob = json.dumps(report.as_dict())  # smoke: serializes without raising
    assert '"reason": "r"' in blob
    assert isinstance(KillTarget().key, str)
