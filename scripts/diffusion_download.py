# EXP_PERSISTENCE_EXEMPT  # TODO n/a — downloads, not cells; no ExpRun surface here.
"""Tranche-1 model download for the diffusion-domain expansion (Phases 2 + 3).

Pulls the image-core generators + acceleration assets (Phase 2) and the eval
backbones (Phase 3) named in the plan's §3 model shortlist
(``docs/plans/diffusion-domain-expansion-2026-07-15.md``). Exact HuggingFace
repo ids trace to the survey notes under
``docs/research/diffusion-domain-survey-2026-07-15/`` (t2i-models, acceleration,
image-control-editing, evaluation).

Design constraints (all load-bearing, from the plan + lab conventions):

* **Cache lives on /home, never /data RAID0.** The HF cache root is asserted to
  resolve under ``/home`` before anything downloads (hard-fail otherwise). All
  weights land in ``~/.cache/huggingface`` (555 GB free) — /data is 88% full and
  has no redundancy.
* **Sequential, one repo at a time.** Parallel partial-writes into the shared HF
  cache are a named campaign risk. A non-blocking lockfile in the cache root
  refuses a second concurrent invocation so two pipeline runs can't race the
  cache. (Intra-repo multi-file fetch threads are safe — different blobs.)
* **INT4 only for nunchaku FLUX (Ampere sm_86).** The svdq-fp4 variants are
  Blackwell-only and must never be downloaded. Nunchaku entries carry
  ``allow_patterns=["*int4*"]`` so fp4 blobs are never fetched, plus a post-pull
  guard that flags any ``fp4`` file that slips through.
* **Never crash the run on one bad repo.** Repo ids the notes were unsure about
  carry ``verify=True``; the script calls ``huggingface_hub.repo_exists`` first
  and SKIPS (logs, continues) a missing repo instead of aborting the batch.

labjobs-wrapped (``lab.platform.labjobs.Job`` + a ``bar`` updated per repo) so the
unattended pull is legible in the TUI; falls back to a no-op stub if the import
fails so the script still runs headless.

Usage::

    /data/lab/code/.venv/bin/python scripts/diffusion_download.py            # download
    /data/lab/code/.venv/bin/python scripts/diffusion_download.py --dry-run  # verify + manifest only
"""

from __future__ import annotations

import argparse
import fcntl
import os
import shutil
import sys
import time
from dataclasses import dataclass
from pathlib import Path

from huggingface_hub import repo_exists, snapshot_download
from huggingface_hub.constants import HF_HUB_CACHE

try:  # labjobs is a drop-in; fall back to a no-op stub so this still runs headless.
    from lab.platform.labjobs import Job as _Job
except Exception:  # pragma: no cover - defensive: TUI/platform absent
    _Job = None


# --------------------------------------------------------------------------- #
# Manifest
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class ModelEntry:
    """One HuggingFace repo to pull.

    ``allow_patterns`` scopes a partial snapshot (e.g. only the INT4 files from a
    nunchaku repo, or only the SDXL 4-step LoRA out of a multi-model repo). When
    ``None`` the full repo is pulled. ``verify`` gates a ``repo_exists`` check
    before download for repo ids the survey notes flagged as uncertain.
    """

    repo_id: str
    tranche: str  # phase{2,3}-* (tranche 1) | phase{5,6,7}-* (tranche 2)
    est_gb: float
    note: str
    allow_patterns: list[str] | None = None
    verify: bool = False
    repo_type: str = "model"


