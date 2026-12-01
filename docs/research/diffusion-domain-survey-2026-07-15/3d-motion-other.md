---
doc_id: diffusion-domain-survey-2026-07-15-3d-motion-other
title: '3D, motion, and other modalities'
zone: lab
kind: guide
status: active
owner: m
created: '2026-07-15'
last_updated: '2026-07-15'
last_verified: '2026-07-15'
tags:
- lab
- research
- survey
- diffusion
---

# Diffusion Modalities Survey — 3D, Human Motion, World Models, and the Long Tail

**Date:** 2026-07-15
**Scope:** The "remaining" generative-diffusion modalities beyond image/audio/video: (a) image/text-to-3D, (b) human-motion diffusion, (c) world models / interactive video (brief scan), (d) emerging edges (4D, molecule/protein noted out-of-scope).
**Hardware frame:** one RTX 3080 Ti (12 GB VRAM, Ampere SM86 — bf16 yes, FP8 no), 64 GB RAM, ~235 GB disk budget. Cloud is an optional paid tier.
**Bottom line up front:** This is a genuinely lower-priority tier for a lab whose unit of success is a *deployable local agent driving software workflows*. 3D asset generation is the only sub-area that is both (i) mature enough to be reliable and (ii) fits 12 GB. Motion, world models, and 4D are either niche-for-our-mission, cloud-only at 12 GB, or research-grade. Recommendation preview: **adopt one 3D pipeline (TRELLIS 1.x + a fast feed-forward model) as an agent tool; keep motion diffusion as a one-day spike if an avatar/animation use case appears; defer world models and 4D entirely.**

---

## (a) Image/Text-to-3D — the one mature, 12-GB-friendly sub-domain

The 3D field has bifurcated into two families that a workflow agent would call for different jobs:

### Family 1 — Fast feed-forward reconstructors (sub-second, tiny VRAM)
These are single-forward-pass transformers, not iterative diffusion; they are the "cheap, instant preview" tier.

- **TripoSR** (Stability AI + Tripo, arXiv 2403.02151, Mar 2024). Single image → textured mesh in **<0.5 s**; runs in **6–8 GB VRAM**, even CPU-capable. **MIT license.** The reliable baseline. HF: `stabilityai/TripoSR`.
- **SF3D / Stable Fast 3D** (Stability AI, arXiv 2408.00653, Aug 2024). Built on TripoSR; adds UV-unwrapping, delighting, and material-parameter prediction for game-ready assets. **~0.5 s on ~6–7 GB VRAM.** License: **Stability AI Community License** (free under \$1M revenue; not fully permissive — check terms). Repo: `Stability-AI/stable-fast-3d`.

These two are the safest local bets: they fit 12 GB with room to spare and are fast enough to be an interactive agent tool. Quality is "good preview," not "production hero asset."

### Family 2 — Native-3D flow-matching / diffusion generators (higher fidelity, heavier)
These are true rectified-flow / flow-matching transformers producing higher-quality geometry, the current SOTA direction.

