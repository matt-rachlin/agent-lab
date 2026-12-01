---
doc_id: diffusion-domain-survey-2026-07-15-agentic-workflows
title: 'LLM agents driving generation workflows'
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

# Prior Art: LLM Agents Driving Diffusion / Generation Workflows

*Research note — 2026-07-15. Scope: systems where an LLM/VLM plans, constructs, or refines
image/asset generation pipelines. Focus on design lessons + measured results, sized against a
single 12 GB Ampere card.*

## 1. Two architectural lineages

The field splits cleanly into two families, and the split matters for what we build.

**(A) Model/prompt routers — the LLM picks a model and rewrites the prompt, but the pipeline is fixed.**

- **DiffusionGPT** (arXiv 2401.10061, Jan 2024). LLM controller + a **Tree-of-Thought** over
  domain-expert checkpoints (community SD/SDXL fine-tunes), with an **Advantage Database** that
  injects human-preference feedback into model selection. Four stages: prompt parse → ToT build/search
  → model select with feedback → generate. Reported to beat vanilla SD1.5/SDXL on realism and semantic
  alignment (win-rate numbers are in the paper but were not verifiable from secondary sources — treat as
  author-reported). Lesson: **routing to the right fine-tune + a prompt-extension agent is a cheap,
  training-free quality lever.**
- **RPG — Recaption, Plan, Generate** (arXiv 2401.11708, ICML 2024; repo `YangLing0818/RPG-DiffusionMaster`).
  Training-free. An MLLM (a) *recaptions* the prompt into detailed sub-prompts, (b) *plans* a spatial
  layout via chain-of-thought, (c) drives **complementary regional diffusion** — each subregion generated
  with its own sub-prompt then blended. Compatible with SDXL/ControlNet backbones. Claims to beat DALL-E 3
  and SDXL on multi-object / multi-attribute compositional prompts. Lesson: **CoT planning + region-wise
  generation is the standard fix for "prompt has 3 objects, model paints 2."**

**(B) Workflow constructors — the LLM writes/edits the pipeline graph itself (ComfyUI-centric).**
This is the larger, faster-moving cluster and where 2025-2026 activity concentrated. ComfyUI won because
its pipelines are **JSON graphs**, which is a natural prediction target for an LLM.

## 2. The ComfyUI agent cluster (chronological, with numbers)

- **ComfyGen** (arXiv 2410.01731, NVIDIA + Tel Aviv U, ICLR 2025). Introduced the task
  *prompt-adaptive workflow generation*: tailor the whole workflow (model, LoRAs, samplers, steps) **per
  prompt**. Two methods — a training-free "in-context" selector (ComfyGen-IC) and a **tuning-based**
  predictor trained on (prompt → workflow → human-preference score) data (ComfyGen-FT). Both beat
  monolithic models *and* fixed hand-built workflows on human-preference and prompt-alignment scores.
  Lesson: **the best workflow is prompt-dependent; a learned selector beats one golden pipeline.**
- **GenAgent** (Wang et al., 2024; HF papers/2409.01392; benchmark **OpenComfy**). Represents workflows
  as **code**, builds them incrementally with collaborative agents, and self-corrects from execution
  feedback. Lesson: **code-as-workflow + step-wise construction + run-and-repair loop.**
- **ComfyBench / ComfyAgent** (Xue et al., CVPR 2025; project `xxyqwq.github.io/ComfyBench`). The
  reference benchmark: **200 tasks** (100 *vanilla* / 60 *complex* / 40 *creative*), plus annotations for
  **3,205 nodes** and 20 reference workflows. ComfyAgent is a multi-agent system that learns from existing
  workflows. **Hard numbers:** best overall **resolve rate ≈ 32.5%** (GPT-4o+ComfyAgent tied with
  o1-preview+RAG); ComfyAgent resolves only **~15% of creative tasks**. Five LLMs benchmarked
  (Llama-3.1-70B, Claude-3.5-Sonnet, GPT-4o, o1-mini, o1-preview). **Key takeaway: even frontier models
  autonomously build correct novel Comfy graphs only ~1/3 of the time — creative composition is unsolved.**
- **ComfyGPT** (arXiv 2503.17671, Mar 2025). Self-optimizing 4-agent system: **ReformatAgent** (normalize
  query) → **FlowAgent** (an LLM trained with **SFT + GRPO** that generates workflows *and auto-corrects
  errors*) → **RefineAgent** (RAG-backed quality pass) → **ExecuteAgent** (emit Comfy JSON + run). Ships
  **FlowDataset** (13,571 workflow-description pairs) and **FlowBench** (1,000-entry benchmark) with 4
  metrics: Format Validation, Pass Accuracy, Pass Instruct Alignment, Pass Node Diversity. Claims SOTA over
  prior LLM methods. Lesson: **a workflow-specialized, RL-tuned generator beats prompting a general LLM.**