# Revision pins (audit X-6 ratchet: no unpinned HF loads). SHAs = the snapshots
# verified on-box 2026-07-15; bump deliberately, never float on main.
PINNED_REVISIONS: dict[str, str] = {
    "stabilityai/stable-diffusion-xl-base-1.0": "462165984030d82259a11f4367a4eed129e94a7b",
    "Tongyi-MAI/Z-Image-Turbo": "f332072aa78be7aecdf3ee76d5c247082da564a6",
    "mit-han-lab/nunchaku-flux.1-dev": "78a60692b641c7cd33c610e7f7c75391d23dee0c",
    "mit-han-lab/nunchaku-flux.1-schnell": "fd71fb0a6e51de65bb2ee12ade1278e63633eef4",
    "Efficient-Large-Model/Sana_Sprint_1.6B_1024px_diffusers": "b3c9ce6f29ad4161a00fa58a62e476b9c75ca934",
    "Efficient-Large-Model/Sana_Sprint_0.6B_1024px_diffusers": "a7d9fc31dd5c3f5e22dbfd78360777ceed56ae97",
    "tianweiy/DMD2": "be22767697a1f3ca656b73c776e15fa335c86c6c",
    "ByteDance/Hyper-SD": "bc08d970a87c74c71209491d64e3525845698863",
    "brad-twinkl/controlnet-union-sdxl-1.0-promax": "811781bc9f43d0471d806551de923eeecdf14068",
    "Qwen/Qwen2.5-VL-3B-Instruct": "66285546d2b821cf421d4f5eb2576359d3770cd3",
    "xswu/HPSv2": "697403c78157020a1ae59d23f111aa58ced35b0a",
    "THUDM/ImageReward": "5736be03b2652728fb87788c9797b0570450ab72",
    "google/siglip-so400m-patch14-384": "9fdffc58afc957d1a03a25b10dba0329ab15c2a3",
    "openai/clip-vit-large-patch14-336": "ce19dc912ca5cd21c8a653c79e251e808ccabcd1",
    # ---- Tranche 2 (Phases 5-7). SHAs = current `main` HEAD resolved on-box via
    #      HfApi.model_info 2026-07-15; hard-pinned before any download.
    "Wan-AI/Wan2.2-TI2V-5B-Diffusers": "b8fff7315c768468a5333511427288870b2e9635",
    "Wan-AI/Wan2.1-T2V-1.3B-Diffusers": "0fad780a534b6463e45facd96134c9f345acfa5b",
    "Wan-AI/Wan2.1-VACE-1.3B-diffusers": "ec4d2cb062b548996b179d493fdd05340de702a1",
    "Lightricks/LTX-Video": "8984fa25007f376c1a299016d0957a37a2f797bb",
    "SWivid/F5-TTS": "84e5a410d9cead4de2f847e7c9369a6440bdfaca",
    "ResembleAI/chatterbox": "5bb1f6ee58e50c3b8d408bc82a6d3740c2db6e18",
    "microsoft/TRELLIS-image-large": "25e0d31ffbebe4b5a97464dd851910efc3002d96",
    "fancyfeast/llama-joycaption-beta-one-hf-llava": "ebf414ea497a020da0f82df3913e5b6cb8e9663a",
    "diffuse-cpp/LLaDA-8B-Instruct-GGUF": "f80c9ca008bc4de577abe02790cb323e431702fe",
    "mradermacher/Dream-Coder-v0-Instruct-7B-GGUF": "96b43c950db47391422bb2d39597aa3a08df718a",
    # ---- EXP-080 FLUX GGUF arm (2026-07-15). SHAs resolved on-box via
    #      HfApi.model_info; the nunchaku svdq-int4 arm is unrunnable on sm_86
    #      (no wheel) so the GGUF path is the FLUX quality anchor.
    "city96/FLUX.1-dev-gguf": "3c60ac659f4b1f2ab3ca8bd4488272069b36a148",
    "black-forest-labs/FLUX.1-dev": "3de623fc3c33e44ffbe2bad470d0f45bccf2eb21",
    # ---- Phase 5 audio REPLACEMENTS (2026-07-15). The two originally-pinned
    #      audio repos were the wrong FORMAT for the diffusers pipelines that
    #      were written against them (neither ships model_index.json), so
    #      from_pretrained could never construct a pipeline — the pipeline class
    #      existing did not imply the checkpoint fits it. Both pins are retired
    #      and replaced below; see each MANIFEST entry for the full reasoning.
    #        retired: ACE-Step/acestep-v15-sft            (transformers+auto_map)
    #        retired: stabilityai/stable-audio-open-small (stable-audio-tools)
    #      SHAs = current `main` HEAD resolved on-box via HfApi.model_info
    #      2026-07-15; hard-pinned before any download.
    "ACE-Step/acestep-v15-xl-turbo-diffusers": "200ba991ae448051e14b0183157e35c2d27c9fb0",
    "stabilityai/stable-audio-open-1.0": "f21265c1e2710b3bd2386596943f0007f55f802e",
}


