"""Smoke tests for the DoRA toggle on the qwen3-4b tool-call SFT recipe
(EXP-037 / Phase 0 #4, agent-build-2026-06-18).

Pins:

1. ``/data/lab/ft/train_toolcall_qlora.py`` exposes ``--use-dora``
   (default False) and a ``build_peft_kwargs`` helper that materializes
   the right LoraConfig kwargs for both flag values.
2. ``conf/sweep/exp-037-dora-vs-lora-toolcall.yaml`` resolves to exactly
   two arms (lora + dora) with the expected ``use_dora`` extra-key
   payload and matching seed-keyed model ids on each arm.

Same load-by-importlib pattern as
``test_build_sft_dataset_excludes_brutal.py`` — the FT scripts live at
``/data/lab/ft/`` per existing convention, so we skip if the host
doesn't have them. We do NOT import unsloth/torch and we do NOT call
``main()``."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

_TRAIN_SCRIPT = Path("/data/lab/ft/train_toolcall_qlora.py")
_SWEEP_YAML = (
    Path(__file__).resolve().parents[3] / "conf" / "sweep" / "exp-037-dora-vs-lora-toolcall.yaml"
)


def _load_train_script():
    if not _TRAIN_SCRIPT.exists():
        pytest.skip(f"{_TRAIN_SCRIPT} not present on this host")
    spec = importlib.util.spec_from_file_location("_train_toolcall_qlora", _TRAIN_SCRIPT)
    assert spec is not None
    assert spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["_train_toolcall_qlora"] = mod
    # Soft imports: parse_args + build_peft_kwargs do not touch
    # unsloth/torch at import time (the heavy imports live above and
    # take time but are GPU-free).
    spec.loader.exec_module(mod)
    return mod


def test_parser_exposes_use_dora_flag() -> None:
    mod = _load_train_script()
    # parse_args() builds a parser + calls parse; introspect via a probe.
    ns_default = _probe_parse(mod, [])
    assert ns_default.use_dora is False, "default must preserve existing LoRA recipe"
    ns_dora = _probe_parse(mod, ["--use-dora"])
    assert ns_dora.use_dora is True


def _probe_parse(mod, argv: list[str]):
    """Run parse_args with controlled argv (avoids reading sys.argv from pytest)."""
    import sys as _sys

    saved = _sys.argv
    try:
        _sys.argv = ["train_toolcall_qlora.py", *argv]
        return mod.parse_args()
    finally:
        _sys.argv = saved


def test_build_peft_kwargs_lora_default() -> None:
    mod = _load_train_script()
    args = _probe_parse(mod, [])
    kw = mod.build_peft_kwargs(args)
    assert kw["use_dora"] is False
    # Recipe knobs the rest of the lab depends on must remain pinned.
    assert kw["r"] == 16
    assert kw["lora_alpha"] == 32
    assert kw["lora_dropout"] == 0
    assert kw["bias"] == "none"
    assert kw["use_gradient_checkpointing"] == "unsloth"
    assert kw["use_rslora"] is False
    assert kw["loftq_config"] is None
    assert set(kw["target_modules"]) == {
        "q_proj",
        "k_proj",
        "v_proj",
        "o_proj",
        "gate_proj",
        "up_proj",
        "down_proj",
    }


def test_build_peft_kwargs_dora_on() -> None:
    mod = _load_train_script()
    args = _probe_parse(mod, ["--use-dora"])
    kw = mod.build_peft_kwargs(args)
    assert kw["use_dora"] is True
    # Everything else must remain identical — the flag is a flip, not a
    # recipe rewrite. Differing knobs would invalidate EXP-037's
    # "DoRA-vs-LoRA at fixed compute" framing.
    assert kw["r"] == 16
    assert kw["lora_alpha"] == 32
    assert kw["use_rslora"] is False


def test_build_peft_kwargs_only_use_dora_differs() -> None:
    """Hard-pin the EXP-037 fairness contract: lora kwargs == dora kwargs
    modulo ``use_dora``. Any drift means the A/B is no longer apples-to-apples
    and the H1 is unidentifiable."""
    mod = _load_train_script()
    lora_kw = mod.build_peft_kwargs(_probe_parse(mod, []))
    dora_kw = mod.build_peft_kwargs(_probe_parse(mod, ["--use-dora"]))
    diff_keys = {k for k in lora_kw if lora_kw[k] != dora_kw.get(k)}
    assert diff_keys == {"use_dora"}, f"unexpected drift: {diff_keys}"


# ---------------------------------------------------------------------
# Sweep yaml shape — two arms, paired-seed model ids.
# ---------------------------------------------------------------------


def test_sweep_yaml_loads_and_has_two_arms() -> None:
    if not _SWEEP_YAML.exists():
        pytest.skip(f"{_SWEEP_YAML} not present")
    from lab.sweep.config import load_sweep

    cfg = load_sweep(_SWEEP_YAML)
    assert cfg.experiment.slug == "EXP-037"
    assert cfg.tasks.suite == "bfcl-v3-ast"
    assert cfg.seeds == [1, 2, 3, 4, 5, 6, 7, 8]
    # Two arms — exactly.
    assert len(cfg.configs) == 2
    names = sorted(c.name for c in cfg.configs)
    assert names == ["dora-greedy-1024", "lora-greedy-1024"]
    by_name = {c.name: c for c in cfg.configs}
    assert by_name["lora-greedy-1024"].extra == {"arm": "lora", "use_dora": False}
    assert by_name["dora-greedy-1024"].extra == {"arm": "dora", "use_dora": True}


def test_sweep_yaml_resolves_paired_arm_models() -> None:
    if not _SWEEP_YAML.exists():
        pytest.skip(f"{_SWEEP_YAML} not present")
    from lab.sweep.config import load_sweep

    cfg = load_sweep(_SWEEP_YAML)
    lora_models = [m for m in cfg.models if "-lora-s" in m]
    dora_models = [m for m in cfg.models if "-dora-s" in m]
    # 8 seeds per arm, paired.
    assert len(lora_models) == 8
    assert len(dora_models) == 8
    lora_seeds = sorted(int(m.rsplit("-s", 1)[1]) for m in lora_models)
    dora_seeds = sorted(int(m.rsplit("-s", 1)[1]) for m in dora_models)
    assert lora_seeds == [1, 2, 3, 4, 5, 6, 7, 8]
    assert dora_seeds == [1, 2, 3, 4, 5, 6, 7, 8]
