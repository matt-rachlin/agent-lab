"""Pins the explicit-exclusion contract for build_sft_dataset per 2026-06-15 audit P4.2.

The brutal suite must NEVER end up in the SFT mix — F-021's clean-held-out
H2 claim depends on it. The previous implementation relied on a temporal
accident (no verified brutal trajectories existed at training time);
this test pins the explicit code-level exclusion."""

import importlib.util
import sys
from pathlib import Path

# Tests will be skipped at collection if /data/lab/ft/ isn't importable — that's fine.
# Test the INCLUDED_SUITES + EXCLUDED_SUITES constants without needing the DB.
_BUILD_SFT_PATH = Path("/data/lab/ft/build_sft_dataset.py")


def _load():
    if not _BUILD_SFT_PATH.exists():
        return None
    spec = importlib.util.spec_from_file_location("_build_sft", _BUILD_SFT_PATH)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["_build_sft"] = mod
    spec.loader.exec_module(mod)
    return mod


def test_included_and_excluded_lists_disjoint():
    mod = _load()
    if mod is None:
        import pytest

        pytest.skip("/data/lab/ft/build_sft_dataset.py not present")
    assert hasattr(mod, "INCLUDED_SUITES")
    assert hasattr(mod, "EXCLUDED_SUITES")
    assert not (set(mod.INCLUDED_SUITES) & set(mod.EXCLUDED_SUITES))


def test_brutal_in_excluded():
    mod = _load()
    if mod is None:
        import pytest

        pytest.skip("/data/lab/ft/build_sft_dataset.py not present")
    assert "pbs-agent-brutal-v0.1" in mod.EXCLUDED_SUITES


def test_constraint_v02_and_v03_excluded():
    mod = _load()
    if mod is None:
        import pytest

        pytest.skip("/data/lab/ft/build_sft_dataset.py not present")
    assert "pbs-agent-constraint-v0.2" in mod.EXCLUDED_SUITES
    assert "pbs-agent-constraint-v0.3" in mod.EXCLUDED_SUITES
