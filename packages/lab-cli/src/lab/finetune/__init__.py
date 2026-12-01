"""``lab.finetune`` — LoRA-on-your-own-data pipeline (Wave-4, roadmap §64).

The productized "fine-tune your own assistant" capability: a dataset of the
user's own data → a QLoRA adapter for a local base model → a registered,
Bundle-usable servable model. Generalizes the lab's proven FT-TOOLCALL-001
recipe (EXP-013) into a config-driven pipeline.

Entrypoint: ``lab finetune ...`` (see :mod:`lab.cli.finetune`) or
:func:`lab.finetune.pipeline.run_pipeline`.

Stage modules:
  * :mod:`lab.finetune.config`   — validated :class:`FinetuneConfig` (+ id contract)
  * :mod:`lab.finetune.dataset`  — ingest/validate/normalize the user's data
  * :mod:`lab.finetune.train`    — the Unsloth QLoRA call path (lazy GPU imports)
  * :mod:`lab.finetune.serve`    — Ollama create + LiteLLM route (+ tool-call smoke)
  * :mod:`lab.finetune.registry` — the provenance-carrying ``models`` row write
  * :mod:`lab.finetune.pipeline` — the end-to-end orchestrator

Top-level names are resolved **lazily** (PEP 562): importing the training path
(``lab.finetune.train``, which needs torch/unsloth) must not drag in the
registry/pipeline chain (which needs ``lab.core``/psycopg). This keeps the
GPU-venv import surface and the gate-venv import surface disjoint and minimal.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from lab.finetune.config import FinetuneConfig
    from lab.finetune.dataset import DatasetStats, normalize_dataset, validate_dataset
    from lab.finetune.pipeline import PipelineReceipt, run_pipeline

__all__ = [
    "DatasetStats",
    "FinetuneConfig",
    "PipelineReceipt",
    "normalize_dataset",
    "run_pipeline",
    "validate_dataset",
]

_LAZY = {
    "FinetuneConfig": "lab.finetune.config",
    "DatasetStats": "lab.finetune.dataset",
    "normalize_dataset": "lab.finetune.dataset",
    "validate_dataset": "lab.finetune.dataset",
    "PipelineReceipt": "lab.finetune.pipeline",
    "run_pipeline": "lab.finetune.pipeline",
}


def __getattr__(name: str) -> Any:
    module = _LAZY.get(name)
    if module is None:
        raise AttributeError(f"module 'lab.finetune' has no attribute {name!r}")
    import importlib

    return getattr(importlib.import_module(module), name)