# Repo ids sourced from the survey notes (file:line in the note is in `note`).
# Nunchaku entries: INT4 ONLY — svdq-fp4 is Blackwell-only, never downloaded.
MANIFEST: list[ModelEntry] = [
    ModelEntry(
        repo_id="openai/clip-vit-large-patch14-336",
        tranche="phase3-eval",
        est_gb=1.7,
        note="CMMD embedder backbone (evaluation.md; lab.eval.scorers.diffusion.cmmd default). "
        "Fetched + pinned 2026-07-15.",
        allow_patterns=["*.safetensors", "*.json", "*.txt", "*.model"],
    ),
    # ---- Phase 2: image core (t2i-models.md, acceleration.md, image-control-editing.md) ----
    ModelEntry(
        repo_id="stabilityai/stable-diffusion-xl-base-1.0",
        tranche="phase2-image-core",
        est_gb=7.0,
        note="SDXL 1.0 base — fine-tune/ControlNet/IP-Adapter substrate (t2i-models.md §SDXL, "
        "CreativeML OpenRAIL++-M, commercial OK). fp16 variant ONLY (*.fp16.safetensors, "
        "~7 GB vs ~14 GB fp32); backend loads variant='fp16'.",
        allow_patterns=[
            "**/*.fp16.safetensors",
            "**/config.json",
            "model_index.json",
            "scheduler/*.json",
            "tokenizer*/*.json",
            "tokenizer*/*.txt",
        ],
    ),
    ModelEntry(
        repo_id="Tongyi-MAI/Z-Image-Turbo",
        tranche="phase2-image-core",
        est_gb=16.0,
        note="Z-Image-Turbo 6B Apache-2.0, primary daily driver (t2i-models.md §Z-Image, "
        "official card). Full diffusers repo; fp8/GGUF quant applied at load time.",
    ),
    ModelEntry(
        repo_id="mit-han-lab/nunchaku-flux.1-dev",
        tranche="phase2-image-core",
        est_gb=9.0,
        note="FLUX.1-dev nunchaku SVDQuant INT4, ~8.7 GB, sm_86 (acceleration.md §6 source). "
        "INT4 ONLY. Org naming in flux (nunchaku-tech/*) — verify. Alt: nunchaku-tech/nunchaku-flux.1-dev.",
        allow_patterns=["*int4*"],
        verify=True,
    ),
    ModelEntry(
        repo_id="mit-han-lab/nunchaku-flux.1-schnell",
        tranche="phase2-image-core",
        est_gb=9.0,
        note="FLUX.1-schnell (Apache-2.0 fast path) nunchaku INT4 (t2i-models.md §FLUX). "
        "INT4 ONLY. Repo id inferred from the -dev sibling — verify.",
        allow_patterns=["*int4*"],
        verify=True,
    ),
    ModelEntry(
        repo_id="Efficient-Large-Model/Sana_Sprint_1.6B_1024px_diffusers",
        tranche="phase2-image-core",
        est_gb=3.5,
        note="Sana-Sprint 1.6B sub-second draft tier (acceleration.md §1). Repo id inferred "
        "from the 0.6B card by pattern — verify.",
        verify=True,
    ),
    ModelEntry(
        repo_id="Efficient-Large-Model/Sana_Sprint_0.6B_1024px_diffusers",
        tranche="phase2-image-core",
        est_gb=1.5,
        note="Sana-Sprint 0.6B (acceleration.md §Sources, cited exactly).",
    ),
    ModelEntry(
        repo_id="tianweiy/DMD2",
        tranche="phase2-image-core",
        est_gb=0.4,
        note="DMD2 SDXL 4-step distill LoRA (acceleration.md §1). Multi-asset repo — scope to "
        "the SDXL 4-step LoRA. Filename convention varies — verify.",
        allow_patterns=["*sdxl*4step*lora*", "*sdxl*4step*Lora*"],
        verify=True,
    ),
    ModelEntry(
        repo_id="ByteDance/Hyper-SD",
        tranche="phase2-image-core",
        est_gb=0.8,
        note="Hyper-SDXL 4-step (+1-step) distill LoRA (acceleration.md §1). Scope to the SDXL LoRAs.",
        allow_patterns=["Hyper-SDXL-4steps-lora.safetensors", "Hyper-SDXL-1step-lora.safetensors"],
    ),
    ModelEntry(
        repo_id="brad-twinkl/controlnet-union-sdxl-1.0-promax",
        tranche="phase2-image-core",
        est_gb=2.5,
        note="SDXL ControlNet-Union-Promax, 12 conditions + 5 edit modes (image-control-editing.md "
        "§1, cited exactly). safetensors + config only.",
        allow_patterns=["*.safetensors", "*.json", "*.txt"],
    ),
    # ---- Phase 3: eval backbones (evaluation.md) ----
    ModelEntry(
        repo_id="Qwen/Qwen2.5-VL-3B-Instruct",
        tranche="phase3-eval",
        est_gb=7.0,
        note="VQAScore alignment backbone (evaluation.md §alignment; t2v_metrics small-VRAM path).",
    ),
    ModelEntry(
        repo_id="xswu/HPSv2",
        tranche="phase3-eval",
        est_gb=4.0,
        note="HPSv2 preference-score checkpoint (evaluation.md §preference). OpenCLIP ViT-H "
        "backbone is fetched by the hpsv2 package at runtime. Repo id uncertain — verify.",
        verify=True,
    ),
    ModelEntry(
        repo_id="THUDM/ImageReward",
        tranche="phase3-eval",
        est_gb=2.0,
        note="ImageReward faithfulness reward model (evaluation.md §preference). Repo id "
        "uncertain (also seen under zai-org) — verify.",
        verify=True,
    ),
    ModelEntry(
        repo_id="google/siglip-so400m-patch14-384",
        tranche="phase3-eval",
        est_gb=1.7,
        note="Aesthetic Predictor v2.5 SigLIP (SoViT-400M) backbone (evaluation.md §aesthetic). "
        "The tiny MLP head is fetched by the aesthetic-predictor-v2-5 package. Verify backbone id.",
        verify=True,
    ),
    # ===================================================================== #
    # Tranche 2 — Phase 5 (video/audio/3D) + Phase 6 (caption) + Phase 7 (dLLM)
    # (plan §"Phase 5 — Modality expansion", §"Phase 6 — Adaptation",
    #  §"Phase 7 — Language-diffusion research track").
    #
    # NB Wan/LTX diffusers repos ship full-precision weights with NO fp16
    # variant to filter to (the survey's "~7-11 GB fp16" numbers assume runtime
    # casting). We pull the COMPLETE, self-contained pipeline (transformer +
    # umt5-xxl text encoder + VAE + tokenizer/scheduler configs) so each model
    # is runnable standalone — a pipeline missing its text encoder is not
    # deployable. Leanness is still applied: media/*.png dropped, .pt duplicates
    # dropped where a .safetensors exists, and multi-checkpoint repos scoped to a
    # single checkpoint. Actual sizes therefore exceed the rough survey estimates.
    # ===================================================================== #
    ModelEntry(
        repo_id="Wan-AI/Wan2.2-TI2V-5B-Diffusers",
        tranche="phase5-video",
        est_gb=34.2,
        note="Wan 2.2 TI2V-5B (Apache-2.0) — the Phase 5 quality engine, best native 12 GB fit, "
        "480p clean (plan §Phase 5, ADOPT-NOW). Full diffusers pipeline; bf16 umt5-xxl text encoder "
        "bundled. fp8/GGUF quant applied at load time.",
        allow_patterns=["*.safetensors", "*.json", "*.model"],
    ),
    ModelEntry(
        repo_id="Wan-AI/Wan2.1-T2V-1.3B-Diffusers",
        tranche="phase5-video",
        est_gb=28.9,
        note="Wan 2.1 T2V-1.3B (Apache-2.0) — lightweight text-to-video. Full diffusers pipeline "
        "(transformer 1.3B + fp32 umt5-xxl text encoder + VAE). Survey's ~7 GB counted "
        "transformer+VAE only; the bundled fp32 T5 encoder dominates.",
        allow_patterns=["*.safetensors", "*.json", "*.model"],
    ),
    ModelEntry(
        repo_id="Wan-AI/Wan2.1-VACE-1.3B-diffusers",
        tranche="phase5-video",
        est_gb=19.0,
        note="Wan 2.1 VACE-1.3B (Apache-2.0) — the 'video ControlNet' (pose/depth/canny/reference/"
        "inpaint on Wan), plan §Phase 5 ADOPT-NOW. Full diffusers pipeline incl fp32 umt5-xxl.",
        allow_patterns=["*.safetensors", "*.json", "*.model"],
    ),
    ModelEntry(
        repo_id="Lightricks/LTX-Video",
        tranche="phase5-video",
        est_gb=6.3,
        note="LTX-Video 2B-distilled 0.9.8 (fast 8-step iteration engine, plan §Phase 5 ADOPT-NOW). "
        "Single-file checkpoint scoped from a multi-checkpoint repo; T5 text encoder loads "
        "separately at runtime. fp16 weights (fp8 duplicates excluded).",
        allow_patterns=["ltxv-2b-0.9.8-distilled.safetensors"],
    ),
    # ---- Phase 5: audio ----
    #
    # NB BOTH audio generators were re-pinned 2026-07-15 after the originals
    # proved un-loadable. The pipelines (pipelines/song.py, pipelines/sfx.py)
    # were correct all along — they pass valid kwargs to diffusers'
    # AceStepPipeline / StableAudioPipeline, both of which DO exist at diffusers
    # 0.39. The *checkpoints* were wrong: neither original repo ships a
    # model_index.json, so from_pretrained cannot assemble a pipeline from
    # either. "The class exists" is not evidence that "the checkpoint fits it";
    # only a real load attempt is.
    ModelEntry(
        repo_id="ACE-Step/acestep-v15-xl-turbo-diffusers",
        tranche="phase5-audio",
        est_gb=11.1,
        note="ACE-Step v1.5 XL Turbo (MIT) — music workhorse, full songs, LoRA-trainable "
        "(plan §Phase 5 ADOPT-NOW). REPLACES ACE-Step/acestep-v15-sft, which declares "
        "library_name: transformers + auto_map custom code and has NO model_index.json: "
        "loading it would need trust_remote_code=True (arbitrary repo code at load — the same "
        "RCE class ADR-074 rule 2 refuses pickle weights for), so it is refused on policy, not "
        "convenience. This is the repo diffusers' own AceStepPipeline example points at. "
        "NOTE it is the XL (4B DiT / 5.54B pipeline) build — every diffusers-format v1.5 repo "
        "is — so the registry's params/vram_class were corrected to match what we actually run. "
        "Full pipeline (transformer 2 shards + Qwen3 text encoder + condition encoder + "
        "Oobleck VAE); root silence_latent.pt EXCLUDED — it is a legacy stable-audio-tools "
        "artifact and a pickle; diffusers reads silence_latent as a persistent buffer inside "
        "condition_encoder/*.safetensors (verified: buffer is non-zero after load).",
        allow_patterns=[
            "model_index.json",
            "condition_encoder/*",
            "scheduler/*.json",
            "text_encoder/config.json",
            "text_encoder/model.safetensors",
            "tokenizer/*",
            "transformer/config.json",
            "transformer/*.safetensors",
            "transformer/*.index.json",
            "vae/*.json",
            "vae/diffusion_pytorch_model.safetensors",
            "README.md",
        ],
    ),
    ModelEntry(
        repo_id="stabilityai/stable-audio-open-1.0",
        tranche="phase5-audio",
        est_gb=5.3,
        note="Stable Audio Open 1.0 (Stability AI Community License, conditional-commercial) — "
        "SFX / short-audio generation. REPLACES stabilityai/stable-audio-open-small, which ships "
        "only the stable-audio-tools layout (model_config.json + model.safetensors, no "
        "model_index.json); the stable-audio-tools runtime that loads it declares "
        "requires_python <3.11 / torch==2.7.1 vs this box's 3.12 / 2.9.1, so that route is "
        "infeasible, not merely unpreferred. This repo IS diffusers-native. Scoped to the "
        "diffusers components ONLY: ~5.3 GB of a 15.68 GB repo. The 4.85 GB model.ckpt + "
        "0.62 GB vae_model.ckpt are pickle-class weights and are deliberately NEVER fetched "
        "(ADR-074 rule 2) — which is what keeps the registry entry's format: safetensors honest; "
        "the *_attribution2.csv training-set dumps (52 MB) and the .png are dropped as ballast. "
        "GATED (gated=auto): needs the Stability license accepted on the model page by the "
        "account holding the box HF token — a human legal act, never automated. Unaccepted as "
        "of 2026-07-15 (403 GatedRepoError at this SHA), so this entry is pinned + scoped but "
        "NOT yet downloaded.",
        allow_patterns=[
            "model_index.json",
            "LICENSE.md",
            "projection_model/*",
            "scheduler/*.json",
            "text_encoder/config.json",
            "text_encoder/model.safetensors",
            "tokenizer/*",
            "transformer/config.json",
            "transformer/diffusion_pytorch_model.safetensors",
            "vae/config.json",
            "vae/diffusion_pytorch_model.safetensors",
        ],
    ),
    ModelEntry(
        repo_id="SWivid/F5-TTS",
        tranche="phase5-audio",
        est_gb=1.4,
        note="F5-TTS v1 Base — zero-shot voice-clone TTS. Scoped to the v1_Base safetensors + vocab "
        "(older base/bigvgan .pt checkpoints excluded).",
        allow_patterns=["F5TTS_v1_Base/*"],
    ),
    ModelEntry(
        repo_id="ResembleAI/chatterbox",
        tranche="phase5-audio",
        est_gb=3.2,
        note="Chatterbox TTS — expressive English voice clone. Scoped to core English safetensors "
        "(t3_cfg + s3gen + ve + tokenizer + conds); multilingual t3 variants + .pt duplicates "
        "excluded to stay lean.",
        allow_patterns=[
            "t3_cfg.safetensors",
            "s3gen.safetensors",
            "ve.safetensors",
            "tokenizer.json",
            "conds.pt",
        ],
    ),
    # ---- Phase 5: 3D ----
    ModelEntry(
        repo_id="microsoft/TRELLIS-image-large",
        tranche="phase5-3d",
        est_gb=3.3,
        note="TRELLIS image-large (MIT) — image→3D (mesh / Gaussian-splat / RF outputs), plan "
        "§Phase 5. All ckpts already fp16.",
        allow_patterns=["ckpts/*", "pipeline.json"],
    ),
    # ---- Phase 6: adaptation (captioning for the LoRA training track) ----
    ModelEntry(
        repo_id="fancyfeast/llama-joycaption-beta-one-hf-llava",
        tranche="phase6-caption",
        est_gb=17.0,
        note="JoyCaption Beta One (LLaVA) — the default captioner for the Phase 6 LoRA data track "
        "(plan §Phase 6). bf16 LLaVA, 4 safetensors shards + processor/tokenizer configs.",
        allow_patterns=["*.safetensors", "*.json"],
    ),
    # ---- Phase 7: language-diffusion research track (EXP-084 code-infill dLLMs) ----
    # Diffusion-LLM weights (masked-diffusion arch); run via a diffusion-aware
    # llama.cpp fork (`llama-diffusion-cli` / diffuse-cpp), NOT stock llama.cpp.
    # Lower provenance bar than image gen (code-eval only) but noted either way.
    ModelEntry(
        repo_id="diffuse-cpp/LLaDA-8B-Instruct-GGUF",
        tranche="phase7-dllm",
        est_gb=5.5,
        note="LLaDA-8B-Instruct (base GSAI-ML/LLaDA-8B-Instruct, MIT) Q4_K_M GGUF. Chosen from "
        "diffuse-cpp (the diffusion-LLM llama.cpp project matching the plan's llama-diffusion-cli) "
        "so the masked-diffusion path actually runs; mradermacher/LLaDA-8B-Instruct-GGUF Q4_K_M is "
        "the trusted stock-llama.cpp alternative. Single Q4_K_M file only.",
        allow_patterns=["llada-8b-q4km.gguf"],
    ),
    ModelEntry(
        repo_id="mradermacher/Dream-Coder-v0-Instruct-7B-GGUF",
        tranche="phase7-dllm",
        est_gb=4.7,
        note="Dream-Coder-v0-Instruct-7B (base Dream-org/Dream-Coder-v0-Instruct-7B, Apache-2.0) "
        "Q4_K_M GGUF by mradermacher (established trusted quantizer; no diffuse-cpp build exists "
        "for Dream-Coder). Single Q4_K_M file only. Diffusion sampling needs a diffusion-aware "
        "runtime — EXP-084 concern, not a download issue.",
        allow_patterns=["Dream-Coder-v0-Instruct-7B.Q4_K_M.gguf"],
    ),
    # ===================================================================== #
    # EXP-080 FLUX hero-image arm (appended 2026-07-15).
    #
    # WHY GGUF AND NOT THE PRE-REGISTERED nunchaku svdq-int4: nunchaku ships no
    # wheel this box can install (nothing on PyPI; no release assets on either
    # nunchaku-tech/nunchaku or mit-han-lab/nunchaku for sm_86 / py3.12 /
    # torch 2.9). The INT4 weights are cached but unloadable. GGUF Q5 is the
    # substitute quality anchor — a DIFFERENT quantization, not a like-for-like
    # swap (see docs/exp/EXP-080-local-t2i-baseline.md §deviation).
    #
    # NB Q5_K_M DOES NOT EXIST in city96/FLUX.1-dev-gguf (verified against the
    # live file list 2026-07-15: the repo ships Q5_0 / Q5_1 / Q5_K_S, no K_M).
    # Q5_K_S @ 8.29 GB is the closest K-quant Q5 and matches the ~8.5 GB budget.
    # ===================================================================== #
    ModelEntry(
        repo_id="city96/FLUX.1-dev-gguf",
        tranche="phase2-image-core",
        est_gb=8.3,
        note="FLUX.1-dev 12B GGUF Q5_K_S transformer — the EXP-080 hero-image quality anchor, "
        "substituting the unrunnable nunchaku svdq-int4 arm (no sm_86 wheel). city96 is the "
        "canonical FLUX GGUF requantizer (ComfyUI-GGUF author). Transformer ONLY: the text "
        "encoders + VAE come from the base repo below. Weights carry the FLUX.1-dev "
        "Non-Commercial license (LICENSE.md pulled alongside) — internal_only in the registry.",
        allow_patterns=["flux1-dev-Q5_K_S.gguf", "LICENSE.md"],
    ),
    ModelEntry(
        repo_id="black-forest-labs/FLUX.1-dev",
        tranche="phase2-image-core",
        est_gb=9.9,
        note="FLUX.1-dev NON-TRANSFORMER components (T5-XXL text_encoder_2 ~9.5 GB + CLIP-L "
        "text_encoder + VAE + tokenizers/scheduler/model_index) — what FluxPipeline needs "
        "around the GGUF transformer above. The 23.8 GB bf16 transformer is deliberately "
        "EXCLUDED (the GGUF replaces it), as are the flux1-dev.safetensors / ae.safetensors "
        "single-file duplicates: 9.9 GB pulled instead of 57.9 GB. Gated repo (gated=auto); "
        "the box token carries license acceptance. A full bf16 copy exists in the LEGACY /data "
        "HF cache, but ADR-074 rule 6 routes diffusion weights to the /home cache, which is "
        "also where hf_env.pin_hf_cache points every loader — so we re-pull the 9.9 GB slice "
        "rather than read across the /data symlink.",
        allow_patterns=[
            "model_index.json",
            "scheduler/*.json",
            "text_encoder/*.json",
            "text_encoder/model.safetensors",
            "text_encoder_2/*.json",
            "text_encoder_2/*.safetensors",
            "tokenizer/*",
            "tokenizer_2/*",
            "vae/*.json",
            "vae/diffusion_pytorch_model.safetensors",
            # transformer CONFIG ONLY (~1 KB), never its 23.8 GB weights:
            # FluxTransformer2DModel.from_single_file resolves the architecture
            # config from this repo's transformer/ subfolder while the tensors
            # come from the GGUF. Without it the GGUF load reaches for the hub.
            "transformer/config.json",
        ],
    ),
]


