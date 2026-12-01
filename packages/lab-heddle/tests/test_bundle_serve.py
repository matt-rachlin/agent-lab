"""Tests for the Bundle-aware serving path (DEP-01, ADR-079 §6).

Offline throughout: every served run uses a :class:`ListSink` store + ``stub=True``
(scripted :class:`StubLLM`), so no Postgres and no network are touched. The e2e test
closes the deployed==certified==run digest chain by exporting a replay bundle and
reading ``asb_digest`` back off its ``manifest.json``.
"""

from __future__ import annotations

import logging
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
from lab.heddle.bundle.registry import BundleRecord, BundleRegistry, Transition
from lab.heddle.bundle.serve import (
    NotDeployedError,
    NotServableError,
    UnsupportedBodyError,
    serve_bundle,
    spec_from_bundle,
)
from lab.heddle.runs.bundle import BundleManifest, export_bundle
from lab.heddle.runs.events import EventType
from lab.heddle.runs.store import RunStatus
from lab.heddle.runs.worker import AgentSpec, ListSink, StubLLM, default_stub_script, run_worker


class _FixedRegistry:
    """A duck-typed registry returning one hand-built record — for tamper tests."""

    def __init__(self, record: BundleRecord) -> None:
        self._record = record

    def get(self, digest: str) -> BundleRecord | None:
        return self._record


_AT = datetime(2026, 7, 21, 12, 0, 0, tzinfo=UTC)


def _bundle(**overrides: Any) -> AgentSystemBundle:
    fields: dict[str, Any] = {
        "name": "assistant",
        "version": 1,
        "created_at": _AT,
        "body": BodyRef(name="echo"),  # a spec name registered in runs.registry
        "model": ModelPolicy(default="m"),
    }
    fields.update(overrides)
    return AgentSystemBundle.declare(**fields)


def _deployable_bundle(spec_path: Path, **overrides: Any) -> AgentSystemBundle:
    """A Bundle that clears every deployability blocker (verified + real_drive + image)."""
    base: dict[str, Any] = {
        "certificate": Certificate(
            scoreboard_row="row-1",
            trust_level="verified",
            eval_suite="swe-bench-verified",
            verdict="deployable",
            real_drive="F-101",
        ),
        "container": ContainerRef(spec=str(spec_path), image_digest="sha256:" + "c" * 64),
        "tools": (ToolGrant(name="shell_exec"),),
    }
    base.update(overrides)
    return _bundle(**base)


def _deploy(reg: BundleRegistry, bundle: AgentSystemBundle) -> str:
    reg.register(bundle, at=_AT)
    reg.promote(bundle.address, "certified", at=_AT)
    reg.promote(bundle.address, "deployed", at=_AT)
    return bundle.address


def _started_event(sink: ListSink) -> Any:
    return next(e for e in sink.events if e.type is EventType.RUN_STARTED)


# --------------------------------------------------------------------------- #
# spec_from_bundle — the manifest → runnable-spec overlay
# --------------------------------------------------------------------------- #


def test_spec_from_bundle_overlays_model_and_tools() -> None:
    base = AgentSpec(name="echo", system_prompt="hi", tools=(), model_id="old-model")
    manifest = _bundle(
        model=ModelPolicy(default="qwen3-4b"),
        tools=(ToolGrant(name="shell_exec"), ToolGrant(name="read_file")),
        container=ContainerRef(spec="conf/agents/echo.yaml"),
    )
    spec = spec_from_bundle(manifest, base=base)
    assert spec.model_id == "qwen3-4b"
    assert spec.tools == ("shell_exec", "read_file")
    # System prompt / name are inherited from the base, not the manifest.
    assert spec.name == "echo"
    assert spec.system_prompt == "hi"


def test_spec_from_bundle_resolves_base_from_registry() -> None:
    # No base passed → resolved from runs.registry by body.name ("echo" is built in).
    manifest = _bundle(model=ModelPolicy(default="m2"))
    spec = spec_from_bundle(manifest)
    assert spec.name == "echo"
    assert spec.model_id == "m2"


# --------------------------------------------------------------------------- #
# serve_bundle — resolve deployed record, stamp asb_digest, drive the run
# --------------------------------------------------------------------------- #


