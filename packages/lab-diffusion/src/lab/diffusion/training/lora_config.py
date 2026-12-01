"""Typed LoRA config → ai-toolkit YAML training config (survey §3 + §6).

ai-toolkit (ostris/ai-toolkit, MIT) is config-file driven: a ``run.py <cfg.yaml>``
where the YAML declares a ``job: extension`` with one ``sd_trainer`` process block
(``network`` / ``save`` / ``datasets`` / ``train`` / ``model`` / ``sample``). This
module builds that dict from a **typed, validated** :class:`LoRATrainConfig` and
emits the YAML — so the 12 GB-safe knobs are chosen from the survey and pinned, not
hand-edited per run.

Two base families, character vs style presets, at the survey's confirmed on-box
settings (survey §2: "SDXL … comfortable" and "Z-Image … LoRA training confirmed on
12 GB, ai-toolkit low-VRAM"; §6 times: SDXL LoRA ~3-5 h, Z-Image ~a few hours):

* **SDXL** — bf16, rank 16 (character) / 32 (style, more capacity for texture),
  1024 longest-edge with 768/1024 buckets, batch 1, gradient checkpointing, 8-bit
  AdamW, LR 1e-4, DDPM noise scheduler. No base quantization needed (SDXL fits
  bf16 at 12 GB). ~1800-2500 steps.
* **Z-Image (Turbo 6B)** — bf16 compute over an **fp8-quantized base** with
  ``low_vram`` layer offload (the confirmed 12 GB path), rank 16/32, FlowMatch
  noise scheduler, LR 1e-4, batch 1, gradient checkpointing. ~1800-2500 steps.

The exact per-family model-architecture flag keys (``is_xl`` for SDXL; the
Z-Image arch flag) live in :data:`_ARCH_FLAGS` and ride the ai-toolkit commit the
bootstrap pins — ai-toolkit's config surface "changes quickly" (survey §3), so they
are data, adjustable without touching the emit logic, and covered by the golden
tests. Pure pydantic + pyyaml; no torch, no ai-toolkit import.
"""

from __future__ import annotations

import enum
from typing import Any

import yaml
from pydantic import BaseModel, Field, model_validator

__all__ = [
    "BaseFamily",
    "LoRAKind",
    "LoRATrainConfig",
    "SampleConfig",
]


class BaseFamily(enum.StrEnum):
    """The base model family a LoRA trains against (drives the arch flags)."""

    SDXL = "sdxl"
    Z_IMAGE = "z-image"


class LoRAKind(enum.StrEnum):
    """Character (subject identity) vs style (texture / rendering) LoRA."""

    CHARACTER = "character"
    STYLE = "style"


#: Per-family ai-toolkit ``model`` block architecture flags + base defaults.
#: These are the keys that move with ai-toolkit's fast-changing config surface;
#: pinned here as data against the bootstrap's ai-toolkit commit.
_ARCH_FLAGS: dict[BaseFamily, dict[str, Any]] = {
    BaseFamily.SDXL: {
        "is_xl": True,
        "quantize": False,  # SDXL fits bf16 on 12 GB — no base quant needed
    },
    BaseFamily.Z_IMAGE: {
        # ai-toolkit's Z-Image arch selector is "zimage" (no hyphen) — verified
        # against the pinned bootstrap commit at
        # extensions_built_in/diffusion_models/z_image/z_image.py:54 (`arch = "zimage"`).
        # NOT "z-image": that is the lab's own registry id (BaseFamily.Z_IMAGE) and
        # is not a valid ai-toolkit arch, which would fail at model-load time.
        "arch": "zimage",
        "quantize": True,  # fp8-quantized base — the confirmed 12 GB low-VRAM path
    },
}

#: Per-family default HF base path (the registry ``path`` of the base entry).
_DEFAULT_BASE_PATH: dict[BaseFamily, str] = {
    BaseFamily.SDXL: "stabilityai/stable-diffusion-xl-base-1.0",
    BaseFamily.Z_IMAGE: "Tongyi-MAI/Z-Image-Turbo",
}