- **ComfyMind** (arXiv 2505.17908, May 2025; `EnVision-Research/ComfyMind`). Two ideas worth stealing:
  the **Semantic Workflow Interface (SWI)** — abstract low-level node graphs into *named, natural-language
  callable functions* so the planner composes modules instead of wiring nodes (cuts structural errors); and
  **Search-Tree Planning with local feedback** — hierarchical decomposition where each subtask is executed
  and repaired independently. Reported **comparable to GPT-Image-1** across ComfyBench, GenEval, and
  Reason-Edit. **Lesson: give the agent a module-level API, not raw graph JSON — this is the single most
  repeated design win.**
- **ComfyUI-Copilot** (arXiv 2506.05010, ACL 2025 demo; `AIDC-AI/ComfyUI-Copilot`, shipped GitHub
  2026-02-23). Production plugin, not just a paper. Hierarchical multi-agent (central assistant + workers)
  over curated Comfy knowledge bases: node/model/LoRA recommendation, one-click workflow build, automatic
  debugging. **Real usage numbers:** 65.4% acceptance on recommended nodes, **85.9% on proposed
  workflows**; >85K queries from 19K users / 22 countries; 1.6K stars by May 2025. **Lesson: users accept
  full-workflow suggestions far more than piecemeal node edits — plan at the workflow granularity.**
- **ComfyUI-R1** (arXiv 2506.09790, Jun 2025; integrated into ComfyUI-Copilot). First **reasoning model**
  for workflow gen: a **7B** model, two-stage train (long-CoT SFT cold-start on 4K curated workflows →
  RL with a rule+metric hybrid reward for format validity / structural integrity / node fidelity). **Hard
  numbers: 97% format validity, 67% end-to-end ComfyBench pass — +11 absolute points over the prior best
  (which used GPT-4o / Claude).** **Lesson: a small, task-specialized local 7B beats prompting frontier
  closed models on this narrow task — directly relevant to a local-first lab.**
- **2026 frontier (low verification — search snippets only):** *ComfySearch* (arXiv 2601.04060, autonomous
  exploration/reasoning over Comfy workflows) and *COMFYCLAW* (arXiv 2607.01709, self-evolving skill
  harnesses). Direction of travel: agents that *accumulate reusable skills/workflows* rather than rebuild
  each time.

## 3. Iterative self-refinement (generate → critique → regenerate) — measured gains

This is the highest-ROI, model-agnostic lever, and the gains are now quantified.

- **Idea2Img** (arXiv 2310.08541, Microsoft, ECCV 2024). The seminal loop: GPT-4V drafts a prompt →
  generates → critiques its own image → revises, while **remembering the probed T2I model's quirks**.
  Validated by human preference study. Lesson: **the critic should learn the specific generator's failure
  modes across iterations, not critique in the abstract.**
- **Iterative Refinement Improves Compositional Image Generation** (arXiv 2601.15286, 2026). Cleanest
  measured result: T2I model + **VLM critic** + image editor + verifier, test-time loop. **+16.9% all-correct
  on ConceptMix (k=7), +13.8% on T2I-CompBench (3D-Spatial), +12.5% on Visual Jenga**, all vs
  compute-matched parallel sampling. Punchline: **"a strong VLM critic + a standard editing model is enough
  for SOTA compositional generation — without heavy tool stacks or model-specific training."** This is
  buildable locally today.
- **LumiGen** (arXiv 2508.04732, 2025). LVLM-enhanced iterative framework for fine-grained T2I — same
  generate/critique/refine skeleton.
- **Promptist / "Optimizing Prompts for T2I"** (arXiv 2212.09611, NeurIPS 2023) and follow-ups (e.g.
  ScienceDirect S104732032500255X, 2025). A **learned prompt rewriter**: SFT on hand-engineered prompts,
  then RL with a reward = aesthetic score + CLIP alignment. Beats manual prompt engineering, biggest gains
  **out-of-domain**. Lesson: **a small RL-tuned rewriter in front of the sampler is a durable, cheap gain;
  keep original user intent in the reward or it drifts.**

## 4. Multi-asset / consistency pipelines

