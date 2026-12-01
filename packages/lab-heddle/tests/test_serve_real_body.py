"""Tests for the R4 real-body serve route (ADR-079 §6 with the ADR-063 mission bridge).

The Bundle-aware serving path now picks a serve route worker-first (:func:`resolve_route`):
a registered worker agent-spec drives ``run_worker`` (Wave-1, unchanged); a bridgeable
real ``lab.bodies.*`` body drives ``lab_bridge.run_callable`` on its own containerized
(ADR-039) harness. These tests pin the routing and assert the ``asb_digest`` provenance
stamp threads onto the bridged run's ``RunStarted`` — WITHOUT any real containerized
inference: ``lab_bridge.run_callable`` and the bridge registry are monkeypatched.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from lab.heddle.bundle import (
    AgentSystemBundle,
    BodyRef,
    Certificate,
    ContainerRef,
    ModelPolicy,
    ToolGrant,
)
from lab.heddle.bundle import serve as serve_mod
from lab.heddle.bundle.registry import BundleRegistry
from lab.heddle.bundle.serve import (
    NotServableError,
    UnsupportedBodyError,
    resolve_route,
    serve_bundle,
)
from lab.heddle.runs.events import Event, EventType
from lab.heddle.runs.lab_bridge import BridgeResult, CallableAgentSpec
from lab.heddle.runs.store import RunStatus
from lab.heddle.runs.worker import ListSink

_AT = datetime(2026, 7, 21, 12, 0, 0, tzinfo=UTC)


# --------------------------------------------------------------------------- #
# Fixtures — a fake bridgeable "coder" spec + a monkeypatched run_callable that
# records what it was handed and emits a minimal RunStarted→RunFinished so the
# projected RunState is real (no lab.bodies import, no network, no container).
# --------------------------------------------------------------------------- #


def _fake_coder_spec() -> CallableAgentSpec:
    return CallableAgentSpec(
        name="coder",
        entrypoint="lab.bodies.coder.body:code",
        verification_posture="verified",
        input_adapter=lambda job: job,
        result_adapter=lambda raw: BridgeResult(final="ok", raw=raw),
        system_prompt="you code",
        model_id="qwen3-coder-30b",
        tier="H1",
        container_spec="conf/agents/text-only-litellm-with-lab.yaml",
        tools=("fs_read", "propose_patch"),
        description="fake coder for routing tests",
    )


class _Captured:
    """Records the args a monkeypatched ``run_callable`` was invoked with."""

    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    def run_callable(
        self,
        spec: CallableAgentSpec,
        job: dict[str, Any],
        store: Any,
        *,
        run_id: str | None = None,
        bus: Any = None,
        policy: Any = None,
        steer_poll_interval: float = 0.05,
        asb_digest: str | None = None,
    ) -> tuple[BridgeResult, str]:
        rid = run_id or "bridge-fake"
        self.calls.append(
            {"spec": spec, "job": dict(job), "run_id": rid, "bus": bus, "asb_digest": asb_digest}
        )
        # Emit a real RunStarted (carrying asb_digest exactly as the real bridge does)
        # plus a terminal RunFinished, so store.replay(rid) projects a FINISHED RunState.
        started_payload: dict[str, Any] = {"agent": spec.name, "goal": "bridge:coder"}
        if asb_digest is not None:
            started_payload["asb_digest"] = asb_digest
        s = store.append_event(
            Event.new(rid, EventType.RUN_STARTED, "worker:coder", started_payload)
        )
        store.append_event(
            Event.new(rid, EventType.RUN_FINISHED, "worker:coder", {"result": "ok"}, caused_by=s.id)
        )
        return BridgeResult(final="ok", raw={"patch": "", "explanation": "ok"}), rid


def _bundle(**overrides: Any) -> AgentSystemBundle:
    fields: dict[str, Any] = {
        "name": "coder-bundle",
        "version": 1,
        "created_at": _AT,
        "body": BodyRef(name="coder"),
        "model": ModelPolicy(default="qwen3-coder-480b-cloud"),
    }
    fields.update(overrides)
    return AgentSystemBundle.declare(**fields)


def _deployable_coder_bundle(spec_path: Path, **overrides: Any) -> AgentSystemBundle:
    base: dict[str, Any] = {
        "certificate": Certificate(
            scoreboard_row="row-coder",
            trust_level="verified",
            eval_suite="coder-smoke",
            verdict="deployable",
            real_drive="F-xxx",
        ),
        "container": ContainerRef(spec=str(spec_path), image_digest="sha256:" + "d" * 64),
        "tools": (ToolGrant(name="fs_read"), ToolGrant(name="propose_patch")),
    }
    base.update(overrides)
    return _bundle(**base)


def _deploy(reg: BundleRegistry, bundle: AgentSystemBundle) -> str:
    reg.register(bundle, at=_AT)
    reg.promote(bundle.address, "certified", at=_AT)
    reg.promote(bundle.address, "deployed", at=_AT)
    return bundle.address


# --------------------------------------------------------------------------- #
# resolve_route — worker-first, bridge second, else refuse
# --------------------------------------------------------------------------- #


def test_resolve_route_worker_for_registered_spec() -> None:
    # "echo" is a built-in worker spec — worker route, never touches the bridge.
    manifest = _bundle(body=BodyRef(name="echo"), tools=())
    assert resolve_route(manifest) == "worker"


def test_resolve_route_bridge_for_bridgeable_body(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(serve_mod, "_bridgeable_specs", lambda: {"coder": _fake_coder_spec()})
    manifest = _bundle(body=BodyRef(name="coder"), tools=())
    assert resolve_route(manifest) == "bridge"


def test_resolve_route_refuses_unknown_body(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(serve_mod, "_bridgeable_specs", lambda: {"coder": _fake_coder_spec()})
    manifest = _bundle(body=BodyRef(name="no-such-body"), tools=())
    with pytest.raises(UnsupportedBodyError, match="neither"):
        resolve_route(manifest)


# --------------------------------------------------------------------------- #
# serve_bundle — the body route drives run_callable + threads asb_digest
# --------------------------------------------------------------------------- #


def test_serve_bundle_body_route_threads_asb_digest(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cap = _Captured()
    monkeypatch.setattr(serve_mod, "_bridgeable_specs", lambda: {"coder": _fake_coder_spec()})
    monkeypatch.setattr(serve_mod.lab_bridge, "run_callable", cap.run_callable)

    reg = BundleRegistry(root=tmp_path / "reg")
    spec_file = tmp_path / "coder.yaml"
    spec_file.write_text("name: coder\n", encoding="utf-8")
    digest = _deploy(reg, _deployable_coder_bundle(spec_file))

    sink = ListSink()
    state = serve_bundle(
        digest,
        "",
        registry=reg,
        store=sink,
        body_job={"task": "add a docstring", "repo_root": "/tmp/repo"},
        run_id="bridge-r4",
    )

    # run_callable was driven (the bridge route), NOT run_worker.
    assert len(cap.calls) == 1
    call = cap.calls[0]
    # asb_digest passed to the bridge is the registry's canonical address.
    assert call["asb_digest"] == reg.get(digest).digest  # type: ignore[union-attr]
    assert call["asb_digest"] == digest
    # The Bundle's model.default overrides the body model on the served run.
    assert call["job"]["model"] == "qwen3-coder-480b-cloud"
    assert call["job"]["task"] == "add a docstring"
    # The stamp landed on the run's RunStarted (what an export would carry).
    started = next(e for e in sink.events if e.type is EventType.RUN_STARTED)
    assert started.payload["asb_digest"] == digest
    # Both routes return a folded RunState.
    assert state.status is RunStatus.FINISHED


def test_serve_bundle_body_route_parses_json_input(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # No body_job → the string input is parsed as a JSON object job.
    cap = _Captured()
    monkeypatch.setattr(serve_mod, "_bridgeable_specs", lambda: {"coder": _fake_coder_spec()})
    monkeypatch.setattr(serve_mod.lab_bridge, "run_callable", cap.run_callable)

    reg = BundleRegistry(root=tmp_path / "reg")
    spec_file = tmp_path / "coder.yaml"
    spec_file.write_text("name: coder\n", encoding="utf-8")
    digest = _deploy(reg, _deployable_coder_bundle(spec_file))

    sink = ListSink()
    serve_bundle(
        digest,
        '{"task": "fix bug", "repo_root": "/tmp/r"}',
        registry=reg,
        store=sink,
    )
    assert cap.calls[0]["job"]["task"] == "fix bug"
    assert cap.calls[0]["job"]["repo_root"] == "/tmp/r"


def test_serve_bundle_body_route_refuses_narrowed_tool_surface(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The fake coder's real surface is ("fs_read", "propose_patch"); a Bundle declaring
    # only a SUBSET would be served with the body's full surface — refuse (run != deployed).
    cap = _Captured()
    monkeypatch.setattr(serve_mod, "_bridgeable_specs", lambda: {"coder": _fake_coder_spec()})
    monkeypatch.setattr(serve_mod.lab_bridge, "run_callable", cap.run_callable)

    reg = BundleRegistry(root=tmp_path / "reg")
    spec_file = tmp_path / "coder.yaml"
    spec_file.write_text("name: coder\n", encoding="utf-8")
    narrowed = _deployable_coder_bundle(spec_file, tools=(ToolGrant(name="fs_read"),))
    digest = _deploy(reg, narrowed)

    sink = ListSink()
    with pytest.raises(NotServableError, match="declared tool surface"):
        serve_bundle(
            digest, "", registry=reg, store=sink, body_job={"task": "t", "repo_root": "/x"}
        )
    # The bridge was never driven — the refusal is total.
    assert cap.calls == []
    assert sink.events == []


def test_serve_bundle_body_route_refuses_undeclared_extra_tool(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A Bundle declaring an EXTRA tool the body cannot actually run is equally unfaithful.
    monkeypatch.setattr(serve_mod, "_bridgeable_specs", lambda: {"coder": _fake_coder_spec()})
    monkeypatch.setattr(serve_mod.lab_bridge, "run_callable", _Captured().run_callable)

    reg = BundleRegistry(root=tmp_path / "reg")
    spec_file = tmp_path / "coder.yaml"
    spec_file.write_text("name: coder\n", encoding="utf-8")
    extra = _deployable_coder_bundle(
        spec_file,
        tools=(
            ToolGrant(name="fs_read"),
            ToolGrant(name="propose_patch"),
            ToolGrant(name="git_push"),
        ),
    )
    digest = _deploy(reg, extra)

    sink = ListSink()
    with pytest.raises(NotServableError, match="body's real surface"):
        serve_bundle(
            digest, "", registry=reg, store=sink, body_job={"task": "t", "repo_root": "/x"}
        )
    assert sink.events == []


def test_serve_bundle_body_route_serves_when_tools_match(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Exact-equality surface → serves (the happy path the equality check must not block).
    cap = _Captured()
    monkeypatch.setattr(serve_mod, "_bridgeable_specs", lambda: {"coder": _fake_coder_spec()})
    monkeypatch.setattr(serve_mod.lab_bridge, "run_callable", cap.run_callable)

    reg = BundleRegistry(root=tmp_path / "reg")
    spec_file = tmp_path / "coder.yaml"
    spec_file.write_text("name: coder\n", encoding="utf-8")
    # _deployable_coder_bundle already declares exactly ("fs_read", "propose_patch").
    digest = _deploy(reg, _deployable_coder_bundle(spec_file))

    sink = ListSink()
    state = serve_bundle(
        digest, "", registry=reg, store=sink, body_job={"task": "t", "repo_root": "/x"}
    )
    assert len(cap.calls) == 1
    assert state.status is RunStatus.FINISHED


def test_serve_bundle_worker_route_unchanged(tmp_path: Path) -> None:
    # A demo worker spec ("echo") still drives run_worker (stub) — the body route did
    # not disturb it. This is the exact Wave-1 behavior.
    reg = BundleRegistry(root=tmp_path / "reg")
    spec_file = tmp_path / "echo.yaml"
    spec_file.write_text("name: echo\n", encoding="utf-8")
    bundle = _bundle(
        body=BodyRef(name="echo"),
        certificate=Certificate(
            scoreboard_row="r",
            trust_level="verified",
            eval_suite="s",
            verdict="deployable",
            real_drive="F-1",
        ),
        container=ContainerRef(spec=str(spec_file), image_digest="sha256:" + "e" * 64),
        tools=(ToolGrant(name="shell_exec"),),
    )
    digest = _deploy(reg, bundle)

    sink = ListSink()
    state = serve_bundle(digest, "hello", registry=reg, store=sink, stub=True)
    started = next(e for e in sink.events if e.type is EventType.RUN_STARTED)
    assert started.payload["agent"] == "echo"
    assert started.payload["asb_digest"] == digest
    assert state.status is RunStatus.FINISHED
