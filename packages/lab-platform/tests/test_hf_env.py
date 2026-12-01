"""HF-cache pinning tests — the /data-symlink guard. CPU-only, no heavy imports."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from lab.platform import hf_env
from lab.platform.hf_env import pin_hf_cache


def test_pin_sets_hf_env_when_unset(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("HF_HOME", raising=False)
    monkeypatch.delenv("HF_HUB_CACHE", raising=False)
    root = pin_hf_cache()
    import os

    assert os.environ["HF_HOME"] == str(root)
    assert os.environ["HF_HUB_CACHE"] == str(root / "hub")


def test_pin_repoints_a_data_symlink_target(monkeypatch: pytest.MonkeyPatch) -> None:
    # The box default HF cache resolves onto /data RAID0 — must be repointed.
    monkeypatch.setenv("HF_HOME", "/data/models/huggingface")
    root = pin_hf_cache()
    import os

    assert os.environ["HF_HOME"] == str(root)
    assert not os.environ["HF_HOME"].startswith("/data")


def test_pin_respects_a_deliberate_non_data_override(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HF_HOME", "/home/somebody/custom-hf")
    monkeypatch.setenv("HF_HUB_CACHE", "/home/somebody/custom-hf/hub")
    pin_hf_cache()
    import os

    # A caller's non-/data choice is respected (not clobbered) unless force=True.
    assert os.environ["HF_HOME"] == "/home/somebody/custom-hf"


def test_force_overwrites_even_a_non_data_value(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HF_HOME", "/home/somebody/custom-hf")
    root = pin_hf_cache(force=True)
    import os

    assert os.environ["HF_HOME"] == str(root)


# ── gated-repo auth survives the HF_HOME move ────────────────────────────────
# huggingface_hub derives HF_TOKEN_PATH as $HF_HOME/token, so repointing HF_HOME
# at the diffusion cache orphans the box's login token and 401s every GATED repo
# (FLUX.1-dev is the first one the domain loads). pin_hf_cache re-points
# HF_TOKEN_PATH back at the real token file.
def test_pin_keeps_token_discoverable_after_home_move(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    legacy_home = tmp_path / "legacy-hf"
    legacy_home.mkdir()
    (legacy_home / "token").write_text("hf_dummy")
    monkeypatch.setenv("HF_HOME", str(legacy_home))
    monkeypatch.delenv("HF_TOKEN", raising=False)
    monkeypatch.delenv("HF_TOKEN_PATH", raising=False)

    pin_hf_cache(force=True)

    assert os.environ["HF_TOKEN_PATH"] == str(legacy_home / "token")
    assert not os.environ["HF_HOME"].startswith(str(legacy_home))


def test_pin_leaves_token_path_unset_when_no_token_exists(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """No token anywhere → don't point HF_TOKEN_PATH at a non-existent file."""
    monkeypatch.setenv("HF_HOME", str(tmp_path / "empty-hf"))
    monkeypatch.delenv("HF_TOKEN", raising=False)
    monkeypatch.delenv("HF_TOKEN_PATH", raising=False)
    monkeypatch.setattr(hf_env, "_DEFAULT_HF_HOME", tmp_path / "also-empty")
    monkeypatch.setattr(hf_env, "diffusion_cache_root", lambda: tmp_path / "diffusion")

    pin_hf_cache(force=True)

    assert "HF_TOKEN_PATH" not in os.environ


