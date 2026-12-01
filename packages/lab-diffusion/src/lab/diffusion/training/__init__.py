"""LoRA adaptation / training track (plan §1.1 Adaptation, Phase 6, EXP-D3).

The lab's local style/subject LoRA capability, EXP-gated (EXP-083) before it
becomes a promised pipeline stage. Four cooperating modules:

* :mod:`~lab.diffusion.training.dataset_prep` — an image directory → a clean
  training set: exact + near-duplicate dedupe, a survey-grounded resize policy,
  and one caption sidecar ``.txt`` per image written by a **pluggable captioner
  callable** (default: the local Qwen2.5-VL VLM over the lab LiteLLM proxy;
  JoyCaption Beta One behind a lazy import + install message).
* :mod:`~lab.diffusion.training.lora_config` — a typed config that emits an
  **ai-toolkit** YAML training config for SDXL and Z-Image character/style LoRA
  at the survey's 12 GB-safe presets (rank / resolution / batch / grad-checkpoint
  / optimizer / offload).
* :mod:`~lab.diffusion.training.lora_run` — composes dataset → config → an
  ai-toolkit **subprocess** invocation under the full ADR-076 GPU discipline
  (``gpu_lease`` + ``wait_for_gpu_free`` + labjobs + process-per-job, launched
  detached + memory-capped via ``systemd-run`` as an overnight ``pueue`` batch).
  ai-toolkit is third-party training code — it is **invoked via its own venv from
  the bootstrap script, never imported** into a lab process.
* :mod:`~lab.diffusion.training.registry_entry` — post-training, emits the
  ``models/*.yaml`` LoRA registry entry carrying ``base_model`` + the ADR-074
  derivative-inheritance license fields + the SHA-256 of the trained
  ``.safetensors`` output (a Flux-dev-derived LoRA comes out non-commercial, full
  stop — enforced by :func:`lab.diffusion.registry.effective_license`).

Pure data + stdlib + pydantic at import time — no torch, no diffusers, and no
ai-toolkit import anywhere. PIL, labjobs, ``gpu_lease``, and the LiteLLM client
are imported lazily inside the functions that need them, so
``import lab.diffusion.training`` stays safe in the torch-less gate ``.venv``.
"""

from __future__ import annotations

from lab.diffusion.training import dataset_prep, lora_config, lora_run, registry_entry

__all__ = ["dataset_prep", "lora_config", "lora_run", "registry_entry"]
