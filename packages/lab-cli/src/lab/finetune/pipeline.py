"""End-to-end orchestrator: dataset → QLoRA → adapter → registered servable model.

``run_pipeline`` is the productized "fine-tune your own assistant" path. Given a
:class:`~lab.finetune.config.FinetuneConfig` it:

1. **normalizes** the user's dataset (:mod:`lab.finetune.dataset`) → a
   ``{messages_json, tools_json}`` JSONL with a recorded SHA-256;
2. **trains** the QLoRA adapter (:func:`lab.finetune.train.run_training`) inside
   an :class:`~lab.platform.exp_persistence.ExpRun` — so the training run has
   incremental trace + checkpoint + an MLflow run + a labjobs card (the lab's
   experiment-persistence invariant), even for a single-step smoke;
3. **serves** it (:mod:`lab.finetune.serve`) — Ollama create + LiteLLM route;
4. **registers** it (:mod:`lab.finetune.registry`) as a ``models`` row whose
   ``litellm_id`` a Bundle sets as ``model.default``.

Each stage is independently switchable so the non-GPU stages can be validated
without a GPU (``do_train=False``), and the GPU stage can be smoke-gated
(``cfg.max_steps``). The GPU-stack imports live in ``train`` and stay lazy, so
importing this module in the gate venv is torch-free.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from lab.finetune.config import GGUF_QUANT_MAP, FinetuneConfig
from lab.finetune.dataset import DatasetStats, normalize_dataset
from lab.finetune.registry import RegisteredModel, build_registry_row, register_adapter_model
from lab.finetune.serve import ollama_create, toolcall_smoke, upsert_litellm_route

__all__ = ["PipelineReceipt", "run_pipeline"]


@dataclass
class PipelineReceipt:
    """What ``run_pipeline`` produced — the audit trail of one fine-tune run."""

    litellm_id: str
    ollama_tag: str
    dataset_stats: DatasetStats
    normalized_dataset: Path
    train_result: Any | None = None  # TrainResult; Any to keep torch out of import
    registered: RegisteredModel | None = None
    smoke_tool_calls: int | None = None
    stages_run: list[str] = field(default_factory=list)
    stages_skipped: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {
            "litellm_id": self.litellm_id,
            "ollama_tag": self.ollama_tag,
            "dataset_stats": self.dataset_stats.as_dict(),
            "normalized_dataset": str(self.normalized_dataset),
            "train_result": self.train_result.as_dict() if self.train_result else None,
            "registered_model_id": self.registered.model_id if self.registered else None,
            "smoke_tool_calls": self.smoke_tool_calls,
            "stages_run": self.stages_run,
            "stages_skipped": self.stages_skipped,
        }


def run_pipeline(
    cfg: FinetuneConfig,
    *,
    do_train: bool = True,
    do_serve: bool = True,
    do_register: bool = True,
    do_smoke: bool = False,
    strict_dataset: bool = False,
    litellm_url: str = "http://localhost:4000",
    litellm_key: str | None = None,
) -> PipelineReceipt:
    """Run the fine-tune pipeline for ``cfg`` and return a :class:`PipelineReceipt`.

    Args:
        do_train: run the GPU training step (Unsloth QLoRA). When False, the
            adapter/GGUF are assumed already present under ``cfg.resolved_output_dir``
            (re-serve / re-register path).
        do_serve: Ollama create + LiteLLM route upsert.
        do_register: UPSERT the ``models`` registry row.
        do_smoke: run the tool-call smoke through the LiteLLM route (needs the
            route live — restart LiteLLM out of band first).
        strict_dataset: reject the run on any unusable dataset row (else skip them).
    """
    out_dir = cfg.resolved_output_dir
    out_dir.mkdir(parents=True, exist_ok=True)

    # ── 1. dataset ───────────────────────────────────────────────────────────
    normalized = out_dir / "train_normalized.jsonl"
    stats = normalize_dataset(cfg.dataset_path, normalized, strict=strict_dataset)
    receipt = PipelineReceipt(
        litellm_id=cfg.litellm_id,
        ollama_tag=cfg.ollama_tag,
        dataset_stats=stats,
        normalized_dataset=normalized,
    )
    receipt.stages_run.append("dataset")

    # ── 2. train (inside ExpRun — persistence invariant + labjobs card) ──────
    train_result = None
    if do_train:
        from lab.platform.exp_persistence import ExpRun

        train_cfg = cfg.model_copy(update={"dataset_path": normalized})
        with ExpRun(
            exp_slug=cfg.mlflow_experiment_name,
            out_dir=out_dir / "exprun",
            run_label=cfg.name,
            params={
                "base_model": cfg.base_model,
                "lora_r": cfg.lora_r,
                "lora_alpha": cfg.lora_alpha,
                "use_dora": cfg.use_dora,
                "epochs": cfg.epochs,
                "max_steps": cfg.max_steps,
                "dataset_sha256": stats.sha256,
                "n_train_rows": stats.n_rows,
            },
            mlflow_experiment_name=cfg.mlflow_experiment_name,
            mlflow_tracking_uri=cfg.resolved_mlflow_uri(),
        ) as run:
            from lab.finetune.train import run_training

            train_result = run_training(train_cfg, run=run)
        receipt.train_result = train_result
        receipt.stages_run.append("train")
    else:
        receipt.stages_skipped.append("train")

    # ── 3. serve (Ollama create + LiteLLM route) ─────────────────────────────
    if do_serve:
        served_quant = cfg.quants[0]
        gguf = (
            train_result.gguf_paths.get(served_quant)
            if train_result
            else out_dir / f"{cfg.name}-{served_quant}.gguf"
        )
        if gguf is None or not Path(gguf).is_file():
            raise FileNotFoundError(
                f"served GGUF for quant {served_quant!r} not found "
                f"(expected {out_dir / f'{cfg.name}-{served_quant}.gguf'}); "
                "train first or point output_dir at an existing export"
            )
        ollama_create(cfg, Path(gguf), out_dir / f"Modelfile.{cfg.ollama_model}")
        _upsert_route_file(cfg)
        receipt.stages_run.append("serve")
    else:
        receipt.stages_skipped.append("serve")

    # ── 4. register (models row) ─────────────────────────────────────────────
    if do_register:
        _id_suffix, _arg = GGUF_QUANT_MAP[cfg.quants[0]]
        row = build_registry_row(
            litellm_id=cfg.litellm_id,
            ollama_tag=cfg.ollama_tag,
            publisher="lab",
            name=cfg.name,
            variant=None,
            quant=cfg.quants[0].upper(),
            capabilities=cfg.capabilities,
            base_model=cfg.base_model,
            dataset_sha256=stats.sha256,
            lora_r=cfg.lora_r,
            lora_alpha=cfg.lora_alpha,
            use_dora=cfg.use_dora,
            n_train_rows=stats.n_rows,
            vram_gb=None,
            context_max=cfg.max_seq_length,
            license_note=cfg.license_note,
        )
        receipt.registered = register_adapter_model(row)
        receipt.stages_run.append("register")
    else:
        receipt.stages_skipped.append("register")

    # ── 5. smoke (tool-call through the live LiteLLM route) ───────────────────
    if do_smoke:
        key = litellm_key or _read_litellm_key()
        receipt.smoke_tool_calls = toolcall_smoke(
            cfg.litellm_id, litellm_url=litellm_url, api_key=key
        )
        receipt.stages_run.append("smoke")
    else:
        receipt.stages_skipped.append("smoke")

    return receipt


def _upsert_route_file(cfg: FinetuneConfig) -> None:
    """Read → upsert route → write ``cfg.litellm_config_path`` (idempotent)."""
    path = Path(cfg.litellm_config_path)
    text = path.read_text(encoding="utf-8")
    new_text, changed = upsert_litellm_route(text, cfg)
    if changed:
        path.write_text(new_text, encoding="utf-8")


def _read_litellm_key(path: str = "/data/lab/services/litellm-master-key") -> str:
    return Path(path).read_text(encoding="utf-8").strip()
