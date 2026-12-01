---
doc_id: core-agent-capabilities-survey-2026-06-17-embodied-action
title: 'Embodied Agents and Vision-Language-Action Models: A Research Brief (2024-2026)'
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

# Embodied Agents and Vision-Language-Action Models: A Research Brief (2024-2026)

## Executive Summary

The period 2024-2026 marks the consolidation of vision-language-action (VLA) models as the dominant paradigm for general-purpose robot policies. What began with Google's RT-1 (2022) and RT-2 (2023) as proofs-of-concept that internet-scale vision-language models (VLMs) could be co-fine-tuned for robot control has matured into a competitive ecosystem of open-source models (OpenVLA, Octo, π0, OpenVLA-OFT), large multi-embodiment datasets (Open X-Embodiment, DROID, AgiBot World), and several commercial robotics-foundation-model labs (Physical Intelligence, Figure, 1X, Skild AI). The central thesis—that pre-trained VLMs transfer enough common-sense and visual grounding to bootstrap manipulation policies—has held up empirically, but the field is now confronting hard limits on dexterity, long-horizon planning, and inference latency.

## RT-1 and RT-2: The Foundation

**RT-1 (Robotics Transformer 1)**, introduced by Google in late 2022, established the template: a 35M-parameter Transformer trained on ~130k episodes collected across 13 robots over 17 months. Key contributions were the demonstration that a single model could absorb diverse manipulation skills and that data scaling—not architectural exotica—drove generalization. RT-1 tokenized images via EfficientNet + FiLM conditioning, compressed actions to 256 discrete bins per dimension, and produced control at ~3 Hz.

**RT-2 (2023)** took the more consequential step: it reused the *exact* PaLI-X / PaLM-E VLM weights and treated robot actions as another language to be generated. Actions were string-encoded (`"1 128 91 241 5 101 127"`), letting the VLM's existing reasoning circuitry transfer to control. RT-2 showed emergent capabilities absent in RT-1—symbolic reasoning ("move the banana to the sum of 2+1"), semantic generalization to unseen objects, and chain-of-thought for multi-step tasks—at the cost of cloud inference (the 55B model ran off-robot at ~1-3 Hz).

RT-2's key insight, repeated across the field since: **co-fine-tuning** on web data + robot data preserves VLM capabilities; pure robot fine-tuning loses them. This has held in every subsequent VLA.

## The Open-Source Wave: OpenVLA, Octo, π0

**OpenVLA (Stanford/Berkeley/Google, June 2024)** was the inflection point for the open ecosystem. Built on Prismatic-7B (Llama-2 7B + DINOv2 + SigLIP vision encoders), trained on 970k Open X-Embodiment episodes, OpenVLA matched or beat the closed 55B RT-2-X on 29-task evaluation while being 7× smaller. Critically, weights, training code, and the full data pipeline were released. The action head retained RT-2's discretization: 256 bins per dimension, predicted autoregressively as language tokens.

OpenVLA exposed three limits that have driven follow-on work:

1. **Throughput**: ~6 Hz on an A100, too slow for high-frequency control.
2. **Single-arm bias**: trained mostly on 7-DoF arms; bimanual and humanoid transfer was weak.
3. **No action chunking**: predicting one step at a time hurt smoothness and made closed-loop control jittery.

**Octo (Berkeley, 2024)** took a different bet: smaller (27M-93M parameters), diffusion-based action head, designed from day one for multi-embodiment. Octo trained on 800k OXE episodes with a flexible task-conditioning scheme (language *or* goal image). Diffusion action heads—borrowed from Diffusion Policy (Chi et al., 2023)—proved important: they handled multimodal action distributions (e.g., grasp left *or* right) far better than the MSE or discretized heads in RT-1/OpenVLA.

**π0 (Physical Intelligence, Oct 2024)** is the current high-water mark for openly described VLAs. π0 pairs a PaliGemma-3B VLM backbone with a *flow-matching* action expert (a separate 300M-parameter transformer that runs at 50 Hz). The flow-matching head generates 50-step action chunks in one shot, decoupling VLM inference (~5 Hz) from control (~50 Hz). Trained on ~10k hours of in-house teleoperation data plus OXE, π0 demonstrated dexterous tasks—folding laundry, bussing tables, assembling cardboard boxes—that prior open VLAs could not approach. The π0.5 follow-up (early 2025) added open-world generalization claims (deploying in unseen kitchens with zero in-house data).

**OpenVLA-OFT (2025)** addressed OpenVLA's throughput and chunking gaps: parallel decoding of action chunks via bidirectional attention, continuous (not discretized) action regression, and FiLM-conditioned vision. ~25× faster inference than vanilla OpenVLA on the same hardware, with higher LIBERO success rates.

## Datasets: The Real Bottleneck

The 2024-2026 period made clear that the architectural delta between competitive VLAs is now small; **data is the moat.**

- **Open X-Embodiment (OXE, late 2023)** aggregated 22 robots, 60 datasets, ~1M+ episodes. It's the de facto pre-training mix for every open VLA.
- **DROID (2024)** added 76k teleoperated episodes specifically focused on diverse environments (564 scenes, 86 tasks) and is now standard in the pre-training cocktail.
- **AgiBot World (AgiBot, 2024-2025)** released ~1M humanoid bimanual episodes—a step-change for humanoid VLA training.
- **Bridge V2** remains the LIBERO/benchmark reference set.

The persistent gap: ~10⁶ robot episodes vs. ~10¹² text tokens or ~10¹⁰ image-text pairs. The field has responded with three strategies: (a) co-training with web data (universal), (b) synthetic data from simulation (RoboCasa, MimicGen), and (c) video pre-training on egocentric human data (Ego4D, EgoExo4D, EPIC-Kitchens). The video-pretraining bet—learning affordances and physics from passive video before any robot data—is the most active research direction as of 2026.

