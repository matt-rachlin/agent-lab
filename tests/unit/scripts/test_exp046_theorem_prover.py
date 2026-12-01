"""Unit tests for the arg/manifest-loading surface of
``scripts/exp046_theorem_prover.py``.

These cover the dispatch-wiring contract that EXP-046d depends on: the
driver must accept ``--suite-manifest / --exp-slug / --pre-reg /
--n-tasks / --n-seeds / --smoke`` and must load BOTH the miniF2F valid
(EXP-046/046c) and test (EXP-046d) manifests, which share a byte-identical
schema. No model, Lean, or container calls are exercised — only the
``--validate-manifest-only`` dry path and the pure helpers.
"""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[3]
DRIVER_PATH = _REPO_ROOT / "scripts" / "exp046_theorem_prover.py"
VALID_MANIFEST = _REPO_ROOT / "docs" / "exp" / "_data" / "minif2f-valid-v0.1.yaml"
TEST_MANIFEST = _REPO_ROOT / "docs" / "exp" / "_data" / "minif2f-test-v0.1.yaml"


def _import_driver():  # type: ignore[no-untyped-def]
    """Import the script-style driver from its path under a stable name."""
    name = "exp046_theorem_prover"
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, DRIVER_PATH)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def driver():  # type: ignore[no-untyped-def]
    return _import_driver()


# ---------- manifest loading ----------


@pytest.mark.parametrize("manifest", [VALID_MANIFEST, TEST_MANIFEST])
def test_load_tasks_parses_both_manifests(driver, manifest: Path) -> None:  # type: ignore[no-untyped-def]
    tasks = driver._load_tasks(manifest)
    assert len(tasks) == 244
    t = tasks[0]
    assert t.slug
    assert t.category
    assert t.formal_statement


def test_both_manifests_share_category_schema(driver) -> None:  # type: ignore[no-untyped-def]
    valid_cats = {t.category for t in driver._load_tasks(VALID_MANIFEST)}
    test_cats = {t.category for t in driver._load_tasks(TEST_MANIFEST)}
    # Test split's categories must be a subset of what the valid-split
    # measurement shape already handles (no unseen stratum).
    assert test_cats <= valid_cats


# ---------- cell-selection policy ----------


def test_select_full_sweep(driver) -> None:  # type: ignore[no-untyped-def]
    tasks = driver._load_tasks(TEST_MANIFEST)
    sel, seeds = driver._select_tasks_and_seeds(tasks, smoke=False, n_tasks=244, n_seeds=8)
    assert len(sel) == 244
    assert seeds == list(range(8))
    assert len(sel) * len(seeds) == 1952


def test_select_smoke_unchanged(driver) -> None:  # type: ignore[no-untyped-def]
    tasks = driver._load_tasks(VALID_MANIFEST)
    sel, seeds = driver._select_tasks_and_seeds(tasks, smoke=True, n_tasks=244, n_seeds=8)
    # Smoke policy preserved from EXP-046/046c: first 6 tasks x seed 0.
    assert len(sel) == 6
    assert seeds == [0]


def test_select_n_tasks_cap(driver) -> None:  # type: ignore[no-untyped-def]
    tasks = driver._load_tasks(TEST_MANIFEST)
    sel, seeds = driver._select_tasks_and_seeds(tasks, smoke=False, n_tasks=10, n_seeds=4)
    assert len(sel) == 10
    assert seeds == [0, 1, 2, 3]


# ---------- --validate-manifest-only dry path (no model / Lean / ExpRun) ----------


def _run_validate(manifest: Path, *extra: str) -> dict:
    result = subprocess.run(
        [
            sys.executable,
            str(DRIVER_PATH),
            "--suite-manifest",
            str(manifest),
            "--validate-manifest-only",
            *extra,
        ],
        check=False,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


def test_validate_manifest_only_test_split_full() -> None:
    out = _run_validate(
        TEST_MANIFEST,
        "--exp-slug",
        "EXP-046d",
        "--pre-reg",
        "docs/exp/EXP-046d-l1-cross-eval-minif2f-test.md",
        "--n-tasks",
        "244",
        "--n-seeds",
        "8",
    )
    assert out["manifest_task_count"] == 244
    assert out["selected_tasks"] == 244
    assert out["planned_cells"] == 1952
    assert out["exp_slug"] == "EXP-046d"
    assert sum(out["categories"].values()) == 244


def test_validate_manifest_only_valid_split_default() -> None:
    out = _run_validate(VALID_MANIFEST)
    assert out["manifest_task_count"] == 244
    assert out["exp_slug"] == "EXP-046"  # default preserved


def test_validate_manifest_only_smoke() -> None:
    out = _run_validate(TEST_MANIFEST, "--smoke")
    assert out["smoke"] is True
    assert out["selected_tasks"] == 6
    assert out["seeds"] == [0]
    assert out["planned_cells"] == 6