- **AutoStudio** (arXiv 2406.01388, CVPRW 2026; `donahowe/AutoStudio`). Training-free multi-agent for
  **multi-turn** consistent-subject generation: **subject manager** (tracks each character across turns) +
  **layout generator** (bounding boxes) + **supervisor** (layout critique) + **drawer** (a **Parallel-UNet**
  with dual cross-attention for subject-aware features). **+13.65% avg FID, +2.83% char-char similarity on
  CMIGBench.** Lesson: **hold identity in an explicit agent-managed memory keyed per subject; don't rely on
  the prompt to carry consistency across a set.**
- **Character consistency toolbox (community-verified 2025-2026 practice):** for a fixed cast, the working
  recipe is **(a) IP-Adapter / IP-Adapter-FaceID or InstantID** for training-free identity transfer at
  inference, **(b) a per-character identity LoRA** (curated face + varied pose/outfit/light, conservative
  rank/steps) when you need robustness across many shots, **(c) ControlNet (pose/depth/edges)** for
  layout/pose control, and **(d) fixed seeds** for reproducibility. LoRA > IP-Adapter for *robust* identity;
  IP-Adapter wins for *fast/zero-train*. Storyboard/comic systems (MM-StoryAgent, and 2026 storyboarding
  agents like CANVAS) layer segmentation-masking + inpainting on top. **Lesson for us: the agent's job is to
  choose and parameterize these adapters per-shot and enforce seed/LoRA discipline — a structured tool
  surface, not free-text.**

## 5. What tool surface an LLM agent needs to drive generation well

Converging lessons across the systems above:

1. **Module-level API beats raw graph JSON.** ComfyMind's SWI, GenAgent's code-workflows, and
   ComfyUI-Copilot's high workflow-acceptance all point the same way: expose **named callable functions
   with typed params** ("text2img(prompt, model, steps, cfg, lora=[...])"), not 3,205 raw nodes. Raw JSON
   is where the ~2/3 ComfyBench failures live. Keep raw-graph access as an escape hatch for the ~15%
   creative tasks that need novel wiring.
