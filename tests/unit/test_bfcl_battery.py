"""Stage 0b #9 — independent re-grade path (BFCL battery)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import httpx
import pytest

from lab.eval import bfcl_battery
from lab.eval.bfcl_battery import _independent_grade, _load


def _tc(name: str) -> dict[str, object]:
    return {"function": {"name": name, "arguments": "{}"}}


def test_independent_grade_matches_expected_name():
    assert _independent_grade([_tc("f")], [{"f": {"x": [1]}}])


def test_independent_grade_fails_on_wrong_name():
    assert not _independent_grade([_tc("g")], [{"f": {"x": [1]}}])


def test_independent_grade_fails_on_no_call():
    assert not _independent_grade([], [{"f": {"x": [1]}}])


# ---------------------------------------------------------------------------
# _load: exact-N, category-balanced (audit correctness #19)
# ---------------------------------------------------------------------------


class _FakeRubric:
    def __init__(self, category: str) -> None:
        self.raw_functions: list[dict[str, Any]] = []
        self.ground_truth: list[dict[str, Any]] = []
        self.bfcl_category = category


class _FakeTask:
    def __init__(self, category: str, idx: int) -> None:
        self.input = f"{category}-{idx}"
        self.system = ""
        self.tools: list[dict[str, Any]] = []
        self.rubric = _FakeRubric(category)


def _patch_loader(monkeypatch: pytest.MonkeyPatch, per_cat: int) -> None:
    def fake_loader(cats: list[str], *, limit_per_category: int) -> list[_FakeTask]:
        out: list[_FakeTask] = []
        for c in cats:
            for i in range(min(limit_per_category, per_cat)):
                out.append(_FakeTask(c, i))
        return out

    monkeypatch.setattr(bfcl_battery, "load_bfcl_tasks", fake_loader)


def test_load_delivers_exactly_n_not_undercounted(monkeypatch: pytest.MonkeyPatch) -> None:
    # 4 categories, n=30: floor(30/4)=7 -> 28 (the old under-count). Must be 30.
    _patch_loader(monkeypatch, per_cat=100)
    tasks = _load(30)
    assert len(tasks) == 30


def test_load_returns_all_when_fewer_available(monkeypatch: pytest.MonkeyPatch) -> None:
    # Only 2 per category available (8 total) but 30 requested -> all 8, no crash.
    _patch_loader(monkeypatch, per_cat=2)
    tasks = _load(30)
    assert len(tasks) == 8


# ---------------------------------------------------------------------------
# _call: infra errors are distinguished from model failures (#19)
# ---------------------------------------------------------------------------


@dataclass
class _FakeSettings:
    litellm_url: str = "http://test-proxy:4000"
    litellm_key: str = "k"


def _bfcl_task() -> Any:
    return bfcl_battery._Task(
        input="q",
        system="",
        tools=[],
        raw_functions=[],
        ground_truth=[{"f": {}}],
        category="simple",
    )


def test_call_flags_infra_error_on_transport_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(**_: Any) -> Any:
        raise httpx.ConnectError("proxy down")

    monkeypatch.setattr(bfcl_battery, "call_litellm_chat", boom)
    ast, indep, emitted, infra = bfcl_battery._call(
        _FakeSettings(), "k", "some-model", _bfcl_task(), seed=1, system="", tool_choice="required"
    )
    assert infra is True, "a transport error must be flagged as infra, not model failure"
    assert (ast, indep, emitted) == (False, False, False)


def test_call_no_infra_on_normal_response(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        bfcl_battery,
        "call_litellm_chat",
        lambda **_: ({"choices": [{"message": {"tool_calls": []}}]}, 1),
    )
    monkeypatch.setattr(bfcl_battery, "grade_bfcl_response", lambda **_: {"valid": False})
    *_rest, infra = bfcl_battery._call(
        _FakeSettings(), "k", "some-model", _bfcl_task(), seed=1, system="", tool_choice="required"
    )
    assert infra is False
