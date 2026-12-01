---
doc_id: group-a-domain-integration-2026-06-19
title: 'Group A domain integration — 10 research areas missing from the lab''s self-declared scope, with per-domain recommendations for first-step integration'
zone: lab
kind: guide
status: draft
owner: m
created: '2026-06-19'
last_updated: '2026-06-19'
last_verified: '2026-06-19'
tags:
- lab
- domains
- planning
- group-a
- integration
- charter
depends_on:
- kind: doc
  target: lab-domains-map
- kind: doc
  target: lab-charter
- kind: doc
  target: lab-roadmap-2026-06
---

# Group A domain integration — 2026-06-19

## TL;DR

The 2026-06-18 domain-mapping pass produced 11 declared research domains. The 2026-06-19 audit (this session) found **10 more domains** that are charter-relevant for "deployable local agents on a 12 GB-VRAM box that drive real software workflows" but are currently absent from the lab's roadmap, domain map, EXP queue, and body inventory. This doc captures each as a candidate for integration, points at the 88 paper notes seeded today as the entry-point reading, and proposes one concrete first-step EXP or body or runbook per domain. The lab still maintains the "no new domain until two existing domains climb a rung" rule (per `domains.md`) — these are queued additions, not active commitments.

## Why this matters now

- The lab's mission is **deployable local agents that drive real software workflows on a single RTX 3080 Ti (12 GB, bf16, no FP8)**.
- 4 of the 10 missing domains are **structurally load-bearing** for that constraint and the lab has been quietly leaving them on the table:
  - **Multimodal** — agents that read screens / docs / images. Without it, "drive real software workflows" excludes anything graphical.
  - **Computer use / GUI agents** — currently filed under ai-assisted-coding; the OSWorld / browser-agent / Android-agent space is distinct in practice.
  - **Quantization + efficient inference** — every local-model deploy decision sits on this thread. Currently bundled in llmops with no research thread.
  - **Reasoning models / RL on reasoning** — the lab USES DeepSeek-R1 / Kimi-k2 as judges + sweep models; F-036 (today's sandbagging finding) flagged a reasoning-model confound that already cost a finding because the lab has no thread on this training methodology.
- The other 6 are charter-adjacent — high-value, lower-urgency.

## The 10 domains

For each: charter relevance, lab connection (existing threads it ties into), the papers seeded today (~/lab/papers/ tagged with the domain), and a concrete first-step recommendation.

---

### 1. Vision-language / multimodal

- **Charter relevance**: ★★★★★ Structurally load-bearing. Agents that can't see screens, read documents, or interpret images cannot "drive real software workflows" outside CLIs.
- **Lab connection**: NONE YET. Zero existing bodies, EXPs, or evals touch multimodal input.
- **Papers seeded** (`tags: [paper, vision-language-multimodal]`): 8 in `~/lab/papers/`. Includes Qwen2.5-VL (flagship open-VLM), InternVL3, MiniCPM-V 4.5 (efficient/edge), Molmo + PixMo (open weights + open data), ScreenSpot-Pro (GUI grounding), Phi-Ground (GUI training), ChartQAPro (chart QA), Ocean-OCR (document understanding).
- **First-step recommendation**: **Wire a `vlm_query` MCP tool** that wraps an in-process Qwen2.5-VL-7B-bf16 or MiniCPM-V-4.5 (both fit in 12 GB at bf16 with tiled VAE). Then a `screen_perceive` body that takes a screenshot path + question and returns a structured perception object. Smoke against ScreenSpot-Pro's 23-app, 5-industry, 3-OS GUI tasks (n=20 sample). Time-budget: 1 sprint. ADR question: should multimodal bodies be a new package `lab.bodies.vision.*` or extend `lab.bodies.perception.*`?

---

### 2. Computer use / GUI agents

- **Charter relevance**: ★★★★★ Most "real software workflows" require touching a screen at some point — browsers, IDEs, dashboards, apps the lab itself runs.
- **Lab connection**: Partial. Existing `lab.bodies.agentless` is for SWE-bench-style code agents (no UI); the GUI/computer-use space is distinct. The lab has `/data/lab/gui` runner + 6 tasks per domains.md (maturity 2). The 2025 GUI-agent literature is now far ahead of that scaffold.
- **Papers seeded** (`tags: [paper, computer-use-gui-agents]`): 8. UI-TARS + UI-TARS-2 (end-to-end GUI agents, OSWorld 24.6 / 47.5), Jedi (grounding training data), ScreenSpot-Pro (high-res benchmark), An Illusion of Progress (web-agent overstatement diagnosis + Online-Mind2Web), GUI-Owl-7B (open foundation model, AndroidWorld 73.3 / OSWorld 37.7 — fits 12 GB bf16), MobileUse (hierarchical reflection wrapper), Dawn of GUI Agent (Claude 3.5 computer-use case study).
- **First-step recommendation**: **GUI-Owl-7B as a deploy candidate.** Mirror it to lab models; wire a `gui_act` body that takes (screenshot, instruction) → (action_type, target_bbox, args); smoke against AndroidWorld N=8 cells. EXP-NNN pre-reg with H1 = parity-or-better with the published 73.3 on AndroidWorld. This is the lab's clearest path to a "first deployable GUI agent."

---

### 3. Reasoning models / RL on reasoning

- **Charter relevance**: ★★★★★ The lab uses DeepSeek-R1 + Kimi-k2 / k2.6 as judges and sweep models without understanding their training methodology. F-036's reasoning-model confound (today) is the first known cost: cohort framing reversed on a single-model leave-one-out because deepseek-r1-7b's honest-arm collapsed (0.015) under a non-reasoning prompt surface.
- **Lab connection**: Strong implicit usage; zero research thread. F-036, EXP-047, judge selection in EXP-030 v3/v4.
- **Papers seeded** (`tags: [paper, reasoning-models-rl]`): 8. DeepSeek-R1 (canonical), Kimi k1.5 (concurrent), Kimi K2 (open agentic), RLVR theory (implicit incentivization), Demystifying Long-CoT, Small Models Struggle to Learn (distillation gap), s1 (test-time scaling via budget forcing), ThinkPRM (process reward models for reasoning).
- **First-step recommendation**: **F-036 amendment writing first** — re-read the source papers (especially Demystifying Long-CoT, s1) and revise the F-036 limitations section with a precise statement of the prompting-surface confound, citing the load-bearing reasoning-model behaviors. Then EXP-NNN: re-run EXP-047 with reasoning-model-aware prompting (CoT prefix for r1/k2.6 honest arm). Resolves the F-036 fragility before it propagates to any followup finding.

---

### 4. Mechanistic interpretability

- **Charter relevance**: ★★★☆☆ Speculative but high-value. The verifier body is the lab's deployable centerpiece; interp could open "what is the model actually attending to when it grounds vs ungrounds?" as a research thread, and F-036's deception probe would benefit from probe-based deception detection.
- **Lab connection**: NONE YET as a research thread. ADR-027 (guardrail layer) is conceptually adjacent but not interp-based.
- **Papers seeded** (`tags: [paper, mechanistic-interpretability]`): 8. SAE-Reasoning over DeepSeek-R1, Truthful Reps Flip Under Deceptive Instructions, RelP (Relevance Patching), PEAP (position-aware EAP), The Rogue Scalpel (steering compromises safety), SteerMoE, Detecting Strategic Deception with linear probes (directly applicable to F-036), Caught in the Act (mechanistic deception detection).
- **First-step recommendation**: **F-036 follow-on EXP.** Replicate the Goldowsky-Dill linear-probe deception detection (arxiv 2502.03407) on the EXP-047 honest vs elicitation pairs. If the probe separates them, it's a mechanistic confirmation of the sandbagging signal independent of the cohort framing. Lower-cost than re-running the sweep. This is the highest-leverage interp wiring because it directly hardens an existing finding.

---

### 5. Reward modeling / PRMs

- **Charter relevance**: ★★★☆☆ Partly covered by symbolic-reasoning (math PRMs) but RM-training methodology is its own field with implications for verifier-body design.
- **Lab connection**: pbs-math-prm-v0.1 suite + generative_prm framework (Phase 0 #5) + EXP-046 theorem-prover scoreboard.
- **Papers seeded** (`tags: [paper, reward-modeling-prms]`): 8. Implicit-PRM (free PRMs without process labels), PRMBench, RewardAgent (agentic RM + verifiable signals), ThinkPRM (generative PRM), RM-R1 (reward modeling as reasoning), RewardBench 2, StepWiser (stepwise generative judges), InfoRM (IB reward, against hacking).
- **First-step recommendation**: **Promote pbs-math-prm-v0.1 from "DB load failed" to live** (per today's daily log gap), then EXP-046 amendment: add a PRM arm using ThinkPRM (2504.16828). Compare against the existing outcome-reward arm. Lower-risk than building a new RM from scratch.

---

### 6. Quantization + efficient inference

- **Charter relevance**: ★★★★★ Every local-deploy decision sits on this thread. 12 GB VRAM + no FP8 (Ampere) constrains the entire model selection space.
- **Lab connection**: Implicit — every model deploy decision uses quantization (Q4/Q5/Q8) but no research thread tracks the tradeoffs.
- **Papers seeded** (`tags: [paper, quantization-efficient-inference]`): 8. "Give Me BF16 or Give Me Death" (ACL'25 accuracy-perf tradeoffs), FP8 datacenter TCO, CommVQ (KV-quant 1-2 bit), AQUA-KV (adaptive KV-quant), llama.cpp unified quant eval (2026-01), Why LLMs attend to the first token (attention sinks theory), LittleBit (sub-1-bit weights), MILLION (long-context outlier-immunized KV-quant).
- **First-step recommendation**: **Quantization research thread.** Write a runbook at `docs/runbooks/quantization-tradeoffs.md` that documents the lab's current quant choices per model + when to consider each (Q4_K_M vs Q5_K_M vs Q8 vs bf16). Reference today's 8 papers. Then ADR: standardize "default-quant per model class" with the published ceiling losses.

---

### 7. Mixture of Experts (MoE)

- **Charter relevance**: ★★★★☆ MoE lets a 12 GB box host larger effective models via routing. The lab uses minimax-m3-cloud (MoE) but doesn't run any open MoE locally.
- **Lab connection**: Implicit via cloud judges; zero local-MoE research.
- **Papers seeded** (`tags: [paper, mixture-of-experts]`): 8. DeepSeek-V3 tech report, OLMoE (open MoE pretraining), Aux-Loss-Free Load Balancing, ReMoE (differentiable routing), FloE (on-the-fly MoE inference on memory-constrained GPU — directly applicable), Qwen3 tech report, REAP the Experts (50% compression), SlimMoE (Phi-3.5-MoE → tiny/mini).
- **First-step recommendation**: **Smoke OLMoE-1B-7B or SlimMoE locally.** Compare per-token throughput + quality on BFCL vs a dense 7B baseline. If MoE wins on perplexity-per-MB, EXP-NNN pre-reg a MoE-vs-dense bake-off on the lab's task suites.

---

### 8. Speculative decoding

- **Charter relevance**: ★★★★☆ Latency dominates pass^k as N grows in agent loops. The lab uses SGLang per ADR-015 but no decoding-acceleration research.
- **Lab connection**: ADR-015 (SGLang serving) — SGLang supports EAGLE-3 and other spec-decode but the lab hasn't measured the lift.
- **Papers seeded** (`tags: [paper, speculative-decoding]`): 8. EAGLE-3 (SGLang 1.38× throughput), Lookahead Decoding (draft-free), Lookahead Reasoning (step-level), Better Faster LLMs via Multi-Token Prediction (Meta MTP), SuffixDecoding (agentic workloads, vLLM), Efficient Spec Dec of Llama at Scale (production EAGLE), FastMTP (MTP + SGLang), Mirror Speculative Decoding (cross-device).
- **First-step recommendation**: **Measure EAGLE-3 lift on the lab's primary sweep model.** Enable in SGLang config; re-run a small sweep cell (e.g. BFCL N=8 on qwen3-coder-30b) with + without spec-decode; record the wall-clock + quality delta. If the lift matches the published 1.38×, propose ADR-015 amendment to default-on EAGLE-3 for production sweeps.

---

### 9. Long-context / context engineering

- **Charter relevance**: ★★★☆☆ Multi-turn agents accumulate context fast. plan_with_memory (today's body) is RAG-adjacent but distinct from native long-context.
- **Lab connection**: plan_with_memory body + ADR-030 episodic memory + ADR-033 typed message-bus. The contextual-retrieval-paused KB build (`build_lab_self_contextual_kb.py`) is the closest existing thread.
- **Papers seeded** (`tags: [paper, long-context-engineering]`): 8. LongRoPE2 (near-lossless 128K), Rope-to-NoPE (hybrid attention), 128K→4M training, MemAgent (multi-conv RL memory — directly relevant to plan_with_memory), HELMET (eval), LongBench v2 (eval), Positional Biases Shift (utilization), NExtLong (training without long docs).
- **First-step recommendation**: **HELMET + LongBench v2 eval as a new lab suite.** Once vendored, run the current lab judge stack on a long-context model (Qwen2.5-7B-128K or similar) to baseline the lab's long-context capability. Combine with the MemAgent paper's ideas to refine plan_with_memory's recall-budget heuristics.

---

### 10. Continual / lifelong learning

- **Charter relevance**: ★★★☆☆ Long-running agents accumulate skills + memories. The lab has the recall side (episodic memory, plan_with_memory); consolidation-without-forgetting is the missing piece.
- **Lab connection**: voyager_skills body (Phase 2 commit 5c179d6), ADR-030 (episodic memory), plan_with_memory body, episodic-to-semantic-consolidation runbook (documented but unimplemented).
- **Papers seeded** (`tags: [paper, continual-lifelong-learning]`): 8. Sparse Memory Finetuning, Spurious Forgetting in CL, SuRe (surprise-driven replay), RFT Mitigates Forgetting, Sculpting Subspaces, MemoryBench, SAGE (RL for skill library — Voyager-style), Lifelong Learning of LLM Agents (roadmap).
- **First-step recommendation**: **Implement the documented but-not-built episodic-to-semantic consolidation pipeline** (`docs/runbooks/episodic-to-semantic-consolidation.md`). The papers seeded today (especially SuRe + Sparse Memory FT) inform the policy: which episodic traces consolidate, at what cadence, into what semantic store shape. Builds on plan_with_memory's existing episodic recall.

---

## Prioritization

If forced to rank by leverage × urgency:

1. **#3 Reasoning models** — already cost a finding (F-036). Fix the fragility before any followup propagates.
2. **#4 Mechanistic interpretability** — cheapest hardening of #3 via the deception-probe paper.
3. **#1 Vision-language + #2 Computer use** — the charter's "drive real software workflows" includes screens. Pick one as the first thread (recommend #2 GUI-Owl-7B path).
4. **#6 Quantization** — runbook + ADR are 1-2 sprints; high payoff in clarity of deploy decisions.
5. **#8 Speculative decoding** — single measurement gives ADR-015 the answer to "should EAGLE-3 be on by default?"
6. **#10 Continual learning** — finally builds the documented-not-built consolidation. Unlocks voyager_skills.
7. **#7 MoE** — open-MoE smoke; gates a larger bake-off.
8. **#9 Long-context** — vendor HELMET + LongBench v2 first.
9. **#5 Reward modeling** — EXP-046 amendment with ThinkPRM arm.

## Constraints

- Per `docs/domains.md` rule: "no new domain until two existing domains climb a rung." Don't activate all 10 simultaneously. Pick 2-3 as the first batch.
- Each integration step should land as a doc-graph entry (runbook OR ADR OR EXP pre-reg) so the lab's domain-map gets formally extended at `docs/domains.md` only after the integration evidence exists.
- The papers seeded today are starting points; do not treat the queue as a reading commitment, treat it as available inputs when an EXP / runbook / ADR for the domain is being authored.

## Followups

- **Domain map update**: once 2+ of the 10 domains climb to maturity 2 (validated against a live model), amend `docs/domains.md` with new rows under the appropriate pillars (multimodal + computer-use under Capability; quantization + spec-decode + MoE under Architecture & serving; reasoning + interp + RM + continual under Training; long-context could be Capability or Architecture).
- **Paper triage**: `lab-paper-triage` (Phase 3 agent) will surface highest-priority queued papers from `~/lab/papers/` for the active domains.
- **Roadmap entry**: the next `roadmap-2026-NN.md` should list the chosen 2-3 first-batch domains as named bets.

## Source artifacts

- **Domain map (canonical)**: `docs/domains.md`.
- **Charter**: `docs/charter.md`.
- **Roadmap**: `docs/roadmap-2026-06.md`.
- **Paper queue** (this session's seed): `~/lab/papers/*.md` (88 total — 8 per domain × 11 domains; D2 over-delivered with 10).
- **2026-06-19 commits**: `195a680` (9-agent batch), `acbe892` (log+CHANGELOG), `2e7cf46` (EXP-030b shadow-mode), `9bcfac1` (lab agent fleet Phase 1).
- **EXP-030b record-claim trace** for this doc's load-bearing claims: TBD — agent will record when this is committed.
