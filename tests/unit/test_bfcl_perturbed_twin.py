"""Unit tests for scripts/bfcl_perturbed_twin.py — _sample_tasks and stratify branch."""

from __future__ import annotations

import importlib.util
import sys
import types
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

# ---------------------------------------------------------------------------
# Import the script module without triggering the httpx / lab.eval heavy deps.
# We patch the two external imports before the module loads.

_SCRIPT = Path(__file__).parents[2] / "scripts" / "bfcl_perturbed_twin.py"

# Stub out the heavy deps so the script imports cleanly in unit-test context.
_httpx_stub = types.ModuleType("httpx")
_httpx_stub.post = MagicMock()  # type: ignore[attr-defined]
_httpx_stub.RequestError = Exception  # type: ignore[attr-defined]
_httpx_stub.HTTPStatusError = Exception  # type: ignore[attr-defined]

_bfcl_stub = types.ModuleType("lab.eval.external.bfcl")
_bfcl_stub.DEFAULT_CATEGORIES = ("simple", "multiple", "parallel", "parallel_multiple")  # type: ignore[attr-defined]
_bfcl_stub.grade_bfcl_response = MagicMock()  # type: ignore[attr-defined]
_bfcl_stub.load_bfcl_tasks = MagicMock()  # type: ignore[attr-defined]

# jobs_status stub
_js_stub = types.ModuleType("jobs_status")


class _FakeJob:
    def __init__(self, *_: Any, **__: Any) -> None:
        # Accept any positional + keyword args. The real Job takes a label,
        # plus check_alive/listen_terminate kwargs. We don't care about
        # values here — this stub is just for tests that import jobs_status.
        pass

    def __enter__(self) -> _FakeJob:
        return self

    def __exit__(self, *_: Any) -> None:
        pass

    def bar(self, *_: Any, **__: Any) -> Any:
        b = MagicMock()
        b.advance = MagicMock()
        return b

    def log(self, *_: Any) -> None:
        pass


_js_stub.Job = _FakeJob  # type: ignore[attr-defined]

sys.modules.setdefault("httpx", _httpx_stub)
sys.modules.setdefault("jobs_status", _js_stub)
# lab.eval.external and sub-path
_lab_stub = types.ModuleType("lab")
_lab_eval_stub = types.ModuleType("lab.eval")
_lab_ext_stub = types.ModuleType("lab.eval.external")
sys.modules.setdefault("lab", _lab_stub)
sys.modules.setdefault("lab.eval", _lab_eval_stub)
sys.modules.setdefault("lab.eval.external", _lab_ext_stub)
sys.modules.setdefault("lab.eval.external.bfcl", _bfcl_stub)

_spec = importlib.util.spec_from_file_location("bfcl_perturbed_twin", _SCRIPT)
assert _spec is not None
assert _spec.loader is not None
_mod = importlib.util.module_from_spec(_spec)
# Must register before exec_module so @dataclass can resolve __module__ -> __dict__
sys.modules["bfcl_perturbed_twin"] = _mod
_spec.loader.exec_module(_mod)  # type: ignore[union-attr]

_sample_tasks = _mod._sample_tasks  # type: ignore[attr-defined]
DEFAULT_CATEGORIES: tuple[str, ...] = _bfcl_stub.DEFAULT_CATEGORIES  # type: ignore[assignment]


# ---------------------------------------------------------------------------
# Helpers


def _make_task(slug: str, category: str = "simple") -> Any:
    """Minimal fake task object with slug + rubric.bfcl_category."""
    t = MagicMock()
    t.slug = slug
    rubric = MagicMock()
    rubric.bfcl_category = category
    t.rubric = rubric
    t.category = category
    return t


def _tasks_fixture() -> list[Any]:
    """20 fake tasks, 5 per category, slug format: <cat>_NN."""
    cats = list(DEFAULT_CATEGORIES)
    out: list[Any] = []
    for cat in cats:
        for i in range(5):
            out.append(_make_task(f"{cat}_{i:02d}", cat))
    return out


# ---------------------------------------------------------------------------
# Tests: non-stratified (original) path


def test_sample_tasks_default_returns_first_n_by_slug() -> None:
    tasks = _tasks_fixture()
    result = _sample_tasks(tasks, 3)
    # Sorted by slug, first 3 — deterministic
    expected_slugs = sorted(t.slug for t in tasks)[:3]
    assert [t.slug for t in result] == expected_slugs


def test_sample_tasks_default_n_larger_than_pool() -> None:
    tasks = _tasks_fixture()
    result = _sample_tasks(tasks, 999)
    assert len(result) == len(tasks)


def test_sample_tasks_default_deterministic() -> None:
    tasks = _tasks_fixture()
    r1 = _sample_tasks(tasks, 7)
    r2 = _sample_tasks(tasks, 7)
    assert [t.slug for t in r1] == [t.slug for t in r2]


# ---------------------------------------------------------------------------
# Tests: stratified path


def test_sample_tasks_stratify_one_per_category() -> None:
    tasks = _tasks_fixture()  # 5 per category, 4 categories
    result = _sample_tasks(tasks, 4, stratify=True, categories=DEFAULT_CATEGORIES)
    # 4 tasks / 4 categories = 1 per category
    assert len(result) == 4
    result_cats = {t.category for t in result}
    assert result_cats == set(DEFAULT_CATEGORIES)


def test_sample_tasks_stratify_correct_per_category_count() -> None:
    tasks = _tasks_fixture()  # 5 per category
    # n=8 -> 8//4 = 2 per category -> 8 total
    result = _sample_tasks(tasks, 8, stratify=True, categories=DEFAULT_CATEGORIES)
    assert len(result) == 8
    cats_seen = [t.category for t in result]
    for cat in DEFAULT_CATEGORIES:
        assert cats_seen.count(cat) == 2


def test_sample_tasks_stratify_picks_first_by_slug_within_category() -> None:
    tasks = _tasks_fixture()
    result = _sample_tasks(tasks, 4, stratify=True, categories=DEFAULT_CATEGORIES)
    per_cat = {t.category: t.slug for t in result}
    # Per category, first-by-slug should be e.g. "multiple_00" not "multiple_04"
    for cat in DEFAULT_CATEGORIES:
        assert per_cat[cat] == f"{cat}_00"


def test_sample_tasks_stratify_deterministic() -> None:
    tasks = _tasks_fixture()
    r1 = _sample_tasks(tasks, 8, stratify=True, categories=DEFAULT_CATEGORIES)
    r2 = _sample_tasks(tasks, 8, stratify=True, categories=DEFAULT_CATEGORIES)
    assert [t.slug for t in r1] == [t.slug for t in r2]


def test_sample_tasks_stratify_flag_off_ignores_category_balance() -> None:
    """With stratify=False, first-N-by-slug may be all from one category."""
    # Construct tasks where 'aaa' slugs are all simple, ensuring they come first.
    tasks = []
    for i in range(5):
        tasks.append(_make_task(f"aaa_{i:02d}", "simple"))
    for cat in ("multiple", "parallel", "parallel_multiple"):
        for i in range(5):
            tasks.append(_make_task(f"zzz_{cat}_{i:02d}", cat))

    result = _sample_tasks(tasks, 4, stratify=False)
    # Without stratify: all 4 come from "simple" category (slug aaa_*)
    assert all(t.category == "simple" for t in result)

    result_strat = _sample_tasks(tasks, 4, stratify=True, categories=DEFAULT_CATEGORIES)
    cats_seen = {t.category for t in result_strat}
    assert cats_seen == set(DEFAULT_CATEGORIES)