# --------------------------------------------------------------------------- #
# labjobs no-op fallback
# --------------------------------------------------------------------------- #
class _StubBar:
    def update(self, *_a: object, **_k: object) -> None: ...
    def advance(self, *_a: object, **_k: object) -> None: ...
    def complete(self, *_a: object, **_k: object) -> None: ...
    def fail(self, *_a: object, **_k: object) -> None: ...


class _StubJob:
    """No-op stand-in when lab.platform.labjobs is unavailable."""

    def __init__(self, label: str) -> None:
        self.label = label

    def __enter__(self) -> _StubJob:
        return self

    def __exit__(self, *_exc: object) -> None:
        return None

    def bar(self, name: str, total: int) -> _StubBar:
        return _StubBar()

    def log(self, *_a: object, **_k: object) -> None: ...


def _make_job(label: str):  # type: ignore[no-untyped-def]
    if _Job is not None:
        return _Job(label)
    return _StubJob(label)


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #
@dataclass
class RepoResult:
    repo_id: str
    status: str  # downloaded | cached | skipped-404 | failed | dry-verified | dry-missing
    size_gb: float = 0.0
    detail: str = ""


def _assert_cache_on_home() -> Path:
    """The HF cache root MUST resolve under /home — never /data RAID0."""
    cache = Path(os.path.realpath(HF_HUB_CACHE))
    if str(cache).startswith("/data"):
        sys.exit(
            f"FATAL: HF cache root resolves to {cache} (under /data RAID0). "
            "Diffusion weights must live on /home. Unset HF_HOME/HF_HUB_CACHE overrides."
        )
    if not str(cache).startswith("/home"):
        sys.exit(
            f"FATAL: HF cache root resolves to {cache}, not under /home. "
            "Refusing to download to an unexpected location."
        )
    return cache


