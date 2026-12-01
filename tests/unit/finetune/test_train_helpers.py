"""Unit tests for the pure, torch-free helpers in lab.finetune.train.

These pin the recipe knobs (DoRA toggle, smoke max_steps branch) without loading
unsloth/torch — mirroring tests/unit/ft/test_dora_flag.py for the reference script.
"""

from __future__ import annotations

from pathlib import Path

from lab.finetune.config import FinetuneConfig
from lab.finetune.train import build_peft_kwargs, build_sft_config_kwargs


def _cfg(**over: object) -> FinetuneConfig:
    base: dict[str, object] = {"name": "a-b", "dataset_path": Path("/tmp/d.jsonl")}
    base.update(over)
    return FinetuneConfig(**base)  # type: ignore[arg-type]


def test_peft_kwargs_default_is_lora() -> None:
    kw = build_peft_kwargs(_cfg())
    assert kw["use_dora"] is False
    assert kw["r"] == 16
    assert kw["lora_alpha"] == 32
    assert kw["target_modules"] == [
        "q_proj",
        "k_proj",
        "v_proj",
        "o_proj",
        "gate_proj",
        "up_proj",
        "down_proj",
    ]


def test_peft_kwargs_dora_toggle() -> None:
    assert build_peft_kwargs(_cfg(use_dora=True))["use_dora"] is True


def test_sft_full_run_uses_epochs_not_max_steps(tmp_path: Path) -> None:
    kw = build_sft_config_kwargs(_cfg(epochs=3.0), tmp_path)
    assert kw["num_train_epochs"] == 3.0
    assert "max_steps" not in kw
    assert kw["save_strategy"] == "epoch"


def test_sft_smoke_gate_sets_max_steps(tmp_path: Path) -> None:
    kw = build_sft_config_kwargs(_cfg(max_steps=2), tmp_path)
    assert kw["max_steps"] == 2
    assert "num_train_epochs" not in kw
    # smoke: no epoch checkpoint, verbose logging
    assert kw["save_strategy"] == "no"
    assert kw["logging_steps"] == 1
