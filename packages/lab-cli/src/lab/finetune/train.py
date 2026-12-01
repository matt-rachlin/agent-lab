"""The QLoRA training call path — parameterized from the FT-TOOLCALL-001 recipe.

This is a generalization of ``/data/lab/ft/train_toolcall_qlora.py`` (EXP-013,
+19 pp BFCL over base): the same Unsloth QLoRA recipe, but driven by a
:class:`~lab.finetune.config.FinetuneConfig` so any base model + any user dataset
can be trained, and with a ``max_steps`` gate so the exact same code path can be
exercised by a 1-2 step smoke without a multi-hour GPU burn.

GPU-stack imports (``unsloth``, ``trl``, ``datasets``) are **lazy** — inside
:func:`run_training` — so this module (and the whole ``lab.finetune`` package)
imports cleanly in the CI/gate venv, which has no torch. Per Unsloth's contract,
``unsloth`` is imported before ``transformers``/``trl``; :func:`run_training`
enforces that order.

Artifacts written under ``cfg.resolved_output_dir`` (on /home — unique work):
``lora/`` (adapter), ``merged_fp16/`` (merged weights, GGUF source), and, unless
``skip_gguf``, ``<name>-<quant>.gguf`` for each requested quant. The GGUF export
shells out to the SYSTEM llama.cpp (``convert_hf_to_gguf.py`` + ``llama-quantize``)
exactly as the reference script does — Unsloth's ``save_pretrained_gguf`` blocks on
an interactive sudo under headless jobs (it hung FT-TOOLCALL-001's first run).
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from lab.finetune.config import GGUF_QUANT_MAP, FinetuneConfig

if TYPE_CHECKING:
    from lab.platform.exp_persistence import ExpRun

__all__ = [
    "TrainResult",
    "build_peft_kwargs",
    "build_sft_config_kwargs",
    "export_gguf_via_llamacpp",
    "run_training",
]


@dataclass(frozen=True)
class TrainResult:
    """What the training step produced (paths + the numbers worth recording)."""

    lora_dir: Path
    merged_dir: Path
    gguf_paths: dict[str, Path]  # quant token → path (empty if skip_gguf)
    train_runtime_s: float | None
    train_loss: float | None
    n_steps: int | None

    def as_dict(self) -> dict[str, Any]:
        return {
            "lora_dir": str(self.lora_dir),
            "merged_dir": str(self.merged_dir),
            "gguf_paths": {k: str(v) for k, v in self.gguf_paths.items()},
            "train_runtime_s": self.train_runtime_s,
            "train_loss": self.train_loss,
            "n_steps": self.n_steps,
        }


def build_peft_kwargs(cfg: FinetuneConfig) -> dict[str, Any]:
    """Kwargs for ``FastLanguageModel.get_peft_model`` — the LoRA/DoRA knobs.

    Side-effect-free so a test can assert the ``use_dora`` toggle materializes
    without loading torch (mirrors the reference script's testable helper, pinned
    by ``tests/unit/ft/test_dora_flag.py``)."""
    return {
        "r": cfg.lora_r,
        "target_modules": list(cfg.target_modules),
        "lora_alpha": cfg.lora_alpha,
        "lora_dropout": cfg.lora_dropout,
        "bias": "none",
        "use_gradient_checkpointing": "unsloth",
        "random_state": cfg.seed,
        "use_rslora": False,
        "loftq_config": None,
        "use_dora": cfg.use_dora,
    }


def build_sft_config_kwargs(cfg: FinetuneConfig, output_dir: Path) -> dict[str, Any]:
    """Kwargs for ``trl.SFTConfig`` — the optimizer/schedule/logging knobs.

    ``max_steps`` (when set) overrides ``num_train_epochs`` in TRL, which is the
    smoke gate: the identical trainer runs, just for N optimizer steps. Kept pure
    for unit assertions on the smoke-vs-full branch."""
    kwargs: dict[str, Any] = {
        "per_device_train_batch_size": cfg.batch_size,
        "gradient_accumulation_steps": cfg.grad_accum,
        "learning_rate": cfg.learning_rate,
        "warmup_ratio": cfg.warmup_ratio,
        "lr_scheduler_type": "linear",
        "optim": "adamw_8bit",
        "weight_decay": 0.01,
        "bf16": True,
        "logging_steps": 1 if cfg.max_steps else 10,
        "save_strategy": "no" if cfg.max_steps else "epoch",
        "output_dir": str(output_dir / "checkpoints"),
        "seed": cfg.seed,
        "report_to": cfg.report_to,
        "run_name": cfg.name,
    }
    if cfg.max_steps is not None:
        kwargs["max_steps"] = cfg.max_steps
    else:
        kwargs["num_train_epochs"] = cfg.epochs
    return kwargs


def export_gguf_via_llamacpp(
    merged_dir: Path,
    out_dir: Path,
    name: str,
    quants: tuple[str, ...],
) -> dict[str, Path]:
    """Convert the merged-fp16 HF model to GGUF with the SYSTEM llama.cpp.

    Returns ``{quant_token: gguf_path}``. Deliberately not Unsloth's
    ``save_pretrained_gguf`` (blocks on interactive sudo under headless jobs —
    it hung FT-TOOLCALL-001's first run, docs/log/2026-06-13)."""
    lab_home = os.environ.get("LAB_HOME", "/data/lab")
    llamacpp = os.environ.get("LLAMACPP_PATH", f"{lab_home}/vendor/llama.cpp")
    convert = f"{llamacpp}/convert_hf_to_gguf.py"
    quant_bin = f"{llamacpp}/build/bin/llama-quantize"
    env = {**os.environ, "LD_LIBRARY_PATH": f"{llamacpp}/build/bin"}
    f16 = out_dir / f"{name}-f16.gguf"
    subprocess.run(
        [sys.executable, convert, str(merged_dir), "--outfile", str(f16), "--outtype", "f16"],
        check=True,
        env=env,
    )
    print("converted f16 GGUF ->", f16)
    outputs: dict[str, Path] = {}
    for q in quants:
        _id_suffix, quant_arg = GGUF_QUANT_MAP[q]
        out = out_dir / f"{name}-{q}.gguf"
        subprocess.run([quant_bin, str(f16), str(out), quant_arg], check=True, env=env)
        print(f"quantized {q} ->", out)
        outputs[q] = out
    return outputs


def run_training(cfg: FinetuneConfig, run: ExpRun | None = None) -> TrainResult:
    """Train the QLoRA adapter for ``cfg`` and save adapter + merged + GGUF.

    This is the real training call path (Unsloth QLoRA). GPU-stack imports are
    lazy. When ``run`` (an :class:`ExpRun`) is given, per-artifact progress is
    recorded so the training step is an incremental, crash-survivable cell stream
    with a labjobs card + MLflow run.

    ``cfg.max_steps`` gates the number of optimizer steps: set it to 1-2 for a
    smoke that exercises the entire path (load → LoRA → train → save → merge)
    without a multi-hour burn. ``None`` runs the full ``epochs``.
    """
    out_dir = cfg.resolved_output_dir
    out_dir.mkdir(parents=True, exist_ok=True)

    # Env defaults consumed by unsloth/transformers at import — set BEFORE import.
    os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")
    mlflow_uri = cfg.resolved_mlflow_uri()
    if mlflow_uri:
        os.environ.setdefault("MLFLOW_TRACKING_URI", mlflow_uri)
    os.environ.setdefault("MLFLOW_EXPERIMENT_NAME", cfg.mlflow_experiment_name)

    def _record(stage: str, **extra: Any) -> None:
        if run is not None:
            run.record_cell({"task_slug": stage, "status": "ok", "verified": True, **extra})

    # ── lazy GPU-stack imports (unsloth before transformers/trl) ─────────────
    import unsloth  # noqa: F401  # pyright: ignore[reportMissingImports]
    from datasets import (  # pyright: ignore[reportMissingImports]  # optional heavy dep, not in the lean gate env
        load_dataset,
    )
    from trl import SFTConfig, SFTTrainer  # pyright: ignore[reportMissingImports]
    from unsloth import FastLanguageModel  # pyright: ignore[reportMissingImports]
    from unsloth.chat_templates import (  # pyright: ignore[reportMissingImports]
        train_on_responses_only,
    )

    model, tokenizer = (
        FastLanguageModel.from_pretrained(  # MODEL_REVISION_EXEMPT: base model id is user-configured via cfg.base_model; revision belongs in the FT config
            model_name=cfg.base_model,
            max_seq_length=cfg.max_seq_length,
            load_in_4bit=cfg.load_in_4bit,
            load_in_8bit=False,
            full_finetuning=False,
        )
    )
    _record("model_loaded", base_model=cfg.base_model, load_in_4bit=cfg.load_in_4bit)

    model = FastLanguageModel.get_peft_model(model, **build_peft_kwargs(cfg))
    _record("peft_attached", lora_r=cfg.lora_r, use_dora=cfg.use_dora)

    dataset = load_dataset("json", data_files=str(cfg.dataset_path), split="train")

    def to_text(example: dict[str, Any]) -> dict[str, str]:
        messages = json.loads(example["messages_json"])
        tools = json.loads(example.get("tools_json") or "[]")
        return {
            "text": tokenizer.apply_chat_template(
                messages,
                tools=tools or None,
                tokenize=False,
                add_generation_prompt=False,
            )
        }

    dataset = dataset.map(to_text, remove_columns=dataset.column_names, desc="render chat")  # pyright: ignore[reportArgumentType, reportAttributeAccessIssue, reportCallIssue]
    _record("dataset_rendered", n_rows=dataset.num_rows)

    trainer = SFTTrainer(
        model=model,
        tokenizer=tokenizer,
        train_dataset=dataset,
        dataset_text_field="text",
        max_seq_length=cfg.max_seq_length,
        packing=False,
        args=SFTConfig(**build_sft_config_kwargs(cfg, out_dir)),
    )
    # Train on assistant responses only (Qwen3/ChatML instruction+response parts).
    trainer = train_on_responses_only(
        trainer,
        instruction_part="<|im_start|>user\n",
        response_part="<|im_start|>assistant\n",
    )

    stats = trainer.train()
    runtime = stats.metrics.get("train_runtime")
    loss = stats.metrics.get("train_loss")
    n_steps = int(getattr(trainer.state, "global_step", 0)) or None
    print("train_runtime_s:", runtime, "train_loss:", loss, "steps:", n_steps)
    _record("trained", train_runtime_s=runtime, train_loss=loss, n_steps=n_steps)

    lora_dir = out_dir / "lora"
    model.save_pretrained(str(lora_dir))
    tokenizer.save_pretrained(str(lora_dir))
    print("saved LoRA adapter ->", lora_dir)

    merged_dir = out_dir / "merged_fp16"
    model.save_pretrained_merged(str(merged_dir), tokenizer, save_method="merged_16bit")
    print("saved merged fp16 ->", merged_dir)
    _record("adapter_saved", lora_dir=str(lora_dir), merged_dir=str(merged_dir))

    gguf_paths: dict[str, Path] = {}
    if not cfg.skip_gguf:
        gguf_paths = export_gguf_via_llamacpp(merged_dir, out_dir, cfg.name, cfg.quants)
        _record("gguf_exported", quants=list(gguf_paths))

    return TrainResult(
        lora_dir=lora_dir,
        merged_dir=merged_dir,
        gguf_paths=gguf_paths,
        train_runtime_s=runtime,
        train_loss=loss,
        n_steps=n_steps,
    )
