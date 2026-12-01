---
doc_id: core-agent-capabilities-survey-2026-06-17-perception-multimodal
title: 'Multimodal Perception for Agents: Vision-Language Models for Screen Understanding and GUI Parsing (2024-2026)'
zone: lab
kind: guide
status: active
owner: m
created: '2026-06-17'
last_updated: '2026-06-17'
tags:
- lab
- research
- survey
---

# Multimodal Perception for Agents: Vision-Language Models for Screen Understanding and GUI Parsing (2024-2026)

## Overview

Between 2024 and 2026, multimodal perception for autonomous agents underwent a fundamental shift from "vision-language models that can describe screens" to "perception modules specifically engineered for actionable GUI grounding." The defining challenge is no longer whether a VLM can recognize a button — it is whether the model can output a precise pixel coordinate, element bounding box, or semantic handle that a downstream policy can act on, across heterogeneous resolutions, operating systems, and rendering pipelines. This shift produced a distinct lineage of "grounding-specialized" models (UGround, OS-Atlas, SeeClick, Ferret-UI, ShowUI) that diverged from generalist VLMs, alongside chart/diagram comprehension systems that treat visual structure as a parseable artifact rather than a holistic image.

## The Grounding Problem and Its Reformulation

Early agent stacks (2023-early 2024) relied on accessibility trees, DOM snapshots, or HTML scrapes to bridge perception and action. This approach has three failure modes that became increasingly visible: (1) accessibility trees are unreliable or absent on many native applications, web canvases, and games; (2) DOM-derived element ids are brittle across renders and frames; (3) accessibility-tree-only agents fail entirely on desktop OS automation, video conferencing, image editors, and any pixel-rendered surface. The 2024 reformulation, crystallized by UGround (Gou et al., 2024), is to treat the screen as a pure image and require the perception model to map *natural language referring expressions* directly to *pixel coordinates*. The agent's policy emits "click the blue Submit button at the bottom of the dialog"; the grounding model emits `(x, y)`.

This SeeAct-V style decomposition — planner VLM emits language, grounding VLM emits coordinates — has become the dominant architectural pattern. It decouples high-level reasoning (where stronger generalist models like GPT-4o, Claude 3.5/4 Sonnet, Gemini excel) from low-level visual grounding (where specialized smaller models trained on millions of screen-element pairs dominate).

## UGround: Universal Visual Grounding

UGround, released late 2024 by OSU NLP Group, was the first widely-adopted purely-visual grounding model for GUI agents. The training recipe combines roughly 10M synthetically-generated screen-element pairs drawn from web rendering (HTML pages rendered to images with element bounding boxes preserved), supplemented with mobile and desktop screenshots annotated via accessibility metadata. The base model is a LLaVA-NeXT variant fine-tuned for the grounding task.

UGround's key empirical contribution was demonstrating that a vision-only grounding model could match or exceed accessibility-tree-based agents across web (Mind2Web, WebArena), mobile (AndroidWorld), and desktop (OSWorld) benchmarks when paired with a strong planner. On Mind2Web with GPT-4o as planner, UGround-driven SeeAct-V outperformed HTML-based SeeAct on multiple subset evaluations. The model is open-source and has become a common baseline.

Successor releases through 2025 (UGround-V1, UGround-V1-7B, UGround-V1-72B based on Qwen2-VL) scaled both data and backbone. The 72B variant pushed state-of-the-art on ScreenSpot and ScreenSpot-Pro (a high-resolution professional-software benchmark) past 80% on most subsets, though latency makes it less practical for online agent deployment than the 7B variant.

## OS-Atlas: Cross-Platform Foundation Action Model

OS-Atlas (Shanghai AI Lab / Shanghai Jiao Tong, late 2024) framed the same problem at a larger scale and across more platforms. The team assembled the largest publicly-released GUI grounding corpus to date — roughly 13M GUI elements across Windows, macOS, Linux, Android, and Web — and trained a foundation action model that produces both grounding outputs and action predictions in a unified format.

