"""ADR-039 compliance test — the containerization invariant is ENFORCED, not
merely documented. This is the test the original ADR claimed existed but never
had (2026-07-09 audit). It pins the four enforcement guarantees:

1. ``run_agent`` refuses a tool surface when the container marker is absent.
2. The explicit ``allow_uncontainerized`` opt-out passes the check.
3. An empty tool surface is not an "agent" and is not refused.
4. ``build_podman_cmd`` injects the marker, and the dispatch gate refuses a
   spec-less agent script.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from lab.platform.agent_runtime import (
    _CONTAINER_MARKER_ENV,
    ContainerizationError,
    run_agent,
)


def _call(**over: object) -> None:
    kw: dict[str, object] = {
        "settings": None,
        "litellm_key": "x",
        "model": "m",
        "system": "s",
        "user": "u",
        "tools": [object()],
    }
    kw.update(over)
    run_agent(**kw)  # type: ignore[arg-type]


def _assert_passes_adr039_check(**over: object) -> None:
    """Call run_agent and assert it did NOT raise ContainerizationError. It
    still fails later (settings=None) — that later error proves the ADR-039
    check was cleared, which is exactly what we want to verify."""
    try:
        _call(**over)
    except ContainerizationError:  # pragma: no cover - the failure we're testing against
        raise AssertionError("run_agent wrongly refused on the ADR-039 check") from None
    except Exception:
        return  # expected: a later, non-containerization failure


def test_refuses_tool_surface_when_uncontainerized(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(_CONTAINER_MARKER_ENV, raising=False)
    with pytest.raises(ContainerizationError):
        _call()


def test_marker_present_permits(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(_CONTAINER_MARKER_ENV, "1")
    _assert_passes_adr039_check()


def test_explicit_optout_permits(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(_CONTAINER_MARKER_ENV, raising=False)
    _assert_passes_adr039_check(allow_uncontainerized=True)


def test_empty_tool_surface_is_not_an_agent(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(_CONTAINER_MARKER_ENV, raising=False)
    _assert_passes_adr039_check(tools=[])


def test_build_podman_cmd_injects_marker() -> None:
    from lab.platform.container_runner import build_podman_cmd
    from lab.platform.container_spec import load_spec

    spec = load_spec("conf/agents/text-only-litellm-with-lab.yaml")
    argv = build_podman_cmd(spec, ["echo", "hi"])
    assert f"{_CONTAINER_MARKER_ENV}=1" in argv, "container runner must inject the ADR-039 marker"


def test_dispatch_gate_refuses_spec_less_agent(tmp_path: Path) -> None:
    from lab.platform.dispatch import DispatchRefused, _adr_039_gate

    script = tmp_path / "sneaky_agent.py"
    script.write_text(
        "from lab.platform.agent_runtime import run_agent\n"
        "run_agent(tools=[object()])  # no CONTAINER_SPEC marker\n",
        encoding="utf-8",
    )
    with pytest.raises(DispatchRefused):
        _adr_039_gate(script)