def test_serve_bundle_stamps_registry_digest(tmp_path: Path) -> None:
    reg = BundleRegistry(root=tmp_path / "reg")
    spec_file = tmp_path / "echo.yaml"
    spec_file.write_text("name: echo\n", encoding="utf-8")
    digest = _deploy(reg, _deployable_bundle(spec_file))

    sink = ListSink()
    state = serve_bundle(digest, "do the thing", registry=reg, store=sink, stub=True)

    started = _started_event(sink)
    # The stamped digest is the registry's canonical address (== the caller's here).
    assert started.payload["asb_digest"] == reg.get(digest).digest  # type: ignore[union-attr]
    assert started.payload["asb_digest"] == digest
    assert state.status is RunStatus.FINISHED


def test_serve_bundle_produces_an_interaction_trace(tmp_path: Path) -> None:
    """Wave-4 (roadmap §44): a served Bundle run is bracketed as ONE interaction,
    with the run's asb_digest on it — zero changes to the worker loop."""
    from lab.heddle.runs.interaction import list_interactions

    reg = BundleRegistry(root=tmp_path / "reg")
    spec_file = tmp_path / "echo.yaml"
    spec_file.write_text("name: echo\n", encoding="utf-8")
    digest = _deploy(reg, _deployable_bundle(spec_file))

    sink = ListSink()
    state = serve_bundle(digest, "trace me", registry=reg, store=sink, stub=True)

    # exactly one interaction spans the served run, carrying the deployed address
    records = list_interactions(sink, state.run_id)
    assert len(records) == 1
    rec = records[0]
    assert rec.status == "finished"
    assert rec.request == "trace me"
    assert rec.asb_digest == digest
    assert len(rec.llm_calls) >= 1  # the served turns were captured
    # the interaction brackets are on the same durable log as the run's own facts
    types = [e.type for e in sink.events]
    assert EventType.INTERACTION_STARTED in types
    assert EventType.INTERACTION_FINISHED in types
    assert types[0] is EventType.INTERACTION_STARTED  # opens before RunStarted


def test_serve_bundle_span_close_failure_does_not_crash_a_finished_run(tmp_path: Path) -> None:
    """Bug #1 regression, end-to-end through serve_bundle: a transient failure to
    write the InteractionFinished bracket (AFTER RunFinished is committed) must be
    swallowed — the serve still returns a FINISHED RunState, never a raise."""
    from lab.heddle.runs.interaction import list_interactions

    class _FailOnFinish(ListSink):
        def append_event(self, event: Any) -> Any:
            if event.type is EventType.INTERACTION_FINISHED:
                raise RuntimeError("transient store failure on InteractionFinished")
            return super().append_event(event)

    reg = BundleRegistry(root=tmp_path / "reg")
    spec_file = tmp_path / "echo.yaml"
    spec_file.write_text("name: echo\n", encoding="utf-8")
    digest = _deploy(reg, _deployable_bundle(spec_file))

    sink = _FailOnFinish()
    # trace=True (default) wraps `sink` in an InteractionSink; the closing bracket
    # append will raise, but that must NOT propagate out of serve_bundle.
    state = serve_bundle(digest, "x", registry=reg, store=sink, stub=True)
    assert state.status is RunStatus.FINISHED  # the run succeeded despite the trace failure
    assert any(e.type is EventType.RUN_FINISHED for e in sink.events)  # its facts committed
    assert not any(e.type is EventType.INTERACTION_FINISHED for e in sink.events)  # bracket dropped
    # The span degrades to `running` — recorded, never lost, never fatal.
    records = list_interactions(sink, state.run_id)
    assert len(records) == 1
    assert records[0].status == "running"


def test_serve_bundle_trace_off_appends_no_brackets(tmp_path: Path) -> None:
    reg = BundleRegistry(root=tmp_path / "reg")
    spec_file = tmp_path / "echo.yaml"
    spec_file.write_text("name: echo\n", encoding="utf-8")
    digest = _deploy(reg, _deployable_bundle(spec_file))

    sink = ListSink()
    serve_bundle(digest, "x", registry=reg, store=sink, stub=True, trace=False)
    assert not any(
        e.type in (EventType.INTERACTION_STARTED, EventType.INTERACTION_FINISHED)
        for e in sink.events
    )


