"""Unit tests for the ``stats_consult`` agent_as_tool wrapper (Wave 2A).

Validates the FastMCP tool's argument validation, the ``data`` coercion
(dict / JSON string / None / malformed), the lazy-import / consult-error
surface, and the registration in ``TOOL_SERVERS``.

``lab.bodies.stats_consultant.body.consult`` is monkeypatched so the
underlying body never actually runs.
"""

from __future__ import annotations

from typing import Any

import pytest

from lab.agent.tools import TOOL_SERVERS
from lab.agent.tools.stats_consult import stats_consult
from lab.bodies.stats_consultant.body import StatsConsultation


def _ok_consultation(**overrides: Any) -> StatsConsultation:
    base = StatsConsultation(
        test_used="ttest_rel",
        result={"p_value": 0.04},
        interpretation="ok",
        assumptions_checked=["paired"],
        confidence=0.7,
        tool_calls=1,
        stop="stop",
        raw_answer="...",
        mode="prompt",
    )
    for k, v in overrides.items():
        setattr(base, k, v)
    return base


@pytest.fixture
def fake_consult(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    captured: dict[str, Any] = {}

    def _fake(**kwargs: Any) -> StatsConsultation:
        captured.update(kwargs)
        return _ok_consultation()

    monkeypatch.setattr("lab.bodies.stats_consultant.body.consult", _fake)
    return captured


def test_registered_in_tool_servers() -> None:
    assert TOOL_SERVERS["stats_consult"] == "lab.agent.tools.stats_consult"


def test_empty_question_returns_error() -> None:
    res = stats_consult(question="")
    assert res["error"] == "question must be a non-empty string"
    assert res["test_used"] == ""
    assert res["confidence"] == 0.0


def test_whitespace_question_returns_error() -> None:
    res = stats_consult(question="   \n  ")
    assert res["error"] == "question must be a non-empty string"


def test_bad_timeout_returns_error() -> None:
    res = stats_consult(question="q", timeout_sec=-1)
    assert res["error"] is not None
    assert "timeout_sec" in res["error"]


def test_too_big_timeout_returns_error() -> None:
    res = stats_consult(question="q", timeout_sec=999999)
    assert res["error"] is not None
    assert "timeout_sec" in res["error"]


def test_bad_iterations_returns_error() -> None:
    res = stats_consult(question="q", max_iterations=0)
    assert res["error"] is not None
    assert "max_iterations" in res["error"]


def test_basic_call_passes_through(fake_consult: dict[str, Any]) -> None:
    res = stats_consult(question="paired test for A vs B", model="custom-model")
    assert res["error"] is None
    assert res["test_used"] == "ttest_rel"
    assert res["interpretation"] == "ok"
    assert res["confidence"] == 0.7
    assert res["consult_mode"] == "prompt"
    assert res["tool_calls"] == 1
    assert fake_consult["question"] == "paired test for A vs B"
    assert fake_consult["data"] is None
    assert fake_consult["model"] == "custom-model"
    assert fake_consult["mode"] == "auto"


def test_dict_data_threaded(fake_consult: dict[str, Any]) -> None:
    stats_consult(question="q", data={"A": [0.1, 0.2], "B": [0.15, 0.18]})
    assert fake_consult["data"] == {"A": [0.1, 0.2], "B": [0.15, 0.18]}


def test_json_string_data_threaded(fake_consult: dict[str, Any]) -> None:
    stats_consult(question="q", data='{"X": [1.0, 2.0, 3.0]}')
    assert fake_consult["data"] == {"X": [1.0, 2.0, 3.0]}


def test_empty_json_string_treated_as_none(fake_consult: dict[str, Any]) -> None:
    stats_consult(question="q", data="")
    assert fake_consult["data"] is None


def test_malformed_json_string_returns_error() -> None:
    res = stats_consult(question="q", data="{bad json")
    assert res["error"] is not None
    assert "not valid JSON" in res["error"]


def test_json_decoding_to_non_object_returns_error() -> None:
    res = stats_consult(question="q", data="[1, 2, 3]")
    assert res["error"] is not None
    assert "must decode to an object" in res["error"]


def test_malformed_dict_entries_dropped(fake_consult: dict[str, Any]) -> None:
    stats_consult(
        question="q",
        data={
            "A": [0.1, 0.2],  # ok
            "B": ["totally not a number"],  # dropped — float() raises
            "C": "not a list",  # dropped — wrong type
        },
    )
    assert fake_consult["data"] == {"A": [0.1, 0.2]}


def test_all_entries_dropped_becomes_none(fake_consult: dict[str, Any]) -> None:
    stats_consult(question="q", data={"A": ["totally not a number"], "B": "not a list"})
    assert fake_consult["data"] is None


def test_unsupported_data_type_returns_error() -> None:
    res = stats_consult(question="q", data=42)  # type: ignore[arg-type]
    assert res["error"] is not None
    assert "data must be" in res["error"]


def test_consult_exception_surfaces_as_error(monkeypatch: pytest.MonkeyPatch) -> None:
    def _raise(**_kwargs: Any) -> StatsConsultation:
        raise RuntimeError("model went away")

    monkeypatch.setattr("lab.bodies.stats_consultant.body.consult", _raise)
    res = stats_consult(question="q")
    assert res["error"] is not None
    assert "RuntimeError" in res["error"]
    assert "model went away" in res["error"]
    # On error the consultation fields are zeroed out — caller can detect.
    assert res["test_used"] == ""
    assert res["confidence"] == 0.0