## Where LLMs Touch Robotics

Three distinct integration patterns have stabilized:

**1. LLM-as-policy (VLA).** The RT-2/OpenVLA/π0 lineage. The LLM *is* the controller; actions are tokens. Dominant for low-to-mid-level manipulation. Latency-bound at ~5-50 Hz depending on architecture.

**2. LLM-as-planner / Code-as-Policies.** The LLM emits structured plans, code, or skill-graph traversals; lower-level controllers execute. SayCan (2022), Code as Policies (2022), Inner Monologue, and more recently Voyager-style approaches in robotics (e.g., Eureka for reward design). Used heavily in mobile manipulation and long-horizon tasks where reactive VLA control is insufficient. NVIDIA's GR00T N1 (early 2025) explicitly architects a "System 2" VLM planner + "System 1" diffusion-transformer controller, echoing dual-process cognition.

**3. LLM-as-reward / curriculum.** Eureka (NVIDIA, 2023) and DrEureka (2024) use GPT-4 to write RL reward functions; the LLM doesn't run on the robot but shapes training. Eureka-trained pen-spinning and quadruped sim2real results were notable.

Pattern 1 generalizes; pattern 2 plans; pattern 3 trains. Real systems (Figure 02, 1X NEO, Physical Intelligence demos) combine all three.

## Humanoid Push (2024-2026)

The capital flowing into humanoids—Figure ($675M Series B, Feb 2024; partnership with OpenAI, dissolved Feb 2025; in-house "Helix" VLA, Feb 2025), 1X (NEO Beta, household deployment), Tesla Optimus, Apptronik Apollo, Unitree G1/H1, Sanctuary Phoenix—forced the VLA field to confront bimanual coordination and whole-body control. Helix (1X collaborator Figure) and GR00T are the most-described humanoid VLAs as of 2026; both use the dual-system architecture (VLM @ ~7-9 Hz + transformer controller @ 200 Hz) that π0 pioneered.

The unresolved question for humanoids in 2026: does whole-body control belong inside the VLA, or as a separate low-level MPC/RL layer the VLA conditions? Empirically, hybrid stacks are winning—the VLA outputs end-effector targets or contact schedules, and a classical controller handles balance.

## What's Hard Right Now (Late 2025 / 2026)

1. **Dexterity ceiling.** Five-finger manipulation, in-hand reorientation, and contact-rich assembly remain weak. Diffusion Policy + tactile sensing helps but doesn't close the gap.

2. **Long-horizon reliability.** VLAs handle 5-15 second tasks well; 5-minute tasks (cooking, assembly) require explicit planning + memory. Hierarchical VLA proposals (RoboFlamingo, RT-H, GR00T's dual system) are active but not solved.

3. **Sim-to-real for manipulation.** Locomotion sim2real is largely solved (massive parallel RL in Isaac Gym). Manipulation sim2real remains hard due to contact physics and visual gap; methods like RialTo (real-to-sim-to-real) are promising but bespoke.

4. **Evaluation.** LIBERO, SIMPLER, CALVIN, and the new RoboArena (2025) provide benchmarks, but real-robot eval is expensive and high-variance. Pre-registration (ADR-004's `N≥8 seeds + pass^k` discipline) is the right answer; the broader field is undisciplined here.

5. **Safety.** Almost no published work on adversarial robustness of VLAs or red-teaming for embodied deployment. The systemic risk from prompt-injection-into-a-robot is acknowledged but underinvested.

6. **Inference cost.** A 3B-7B VLA running at 30+ Hz on-robot is still rare. Quantization (QuARV, FAST tokenizers), action chunking, and split inference (VLM on-cloud, controller on-edge) are the active mitigations.

## Implications for the Lab

This zone's "deployable local agent on one 3080 Ti" constraint maps awkwardly to VLA work:

- A 7B VLA at bf16 fits on 12 GB VRAM only with KV-cache discipline; π0-size (3B + 300M) is the realistic ceiling.
- Action-chunking + parallel decoding (OpenVLA-OFT, π0) are the right inference patterns for this hardware tier.
- The lab has no manipulation hardware in scope; the realistic research surface is (a) VLA *evaluation* and red-teaming, (b) LLM-as-planner / code-as-policy for software-agent tasks (which is the existing trajectory), or (c) using VLA pre-training datasets (OXE, DROID) as multimodal grounding for non-robot agents.

If a robotics-adjacent EXP is proposed, the contamination probe amendment (n≥100 stratified, paired orig/perturbed) applies cleanly to VLA evals—LIBERO and SIMPLER both have known data-overlap risks with OXE pre-training, and most published VLA results do *not* report contamination checks.

## Key References for Follow-Up

- Brohan et al., *RT-1* (2022), *RT-2* (2023) — Google DeepMind
- Kim et al., *OpenVLA* (arXiv 2406.09246, 2024) — Stanford/Berkeley
- Octo Model Team, *Octo* (arXiv 2405.12213, 2024) — Berkeley
- Black et al., *π0: A Vision-Language-Action Flow Model* (Physical Intelligence, Oct 2024)
- *OpenVLA-OFT* (Kim et al., 2025) — chunked / continuous-action refinement
- *Open X-Embodiment* (arXiv 2310.08864) and *DROID* (2024) — datasets
- NVIDIA, *GR00T N1* (early 2025) — humanoid foundation model
- Chi et al., *Diffusion Policy* (RSS 2023) — action-head ancestor
- Ma et al., *Eureka* (2023), *DrEureka* (2024) — LLM-as-reward

For a 2026 lab survey the most efficient single read is the π0 technical report (it summarizes prior VLAs in its related work) plus the GR00T N1 paper for the dual-system architectural turn.