#: Per-family noise scheduler (UNet DDPM vs flow-matching transformer).
_DEFAULT_SCHEDULER: dict[BaseFamily, str] = {
    BaseFamily.SDXL: "ddpm",
    BaseFamily.Z_IMAGE: "flowmatch",
}

#: Rank (network dim) presets — style gets more capacity than character.
_DEFAULT_RANK: dict[LoRAKind, int] = {
    LoRAKind.CHARACTER: 16,
    LoRAKind.STYLE: 32,
}


class SampleConfig(BaseModel):
    """Validation-sample settings ai-toolkit renders during training."""

    model_config = {"frozen": True}

    prompts: list[str] = Field(default_factory=list)
    sample_every: int = Field(default=250, gt=0)
    width: int = Field(default=1024, gt=0)
    height: int = Field(default=1024, gt=0)
    sample_steps: int = Field(default=20, gt=0)
    guidance_scale: float = Field(default=4.0, ge=0.0)
    seed: int = Field(default=42, ge=0)
    walk_seed: bool = True


class LoRATrainConfig(BaseModel):
    """A typed, validated ai-toolkit LoRA training config.

    Construct directly for full control, or via :meth:`preset` for the survey's
    12 GB-safe defaults per ``(base_family, kind)``. :meth:`to_aitoolkit_dict`
    renders the ai-toolkit YAML dict; :meth:`to_yaml` serializes it.
    """

    model_config = {"frozen": True}

    # ── identity ────────────────────────────────────────────────────────────
    name: str
    base_family: BaseFamily
    kind: LoRAKind
    base_model_path: str  # HF repo id or /home path of the base weights
    dataset_folder: str  # the prepared dataset dir (dataset_prep output)
    output_folder: str  # ai-toolkit training_folder (on /home per ADR-076)
    #: The token the LoRA binds to. Required for a character LoRA (identity needs a
    #: trigger); optional for a style LoRA (a style can be always-on).
    trigger_word: str | None = None

    # ── network (LoRA) ───────────────────────────────────────────────────────
    network_dim: int = Field(default=16, gt=0)
    network_alpha: int = Field(default=16, gt=0)

    # ── training (12 GB-safe) ────────────────────────────────────────────────
    resolutions: list[int] = Field(default_factory=lambda: [768, 1024])
    batch_size: int = Field(default=1, gt=0)
    steps: int = Field(default=2000, gt=0)
    gradient_accumulation_steps: int = Field(default=1, gt=0)
    learning_rate: float = Field(default=1e-4, gt=0.0)
    optimizer: str = "adamw8bit"
    noise_scheduler: str = "ddpm"
    dtype: str = "bf16"
    gradient_checkpointing: bool = True
    low_vram: bool = True
    train_text_encoder: bool = False
    caption_ext: str = "txt"
    caption_dropout_rate: float = Field(default=0.05, ge=0.0, le=1.0)
    cache_latents_to_disk: bool = True
    save_dtype: str = "float16"
    save_every: int = Field(default=250, gt=0)
    max_step_saves_to_keep: int = Field(default=4, gt=0)

    # ── extra model-block arch flags (family arch selector + base quant) ─────
    arch_flags: dict[str, Any] = Field(default_factory=dict)

    sample: SampleConfig = Field(default_factory=SampleConfig)

    @model_validator(mode="after")
    def _check(self) -> LoRATrainConfig:
        if self.batch_size > 2:
            raise ValueError(
                f"batch_size {self.batch_size} exceeds the 12 GB safe ceiling (1-2); "
                "survey §6 — keep batch at 1-2 on 12 GB"
            )
        if self.kind is LoRAKind.CHARACTER and not (self.trigger_word or "").strip():
            raise ValueError("a character LoRA requires a non-empty trigger_word")
        if not self.resolutions:
            raise ValueError("resolutions must be non-empty")
        if any(r <= 0 for r in self.resolutions):
            raise ValueError("resolutions must be positive")
        return self

    # ── presets ──────────────────────────────────────────────────────────────
    @classmethod
    def preset(
        cls,
        *,
        name: str,
        base_family: BaseFamily,
        kind: LoRAKind,
        dataset_folder: str,
        output_folder: str,
        trigger_word: str | None = None,
        base_model_path: str | None = None,
        steps: int | None = None,
        sample_prompts: list[str] | None = None,
    ) -> LoRATrainConfig:
        """The survey's 12 GB-safe defaults for ``(base_family, kind)``.

        Fills rank/alpha, resolution, scheduler, optimizer, and base quant from the
        per-family tables; the caller supplies identity + dataset/output paths and
        may override ``steps`` / ``base_model_path`` / sample prompts.
        """
        rank = _DEFAULT_RANK[kind]
        resolutions = (
            [768, 1024] if base_family in (BaseFamily.SDXL, BaseFamily.Z_IMAGE) else [1024]
        )
        sample = SampleConfig(
            prompts=list(sample_prompts or ([trigger_word] if trigger_word else [])),
        )
        return cls(
            name=name,
            base_family=base_family,
            kind=kind,
            base_model_path=base_model_path or _DEFAULT_BASE_PATH[base_family],
            dataset_folder=dataset_folder,
            output_folder=output_folder,
            trigger_word=trigger_word,
            network_dim=rank,
            network_alpha=rank,
            resolutions=resolutions,
            steps=steps if steps is not None else 2000,
            noise_scheduler=_DEFAULT_SCHEDULER[base_family],
            arch_flags=dict(_ARCH_FLAGS[base_family]),
            sample=sample,
        )

    # ── emission ───────────────────────────────────────────────────────────
    def _model_block(self) -> dict[str, Any]:
        flags = dict(_ARCH_FLAGS[self.base_family])
        flags.update(self.arch_flags)  # explicit overrides win
        block: dict[str, Any] = {"name_or_path": self.base_model_path, "low_vram": self.low_vram}
        block.update(flags)
        return block

    def to_aitoolkit_dict(self) -> dict[str, Any]:
        """Render the ai-toolkit config as a plain dict (ready for YAML dump)."""
        process: dict[str, Any] = {
            "type": "sd_trainer",
            "training_folder": self.output_folder,
            "device": "cuda:0",
            "network": {
                "type": "lora",
                "linear": self.network_dim,
                "linear_alpha": self.network_alpha,
            },
            "save": {
                "dtype": self.save_dtype,
                "save_every": self.save_every,
                "max_step_saves_to_keep": self.max_step_saves_to_keep,
            },
            "datasets": [
                {
                    "folder_path": self.dataset_folder,
                    "caption_ext": self.caption_ext,
                    "caption_dropout_rate": self.caption_dropout_rate,
                    "cache_latents_to_disk": self.cache_latents_to_disk,
                    "resolution": list(self.resolutions),
                }
            ],
            "train": {
                "batch_size": self.batch_size,
                "steps": self.steps,
                "gradient_accumulation_steps": self.gradient_accumulation_steps,
                "train_unet": True,
                "train_text_encoder": self.train_text_encoder,
                "gradient_checkpointing": self.gradient_checkpointing,
                "noise_scheduler": self.noise_scheduler,
                "optimizer": self.optimizer,
                "lr": self.learning_rate,
                "dtype": self.dtype,
            },
            "model": self._model_block(),
            "sample": {
                "sampler": self.noise_scheduler,
                "sample_every": self.sample.sample_every,
                "width": self.sample.width,
                "height": self.sample.height,
                "prompts": list(self.sample.prompts),
                "neg": "",
                "seed": self.sample.seed,
                "walk_seed": self.sample.walk_seed,
                "guidance_scale": self.sample.guidance_scale,
                "sample_steps": self.sample.sample_steps,
            },
        }
        if self.trigger_word:
            process["trigger_word"] = self.trigger_word
        return {
            "job": "extension",
            "config": {"name": self.name, "process": [process]},
            "meta": {"name": self.name, "version": "1.0"},
        }

    def to_yaml(self) -> str:
        """Serialize :meth:`to_aitoolkit_dict` to a deterministic YAML string."""
        return yaml.safe_dump(
            self.to_aitoolkit_dict(),
            sort_keys=False,
            default_flow_style=False,
            allow_unicode=True,
        )