- **TRELLIS** (Microsoft Research, CVPR'25 Spotlight; repo `microsoft/TRELLIS`). Unified **Structured LATent (SLAT)** representation → can decode to **mesh (GLB), 3D Gaussian splat (.ply), or radiance field** — the versatile output story is its selling point. Image and text variants; largest image model is **1.2B params** (`TRELLIS-image-large`), text variants 342M / 1.1B. Roughly **30 s on an RTX 3090**; fp16 mode brings VRAM to **~8 GB** (native repo asks ~16 GB but half-precision fits our card). **MIT license — fully commercial-safe.** This is the strongest overall local pick: permissive license, multi-format output, fits 12 GB in fp16.
- **TRELLIS.2 / TRELLIS.2-4B** (Microsoft, arXiv Dec 16 2025; HF `microsoft/TRELLIS.2-4B`; repo `microsoft/TRELLIS.2`). A **4B-param** flow-matching transformer using a "field-free" sparse-voxel **O-Voxel** structure; outputs **mesh + PBR materials as GLB**, up to **1536³** resolution. **MIT license.** BUT: the model card lists **minimum 24 GB VRAM (tested A100/H100)**. Secondary blogs claim an 8 GB/256-res and 12 GB/512-res tier, and ~16 GB generation / up to 30 GB during rendering — those quant/low-res numbers are **not confirmed by the official card** and should be treated as unverified community claims. Treat TRELLIS.2 as **cloud-or-24GB for now**, revisit if an official low-VRAM path lands.
- **TripoSG** (VAST-AI, arXiv 2502.06608, Feb 2025; HF `VAST-AI/TripoSG`). Large-scale **rectified-flow transformer with MoE**, SDF representation; high-fidelity single-image→shape. Community guidance cites **~6 GB VRAM** recommended — surprisingly light; fits 12 GB comfortably. Geometry-focused (shape, not textures). Good complement to a texture-painting step.
- **Hunyuan3D** family (Tencent). Version map matters:
  - **Hunyuan3D-2.0 / 2.1** are the **locally runnable** open weights. **2.1** is fully open-sourced (shape model, PBR texture model, VAE, training code). VRAM: **~10 GB shape / ~21 GB texture / ~29 GB shape+texture combined.** So shape-only fits 12 GB; **full PBR texture pass does not fit natively** — needs offload/sequential staging or a `-2GP` "GPU-poor" fork (`deepbeepmeep/Hunyuan3D-2GP`) that aggressively offloads. Meshes: 300k–600k triangles for complex subjects.
  - **Hunyuan3D-2.5** (tech report Jun 23 2025): **10B "LATTICE" shape model**, geometry resolution 1024, CLIP score 0.821, **8–20 s on RTX 4090**. As of early-mid 2026 it is a **research preview — full local inference weights not separately released**; use 2.1 for local. 10B shape model would not fit 12 GB regardless.
  - **License caveat:** Hunyuan3D ships under the **Tencent Hunyuan Community License**, which carries **regional usage restrictions (EU / UK / Korea excluded)** and a large-MAU commercial gate — *not* MIT. This is a real adoption friction vs. TRELLIS's MIT.

### Multiview diffusion (Zero123++ / MVDream) — mostly a component now
- **Zero123++** (single image → consistent multiview) and **MVDream** (text → consistent multiview) are 2023-era priors. In 2025–26 they persist mainly as **baselines and as internal components** feeding downstream 3D lifters (SV3D, LGM, dynamic-NeRF/GS pipelines), not as end-user tools. Native-3D generators (TRELLIS, TripoSG, Hunyuan3D) have largely absorbed the "one image → 3D" job with better geometry. **Do not adopt these directly** — you'd consume them transitively if at all.

### Texture-painting pipelines
The modern pattern is **geometry model + separate PBR-texture diffusion pass**. Hunyuan3D-2.1 ships a dedicated PBR texture-synthesis model (the 21 GB stage). TRELLIS bakes appearance into SLAT and can emit textured GLB directly. For a 12 GB agent, the practical pipeline is: **TRELLIS (fp16) or TripoSG for geometry → optional texture pass staged sequentially (not co-resident) or offloaded to cloud** if PBR quality matters.

### Output formats a planner must know
- **GLB / mesh** — the interchange asset for game engines, Blender, three.js. What agents should emit.
- **3D Gaussian splat (.ply)** — high-fidelity radiance representation; not directly mesh-editable; TRELLIS can emit it.
- **Radiance field** — intermediate; usually converted to mesh/GS for downstream use.

### Ecosystem maturity: HIGH
ComfyUI has first-class nodes for Hunyuan3D and TRELLIS; NVIDIA ships TRELLIS as a NIM; HF hosts weights for all of the above; one-click installers exist. This is the most tool-agent-ready of the four sub-domains.

---

## (b) Human Motion Diffusion — mature models, narrow fit for our mission

- **MDM — Motion Diffusion Model** (Tevet et al., `GuyTevet/motion-diffusion-model`, mdm-page). The foundational text-to-motion diffusion model. **MIT license** (depends on CLIP/SMPL/SMPL-X, PyTorch3D, HumanML3D/KIT datasets, each with own license). "Lightweight resources" to train; outputs SMPL-parameterized skeletal motion ready for animation frameworks without test-time optimization. Very small by generative standards — trivially fits 12 GB.
- **MoMask** (Guo et al., arXiv 2312.00063; ericguo5513.github.io/momask). Generative **masked** modeling (not diffusion per se) with hierarchical residual VQ. SOTA text-to-motion: **FID 0.045 on HumanML3D** (vs T2M-GPT 0.141), 0.228 on KIT-ML. Small model, fits easily.
- **2025–26 frontier:** **MoMask++** (multi-scale residual VQ + single masked transformer, SOTA on HumanML3D and the new **SnapMoGen** expressive-text benchmark, arXiv 2507.09122); **HY-Motion 1.0** (Tencent, "Scaling Flow Matching for Text-to-Motion," arXiv 2512.23464); plus DART, LoM, ReAlign (reward-guided). The field is active and moving to flow-matching + scaling.

**Uses:** text→skeletal animation, game/animation previz, avatar gesture, motion inpainting/editing (MotionFix), timeline-controlled multi-action sequences. Output is SMPL/skeleton keyframes — needs a rig/retarget step to become a usable character animation.

**12 GB feasibility:** Trivial. These models are tiny (motion is low-dimensional). VRAM is a non-issue.
**Maturity:** Research-mature, but the *deployment ecosystem* (rig retargeting, engine export, agent-callable API) is thin compared to 3D. HumanML3D licensing (research-oriented, SMPL body model has its own registration/terms) is a commercial friction.
**Fit for this lab:** Low. It only matters if a workflow needs animated humanoid assets. Keep as a bookmarked one-day spike.

---

## (c) World Models / Interactive Video — brief scan, cloud-only at 12 GB

Fast-moving in 2026 but structurally out of reach locally:

- **Genie 3** (Google DeepMind, blog Aug 2025; "Project Genie" web UI Jan 2026): text→**interactive 3D environment, 720p @ 24 fps**, minutes of consistency. Closed, cloud, subscription.
- **Oasis / Oasis 3** (Decart): real-time playable AI-generated Minecraft; Oasis 3 does photorealistic real-time driving (TechCrunch Jun 2026). Real-time inference requires datacenter-class GPUs.
- **Mirage 2 / MirageLSD** (Decart / Dynamics Labs): live-stream diffusion, image+text→playable world.
- **Odyssey-2**: causal autoregressive "interactive video," frame-by-frame streaming.

**12 GB feasibility:** Essentially none for real-time interactive generation — these need real-time video-diffusion throughput (tens of fps at 720p) that far exceeds an Ampere 12 GB card. All are closed or datacenter-hosted. **Cloud-only, and mostly not even self-hostable.**
**Fit:** Defer entirely. Interesting to watch, irrelevant to a local-agent software-workflow mission in 2026.

---

## (d) Emerging edges

- **4D generation (dynamic 3D / video→4D):** Very active research (SV4D, CAT4D, 4Real-Video-V2, TriDiff-4D, Diffusion4D, Gaussian Variation Field Diffusion, SS4D). Pattern: multiview video diffusion + dynamic Gaussian-splat/NeRF optimization with SDS. **Research-grade, object-centric, slow, VRAM-heavy, no clean local tool.** Defer.
- **3D scene generation** (SceneMaker, HouseCrafter): lifting to full scenes vs. single objects — emerging, not yet a reliable local tool.
- **Molecule / protein diffusion (OUT OF SCOPE):** Exists and is significant (RFdiffusion, protein/ligand generative diffusion), but orthogonal to this lab's asset-generation domain — noted only for completeness.

---

## Confidence + gaps

- **High confidence:** TripoSR/SF3D/TRELLIS/TripoSG/Hunyuan3D-2.1 param counts, VRAM, licenses, formats (primary repos/HF/arXiv). MDM/MoMask licenses and benchmarks (primary).
- **Medium/low confidence:** TRELLIS.2's *low-VRAM* claims (8–16 GB) — official card says 24 GB minimum; the sub-12-GB tier is community-blog-sourced and **unverified**. Treat as cloud/24GB. Hunyuan3D-2.5's exact local availability may shift; verify at run time.
- **Conflict flagged:** TRELLIS.2 VRAM — official (24 GB) vs. secondary blogs (8–16 GB). Weighted toward the official model card.

---

## Sources
- [microsoft/TRELLIS.2-4B (HF model card)](https://huggingface.co/microsoft/TRELLIS.2-4B) — primary; official Microsoft card, 24 GB min, MIT, 4B, GLB/PBR.
- [microsoft/TRELLIS (GitHub)](https://github.com/microsoft/TRELLIS) — primary; original TRELLIS, SLAT, multi-format output, CVPR'25.
- [TRELLIS 3D guide (Clore.ai)](https://docs.clore.ai/guides/3d-generation/trellis-3d) — secondary; ~30 s on 3090, MIT commercial, output formats.
- [TripoSR arXiv 2403.02151](https://arxiv.org/abs/2403.02151) / [Stability announcement](https://stability.ai/news-updates/triposr-3d-generation) — primary; <0.5 s, low-budget.
- [SF3D arXiv 2408.00653](https://arxiv.org/pdf/2408.00653) / [Stability-AI/stable-fast-3d](https://github.com/Stability-AI/stable-fast-3d) — primary; 0.5 s, ~6–7 GB, UV+PBR.
- [TripoSG arXiv 2502.06608](https://arxiv.org/pdf/2502.06608) / [VAST-AI/TripoSG (HF)](https://huggingface.co/VAST-AI/TripoSG) — primary; rectified-flow MoE, ~6 GB.
- [Tencent-Hunyuan/Hunyuan3D-2.1 (GitHub)](https://github.com/tencent-hunyuan/hunyuan3d-2.1) — primary; 10/21/29 GB VRAM stages, PBR, open weights.
- [Hunyuan3D versions explained](https://hunyuan3d.cc/hunyuan3d-versions/) — secondary; 2.0/2.1/2.5/3.x map, 2.5 = 10B LATTICE research preview.
- [Hunyuan3D-2GP (deepbeepmeep)](https://github.com/deepbeepmeep/Hunyuan3D-2GP) — primary; GPU-poor offload fork.
- [MDM page](https://guytevet.github.io/mdm-page/) / [GuyTevet/motion-diffusion-model](https://github.com/GuyTevet/motion-diffusion-model/blob/main/README.md) — primary; MIT, SMPL, text-to-motion.
- [MoMask arXiv 2312.00063](https://arxiv.org/abs/2312.00063) / [project page](https://ericguo5513.github.io/momask/) — primary; FID 0.045 HumanML3D.
- [SnapMoGen / MoMask++ arXiv 2507.09122](https://arxiv.org/html/2507.09122) — primary; 2025 SOTA, expressive text.
- [HY-Motion 1.0 arXiv 2512.23464](https://arxiv.org/html/2512.23464) — primary; flow-matching text-to-motion scaling.
- [Genie 3 (DeepMind blog)](https://deepmind.google/blog/genie-3-a-new-frontier-for-world-models/) — primary; 720p/24fps interactive world.
- [Oasis 3 driving (TechCrunch Jun 2026)](https://techcrunch.com/2026/06/10/decarts-new-world-model-can-simulate-hours-of-photorealistic-driving-with-some-caveats/) — secondary; real-time world model.
- [MirageLSD (Decart)](https://decart.ai/publications/mirage) — primary-ish; live-stream diffusion.
- [4Real arXiv 2406.07472](https://arxiv.org/abs/2406.07472) / [4Real-Video-V2 2506.18839](https://arxiv.org/pdf/2506.18839) — primary; 4D scene generation state.
