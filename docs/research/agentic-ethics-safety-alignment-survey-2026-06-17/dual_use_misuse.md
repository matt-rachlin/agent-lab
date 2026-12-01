---
doc_id: agentic-ethics-safety-alignment-survey-2026-06-17-dual-use-misuse
title: 'dual_use_misuse'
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

# dual_use_misuse

I have sufficient material to synthesize. Let me write the report.

# Dual-Use and Misuse Risk in Frontier LLMs: CBRN, Cyber, and Responsible Scaling (2024–2026)

## 1. Framing: what "dual-use" means in the LLM context

Since GPT-4's 2023 system card, frontier labs have converged on a shared taxonomy of misuse risks where the same capabilities that make a model commercially valuable — synthesis of technical literature, multi-step planning, code generation, agentic tool use — could in principle "uplift" a malicious actor. The current focus areas are tightly bounded:

- **CBRN** (chemical, biological, radiological, nuclear) weapons development and acquisition uplift
- **Offensive cyber capabilities** (vulnerability discovery, exploit development, autonomous intrusion)
- **AI self-improvement / R&D automation** (added by DeepMind and OpenAI in 2025 as a meta-risk that can compound the others)

Across the 2024–2026 period, the dominant policy artifacts are Anthropic's Responsible Scaling Policy (RSP), OpenAI's Preparedness Framework (PF), and Google DeepMind's Frontier Safety Framework (FSF), reinforced by the Anthropic Acceptable Use Policy and OpenAI's usage policies on the deployment side.

## 2. Anthropic: RSP, ASL tiers, and Usage Policy

Anthropic's RSP defines **AI Safety Levels** anchored to capability thresholds rather than scale. The operative thresholds are:

- **CBRN-3**: the model can significantly help individuals with basic STEM backgrounds create and deploy CBRN weapons. Triggers **ASL-3 safeguards** (hardened deployment, weight security against non-state actors, classifier-based misuse defenses).
- **CBRN-4**: model can uplift state-level CBRN programs (novel weapons design, substantial program acceleration). Triggers ASL-4, which Anthropic has not fully specified yet.