def test_pin_never_clobbers_an_explicit_token_path(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    legacy_home = tmp_path / "legacy-hf"
    legacy_home.mkdir()
    (legacy_home / "token").write_text("hf_dummy")
    monkeypatch.setenv("HF_HOME", str(legacy_home))
    monkeypatch.setenv("HF_TOKEN_PATH", "/home/somebody/my-token")
    monkeypatch.delenv("HF_TOKEN", raising=False)

    pin_hf_cache(force=True)

    assert os.environ["HF_TOKEN_PATH"] == "/home/somebody/my-token"


def test_pin_defers_to_an_explicit_hf_token(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """An in-env HF_TOKEN wins outright; no token-file indirection needed."""
    legacy_home = tmp_path / "legacy-hf"
    legacy_home.mkdir()
    (legacy_home / "token").write_text("hf_dummy")
    monkeypatch.setenv("HF_HOME", str(legacy_home))
    monkeypatch.setenv("HF_TOKEN", "hf_from_env")
    monkeypatch.delenv("HF_TOKEN_PATH", raising=False)

    pin_hf_cache(force=True)

    assert "HF_TOKEN_PATH" not in os.environ


# ── the pin must survive huggingface_hub being imported FIRST ────────────────
# Every test above pins BEFORE the import, which is why none of them could catch
# the 2026-07-15 defect: huggingface_hub freezes each cache path into a module
# constant at ITS import, so a pin that only sets env vars is a silent no-op once
# diffusers (which imports huggingface_hub) has been imported — and every video
# load then resolved against the box-default cache on the /data RAID0 symlink
# (ADR-074 rule 6). These tests import the real huggingface_hub first, then pin.
#
# monkeypatch.setattr restores every constant at teardown, so mutating the real
# module here cannot leak into another test.
def _data_default(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """Point hf_env at a tmp diffusion cache; return the expected root."""
    diffusion_root = tmp_path / "huggingface-diffusion"
    monkeypatch.setattr(hf_env, "diffusion_cache_root", lambda: diffusion_root)
    monkeypatch.setenv("HF_HOME", "/data/models/huggingface")
    monkeypatch.delenv("HF_HUB_CACHE", raising=False)
    monkeypatch.delenv("HF_ASSETS_CACHE", raising=False)
    return diffusion_root


def test_pin_repins_huggingface_hub_constants_imported_first(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The regression: env-only pinning leaves the frozen constant on /data."""
    import huggingface_hub.constants as hub_constants  # imported FIRST (as diffusers does)

    diffusion_root = _data_default(monkeypatch, tmp_path)
    # Simulate the box default: ~/.cache/huggingface is a symlink onto /data RAID0.
    monkeypatch.setattr(hub_constants, "HF_HOME", "/data/models/huggingface")
    monkeypatch.setattr(hub_constants, "HF_HUB_CACHE", "/data/models/huggingface/hub")
    monkeypatch.setattr(hub_constants, "HF_ASSETS_CACHE", "/data/models/huggingface/assets")

    pin_hf_cache()

    # Before the fix these still read /data/... — the env var alone moved nothing.
    assert str(diffusion_root / "hub") == hub_constants.HF_HUB_CACHE
    assert str(diffusion_root) == hub_constants.HF_HOME
    assert str(diffusion_root / "assets") == hub_constants.HF_ASSETS_CACHE


def test_pin_repins_from_import_copies_not_just_the_constants_module(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """``from ..constants import HF_HUB_CACHE`` copies must move too.

    Rewriting ``huggingface_hub.constants`` alone is not sufficient: a module that
    took a ``from``-import holds its own binding, which keeps the stale /data value.
    """
    from huggingface_hub.utils import _cache_manager

    diffusion_root = _data_default(monkeypatch, tmp_path)
    monkeypatch.setattr(_cache_manager, "HF_HUB_CACHE", "/data/models/huggingface/hub")

    pin_hf_cache()

    # getattr, not attribute access: HF_HUB_CACHE is a private re-import mypy
    # (correctly) refuses to see as an exported attribute of this module.
    assert getattr(_cache_manager, "HF_HUB_CACHE") == str(diffusion_root / "hub")  # noqa: B009


def test_pin_respects_a_deliberate_non_data_constant(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A constant already pointing off /data is a caller's choice — don't clobber."""
    import huggingface_hub.constants as hub_constants

    _data_default(monkeypatch, tmp_path)
    monkeypatch.setattr(hub_constants, "HF_HUB_CACHE", "/home/somebody/custom-hf/hub")

    pin_hf_cache()

    assert hub_constants.HF_HUB_CACHE == "/home/somebody/custom-hf/hub"


def test_force_repins_even_a_non_data_constant(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    import huggingface_hub.constants as hub_constants

    diffusion_root = _data_default(monkeypatch, tmp_path)
    monkeypatch.setattr(hub_constants, "HF_HUB_CACHE", "/home/somebody/custom-hf/hub")

    pin_hf_cache(force=True)

    assert str(diffusion_root / "hub") == hub_constants.HF_HUB_CACHE


def test_repin_never_triggers_a_lazy_module_import(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Probing must read ``__dict__``, never ``getattr`` — lazy modules import on miss.

    ``transformers`` / ``diffusers`` are ``_LazyModule``s whose ``__getattr__``
    imports a submodule to resolve an unknown name. A ``getattr``-based probe
    therefore drags in the model zoo as a side effect of pinning a cache path —
    which on this box crashed the pin outright via an unrelated timm/transformers
    incompatibility (2026-07-15). This double explodes on any ``__getattr__``.
    """
    import sys
    import types

    class _ExplodingLazyModule(types.ModuleType):
        def __getattr__(self, name: str) -> object:
            raise AssertionError(f"lazy __getattr__ triggered for {name!r} — use __dict__")

    lazy = _ExplodingLazyModule("transformers.fake_lazy")
    # A real, already-bound global: this one MUST still be repinned.
    lazy.__dict__["HF_HOME"] = "/data/models/huggingface"
    monkeypatch.setitem(sys.modules, "transformers.fake_lazy", lazy)
    diffusion_root = _data_default(monkeypatch, tmp_path)

    pin_hf_cache()  # must not raise

    assert lazy.__dict__["HF_HOME"] == str(diffusion_root)


def test_repin_ignores_unrelated_modules(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Only the HF packages are rewritten — a same-named global elsewhere is safe."""
    import sys
    import types

    decoy = types.ModuleType("transformers_lookalike")
    setattr(decoy, "HF_HUB_CACHE", "/data/somewhere/hub")  # noqa: B010 - dynamic module global
    monkeypatch.setitem(sys.modules, "transformers_lookalike", decoy)
    _data_default(monkeypatch, tmp_path)

    pin_hf_cache()

    assert getattr(decoy, "HF_HUB_CACHE") == "/data/somewhere/hub"  # noqa: B009
