---
doc_id: agentic-evaluation-survey-2026-06-17-multimodal-eval
title: 'Multimodal Agent Evaluation: Benchmarks for GUI Grounding, Computer Use, and Contamination-Resistant Assessment (2024-2026)'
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

# Multimodal Agent Evaluation: Benchmarks for GUI Grounding, Computer Use, and Contamination-Resistant Assessment (2024-2026)

## Overview

Between 2024 and 2026, multimodal agent evaluation has shifted from static visual question answering toward dynamic, interactive benchmarks that test grounding, planning, and execution in real software environments. The field has converged on three axes: (1) GUI element grounding (can the model click the right pixel?), (2) full computer-use tasks (can the model complete a real workflow?), and (3) contamination-resistant designs that resist the train/test leakage now endemic to web-scraped corpora. This report surveys the dominant benchmarks, recent results, and open methodological problems.

## GUI Grounding: ScreenSpot and its successors

**ScreenSpot** (Cheng et al., 2024) was the first widely-adopted benchmark explicitly targeting GUI grounding for visual language models. It contains 1,272 instructions across mobile (iOS/Android), desktop (macOS/Windows), and web platforms, paired with screenshots and bounding-box ground truth for the target element. The task is deceptively simple: given a natural-language instruction and a screenshot, output the (x, y) coordinate of the correct element. Early VLMs (GPT-4V, baseline LLaVA variants) scored under 20% on desktop and web subsets, while SeeClick (the paper's proposed model, a fine-tuned Qwen-VL with 1M synthetic GUI examples) reached ~53% average accuracy.

**ScreenSpot-Pro** (2024-2025) extended the original to high-resolution professional software — CAD, IDEs, creative tools, scientific applications — at native 4K+ resolution. This exposed a sharp resolution wall: models that handled 1080p mobile screens at 70%+ collapsed to single-digit accuracy on professional desktop captures, because the tokenizer either downsamples to illegibility or blows past context limits. UI-TARS-7B (ByteDance, late 2024) reported ~58% on ScreenSpot-Pro, and ShowUI, OS-Atlas, and Aguvis all clustered in the 40-60% range. By early 2026, frontier models with native high-resolution vision (Claude 3.5/3.7 Computer Use, GPT-4o variants) had pushed ScreenSpot-Pro into the 70%+ range, but the benchmark remains a meaningful discriminator for sub-frontier models.

**ScreenSpot-v2** appeared alongside OS-Atlas (Wu et al., 2024) with cleaned annotations after the community discovered ~15% of ScreenSpot's bounding boxes were imprecise or ambiguous. The error rate on the original benchmark was masking real model improvements, an instructive case for benchmark hygiene.

## OSWorld-G and the OSWorld family

**OSWorld** (Xie et al., 2024) introduced a fully executable evaluation environment: a Docker-based Ubuntu desktop with 369 tasks spanning Chrome, LibreOffice, GIMP, VS Code, file manager, and Thunderbird. Unlike ScreenSpot's single-shot grounding, OSWorld tasks require multi-step planning, often 10-30 actions, with execution-based scoring (did the file get saved? did the email send?). Initial results were grim: Claude 3 Opus scored 14.9%, GPT-4V 12.2%, while human performance was 72.4% — a gap roughly 5× larger than contemporary text-only benchmarks.

**OSWorld-G** is the grounding-focused subset/derivative released in 2025, isolating the perception failure mode by providing the correct planning trace and scoring only on whether the model can identify the right screen region. This decomposition has been important: it lets researchers attribute failure to grounding vs. planning vs. execution. Results through early 2026 show grounding accuracy has improved dramatically (UI-TARS-72B, Claude Computer Use, OS-Atlas-Pro all exceed 60% on grounding subsets) while end-to-end OSWorld scores have crawled from 14% to ~40-50% — confirming the bottleneck has shifted to long-horizon planning and error recovery.

**WindowsAgentArena** (Bonatti et al., Microsoft, 2024) is the Windows analog with 154 tasks across 11 applications, executed in Azure VMs in parallel for ~20-minute eval runs. The shorter eval cycle has made it popular as a development loop. Anthropic's Claude 3.5 Computer Use was first benchmarked here and on OSWorld at release.

**AndroidWorld** (Rawles et al., DeepMind, 2024) provides 116 Android tasks across 20 real apps in an emulator, with deterministic initial states reseeded per run. The deterministic seeding is a critical detail — earlier mobile benchmarks (AndroidArena, MobileEnv) had non-reproducible app states that contaminated cross-run comparisons.

## GUI-World and broader video/interaction benchmarks

**GUI-World** (Chen et al., 2024) takes a different tack: rather than evaluating action prediction, it tests GUI *understanding* via 12,000+ video clips of human GUI interactions paired with QA. The eight task categories include basic comprehension, sequential reasoning, predictive reasoning, and dynamic state tracking. The key contribution is exposing that VLMs which score well on static screenshot QA collapse on video — they cannot integrate state changes over time. GPT-4V scored ~42% on dynamic tasks vs. ~71% on static screenshot QA from the same UI surfaces. This temporal grounding gap is now a recognized open problem and motivates the design of newer evals like **VideoGUI** (2024) and **Mind2Web-Live** (2025).

**Mind2Web** (Deng et al., 2023, with major 2024-2025 extensions) covers 2,000+ tasks across 137 real websites. Mind2Web-Live (2024) re-runs the original tasks against live websites monthly, partly to detect benchmark decay (a website redesign breaks ground truth) and partly as a contamination probe — frozen 2023 task traces leak into pretraining corpora, so live re-execution gives a cleaner signal.

**VisualWebArena** (Koh et al., 2024) and **WebArena** (Zhou et al., 2024) provide reproducible web environments (self-hosted clones of Reddit, GitLab, OpenStreetMap, e-commerce, CMS) with 910 tasks. Self-hosting was a deliberate contamination-resistance choice: the task distributions, URLs, and DOM structures don't appear in CommonCrawl. State-of-the-art end-to-end success rates climbed from ~14% (GPT-4) at release to ~50% (Claude 3.7 with computer use) by Q1 2026.

## Multimodal reasoning benchmarks

Beyond GUI-specific evals, several benchmarks target compositional multimodal reasoning that agents must do en route to deployable behavior.

**MMMU** (Yue et al., 2024) and **MMMU-Pro** (2024) test college-level multimodal reasoning across 30 subjects. MMMU-Pro tightened the original by filtering text-only-solvable questions (a ~30% contamination issue with original MMMU) and adding a vision-only variant where the question is rendered into the image. Frontier models (Claude 3.7, GPT-4o, Gemini 2.0) all score in the 65-75% range on MMMU-Pro; the original MMMU is largely saturated.

**MathVista** (Lu et al., 2024) and **MathVision** (2024) cover visual math reasoning — chart reading, geometry, scientific figure interpretation. These tasks correlate strongly with downstream agent performance on data-analysis and scientific workflow tasks.

**CharXiv** (Wang et al., 2024) targets scientific chart understanding from arXiv with two question types: descriptive (factual readout) and reasoning (inference across chart elements). Models do well on descriptive (~80%) but poorly on reasoning (~40-50%), and this gap has barely closed in 18 months — a stubborn capability deficit that affects any agent reading dashboards or research papers.

**BLINK** (Fu et al., 2024) tests 14 classical CV tasks (depth, correspondence, forensics, multi-view reasoning) reformulated as multimodal QA. It revealed that VLMs are weak at tasks specialist CV models solve trivially — a finding that motivated several 2025 efforts to integrate specialist vision encoders into agent architectures.

## Contamination-resistant multimodal evaluation

Contamination is the dominant methodological problem. The web-scraped pretraining corpora powering current VLMs almost certainly contain ScreenSpot screenshots, OSWorld task descriptions (released on GitHub), and most MMMU images. Several 2024-2026 designs address this directly.

**PaCoST** (EMNLP 2024) — paired contamination signature tests — is the most cited methodology for textual eval contamination and underlies the lab's 2026-06-17 amendment requiring n≥100 stratified paired orig/perturbed evals for any FT experiment that might overlap its training mix. PaCoST presents the model with original and perturbed (semantically equivalent but lexically novel) variants of held-out questions; statistically significant performance gaps on originals indicate memorization. Multimodal extensions appeared in 2025 (MMCoST, VisCon) that perturb images via crop/blur/recolor while preserving the answer, and perturb text via paraphrase.

**Image perturbation as contamination probe**: the practical workhorse is rendering the same task in a freshly generated UI screenshot (different theme, font, layout) and comparing accuracy. UI-TARS reported ~5% accuracy drop on perturbed variants while several open-source models dropped 15-25%, suggesting heavier memorization.

**Live re-execution** (Mind2Web-Live, OSWorld monthly refresh): the eval environment itself drifts (websites redesign, apps update), so memorized solutions decay. The cost is reproducibility across time — comparing scores across months requires careful versioning.

**Held-out closed evals**: Anthropic, OpenAI, and DeepMind all maintain private multimodal eval sets that have never been published. These are the most trusted signals but are not available to the open community. Reproducibility-conscious community efforts (LMSys VisionArena, ChatbotArena multimodal) use human pairwise preferences on novel queries as a contamination-resistant alternative, at the cost of slower iteration.

**SWE-bench Multimodal** (2024) extends the influential SWE-bench framework to issues that require understanding screenshots/UI mockups. As a deliberately constructed eval from filtered GitHub issues with execution-based scoring, it inherits SWE-bench's contamination resistance (though with the same caveat that solved issues may now appear in training data).

**OSU-NLP's WebVoyager** (2024) uses a GPT-4V judge to score successful task completion on 643 live web tasks across 15 popular sites. The live-web property provides ongoing contamination resistance, but the LLM-judge introduces its own biases.

## Cross-cutting findings

Three patterns emerge from this body of work:

1. **The grounding-planning gap has inverted.** In 2024, VLMs failed primarily at perception — they couldn't find the button. By 2026, frontier models find the button reliably but fail at multi-step planning and error recovery. The benchmark bottleneck has moved from ScreenSpot to OSWorld end-to-end success.

2. **Resolution and context length dominate practical performance.** ScreenSpot-Pro and high-resolution chart benchmarks expose this clearly: models with native 1568+ resolution patches consistently outperform models that downsample, regardless of parameter count.

3. **Contamination resistance is now a benchmark design property, not a post-hoc filter.** New benchmarks (Mind2Web-Live, OSWorld with monthly task refresh, perturbation-paired variants) build it in. The PaCoST n≥100 paired-eval methodology is being adopted as the minimum bar for FT experiment validity.

For deployable local agent work, the practical implications are: (1) use OSWorld-G or ScreenSpot-v2 as the grounding gate, (2) WindowsAgentArena or AndroidWorld as the fast iteration loop, (3) OSWorld end-to-end as the deployability gate, and (4) build a perturbation-paired contamination probe into any FT eval suite.

## Sources

- Cheng et al., "SeeClick: Harnessing GUI Grounding for Advanced Visual GUI Agents" (ACL 2024)
- Xie et al., "OSWorld: Benchmarking Multimodal Agents for Open-Ended Tasks in Real Computer Environments" (NeurIPS 2024)
- Bonatti et al., "Windows Agent Arena: Evaluating Multi-Modal OS Agents at Scale" (Microsoft, 2024)
- Rawles et al., "AndroidWorld: A Dynamic Benchmarking Environment for Autonomous Agents" (DeepMind, 2024)
- Chen et al., "GUI-World: A Dataset for GUI-Oriented Multimodal LLM-Based Agents" (2024)
- Deng et al., "Mind2Web: Towards a Generalist Agent for the Web" (NeurIPS 2023); Mind2Web-Live (2024-2025)
- Koh et al., "VisualWebArena: Evaluating Multimodal Agents on Realistic Visual Web Tasks" (ACL 2024)
- Zhou et al., "WebArena: A Realistic Web Environment for Building Autonomous Agents" (ICLR 2024)
- Yue et al., "MMMU" (CVPR 2024); MMMU-Pro (2024)
- Lu et al., "MathVista" (ICLR 2024); MathVision (2024)
- Wang et al., "CharXiv" (NeurIPS 2024)
- Fu et al., "BLINK: Multimodal Large Language Models Can See but Not Perceive" (ECCV 2024)
- Wu et al., "OS-Atlas: A Foundation Action Model for Generalist GUI Agents" (2024)
- UI-TARS technical report (ByteDance, 2024-2025)
- "PaCoST: Paired Confidence Significance Testing for Benchmark Contamination Detection in LLMs" (EMNLP 2024)
- WebVoyager (OSU-NLP, 2024); SWE-bench Multimodal (2024)
- Anthropic Claude 3.5/3.7 Computer Use technical documentation