def _dir_size_gb(path: Path) -> float:
    """Sum of on-disk bytes for a snapshot dir, resolving HF symlinks to blobs."""
    total = 0
    seen: set[str] = set()
    for p in path.rglob("*"):
        if p.is_symlink():
            real = os.path.realpath(p)
            if real in seen:
                continue
            seen.add(real)
            try:
                total += os.path.getsize(real)
            except OSError:
                continue
        elif p.is_file():
            try:
                total += p.stat().st_size
            except OSError:
                continue
    return total / 1e9


def _already_cached(entry: ModelEntry) -> bool:
    """True if a full snapshot for this scope is already on disk (offline resolve)."""
    try:
        snapshot_download(
            repo_id=entry.repo_id,
            repo_type=entry.repo_type,
            revision=PINNED_REVISIONS[entry.repo_id],
            allow_patterns=entry.allow_patterns,
            local_files_only=True,
        )
        return True
    except Exception:
        return False


def _fp4_guard(local_dir: Path, result: RepoResult) -> None:
    """Belt-and-suspenders: flag any fp4 blob that slipped past allow_patterns."""
    offenders = [
        str(p.name) for p in local_dir.rglob("*") if p.is_file() and "fp4" in p.name.lower()
    ]
    if offenders:
        result.detail = (result.detail + f" WARNING fp4 files present: {offenders[:3]}").strip()


