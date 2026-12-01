"""Unit tests for the analyst / maintainer / comms / ops STAGE_REGISTRY entries.

Each stage adapter is a thin wrapper around its NS-body agent entrypoint:

  * ``analyst``    -> :func:`lab.bodies.analyst.analyst.analyze_experiment`
  * ``maintainer`` -> :func:`lab.bodies.maintainer.maintainer.maintain`
  * ``comms``      -> :func:`lab.bodies.comms.comms.digest` / ``triage``
  * ``ops``        -> :func:`lab.bodies.ops.ops.diagnose`

These tests assert each factory (a) registers, (b) builds a runnable stage
without invoking the body at build time, (c) dispatches to the right body with
the cell's model / extras / threaded litellm_key, and (d) maps the body's return
dict into the stage output (mirroring the emitted claim to ``answer`` for a
downstream verifier). The body entrypoints are monkeypatched at their definition
module, so no LLM / DB / network is touched.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from lab.sweep.runner.composition_cell import STAGE_REGISTRY


def _fake_cell(extra: dict[str, Any] | None = None, model: str = "qwen3-4b-ft") -> Any:
    """Minimal Cell-like SimpleNamespace for the factories."""
    config = SimpleNamespace(extra=extra or {}, scaffold="composition_pipeline")
    return SimpleNamespace(
        run_id="r1",
        experiment_slug="exp-test",
        model_litellm_id=model,
        seed=0,
        config=config,
        task_slug="t1",
        task_payload={"input": ""},
    )


# --------------------------------------------------------------------------- #
# Registration                                                                 #
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize("name", ["analyst", "maintainer", "comms", "ops"])
def test_stage_registered(name: str) -> None:
    assert name in STAGE_REGISTRY


@pytest.mark.parametrize("name", ["analyst", "maintainer", "comms", "ops"])
def test_build_does_not_invoke_body(name: str) -> None:
    """Building the stage must not call the body — the returned callable does."""
    stage = STAGE_REGISTRY[name](_fake_cell(), "key")
    assert callable(stage)


# --------------------------------------------------------------------------- #
# analyst                                                                      #
# --------------------------------------------------------------------------- #


@pytest.fixture
def fake_analyze(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    captured: dict[str, Any] = {}

    def _fake(**kwargs: Any) -> dict[str, Any]:
        captured.update(kwargs)
        return {
            "slug": kwargs["slug"],
            "model": kwargs["model"],
            "tool_calls": 3,
            "stop": "stop",
            "smells": [{"smell": "f017", "model": "m"}],
            "writeup": "analysis writeup",
            "verifier_verdict": {"valid": True},
        }

    monkeypatch.setattr("lab.bodies.analyst.analyst.analyze_experiment", _fake)
    return captured


def test_analyst_dispatches_slug_and_threads_context(fake_analyze: dict[str, Any]) -> None:
    extra = {"analyst_max_tool_calls": 5, "stage_timeout_sec": 30}
    stage = STAGE_REGISTRY["analyst"](_fake_cell(extra, model="qwen3-analyst"), "passed-key")
    out = stage("EXP-018-composition")
    assert fake_analyze["slug"] == "EXP-018-composition"
    assert fake_analyze["model"] == "qwen3-analyst"
    assert fake_analyze["max_tool_calls"] == 5
    assert fake_analyze["timeout"] == 30
    assert fake_analyze["litellm_key"] == "passed-key"
    # return contract: body dict passed through + answer mirror + producer keys.
    assert out["writeup"] == "analysis writeup"
    assert out["answer"] == "analysis writeup"
    assert out["smells"][0]["smell"] == "f017"
    assert out["calls"] == 3
    assert out["model"] == "qwen3-analyst"


def test_analyst_extracts_slug_from_dict(fake_analyze: dict[str, Any]) -> None:
    stage = STAGE_REGISTRY["analyst"](_fake_cell(), "k")
    stage({"slug": "EXP-042-paraphrase", "note": "ignored"})
    assert fake_analyze["slug"] == "EXP-042-paraphrase"


# --------------------------------------------------------------------------- #
# maintainer                                                                   #
# --------------------------------------------------------------------------- #


@pytest.fixture
def fake_maintain(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    captured: dict[str, Any] = {}

    def _fake(**kwargs: Any) -> dict[str, Any]:
        captured.update(kwargs)
        return {
            "task": kwargs["task"],
            "passed": True,
            "tool_calls": 7,
            "stop": "stop",
            "diff_summary": "edited foo.py; tests green",
            "verifier_verdict": {"valid": True},
        }

    monkeypatch.setattr("lab.bodies.maintainer.maintainer.maintain", _fake)
    return captured


def test_maintainer_dispatches_task_workspace_and_test_cmd(fake_maintain: dict[str, Any]) -> None:
    extra = {
        "maintainer_workspace": "/data/lab/scratch/ws1",
        "maintainer_test_cmd": "pytest -q -k widget",
        "maintainer_max_tool_calls": 10,
        "stage_timeout_sec": 60,
    }
    stage = STAGE_REGISTRY["maintainer"](_fake_cell(extra, model="qwen3-mtn"), "mtn-key")
    out = stage("Fix the failing widget test")
    assert fake_maintain["task"] == "Fix the failing widget test"
    assert fake_maintain["workspace"] == "/data/lab/scratch/ws1"
    assert fake_maintain["test_cmd"] == "pytest -q -k widget"
    assert fake_maintain["max_tool_calls"] == 10
    assert fake_maintain["timeout"] == 60
    assert fake_maintain["model"] == "qwen3-mtn"
    assert fake_maintain["litellm_key"] == "mtn-key"
    assert out["passed"] is True
    assert out["answer"] == "edited foo.py; tests green"
    assert out["calls"] == 7


def test_maintainer_default_test_cmd(fake_maintain: dict[str, Any]) -> None:
    stage = STAGE_REGISTRY["maintainer"](_fake_cell({"maintainer_workspace": "/tmp/ws"}), "k")
    stage("do the thing")
    assert fake_maintain["test_cmd"] == "pytest -q"


# --------------------------------------------------------------------------- #
# comms (digest default / triage on demand)                                    #
# --------------------------------------------------------------------------- #


@pytest.fixture
def fake_comms(monkeypatch: pytest.MonkeyPatch) -> dict[str, dict[str, Any]]:
    calls: dict[str, dict[str, Any]] = {"digest": {}, "triage": {}}

    def _fake_digest(**kwargs: Any) -> dict[str, Any]:
        calls["digest"].update(kwargs)
        return {
            "digest_text": "3 open recs; all green",
            "push": "proposed",
            "recs": 3,
            "tool_calls": 2,
            "stop": "stop",
        }

    def _fake_triage(**kwargs: Any) -> dict[str, Any]:
        calls["triage"].update(kwargs)
        return {
            "drafts": [{"draft_id": "d1"}],
            "send": "blocked",
            "tool_calls": 4,
            "stop": "stop",
        }

    monkeypatch.setattr("lab.bodies.comms.comms.digest", _fake_digest)
    monkeypatch.setattr("lab.bodies.comms.comms.triage", _fake_triage)
    return calls


def test_comms_defaults_to_digest(fake_comms: dict[str, dict[str, Any]]) -> None:
    stage = STAGE_REGISTRY["comms"](_fake_cell(model="qwen3-comms"), "comms-key")
    out = stage("ignored upstream payload")
    assert fake_comms["digest"]["model"] == "qwen3-comms"
    assert fake_comms["digest"]["litellm_key"] == "comms-key"
    assert fake_comms["triage"] == {}  # triage not called
    assert out["comms_action"] == "digest"
    assert out["answer"] == "3 open recs; all green"
    assert out["push"] == "proposed"
    assert out["calls"] == 2


def test_comms_triage_action(fake_comms: dict[str, dict[str, Any]]) -> None:
    extra = {"comms_action": "triage", "comms_max_tool_calls": 9, "stage_timeout_sec": 45}
    stage = STAGE_REGISTRY["comms"](_fake_cell(extra), "k")
    out = stage(None)
    assert fake_comms["triage"]["max_tool_calls"] == 9
    assert fake_comms["triage"]["timeout"] == 45
    assert fake_comms["digest"] == {}  # digest not called
    assert out["comms_action"] == "triage"
    assert out["answer"] == "blocked"  # send disposition mirrored as the claim
    assert out["drafts"][0]["draft_id"] == "d1"
    assert out["calls"] == 4


# --------------------------------------------------------------------------- #
# ops                                                                          #
# --------------------------------------------------------------------------- #


@pytest.fixture
def fake_diagnose(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    captured: dict[str, Any] = {}

    def _fake(**kwargs: Any) -> dict[str, Any]:
        captured.update(kwargs)
        return {
            "summary": "disk 82%, all services up",
            "findings": [{"name": "ops_disk"}],
            "proposed_actions": [],
            "applied": [],
            "tool_calls": 5,
            "stop": "stop",
            "verifier_verdict": {"valid": True},
        }

    monkeypatch.setattr("lab.bodies.ops.ops.diagnose", _fake)
    return captured


def test_ops_focus_from_string_input(fake_diagnose: dict[str, Any]) -> None:
    stage = STAGE_REGISTRY["ops"](_fake_cell(model="qwen3-ops"), "ops-key")
    out = stage("disk")
    assert fake_diagnose["focus"] == "disk"
    assert fake_diagnose["model"] == "qwen3-ops"
    assert fake_diagnose["litellm_key"] == "ops-key"
    assert out["answer"] == "disk 82%, all services up"
    assert out["applied"] == []
    assert out["calls"] == 5


def test_ops_focus_falls_back_to_config(fake_diagnose: dict[str, Any]) -> None:
    extra = {"ops_focus": "gpu", "ops_max_tool_calls": 6, "stage_timeout_sec": 20}
    stage = STAGE_REGISTRY["ops"](_fake_cell(extra), "k")
    stage("")  # empty string -> use config default
    assert fake_diagnose["focus"] == "gpu"
    assert fake_diagnose["max_tool_calls"] == 6
    assert fake_diagnose["timeout"] == 20
