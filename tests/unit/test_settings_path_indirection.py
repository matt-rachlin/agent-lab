"""Pins the path-root indirection contract per 2026-06-15 audit P3.1.

The test asserts that environment overrides flow through Settings to the
derived path fields, so a stranger can re-root the lab onto a different
disk by setting LAB_HOME, LAB_CODE_ROOT, etc.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from lab.core.settings import Settings


def test_default_roots_under_data_lab(monkeypatch: pytest.MonkeyPatch) -> None:
    # Clear any LAB_* root overrides from the ambient environment (CI sets
    # LAB_CODE_ROOT to the checkout) so this test sees the true defaults.
    for var in (
        "LAB_HOME",
        "LAB_DATA_HOME",
        "LAB_CODE_ROOT",
        "LAB_SERVICES_ROOT",
        "LAB_RUNS_ROOT",
        "LAB_MODELS_ROOT",
        "LAB_FT_ROOT",
    ):
        monkeypatch.delenv(var, raising=False)
    s = Settings()
    assert s.home == Path("/data/lab")
    assert s.data_home == Path("/data/lab")
    # code_root defaults under the (asserted-above) home root; assert the
    # derivation rather than repeating the absolute literal.
    assert s.code_root == s.home / "code"
    assert s.services_root == Path("/data/lab/services")
    assert s.runs_root == Path("/data/lab/runs")
    assert s.models_root == Path("/data/lab/models")
    assert s.ft_root == Path("/data/lab/ft")


@pytest.mark.parametrize(
    ("env_var", "field"),
    [
        ("LAB_HOME", "home"),
        ("LAB_DATA_HOME", "data_home"),
        ("LAB_CODE_ROOT", "code_root"),
        ("LAB_SERVICES_ROOT", "services_root"),
        ("LAB_RUNS_ROOT", "runs_root"),
        ("LAB_MODELS_ROOT", "models_root"),
        ("LAB_FT_ROOT", "ft_root"),
    ],
)
def test_env_override(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, env_var: str, field: str
) -> None:
    """Each LAB_* env var should redirect its corresponding Settings field."""
    monkeypatch.setenv(env_var, str(tmp_path))
    s = Settings()
    assert getattr(s, field) == tmp_path


def test_all_overrides_together(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """A stranger should be able to re-root every path at once."""
    monkeypatch.setenv("LAB_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("LAB_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("LAB_CODE_ROOT", str(tmp_path / "code"))
    monkeypatch.setenv("LAB_SERVICES_ROOT", str(tmp_path / "services"))
    monkeypatch.setenv("LAB_RUNS_ROOT", str(tmp_path / "runs"))
    monkeypatch.setenv("LAB_MODELS_ROOT", str(tmp_path / "models"))
    monkeypatch.setenv("LAB_FT_ROOT", str(tmp_path / "ft"))
    s = Settings()
    assert s.home == tmp_path / "home"
    assert s.data_home == tmp_path / "data"
    assert s.code_root == tmp_path / "code"
    assert s.services_root == tmp_path / "services"
    assert s.runs_root == tmp_path / "runs"
    assert s.models_root == tmp_path / "models"
    assert s.ft_root == tmp_path / "ft"