def _acquire_lock(cache_root: Path):  # type: ignore[no-untyped-def]
    """Non-blocking flock in the cache root — refuse concurrent pipeline runs."""
    lock_path = cache_root / ".lab-diffusion-download.lock"
    fh = open(lock_path, "w")  # noqa: SIM115 - handle must outlive this fn to hold the flock
    try:
        fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        fh.close()
        sys.exit(
            f"FATAL: another diffusion download holds {lock_path}. "
            "Concurrent pulls corrupt the shared HF cache — refusing to run in parallel."
        )
    return fh


# --------------------------------------------------------------------------- #
# Main flows
# --------------------------------------------------------------------------- #
def _print_manifest(cache_root: Path) -> None:
    print(f"\nDiffusion download manifest (tranche 1+2)  (cache root: {cache_root})")
    print("-" * 100)
    print(f"{'repo_id':52} {'tranche':18} {'est_gb':>7} {'verify':>7}")
    print("-" * 100)
    total = 0.0
    for e in MANIFEST:
        total += e.est_gb
        print(f"{e.repo_id:52} {e.tranche:18} {e.est_gb:7.1f} {e.verify!s:>7}")
    print("-" * 100)
    print(f"{'TOTAL est new download':52} {'':18} {total:7.1f} GB  ({len(MANIFEST)} repos)\n")


