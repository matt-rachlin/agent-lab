"""Typed, validated config for the ``lab finetune`` pipeline (Wave-4, roadmap §64).

The "fine-tune your own assistant" capability: a user brings a dataset of *their
own* data (tasks / messages / preferences, rendered as chat turns) and this
config drives a QLoRA fine-tune of a local base model into a servable adapter.
It is the config half of :mod:`lab.finetune.pipeline`; every knob the pipeline
touches is here, validated, so a run is reproducible from one YAML.

The training recipe mirrors the lab's proven FT-TOOLCALL-001 recipe
(``/data/lab/ft/train_toolcall_qlora.py``, EXP-013 — beat base +19 pp BFCL):
Unsloth QLoRA, r=16 alpha=32, lr 2e-4, 2 epochs, batch-2 x grad-accum-8 effective,
bf16, gradient-checkpointing "unsloth", train-on-responses-only. Those defaults
are lifted verbatim so a user's fine-tune inherits a recipe that actually shipped.

Pure pydantic + pyyaml; no torch/unsloth import — importable in the gate venv.

Naming contract (matches ``/data/lab/ft/post_train_setup.py``): the LiteLLM
``model_name`` == the registry ``litellm_id`` == the Ollama tag with ``:`` → ``-``.
So a config ``name`` of ``qwen3-4b-myassistant`` at quant ``q4_k_m`` yields:

* ollama model  ``qwen3-4b-myassistant-q4``
* ollama tag    ``qwen3-4b-myassistant-q4:latest``
* litellm_id    ``qwen3-4b-myassistant-q4-latest``   ← what a Bundle sets as ``model``
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, Field, field_validator, model_validator

__all__ = [
    "GGUF_QUANT_MAP",
    "FinetuneConfig",
]

#: llama.cpp quant token → the short tag suffix used in the servable id, and the
#: ``llama-quantize`` argument. Mirrors ``train_toolcall_qlora.py``'s ``qmap`` but
#: keyed so we can also derive the ``-q4`` / ``-q5`` / ``-q8`` id suffix.
GGUF_QUANT_MAP: dict[str, tuple[str, str]] = {
    # token       (id_suffix, llama-quantize arg)
    "q4_k_m": ("q4", "Q4_K_M"),
    "q5_k_m": ("q5", "Q5_K_M"),
    "q6_k": ("q6", "Q6_K"),
    "q8_0": ("q8", "Q8_0"),
}

#: LoRA target modules — the 7 attention+MLP projections, the FT-TOOLCALL-001 set.
_DEFAULT_TARGET_MODULES: tuple[str, ...] = (
    "q_proj",
    "k_proj",
    "v_proj",
    "o_proj",
    "gate_proj",
    "up_proj",
    "down_proj",
)


class FinetuneConfig(BaseModel):
    """A validated LoRA-on-your-own-data fine-tune spec.

    Construct directly, load with :meth:`from_yaml`, or take the 12 GB-safe
    assistant defaults with :meth:`preset`. The derived id properties
    (:attr:`ollama_model`, :attr:`ollama_tag`, :attr:`litellm_id`) are the single
    source of truth for the naming contract the serving step relies on.
    """

    model_config = {"frozen": True, "extra": "forbid"}

    # ── identity ─────────────────────────────────────────────────────────────
    #: The adapter/model stem. Lowercase kebab; the servable ids derive from it.
    name: str = Field(min_length=1)
    #: HF repo id (or /home path) the QLoRA trains against. Unsloth 4-bit variants
    #: (``unsloth/Qwen3-4B``) load fastest; any causal-LM repo works.
    base_model: str = "unsloth/Qwen3-4B"
    #: The Ollama tag whose ``TEMPLATE`` + ``PARAMETER`` lines the serving step
    #: reuses (Ollama ignores GGUF-embedded Jinja — the documented failure mode
    #: that broke EXP-013's first export). Must be a pulled base of the SAME family.
    base_ollama_tag: str = "qwen3:4b-instruct"

    # ── data ─────────────────────────────────────────────────────────────────
    #: Path to the user's dataset (JSONL). See :mod:`lab.finetune.dataset` for the
    #: accepted shapes ({messages_json,tools_json} | {messages} | {prompt,completion}).
    dataset_path: Path

    # ── output (on /home — unique work, ADR-074 rule 6 / CLAUDE.md RAID0 rule) ──
    output_dir: Path = Field(default=Path("~/lab-finetune/out"))

    # ── LoRA / QLoRA recipe (FT-TOOLCALL-001 defaults) ───────────────────────
    lora_r: int = Field(default=16, gt=0)
    lora_alpha: int = Field(default=32, gt=0)
    lora_dropout: float = Field(default=0.0, ge=0.0, le=1.0)
    target_modules: tuple[str, ...] = _DEFAULT_TARGET_MODULES
    use_dora: bool = False
    load_in_4bit: bool = True

    # ── training ─────────────────────────────────────────────────────────────
    max_seq_length: int = Field(default=8192, gt=0)
    epochs: float = Field(default=2.0, gt=0.0)
    batch_size: int = Field(default=2, gt=0)
    grad_accum: int = Field(default=8, gt=0)
    learning_rate: float = Field(default=2e-4, gt=0.0)
    warmup_ratio: float = Field(default=0.03, ge=0.0, le=1.0)
    seed: int = Field(default=1, ge=0)
    #: Hard cap on optimizer steps. ``None`` → run the full ``epochs``. Set to a
    #: small int (1-2) for a smoke run that exercises the whole call path without
    #: a multi-hour GPU burn (the pipeline's GPU-discipline lever).
    max_steps: int | None = Field(default=None)

    # ── export / serve ───────────────────────────────────────────────────────
    #: GGUF quantizations to export + which to serve. First entry is the served one.
    quants: tuple[str, ...] = ("q4_k_m",)
    skip_gguf: bool = False
    #: Capabilities recorded on the ``models`` row (drives Bundle model selection).
    capabilities: tuple[str, ...] = ("tool_call", "json")
    #: LICENSE block appended to the Ollama Modelfile + registry ``notes`` — the
    #: base model's license + attribution of the training mix. Inherited posture,
    #: never laundered (a self-trained adapter carries no independent license).
    license_note: str = ""

    # ── infra endpoints (defaults match the m-box serving stack) ─────────────
    ollama_api_base: str = "http://100.64.0.10:11434"
    litellm_config_path: Path = Field(
        default=Path(
            "/data/lab/code/conf/serving/litellm-config.yaml"
        ),  # audit-P3.1-fallback: canonical serving-config default
    )
    mlflow_experiment_name: str = "FT-ASSISTANT"
    mlflow_tracking_uri: str | None = None
    #: TRL/Transformers ``report_to`` for the trainer. Default "mlflow" (the
    #: EXP-013 recipe); set "none" to train on a box without MLflow installed.
    report_to: str = "mlflow"

    # ── validation ───────────────────────────────────────────────────────────
    @field_validator("name")
    @classmethod
    def _name_is_kebab(cls, v: str) -> str:
        if not all(c.isalnum() or c in "-." for c in v):
            raise ValueError(
                f"name {v!r} must be alphanumeric + '-'/'.' only (it becomes an "
                "ollama tag + litellm id)"
            )
        return v

    @model_validator(mode="after")
    def _check(self) -> FinetuneConfig:
        if self.batch_size > 4:
            raise ValueError(
                f"batch_size {self.batch_size} is above the 12 GB safe ceiling; keep "
                "at 1-2 and raise grad_accum for a larger effective batch"
            )
        if not self.quants:
            raise ValueError("quants must be non-empty (the first is the served quant)")
        unknown = [q for q in self.quants if q not in GGUF_QUANT_MAP]
        if unknown:
            raise ValueError(f"unknown quant(s) {unknown}; supported: {sorted(GGUF_QUANT_MAP)}")
        if self.max_steps is not None and self.max_steps <= 0:
            raise ValueError("max_steps must be a positive int or None (full epochs)")
        return self

    # ── derived ids (the naming contract) ────────────────────────────────────
    @property
    def _served_quant_suffix(self) -> str:
        """The ``-q4`` / ``-q5`` / ``-q8`` suffix for the FIRST (served) quant."""
        return GGUF_QUANT_MAP[self.quants[0]][0]

    @property
    def ollama_model(self) -> str:
        """The Ollama model name, e.g. ``qwen3-4b-myassistant-q4``."""
        return f"{self.name}-{self._served_quant_suffix}"

    @property
    def ollama_tag(self) -> str:
        """The Ollama tag, e.g. ``qwen3-4b-myassistant-q4:latest``."""
        return f"{self.ollama_model}:latest"

    @property
    def litellm_id(self) -> str:
        """The registry / LiteLLM id — what a Bundle sets as its ``model``.

        Equals the ollama tag with ``:`` → ``-`` (the post_train_setup convention),
        e.g. ``qwen3-4b-myassistant-q4-latest``.
        """
        return self.ollama_tag.replace(":", "-")

    @property
    def resolved_output_dir(self) -> Path:
        """``output_dir`` with ``~`` expanded and the adapter run subdir applied."""
        return Path(self.output_dir).expanduser() / self.name

    def resolved_mlflow_uri(self) -> str | None:
        """MLflow URI, honoring ``$LAB_MLFLOW_URL`` when the field is unset."""
        import os

        return self.mlflow_tracking_uri or os.environ.get("LAB_MLFLOW_URL")

    # ── (de)serialization ────────────────────────────────────────────────────
    @classmethod
    def from_yaml(cls, path: Path | str) -> FinetuneConfig:
        """Load + validate a config YAML."""
        data = yaml.safe_load(Path(path).expanduser().read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError(f"{path}: expected a top-level mapping, got {type(data)}")
        return cls.model_validate(data)

    def to_yaml(self) -> str:
        """Serialize to a deterministic YAML string (paths as plain strings)."""
        return yaml.safe_dump(self._yaml_dict(), sort_keys=False, allow_unicode=True)

    def _yaml_dict(self) -> dict[str, Any]:
        raw = self.model_dump(mode="json")
        # tuples → lists, Paths already str via mode="json"
        return raw

    @classmethod
    def preset(
        cls,
        *,
        name: str,
        dataset_path: Path | str,
        **overrides: Any,
    ) -> FinetuneConfig:
        """The 12 GB-safe Qwen3-4B assistant defaults; caller supplies name + data."""
        return cls(name=name, dataset_path=Path(dataset_path), **overrides)