def test_serve_bundle_reaches_terminal_finished(tmp_path: Path) -> None:
    reg = BundleRegistry(root=tmp_path / "reg")
    spec_file = tmp_path / "echo.yaml"
    spec_file.write_text("name: echo\n", encoding="utf-8")
    digest = _deploy(reg, _deployable_bundle(spec_file))

    sink = ListSink()
    state = serve_bundle(digest, "run", registry=reg, store=sink, stub=True)
    assert state.status is RunStatus.FINISHED
    # The gated shell_exec is fail-closed under the default unattended_confirm="deny";
    # the run still terminates cleanly (tool denied, then the final message).
    assert any(e.type is EventType.RUN_FINISHED for e in sink.events)


def test_serve_bundle_refuses_non_deployed_and_appends_nothing(tmp_path: Path) -> None:
    reg = BundleRegistry(root=tmp_path / "reg")
    spec_file = tmp_path / "echo.yaml"
    spec_file.write_text("name: echo\n", encoding="utf-8")
    bundle = _deployable_bundle(spec_file)
    # Registered + certified, but NOT deployed.
    reg.register(bundle, at=_AT)
    reg.promote(bundle.address, "certified", at=_AT)

    sink = ListSink()
    with pytest.raises(NotDeployedError, match="not servable"):
        serve_bundle(bundle.address, "x", registry=reg, store=sink, stub=True)
    # No RunStarted (or any event) was appended — the refusal is total.
    assert sink.events == []


def test_serve_bundle_unknown_digest_raises(tmp_path: Path) -> None:
    reg = BundleRegistry(root=tmp_path / "reg")
    sink = ListSink()
    with pytest.raises(NotDeployedError, match="not servable"):
        serve_bundle("sha256:" + "0" * 64, "x", registry=reg, store=sink, stub=True)
    assert sink.events == []


# --------------------------------------------------------------------------- #
# run_worker regression — the asb_digest stamp is additive + off by default
# --------------------------------------------------------------------------- #


def _stub_spec() -> AgentSpec:
    return AgentSpec(name="echo", system_prompt="hi", tools=(), model_id="stub")


def test_run_worker_without_asb_digest_omits_the_key() -> None:
    spec = _stub_spec()
    sink = ListSink()
    run_worker(spec, "go", sink, llm=StubLLM(default_stub_script(spec)), run_id="r1")
    started = _started_event(sink)
    assert "asb_digest" not in started.payload
    assert started.payload == {"agent": "echo", "goal": "go"}


def test_run_worker_with_asb_digest_carries_it() -> None:
    spec = _stub_spec()
    sink = ListSink()
    run_worker(
        spec,
        "go",
        sink,
        llm=StubLLM(default_stub_script(spec)),
        run_id="r2",
        asb_digest="sha256:" + "a" * 64,
    )
    started = _started_event(sink)
    assert started.payload["asb_digest"] == "sha256:" + "a" * 64


# --------------------------------------------------------------------------- #
# e2e — the chain closes: deploy → serve → export → asb_digest survives the bundle
# --------------------------------------------------------------------------- #


def test_e2e_served_run_export_carries_asb_digest(tmp_path: Path) -> None:
    reg = BundleRegistry(root=tmp_path / "reg")
    spec_file = tmp_path / "echo.yaml"
    spec_file.write_text("name: echo\n", encoding="utf-8")
    bundle = _deployable_bundle(spec_file)
    # Sanity: the manifest is structurally valid (ADR-039 tool→spec tie) + deployable.
    bundle.check(spec_root=tmp_path)
    assert bundle.deployability_blockers() == []

    digest = _deploy(reg, bundle)

    sink = ListSink()
    state = serve_bundle(digest, "close the chain", registry=reg, store=sink, stub=True)
    assert state.status is RunStatus.FINISHED

    out = export_bundle(sink, state.run_id, tmp_path / "export", exported_at=_AT)
    manifest = BundleManifest.model_validate_json(
        (out / "manifest.json").read_text(encoding="utf-8")
    )
    # The exported replay bundle carries the deployed Bundle's digest — chain closed.
    assert manifest.asb_digest == digest