def _dry_run(cache_root: Path) -> int:
    _print_manifest(cache_root)
    print("Existence check (repo_exists) for the whole manifest:")
    results: list[RepoResult] = []
    for e in MANIFEST:
        try:
            exists = repo_exists(e.repo_id, repo_type=e.repo_type)
        except Exception as exc:  # network/other — report, don't crash
            print(f"  {e.repo_id:52} ERROR  {exc}")
            results.append(RepoResult(e.repo_id, "failed", detail=str(exc)))
            continue
        status = "dry-verified" if exists else "dry-missing"
        flag = "OK" if exists else "MISSING (would skip)"
        print(f"  {e.repo_id:52} {flag}")
        results.append(RepoResult(e.repo_id, status))
    missing = [r.repo_id for r in results if r.status in ("dry-missing", "failed")]
    if missing:
        print(f"\n{len(missing)} repo(s) would be skipped: {missing}")
    else:
        print("\nAll manifest repos resolve.")
    return 0


def _preflight_space(cache_root: Path) -> None:
    need_gb = sum(e.est_gb for e in MANIFEST) * 1.2  # 20% headroom
    free_gb = shutil.disk_usage(cache_root).free / 1e9
    print(
        f"Pre-flight: need ~{need_gb:.1f} GB (est + 20% headroom), {free_gb:.1f} GB free on {cache_root}."
    )
    if free_gb < need_gb:
        sys.exit(
            f"FATAL: insufficient free space on {cache_root} — need {need_gb:.1f} GB, have {free_gb:.1f} GB."
        )