OS-Atlas's distinguishing claims: (1) cross-platform generalization, especially to desktop OS environments that prior models trained primarily on web data handle poorly; (2) a unified action space that subsumes click/type/scroll/drag/hotkey across platforms; (3) competitive performance with closed planners while being fully open. On ScreenSpot-Pro, OS-Atlas-7B significantly outperformed CogAgent and SeeClick at comparable size, and the 4B variant remained competitive for resource-constrained deployment.

The OS-Atlas data release (OS-Atlas-data) is itself a notable artifact — its scale and platform coverage have made it a standard pre-training corpus for subsequent grounding models.

## AutoUI, SeeClick, Ferret-UI, ShowUI, CogAgent

Several parallel efforts shaped the design space:

**SeeClick** (early 2024) was an early proof that grounding-specialized fine-tuning on GUI screenshots produced large gains over generalist VLMs at the click prediction task. It established ScreenSpot as a standard benchmark.

**Ferret-UI** (Apple, 2024; Ferret-UI 2 in 2025) focused specifically on mobile UI understanding with "any-resolution" handling — slicing high-resolution screens into sub-images while preserving global context — which proved important for parsing dense UIs. Ferret-UI 2 extended this to multi-platform.

**CogAgent** (Tsinghua / Zhipu, 2024) was an early 18B-scale GUI agent with a dual-encoder design: a low-resolution encoder for global layout and a high-resolution encoder for text/icon detail. CogAgent-9B-20241220 substantially improved on the original and was for a period the strongest open agent on GUI benchmarks.

**ShowUI** (Show Lab NUS, late 2024) introduced "UI-Guided Visual Token Selection" to compress redundant visual tokens (large uniform background regions, repeated patterns) and "interleaved vision-language-action streaming" to unify navigation, grounding, and action in one decoder pass. ShowUI's claim was efficiency parity at 2B parameters with much larger models.

**AutoUI / Auto-GUI** (2024) targeted Android specifically, training on AITW (Android in the Wild) trajectories and producing a chain-of-action prediction head. This lineage continued through Android Control and the AndroidWorld benchmark.

**Aguvis** (Salesforce / NUS, late 2024) was an early attempt to train a single model that fully replaces the planner-grounder split, producing both inner-monologue reasoning and grounded actions. Performance was competitive but the SeeAct-V decomposition remained more practical because it allows independent upgrading of planner and grounder.

## Benchmarks: ScreenSpot, ScreenSpot-Pro, OSWorld, WebArena, AndroidWorld

The benchmark stack stabilized around:

- **ScreenSpot / ScreenSpot-Pro / ScreenSpot-v2**: static grounding — given a screenshot and a referring expression, predict the target element's coordinate. ScreenSpot-Pro raised the difficulty with professional-software screenshots (CAD, IDE, video editing) at native high resolution where earlier models collapse.
- **OSWorld** (2024): full desktop OS agent benchmark across Ubuntu/Windows/macOS in containerized VMs, with 369 real-world tasks. Headroom remains large — top open agents in 2025 reached the mid-40% range.
- **WebArena / VisualWebArena**: realistic web tasks in self-hosted sites. VWA specifically requires visual grounding (image-based queries).
- **AndroidWorld** (DeepMind, 2024): 116 tasks across 20 real Android apps, programmatically verified.
- **Windows Agent Arena** (Microsoft, 2024): Windows-specific desktop tasks.
- **Mind2Web / Mind2Web 2** (2025): generalist web agent evaluation extending the original.

The persistent finding across these benchmarks is that grounding accuracy on static ScreenSpot tasks is high (>80% for top models on the standard split), but end-to-end task success on OSWorld and WebArena remains far lower — pointing to planning, memory, and recovery rather than grounding as the current bottleneck for desktop and complex web tasks.

## Chart and Diagram Comprehension

Chart understanding evolved on a partially separate track. The 2024-2026 trajectory:

**ChartQA, ChartGemma, ChartLlama, MatCha, Pix2Struct** established that chart-specific pretraining (rendered chart → underlying data table) substantially outperforms generalist VLMs. **Deplot** and follow-ups pursued an explicit "chart → table" decomposition that lets a downstream LLM reason on structured data rather than pixels.