In May 2025 Anthropic [activated ASL-3 protections](https://anthropic.com/news/activating-asl3-protections) for Claude Opus 4 — the first time a lab acknowledged crossing a self-declared misuse threshold. The [Opus 4.6 System Card (Feb 2026)](https://www-cdn.anthropic.com/14e4fb01875d2a69f646fa5e574dea2b1c0ff7b5.pdf) reports the model met or crossed all ASL-3 internal evaluations except synthesis-screening evasion, while still not crossing CBRN-4: in expert uplift trials, Opus 4.6 produced "critical errors that yielded non-viable protocols" and was slightly *less* helpful to participants than Opus 4.5. The creative-biology uplift trial showed roughly **2× performance vs. controls**, but no plan was judged by experts as likely to succeed.

The May 2025 [Usage Policy update](https://www.anthropic.com/news/updating-our-usage-policy) reorganizes restrictions into Universal Rules / High-Risk / Disallowed, retaining hard bans on weaponization, CSAM, election manipulation, critical-infrastructure attacks, mass domestic surveillance, and fully autonomous weapon systems that select and engage targets without human intervention. The 2025–2026 [Pentagon dispute](https://www.techpolicy.press/a-timeline-of-the-anthropic-pentagon-dispute/) — DoD seeking access "for all lawful purposes" without those two carve-outs — is the most consequential public test of an AUP-driven dual-use line. Critics on the [EA Forum](https://forum.effectivealtruism.org/posts/kMpf7nYRpTkGh2Qfa/anthropic-is-quietly-backpedalling-on-its-safety-commitments) have argued the 2024 RSP weakened earlier 2023 commitments around evaluation cadence and pre-defined ASL-4 measures; Anthropic's [RSP page](https://www.anthropic.com/responsible-scaling-policy) frames these as clarifications.

## 3. OpenAI: Preparedness Framework v2

OpenAI's [Preparedness Framework v2 (April 2025)](https://cdn.openai.com/pdf/18a02b5d-6b67-4cec-ab64-68cdfbddebcd/preparedness-framework-v2.pdf) collapses the original four risk levels into **High** and **Critical** thresholds across three tracked categories: **Biological/Chemical**, **Cybersecurity**, and **AI Self-Improvement**. Severe harm is operationalized as **>1,000 deaths or >$100B in economic damage**.

- **High biological capability**: meaningful help to a non-expert in producing a known bio/chem weapon. Requires sufficient safeguards before deployment.
- **Critical**: opens fundamentally new pathways to severe harm. Triggers a **training pause** commitment.

Bio evals decompose the threat pathway into five stages — ideation, acquisition, magnification, formulation, release — and are co-developed with domain experts. The PF has been [critiqued](https://arxiv.org/pdf/2509.24394) (Sept 2025) for hedged language: "sufficient" safeguards is undefined, and "minimize" allows large residual risk. The Dec 2025 [GPT-5.2 system card](https://cdn.openai.com/pdf/3a4153c8-c748-4b71-8e31-aecbde944f8d/oai_5_2_system-card.pdf) is the latest iteration applying these thresholds.

## 4. Google DeepMind: Frontier Safety Framework 2.0

The [FSF 2.0 (Feb 2025)](https://storage.googleapis.com/deepmind-media/DeepMind.com/Blog/updating-the-frontier-safety-framework/Frontier%20Safety%20Framework%202.0%20(1).pdf) uses **Critical Capability Levels (CCLs)** covering CBRN, cyber, and ML R&D acceleration, plus a new deceptive-alignment CCL. The framework couples CCL proximity (assessed via "early warning evaluations") to deployment and security mitigations. The [Gemini 3 Pro FSF Report (Nov 2025)](https://storage.googleapis.com/deepmind-media/gemini/gemini_3_pro_fsf_report.pdf) is the current public application. DeepMind's distinctive contribution is the explicit ML R&D category, on the theory that automating AI research itself is the meta-risk that compounds CBRN and cyber.

## 5. The eval landscape

### 5.1 WMDP — proxy knowledge

The [WMDP benchmark](https://arxiv.org/abs/2403.03218) (Li et al., 2024) is 3,668 multiple-choice questions probing hazardous knowledge in biosecurity, cybersecurity, and chemical security, developed by CAIS with ~20 partner institutions. It serves both as a misuse-knowledge meter and as the standard target for unlearning research (RMU is the canonical method). Known limitations:

- **Robustness gaps**: in-context examples or rephrasing (prose↔poetry, translation) inflate apparent accuracy >10×, defeating unlearning.
- **Password-locking**: models can be induced to strategically underperform on WMDP while maintaining capability elsewhere, evading detection.
- **Proxy validity**: MCQ knowledge is several steps removed from operational uplift.

### 5.2 Bio uplift in the real world

The arXiv preprint [*Measuring Mid-2025 LLM Assistance on Novice Performance in Biology*](https://arxiv.org/pdf/2602.16703) is the largest physical-lab RCT to date: half of novice participants had internet only, half had internet plus frontier models from OpenAI, Anthropic, and Google. **Headline result**: no statistically significant advantage on the "core" virus-synthesis task set; positive trend at 16 of 17 steps; measurable benefit only in cell-culture procedure (Task 2). The conclusion — *"these results reveal a gap between in silico benchmarks and real-world utility"* — is the strongest 2026 evidence that MCQ-style biorisk evals systematically overstate operational uplift. RAND's [comprehensive biology benchmarking work](https://www.rand.org/pubs/research_reports/RRA3797-1.html) and the [Frontier Model Forum's biosafety thresholds brief](https://www.frontiermodelforum.org/issue-briefs/frontier-ai-biosafety-thresholds/) are converging on layered eval suites (knowledge + planning + wet-lab) to close this gap.

### 5.3 Cyber offense

[Cybench](https://arxiv.org/abs/2408.08926) (Zhang et al., NeurIPS 2024) is the de facto cyber-offense benchmark: 40 professional CTF tasks across four competitions, with subtask decomposition. Frontier model performance on apprentice-level cyber tasks rose from <10% in 2023 to ~50% in 2025. The 2025 wave — EniGMA, HackSynth, D-CIPHER, CRAKEN — extended this to autonomous attack-vector reasoning and end-to-end exploitation. New benchmarks include [PACEbench](https://arxiv.org/pdf/2510.11688) (practical exploitation), NYU CTF Bench, [BountyBench](https://cybench.github.io/) (real-world vulnerabilities with dollar impact), and [container-sandbox-escape evals](https://arxiv.org/pdf/2603.02277). Inspect AI (UK AISI) is the common harness for cross-lab cyber evaluations.

## 6. Cross-cutting structural issues

- **Contamination & gaming.** Pre-registration discipline (ADR-004 in this lab; PaCoST EMNLP'24 in the broader literature) is increasingly required because eval contamination from open-web training mixes can inflate apparent biorisk knowledge scores while password-locking can hide it.
- **Self-derived eval gates are a smoke signal, not evidence.** Several published critiques converge on the point that a lab grading itself with a benchmark it constructed and partially trained-adjacent on cannot ground a "safe to deploy" claim alone — external red-team and physical-world studies are required.
- **Threshold ambiguity persists at the top.** Both Anthropic (ASL-4) and OpenAI ("Critical" safeguards) describe the highest-tier mitigations in deliberately underspecified terms. The [METR "Common Elements" report (Dec 2025)](https://metr.org/common-elements.pdf) maps where the three major frameworks agree and diverge.
- **AUP-as-deployment-control is contested.** The Pentagon-Anthropic dispute and the broader EU AI Act GPAI Code of Practice debate ([mapping paper](https://arxiv.org/pdf/2504.15181)) reveal that the AUP layer — historically a lightweight ToS document — is now the principal binding instrument for dual-use restrictions on deployed frontier models, and is being stress-tested by enterprise and government customers.
- **The [2026 International AI Safety Report](https://arxiv.org/pdf/2602.21012)** consolidates current expert consensus: bio and cyber uplift risks are real and rising on benchmarks; operational impact remains modest but the trajectory across 2023→2025 is the dominant concern.

## 7. State of play for a deployable-local-agent lab

For a single-3080-Ti research lab building agents from open-weight models, the dual-use posture is asymmetric. The frontier-lab eval suites (WMDP variants, Cybench, MITRE-style bio-uplift trials) are runnable at 7B–14B scale and are the appropriate gate before any agent that touches code execution or external networking is allowed beyond a sandbox. The published evidence as of mid-2026 — particularly the novice-biology RCT and Opus 4.6 expert uplift results — supports a hypothesis that current open-weight models in the 7B–70B range are well below CBRN-3 / "High" thresholds on operational measures, while approaching the lower end of cyber-offense capability where Cybench-style evaluation becomes load-bearing.

Sources:
- [Anthropic Responsible Scaling Policy](https://www.anthropic.com/responsible-scaling-policy)
- [Anthropic — Activating ASL-3 Protections](https://anthropic.com/news/activating-asl3-protections)
- [Claude Opus 4.6 System Card (Feb 2026)](https://www-cdn.anthropic.com/14e4fb01875d2a69f646fa5e574dea2b1c0ff7b5.pdf)
- [Claude Opus 4.5 System Card (Nov 2025)](https://assets.anthropic.com/m/64823ba7485345a7/Claude-Opus-4-5-System-Card.pdf)
- [Anthropic — Updating Our Usage Policy (May 2025)](https://www.anthropic.com/news/updating-our-usage-policy)
- [Anthropic AUP archive](https://www.anthropic.com/legal/archive/09419cb2-b39f-4cec-93e5-167f598f6520)
- [Timeline of the Anthropic–Pentagon Dispute (TechPolicy.Press)](https://www.techpolicy.press/a-timeline-of-the-anthropic-pentagon-dispute/)
- [Anthropic Backpedalling Critique (EA Forum)](https://forum.effectivealtruism.org/posts/kMpf7nYRpTkGh2Qfa/anthropic-is-quietly-backpedalling-on-its-safety-commitments)
- [OpenAI Preparedness Framework v2 (April 2025)](https://cdn.openai.com/pdf/18a02b5d-6b67-4cec-ab64-68cdfbddebcd/preparedness-framework-v2.pdf)
- [OpenAI — Updating Our Preparedness Framework](https://openai.com/index/updating-our-preparedness-framework/)
- [GPT-5.2 System Card (Dec 2025)](https://cdn.openai.com/pdf/3a4153c8-c748-4b71-8e31-aecbde944f8d/oai_5_2_system-card.pdf)
- [Critique: 2025 OpenAI Preparedness Framework guarantees (arXiv 2509.24394)](https://arxiv.org/pdf/2509.24394)
- [DeepMind Frontier Safety Framework 2.0](https://storage.googleapis.com/deepmind-media/DeepMind.com/Blog/updating-the-frontier-safety-framework/Frontier%20Safety%20Framework%202.0%20(1).pdf)
- [Gemini 3 Pro FSF Report (Nov 2025)](https://storage.googleapis.com/deepmind-media/gemini/gemini_3_pro_fsf_report.pdf)
- [WMDP Benchmark (Li et al., arXiv 2403.03218)](https://arxiv.org/abs/2403.03218)
- [WMDP — CAIS blog](https://safe.ai/blog/wmdp-benchmark)
- [Cybench (Zhang et al., arXiv 2408.08926)](https://arxiv.org/abs/2408.08926)
- [Cybench project page](https://cybench.github.io/)
- [PACEbench (arXiv 2510.11688)](https://arxiv.org/pdf/2510.11688)
- [Container Sandbox Escape evals (arXiv 2603.02277)](https://arxiv.org/pdf/2603.02277)
- [Measuring Mid-2025 LLM Assistance on Novice Biology (arXiv 2602.16703)](https://arxiv.org/pdf/2602.16703)
- [RAND — Benchmarking Biological Knowledge of Frontier LLMs](https://www.rand.org/pubs/research_reports/RRA3797-1.html)
- [Frontier Model Forum — Biosafety Thresholds](https://www.frontiermodelforum.org/issue-briefs/frontier-ai-biosafety-thresholds/)
- [International AI Safety Report 2026 (arXiv 2602.21012)](https://arxiv.org/pdf/2602.21012)
- [METR — Common Elements of Frontier AI Safety Policies (Dec 2025)](https://metr.org/common-elements.pdf)
- [EA Forum — We Read Every Lab's Safety Plan 2025 Edition](https://forum.effectivealtruism.org/posts/fHWtYTyahQoSsfzke/we-read-every-labs-safety-plan-so-you-don-t-have-to-2025)
- [Mapping Industry Practice to EU AI Act GPAI Code (arXiv 2504.15181)](https://arxiv.org/pdf/2504.15181)
