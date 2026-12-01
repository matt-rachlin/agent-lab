"""CPU-only golden tests for ai-toolkit LoRA config emission."""

from __future__ import annotations

import pytest
import yaml
from lab.diffusion.training.lora_config import (
    BaseFamily,
    LoRAKind,
    LoRATrainConfig,
    SampleConfig,
)
from pydantic import ValidationError


def _sdxl_char() -> LoRATrainConfig:
    return LoRATrainConfig.preset(
        name="knight-sdxl",
        base_family=BaseFamily.SDXL,
        kind=LoRAKind.CHARACTER,
        dataset_folder="/home/user/lora/knight/dataset",
        output_folder="/home/user/lora/knight/out",
        trigger_word="mychar",
        steps=1800,
        sample_prompts=["mychar standing in a forest"],
    )


def test_sdxl_character_preset_golden_dict() -> None:
    cfg = _sdxl_char()
    d = cfg.to_aitoolkit_dict()
    assert d == {
        "job": "extension",
        "config": {
            "name": "knight-sdxl",
            "process": [
                {
                    "type": "sd_trainer",
                    "training_folder": "/home/user/lora/knight/out",
                    "device": "cuda:0",
                    "network": {"type": "lora", "linear": 16, "linear_alpha": 16},
                    "save": {
                        "dtype": "float16",
                        "save_every": 250,
                        "max_step_saves_to_keep": 4,
                    },
                    "datasets": [
                        {
                            "folder_path": "/home/user/lora/knight/dataset",
                            "caption_ext": "txt",
                            "caption_dropout_rate": 0.05,
                            "cache_latents_to_disk": True,
                            "resolution": [768, 1024],
                        }
                    ],
                    "train": {
                        "batch_size": 1,
                        "steps": 1800,
                        "gradient_accumulation_steps": 1,
                        "train_unet": True,
                        "train_text_encoder": False,
                        "gradient_checkpointing": True,
                        "noise_scheduler": "ddpm",
                        "optimizer": "adamw8bit",
                        "lr": 1e-4,
                        "dtype": "bf16",
                    },
                    "model": {
                        "name_or_path": "stabilityai/stable-diffusion-xl-base-1.0",
                        "low_vram": True,
                        "is_xl": True,
                        "quantize": False,
                    },
                    "sample": {
                        "sampler": "ddpm",
                        "sample_every": 250,
                        "width": 1024,
                        "height": 1024,
                        "prompts": ["mychar standing in a forest"],
                        "neg": "",
                        "seed": 42,
                        "walk_seed": True,
                        "guidance_scale": 4.0,
                        "sample_steps": 20,
                    },
                    "trigger_word": "mychar",
                }
            ],
        },
        "meta": {"name": "knight-sdxl", "version": "1.0"},
    }


def test_to_yaml_roundtrips_to_the_same_dict() -> None:
    cfg = _sdxl_char()
    assert yaml.safe_load(cfg.to_yaml()) == cfg.to_aitoolkit_dict()


def test_zimage_preset_uses_flowmatch_and_fp8_quant() -> None:
    cfg = LoRATrainConfig.preset(
        name="hero-zimage",
        base_family=BaseFamily.Z_IMAGE,
        kind=LoRAKind.STYLE,
        dataset_folder="/home/user/lora/hero/ds",
        output_folder="/home/user/lora/hero/out",
    )
    model = cfg.to_aitoolkit_dict()["config"]["process"][0]["model"]
    train = cfg.to_aitoolkit_dict()["config"]["process"][0]["train"]
    # "zimage", not "z-image": the arch string ai-toolkit registers at the pinned
    # bootstrap commit (extensions_built_in/diffusion_models/z_image/z_image.py:54).
    # "z-image" is the lab's registry id and is NOT a valid ai-toolkit arch.
    assert model["arch"] == "zimage"
    assert model["quantize"] is True
    assert model["low_vram"] is True
    assert train["noise_scheduler"] == "flowmatch"
    # Style preset gets the larger rank.
    assert cfg.network_dim == 32


def test_style_lora_needs_no_trigger_word() -> None:
    cfg = LoRATrainConfig.preset(
        name="s",
        base_family=BaseFamily.SDXL,
        kind=LoRAKind.STYLE,
        dataset_folder="/d",
        output_folder="/o",
    )
    # No trigger_word → the ai-toolkit process block omits the key entirely.
    assert "trigger_word" not in cfg.to_aitoolkit_dict()["config"]["process"][0]


def test_character_lora_requires_trigger_word() -> None:
    with pytest.raises(ValidationError, match="character LoRA requires"):
        LoRATrainConfig(
            name="c",
            base_family=BaseFamily.SDXL,
            kind=LoRAKind.CHARACTER,
            base_model_path="x",
            dataset_folder="/d",
            output_folder="/o",
        )


def test_batch_size_ceiling_enforced() -> None:
    with pytest.raises(ValidationError, match="12 GB safe ceiling"):
        LoRATrainConfig(
            name="c",
            base_family=BaseFamily.SDXL,
            kind=LoRAKind.STYLE,
            base_model_path="x",
            dataset_folder="/d",
            output_folder="/o",
            batch_size=4,
        )


def test_explicit_arch_flags_override_family_defaults() -> None:
    cfg = LoRATrainConfig(
        name="c",
        base_family=BaseFamily.SDXL,
        kind=LoRAKind.STYLE,
        base_model_path="x",
        dataset_folder="/d",
        output_folder="/o",
        arch_flags={"quantize": True},
        sample=SampleConfig(),
    )
    assert cfg.to_aitoolkit_dict()["config"]["process"][0]["model"]["quantize"] is True