**ChartMoE** (2024) introduced a mixture-of-experts approach with experts specialized for different chart types and reasoning patterns. **MMC** and **CharXiv** (2024) pushed evaluation to more realistic scientific charts, exposing that earlier benchmarks were saturated on synthetic data while real arxiv charts remained hard. **ChartGemma** (2024) fine-tuned Gemma-based VLMs on diverse real-world chart instructions.

**Diagram understanding** — flowcharts, system architectures, biological pathways, circuit diagrams — remained substantially harder than charts through 2026. **FlowVQA** and **DiagramQA**-style benchmarks consistently show frontier closed models (GPT-4o, Claude 3.5/4, Gemini 1.5/2) substantially ahead of open VLMs, with the gap driven by long-range visual reasoning across connected components. Specialized approaches that extract a graph representation first (node detection + edge tracing) and reason on the graph outperform end-to-end VLMs on structural questions, though they lose information about visual emphasis and styling.

## Set-of-Mark and Visual Prompting

A parallel line of work avoided training new grounding models entirely by augmenting screenshots before they reach a generalist VLM. **Set-of-Mark prompting** (Microsoft, 2023, widely adopted in 2024 agents) overlays numbered marks on detected UI elements; the VLM then emits a mark id rather than a coordinate. This works well with strong closed VLMs and dodges the grounding training problem, but depends on a reliable element detector (omniparser, SAM-based detectors, accessibility-tree-derived boxes). **OmniParser** (Microsoft, late 2024; v2 in 2025) became the standard open detector for this pattern — a YOLO-based icon detector plus a captioning model that produces structured element descriptions feeding into the VLM.

OmniParser v2 + a strong planner (GPT-4o, Claude) became a competitive baseline through 2025-2026, especially for users unwilling to deploy a separate grounding model. The tradeoff is latency (detection adds 1-3 seconds) and detector failures on non-standard UIs.

## Anthropic Computer Use and Closed-Model Grounding

Anthropic's "computer use" capability (Claude 3.5 Sonnet, October 2024; substantially upgraded in Claude 3.7 / 4 / 4.5 lines through 2025-2026) was the first widely-deployed closed model with native pixel grounding for arbitrary desktop screens. Implementation details are not public but capability evaluations indicate Claude's grounding is competitive with specialized open models on web/desktop screenshots and substantially better at recovery, error handling, and multi-step coherence. OpenAI's Operator (2025) and Google's "computer use" Gemini variants followed. These closed systems have generally outpaced open agents on end-to-end task success while open models remain competitive on isolated grounding accuracy.

## What's Settled and What's Open

Settled by 2026:
- The planner-grounder decomposition (SeeAct-V style) is the dominant pattern for open agent stacks.
- Pure-vision grounding is preferable to accessibility-tree dependence for cross-platform deployment.
- Open grounding models at 7B scale (UGround-V1-7B, OS-Atlas-7B, ShowUI-2B) are practical on commodity hardware including the lab's 12 GB 3080 Ti.
- ScreenSpot-Pro has replaced ScreenSpot as the meaningful benchmark for grounding capability.
- OmniParser-style preprocessing + closed VLM remains a competitive deployment pattern when grounding model training is undesirable.

Open as of 2026:
- High-resolution, high-density UIs (CAD, IDEs, data-dense dashboards) still degrade grounding accuracy substantially.
- Diagram and flowchart understanding lags chart understanding by roughly one model generation.
- Robustness to UI changes (A/B-test variants, locale changes, dark mode) is undermeasured.
- Verification — does the agent see what it thinks it sees, post-action — is consistently weak and dominates failure modes in long horizons.
- Latency-quality tradeoffs for online deployment remain unfavorable: 72B grounders are accurate but slow, 7B grounders fast but error-prone on hard screens.

For a lab targeting deployable local agents on a single 3080 Ti, the practical near-term stack is: closed or strong open planner (Claude, GPT, or a 14-32B open VLM swapped via llama-swap) + UGround-V1-7B or OS-Atlas-7B as grounder + OmniParser v2 as a fallback detector for non-standard UIs, with bf16 inference and KV-cache reuse across same-screenshot queries. The chart/diagram path is less mature for local deployment; routing chart-heavy queries to a closed model remains the pragmatic choice through 2026.