# --------------------------------------------------------------------------- #
# Serve-time re-verification — refuse tamper / unfaithful surface / bad body
# --------------------------------------------------------------------------- #


def test_serve_refuses_tampered_record(tmp_path: Path) -> None:
    # A record whose stored digest does not match its manifest's content address.
    spec_file = tmp_path / "echo.yaml"
    spec_file.write_text("name: echo\n", encoding="utf-8")
    bundle = _deployable_bundle(spec_file)
    tampered = BundleRecord(
        digest="sha256:" + "f" * 64,  # NOT bundle.address
        manifest=bundle,
        state="deployed",
        history=(Transition(to_state="deployed", at=_AT),),
    )
    sink = ListSink()
    with pytest.raises(NotServableError, match="tampered record"):
        serve_bundle(
            "sha256:" + "f" * 64,
            "x",
            registry=_FixedRegistry(tampered),  # type: ignore[arg-type]  # duck-typed test registry
            store=sink,
            stub=True,
        )
    assert sink.events == []


def test_serve_refuses_unfaithful_tool_surface(tmp_path: Path) -> None:
    # A deployed Bundle granting a tool that is not in the executable TOOLS set.
    reg = BundleRegistry(root=tmp_path / "reg")
    spec_file = tmp_path / "echo.yaml"
    spec_file.write_text("name: echo\n", encoding="utf-8")
    bundle = _deployable_bundle(spec_file, tools=(ToolGrant(name="teleport"),))
    digest = _deploy(reg, bundle)

    sink = ListSink()
    with pytest.raises(NotServableError, match="teleport"):
        serve_bundle(digest, "x", registry=reg, store=sink, stub=True)
    assert sink.events == []


def test_serve_refuses_unknown_body_with_clean_typed_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A body that is NEITHER a registered worker spec NOR a bridgeable body. We pin the
    # bridge registry to empty (the lab-bridge-unavailable posture) so "coder" — a real
    # lab.bodies.* name but here with no bridge route — falls through to the refusal.
    monkeypatch.setattr("lab.heddle.bundle.serve._bridgeable_specs", dict)
    reg = BundleRegistry(root=tmp_path / "reg")
    bundle = _deployable_bundle(tmp_path / "unused.yaml", body=BodyRef(name="coder"), tools=())
    # tools=() so the manifest needs no container spec; still deployable (cert+image).
    digest = _deploy(reg, bundle)

    sink = ListSink()
    with pytest.raises(UnsupportedBodyError, match="neither"):
        serve_bundle(digest, "x", registry=reg, store=sink, stub=True)
    # A clean typed error, not a raw KeyError — and it is a NotDeployedError subclass
    # (so the CLI's single except gives a clean exit).
    assert issubclass(UnsupportedBodyError, NotDeployedError)
    assert sink.events == []


def test_relaxed_serve_is_logged(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    # require_state != "deployed" is a deliberate relaxed serve — never silent.
    reg = BundleRegistry(root=tmp_path / "reg")
    spec_file = tmp_path / "echo.yaml"
    spec_file.write_text("name: echo\n", encoding="utf-8")
    bundle = _deployable_bundle(spec_file)
    reg.register(bundle, at=_AT)
    reg.promote(bundle.address, "certified", at=_AT)  # certified, NOT deployed

    sink = ListSink()
    with caplog.at_level(logging.WARNING, logger="lab.heddle.bundle.serve"):
        state = serve_bundle(
            bundle.address,
            "x",
            registry=reg,
            store=sink,
            stub=True,
            require_state="certified",
        )
    assert state.status is RunStatus.FINISHED
    assert any(
        "relaxed serve" in rec.message and rec.levelno == logging.WARNING for rec in caplog.records
    )


def test_spec_from_bundle_unknown_body_raises_typed() -> None:
    manifest = _bundle(body=BodyRef(name="coder"))
    with pytest.raises(UnsupportedBodyError, match="Wave-1"):
        spec_from_bundle(manifest)
