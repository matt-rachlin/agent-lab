"""Smoke tests for the preference-learning + merge scripts under /data/lab/ft/.

Master plan ``docs/plans/master-2026-06-17.md`` §2 rows 1-2. These scripts are
out-of-tree (the lab's FT scripts live at ``/data/lab/ft/`` per existing
convention — see ``test_build_sft_dataset_excludes_brutal.py`` for the same
load-by-importlib pattern), so we skip if the host doesn't have them.

These are smoke-only — they assert the entry point exists and that
``parse_args`` accepts the documented flags. We do NOT import unsloth / trl /
torch (no GPU) and we do NOT call ``main()`` (would actually train)."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

_FT_DIR = Path("/data/lab/ft")
_SCRIPTS = {
    "train_dpo": _FT_DIR / "train_dpo.py",
    "train_simpo": _FT_DIR / "train_simpo.py",
    "train_orpo": _FT_DIR / "train_orpo.py",
    "merge_models": _FT_DIR / "merge_models.py",
}


def _load(name: str):
    path = _SCRIPTS[name]
    if not path.exists():
        pytest.skip(f"{path} not present on this host")
    spec = importlib.util.spec_from_file_location(f"_ft_{name}", path)
    assert spec is not None
    assert spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[f"_ft_{name}"] = mod
    # NB: import-time the scripts only do soft imports + argparse setup. The
    # heavy unsloth/trl imports are inside main(), so this is GPU-free.
    spec.loader.exec_module(mod)
    return mod


@pytest.mark.parametrize("name", ["train_dpo", "train_simpo", "train_orpo"])
def test_trainer_script_exposes_main_and_parser(name: str) -> None:
    mod = _load(name)
    assert callable(getattr(mod, "main", None)), f"{name} must expose main()"
    assert callable(getattr(mod, "parse_args", None)), f"{name} must expose parse_args()"
    assert getattr(mod, "DEFAULT_BASE_MODEL", None) == "qwen3-4b-ft-toolcall-q4-latest", (
        f"{name} must default to the lab's SFT'd tool-call model"
    )


@pytest.mark.parametrize("name", ["train_dpo", "train_simpo", "train_orpo"])
def test_trainer_argparser_accepts_canonical_flags(name: str) -> None:
    mod = _load(name)
    # parse_args reads sys.argv; patch it to a no-arg invocation.
    saved = sys.argv
    try:
        sys.argv = [name]
        args = mod.parse_args()
    finally:
        sys.argv = saved

    # Canonical flags every trainer must accept.
    assert hasattr(args, "data")
    assert hasattr(args, "out")
    assert hasattr(args, "model")
    assert hasattr(args, "epochs")
    assert hasattr(args, "lr")
    assert hasattr(args, "seed")
    assert hasattr(args, "run_name")
    # DPO/SimPO/ORPO all expose 'beta' (semantics differ — see each docstring).
    assert hasattr(args, "beta")


def test_merge_models_exposes_main_and_build_config() -> None:
    mod = _load("merge_models")
    assert callable(getattr(mod, "main", None))
    assert callable(getattr(mod, "build_config", None))
    assert callable(getattr(mod, "parse_args", None))
    assert set(mod.STRATEGIES) == {"ties", "dare", "linear", "slerp"}


def test_merge_models_build_config_ties_default() -> None:
    mod = _load("merge_models")
    cfg = mod.build_config(
        models=["base-model", "lora-A", "lora-B"],
        strategy="ties",
        base_model=None,
        weights=None,
        density=0.5,
        dtype="bfloat16",
    )
    assert cfg["merge_method"] == "ties"
    assert cfg["base_model"] == "base-model"  # defaults to first
    assert cfg["dtype"] == "bfloat16"
    # Uniform 1/N weights when --weights omitted.
    weights = [m["parameters"]["weight"] for m in cfg["models"]]
    assert all(abs(w - 1.0 / 3) < 1e-9 for w in weights)


def test_merge_models_build_config_dare_maps_to_dare_ties() -> None:
    mod = _load("merge_models")
    cfg = mod.build_config(
        models=["a", "b"],
        strategy="dare",
        base_model="a",
        weights=[0.6, 0.4],
        density=0.7,
        dtype="bfloat16",
    )
    assert cfg["merge_method"] == "dare_ties"


def test_merge_models_build_config_slerp_requires_two() -> None:
    mod = _load("merge_models")
    with pytest.raises(ValueError, match="slerp requires exactly 2"):
        mod.build_config(
            models=["a", "b", "c"],
            strategy="slerp",
            base_model=None,
            weights=None,
            density=0.5,
            dtype="bfloat16",
        )


def test_merge_models_build_config_linear_no_base() -> None:
    mod = _load("merge_models")
    cfg = mod.build_config(
        models=["a", "b"],
        strategy="linear",
        base_model=None,
        weights=[0.5, 0.5],
        density=0.5,
        dtype="bfloat16",
    )
    assert cfg["merge_method"] == "linear"
    assert "base_model" not in cfg


def test_merge_models_argparser_accepts_strategies() -> None:
    mod = _load("merge_models")
    for strat in ("ties", "dare", "linear", "slerp"):
        args = mod.parse_args(["a", "b", "--strategy", strat, "--out", "/tmp/merge_out"])
        assert args.strategy == strat


def test_merge_models_argparser_rejects_unknown_strategy() -> None:
    mod = _load("merge_models")
    with pytest.raises(SystemExit):
        mod.parse_args(["a", "b", "--strategy", "bogus", "--out", "/tmp/x"])