2. **Structured params + a repair loop.** Every strong system runs **execute → read error → repair**
   (ComfyGPT's FlowAgent auto-correct, GenAgent feedback, ComfyMind local feedback). Machine-readable
   failure semantics (cf. SERF / MCP structured errors, arXiv 2603.13417) enable deterministic
   self-correction. **Budget the loop: 2-4 iterations captures most of the gain (§3).**
3. **Visual/gallery feedback closes the loop.** A VLM critic on the *rendered output* (not just the graph)
   is what delivers the +12–17% compositional gains. The agent needs the image back, plus a scorer
   (VLM/CLIP/aesthetic) as a tool.
4. **Async job model for heavy calls.** Cloud/video tools (Higgsfield-style MCP: Flux 2, GPT-Image-2,
   Nano-Banana-Pro, Sora 2, Veo, Kling) return a **job handle**; the agent polls. Design the local tool
   surface the same way so local and cloud back-ends are interchangeable.
5. **Prompt rewriter as a front stage; model router as a pre-stage.** DiffusionGPT + ComfyGen + Promptist
   all sit *before* generation and are cheap wins to include as default tools.

## 6. Local-fit reality (12 GB Ampere, SM86, bf16, no FP8 compute)

**Runs locally on the 3080 Ti (ComfyUI as the execution substrate):**
- SD1.5, SDXL (with `--lowvram` + tiled VAE), SD3.5 Medium, **Flux.1-dev (12B) only via GGUF Q4/Q5 (~6-7 GB
  weights) + text-encoder (T5-XXL) offload to CPU/RAM** — full bf16 Flux is ~24 GB and will not fit. Note
  Ampere has **no FP8 tensor cores**, so fp8 checkpoints run by upcast (works, slower) — prefer GGUF quants.
- All the *control* machinery is local and cheap: **LoRA, IP-Adapter/InstantID, ControlNet, fixed-seed**
  pipelines — this is exactly the multi-asset/consistency surface (§4).
- The **generate→VLM-critique→regenerate loop (§3)** is local-viable: a small local VLM (e.g. Qwen2.5-VL-7B
  quantized) as critic + SDXL/Flux-GGUF as generator. This is the single highest-ROI thing we can build
  entirely on-box.
- A **workflow-orchestrator LLM** can be local (ComfyUI-R1 **7B** is the standout — a specialized 7B beat
  GPT-4o/Claude at 67% ComfyBench pass). The catch is **GPU contention**: a 7B orchestrator + a diffusion
  model won't co-reside comfortably in 12 GB. Time-share the GPU (our `gpu_lease`) or run the orchestrator
  on CPU / offloaded while the sampler holds VRAM.

**Needs cloud (paid optional tier):**
- Large-scale **video** (Sora 2, Veo, Kling, Seedance) and top-tier unified image models (GPT-Image-1 /
  Nano-Banana-Pro / Flux 2) — VRAM and/or closed weights.
- Running a *large* orchestrator (70B-class) **concurrently** with local diffusion. Either the orchestrator
  or the generator goes to cloud when both must run hot at once.
- Big LoRA *training* batches are tight but doable at low rank/res; heavy training is better off-box.

## Sources

- DiffusionGPT — https://arxiv.org/abs/2401.10061 (primary; arXiv paper)
- RPG-DiffusionMaster — https://arxiv.org/abs/2401.11708 · https://github.com/YangLing0818/RPG-DiffusionMaster (primary + canonical repo)
- ComfyGen (NVIDIA/TAU) — https://arxiv.org/abs/2410.01731 · https://comfygen-paper.github.io/ (primary + project page)
- GenAgent / OpenComfy — https://huggingface.co/papers/2409.01392 (paper page)
- ComfyBench / ComfyAgent — https://openaccess.thecvf.com/content/CVPR2025/html/Xue_ComfyBench_Benchmarking_LLM-based_Agents_in_ComfyUI_for_Autonomously_Designing_Collaborative_CVPR_2025_paper.html · https://xxyqwq.github.io/ComfyBench/ (CVPR 2025 primary + project page; resolve-rate numbers)
- ComfyGPT / FlowBench — https://arxiv.org/abs/2503.17671 · https://comfygpt.github.io/ (primary + project page)
- ComfyMind (SWI + tree planning) — https://arxiv.org/abs/2505.17908 · https://github.com/EnVision-Research/ComfyMind (primary + repo)
- ComfyUI-Copilot — https://arxiv.org/abs/2506.05010 · https://github.com/AIDC-AI/ComfyUI-Copilot (ACL 2025 demo + production repo; adoption numbers)
- ComfyUI-R1 (7B reasoning) — https://arxiv.org/abs/2506.09790 (primary; 97% format / 67% pass numbers)
- Idea2Img — https://arxiv.org/abs/2310.08541 · https://idea2img.github.io/ (ECCV 2024 primary)
- Iterative Refinement Improves Compositional Image Generation — https://arxiv.org/html/2601.15286 (2026; measured +12–17% gains)
- LumiGen — https://arxiv.org/pdf/2508.04732 (2025; LVLM iterative T2I)
- Promptist / Optimizing Prompts for T2I — https://arxiv.org/abs/2212.09611 (NeurIPS 2023) · https://www.sciencedirect.com/science/article/pii/S104732032500255X (2025 RL prompt-opt follow-up)
- AutoStudio — https://arxiv.org/abs/2406.01388 · https://github.com/donahowe/AutoStudio (CVPRW 2026; CMIGBench numbers)
- Character consistency practice (IP-Adapter/LoRA/ControlNet) — https://huggingface.co/docs/diffusers/using-diffusers/ip_adapter · https://apatero.com/blog/anime-character-consistency-complete-guide-2025 (docs + community, 2025)
- MCP tool-surface / async job model — https://mcp.directory/blog/higgsfield-mcp-guide · https://arxiv.org/html/2603.13417v1 (2026 MCP deployment patterns / SERF error recovery)
- 2026 frontier (unverified snippets) — https://arxiv.org/pdf/2601.04060 (ComfySearch) · https://arxiv.org/pdf/2607.01709 (COMFYCLAW)

## Confidence + gaps

- **High confidence:** system identities, arXiv IDs, dates, and the headline numbers I fetched directly —
  ComfyBench (32.5% best resolve / 15% creative / 200 tasks), ComfyUI-R1 (97% / 67% / +11pts),
  ComfyUI-Copilot adoption (85.9% workflow acceptance), AutoStudio (+13.65% FID), the 2601.15286 refinement
  gains (+12–17%).
- **Medium:** DiffusionGPT/ComfyGPT/ComfyGen exact win-rates are author-reported and I saw only bar-charts,
  not tables — directional, not audited.
- **Naming/ID caution:** search results returned arXiv **2409.01392** for *both* GenAgent and ComfyBench;
  I attribute the arXiv id to GenAgent (HF-confirmed) and cite ComfyBench via its CVF/CVPR page. Verify the
  exact ComfyBench arXiv id before citing it in a finding.
- **Unverified:** the 2026 systems ComfySearch and COMFYCLAW are from snippets only — read the PDFs before
  relying on them. No independent third-party reproduction of the ComfyUI-R1 67% number was found.