def _download(cache_root: Path) -> int:
    _print_manifest(cache_root)
    _preflight_space(cache_root)
    lock = _acquire_lock(cache_root)
    results: list[RepoResult] = []
    try:
        with _make_job("diffusion tranche-2 download") as job:
            bar = job.bar("repos", total=len(MANIFEST))
            for i, e in enumerate(MANIFEST):
                bar.update(i, message=e.repo_id)
                res = _download_one(e, job)
                results.append(res)
                job.log(f"{e.repo_id}: {res.status} ({res.size_gb:.2f} GB) {res.detail}".strip())
            bar.update(len(MANIFEST), message="done")
    finally:
        try:
            fcntl.flock(lock, fcntl.LOCK_UN)
            lock.close()
        except OSError:
            pass
    _print_summary(results)
    # Exit non-zero only on a hard failure (a 404 skip is expected, not an error).
    return 1 if any(r.status == "failed" for r in results) else 0


def _download_one(entry: ModelEntry, job) -> RepoResult:  # type: ignore[no-untyped-def]
    # verify gate: skip a missing repo instead of crashing the batch.
    if entry.verify:
        try:
            if not repo_exists(entry.repo_id, repo_type=entry.repo_type):
                print(f"  [skip-404] {entry.repo_id} — repo_exists=False; skipping.")
                return RepoResult(entry.repo_id, "skipped-404", detail="repo_exists=False")
        except Exception as exc:
            print(
                f"  [warn] {entry.repo_id} — repo_exists check failed ({exc}); attempting download anyway."
            )

    pre_cached = _already_cached(entry)
    t0 = time.monotonic()
    try:
        local = snapshot_download(
            repo_id=entry.repo_id,
            repo_type=entry.repo_type,
            revision=PINNED_REVISIONS[entry.repo_id],
            allow_patterns=entry.allow_patterns,
        )
    except Exception as exc:
        print(f"  [FAIL] {entry.repo_id} — {exc}")
        return RepoResult(entry.repo_id, "failed", detail=str(exc))

    local_dir = Path(local)
    size_gb = _dir_size_gb(local_dir)
    status = "cached" if pre_cached else "downloaded"
    res = RepoResult(entry.repo_id, status, size_gb=size_gb)
    if entry.allow_patterns and any("int4" in p for p in entry.allow_patterns):
        _fp4_guard(local_dir, res)
    dt = time.monotonic() - t0
    print(
        f"  [{status:10}] {entry.repo_id:52} {size_gb:6.2f} GB  ({dt:5.1f}s) {res.detail}".rstrip()
    )
    return res


def _print_summary(results: list[RepoResult]) -> None:
    print("\n" + "=" * 100)
    print("End-of-run summary")
    print("=" * 100)
    print(f"{'repo_id':52} {'status':12} {'size_gb':>8}  detail")
    print("-" * 100)
    total = 0.0
    for r in results:
        total += r.size_gb
        print(f"{r.repo_id:52} {r.status:12} {r.size_gb:8.2f}  {r.detail}".rstrip())
    print("-" * 100)
    counts: dict[str, int] = {}
    for r in results:
        counts[r.status] = counts.get(r.status, 0) + 1
    print(
        f"TOTAL on disk (this run's scope): {total:.2f} GB   "
        + "  ".join(f"{k}={v}" for k, v in sorted(counts.items()))
    )


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Download tranche-1 (Phase 2 + 3) diffusion models.")
    ap.add_argument(
        "--dry-run",
        action="store_true",
        help="Only verify repo existence and print the manifest with size estimates; no downloads.",
    )
    args = ap.parse_args(argv)

    cache_root = _assert_cache_on_home()
    if args.dry_run:
        return _dry_run(cache_root)
    return _download(cache_root)


if __name__ == "__main__":
    raise SystemExit(main())
