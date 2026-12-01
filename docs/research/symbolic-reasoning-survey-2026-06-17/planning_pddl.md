---
doc_id: symbolic-reasoning-survey-2026-06-17-planning-pddl
title: 'Classical Planning Meets Large Language Models: A Research Survey (2024-2026)'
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

# Classical Planning Meets Large Language Models: A Research Survey (2024-2026)

## Introduction

The intersection of classical planning and large language models (LLMs) has become one of the most contested research frontiers in AI since 2023. The debate centers on a deceptively simple question: can LLMs actually plan? Subhrajit Roy and Subbarao Kambhampati's influential critique catalyzed a shift in how the field thinks about LLMs in planning contexts — not as autonomous planners, but as components in hybrid neuro-symbolic systems. This survey covers the major threads from 2024 through early 2026: the Valmeekam/Kambhampati critique and its rebuttals, the LLM-as-translator-to-PDDL paradigm (LLM+P, LLM-Modulo, LLM+PDDL), interactive planning methods like LLM-Planner, Tree-of-Thoughts (ToT) applied to planning, and the emerging consensus that LLMs work best as auxiliaries to sound symbolic solvers.

## The Valmeekam/Kambhampati Critique

Karthik Valmeekam, Kaya Stechly, and Subbarao Kambhampati at ASU have produced the most cited skeptical work on LLM planning. Their core empirical contribution is **PlanBench**, a benchmark of classical planning problems (Blocksworld, Logistics, Mystery Blocksworld) used to test LLMs as autonomous planners.

**Key findings (2024-2025):**

- GPT-4 achieves only ~35% accuracy on Blocksworld and drops to near-zero on Mystery Blocksworld (a semantically obfuscated version with renamed predicates that defeats pattern-matching).
- The "Mystery" trick is the load-bearing demonstration: if LLMs were actually reasoning about state-transition structure, renaming predicates shouldn't matter. The collapse from ~35% to ~5% implies the model is leveraging surface statistics of the training distribution, not the underlying combinatorial structure.
- Their 2024 paper "LLMs Can't Plan, But Can Help Planning in LLM-Modulo Frameworks" (ICML 2024) explicitly argues that autoregressive LLMs cannot perform the search required for sound plan synthesis, but they CAN serve as candidate generators, plan critics, or natural-language translators within a sound architecture.
- Their o1/o3 follow-up work in 2025 ("LLMs Still Can't Plan; Can LRMs?") tested OpenAI's reasoning models, finding that o1-preview improved substantially on Blocksworld but still degraded sharply on Mystery Blocksworld and longer-horizon Logistics — suggesting that even RL-tuned chain-of-thought doesn't recover sound search behavior, only better heuristic guessing.

**The harder critique:** Stechly, Marquez, and Kambhampati's "Self-Verification Limitations of LLMs on Reasoning and Planning Tasks" (2024) showed that LLM self-critique loops do not reliably improve planning accuracy — the verifier is no more reliable than the generator, so iterative refinement provides no formal soundness guarantee. This undermines naive ReAct/reflection loops as planning architectures.

## Rebuttals and Counterpoints

The community has not accepted the critique uncritically. Several responses:

- **Hao et al., "Reasoning with Language Model is Planning with World Model" (RAP, EMNLP 2023, extended 2024)**: Frames the LLM itself as a world model for MCTS-style planning. Shows non-trivial gains on Blocksworld and math problems, though Kambhampati's group argues the gains don't transcend the underlying search budget.
- **Silver et al. at IBM Research**: Argued that with sufficient few-shot scaffolding and external verification, LLMs can produce sound plans for restricted domains — but conceded that this is essentially the LLM+P architecture, not autonomous planning.
- **DeepMind's AlphaProof / AlphaGeometry line (2024)**: Demonstrated that LLM + symbolic solver hybrids can win IMO medals on formal math. While not planning per se, the architectural lesson — LLM for proposal, symbolic engine for verification — directly informs the planning debate.

The current consensus, including from formerly bullish researchers, has converged toward: **LLMs are unreliable as standalone planners but valuable as one component in a neuro-symbolic stack.**

## LLM+P and LLM-as-Translator-to-PDDL

The most successful 2024-2026 paradigm uses the LLM as a translator from natural language to PDDL, then hands the formal problem to a sound classical planner (Fast Downward, LAMA, ENHSP).

**Liu et al., "LLM+P: Empowering Large Language Models with Optimal Planning Proficiency" (2023, extended 2024):**
- Pipeline: NL problem description → LLM emits PDDL problem file (the domain file is provided) → Fast Downward computes the plan → LLM translates the plan back to NL.
- Reports near-100% on Blocksworld where GPT-4 alone scores ~35%, because the planner is sound and complete.
- The LLM's role collapses to PDDL syntax generation, which is much closer to a translation task than a reasoning task — a job LLMs are good at.

**Guan et al., "Leveraging Pre-trained LLMs to Construct and Utilize World Models for Model-based Task Planning" (NeurIPS 2023, extended through 2024):**
- Extends LLM+P to also synthesize the PDDL **domain** (not just the problem instance) from natural language, with a human-in-the-loop correction phase. Reports that LLMs can draft plausible action schemas but make systematic errors on preconditions and effects that require expert validation. This is now the standard recipe for "agile" PDDL authoring.

**Kambhampati's LLM-Modulo framework (2024):**
- A formal architecture: LLM proposes candidate plans, formal verifiers (PDDL planner, model checker, simulator, syntactic critic) reject or accept, feedback regenerates. The LLM never claims correctness; soundness is provided by the verifiers.
- Distinct from ReAct/Reflexion in that the critic is a **formally sound** symbolic component, not another LLM call. This is the architectural pattern most aligned with the empirical results.

**Recent 2025-2026 work:**
- **NL2Plan (Gestrin et al., 2024)**: End-to-end NL → PDDL domain + problem → plan, with structured prompting and intermediate validation. Solves benchmarks Code-as-Policies approaches struggle on.
- **PROC2PDDL (Zhang et al., 2024)**: Targets procedural text (recipes, instructions) → PDDL, demonstrating that the translator paradigm scales beyond toy planning domains.
- **AutoToM and "Generating Symbolic World Models via Test-time Scaling of LLMs" (2025)**: Use inference-time compute (sampling + verification) to harden domain synthesis. The "synthesize-then-verify" loop is now standard practice when ground-truth PDDL is unavailable.

## LLM-Planner and Embodied Planning

A distinct thread treats planning in embodied/agentic settings where rigid PDDL is awkward.

**Song et al., "LLM-Planner: Few-Shot Grounded Planning for Embodied Agents with Large Language Models" (ICCV 2023, widely cited and extended 2024):**
- Targets ALFRED (instruction-following in simulated households). Uses GPT-3/4 to generate high-level subgoals, grounded in the current scene via KNN retrieval over object lists, then re-plans dynamically when the executor fails.
- Achieves competitive performance with **<0.5% of training data** vs. fully-trained baselines — the strongest argument for LLM-based planning as a data-efficient alternative.
- The 2024 follow-ups (e.g., "Embodied-LLM-Planner+") add memory and feedback loops; the architectural lesson is that **dynamic replanning grounded in execution traces** is more practical than offline soundness in noisy embodied settings.

## Tree-of-Thoughts and Search-over-LLM-Tokens

ToT (Yao et al., 2023) and its descendants attempt to recover planning by treating LLM-emitted thoughts as nodes in a search tree, with the LLM serving as both successor generator and heuristic evaluator.

**For classical planning specifically:**
- ToT on Blocksworld / Game-of-24 / Crosswords: outperforms CoT by a factor of 2-4x on small problems, but scales poorly because the LLM-as-heuristic is unreliable and branching factors explode.
- **Hao et al.'s RAP (2024)**: MCTS over LLM rollouts, with the LLM serving as both transition model and reward. Stronger than ToT on Blocksworld but still substantially below Fast Downward's optimality.
- **Stechly et al. (2024)** demonstrated that ToT-style search over LLM outputs without an external sound verifier collapses to "compute-amplified guessing" — the LLM's miscalibrated self-evaluation propagates errors. This argues for ToT + symbolic verifier hybrids (effectively LLM-Modulo with search).
- **Stream-of-Search, "Searching by Heating Up" (2024-2025)**: Recent work has trained LLMs to emit search traces (A*, BFS) explicitly in token space, with mixed results — improvements on synthetic domains but unclear generalization. Promising direction but not yet competitive with classical planners.

## Where the Field Sits in 2026

Several stable conclusions have emerged:

1. **Pure-LLM planning is unsound.** No amount of prompting, CoT, ToT, or self-reflection turns an LLM into a reliable planner for combinatorial domains. The Valmeekam critique has held up.
2. **LLM-Modulo / LLM+P is the practical architecture.** Translate to formalism, solve with sound classical methods, translate back. The LLM provides syntactic fluency and grounding in natural language; the planner provides correctness.
3. **Reasoning models (o1, o3, DeepSeek-R1, Claude Opus reasoning modes) help but don't solve.** They narrow the gap on familiar domains but still degrade on obfuscated/long-horizon problems. RL on reasoning traces appears to teach better heuristics, not search.
4. **Domain synthesis is the hard problem.** Translating NL → PDDL problem given a known domain is now reliable; synthesizing the **domain** (predicates, action schemas) from text remains brittle and needs human verification.
5. **Embodied/agentic planning has different gates.** In noisy, partially-observable settings (ALFRED, robotics), LLM-Planner-style dynamic replanning with execution feedback is more practical than offline soundness — but the standard is "good enough to execute," not "provably optimal."
6. **Self-verification is not a substitute for sound verification.** ReAct loops with LLM-only critics don't get you soundness. You need a symbolic component somewhere.

## Open problems for 2026 and beyond

- **Cost of search-over-tokens.** ToT/RAP/Stream-of-Search burn massive inference compute for modest gains. Whether RL on search traces or distilled symbolic procedures scale is an open empirical question.
- **Domain authoring from observation.** Can an LLM watching an agent act in an environment infer the PDDL domain? Early work (world-model learning from trajectories) is promising but not yet practical.
- **Hybrid hierarchical planning.** HTN + LLM, where the LLM proposes task decompositions and a symbolic planner refines, is underexplored and likely high-value.
- **Plan repair and dynamic replanning.** Most LLM+P work assumes the problem is fully specified upfront. Real deployment needs the LLM to detect plan failure, reformulate, and re-invoke the planner — an architectural problem more than a model-capability problem.

## Implications for deployable local agents

For the lab's mission of deployable local agents on a 12GB Ampere GPU, the literature points clearly toward:

- **LLM-Modulo architectures.** A local 7-14B model translates NL to formal specifications; Fast Downward / ENHSP runs on CPU; the symbolic component carries soundness, the LLM carries fluency.
- **Don't trust LLM self-verification.** Findings of importance must be backed by symbolic checks where possible (this aligns with the lab's `result_trust` lifecycle).
- **PDDL translation is a sweet spot for small models.** It's a constrained syntactic transformation, not open-ended reasoning. Even quantized 7B models should be competitive at it given good prompting and validation.
- **Reasoning-tuned models may help but aren't required.** The bulk of practical wins come from the architectural choice (LLM + planner), not from scaling the LLM.

The Kambhampati-style critique should be read not as "give up on LLMs for planning" but as a strong prior on **where the soundness has to come from** — and that prior aligns well with the lab's stated standards for deployability and trust.

---

**Key references (2024-2026):**
- Valmeekam et al., "PlanBench: An Extensible Benchmark for Evaluating LLMs on Planning" (NeurIPS 2023, ongoing updates)
- Kambhampati et al., "LLMs Can't Plan, But Can Help Planning in LLM-Modulo Frameworks" (ICML 2024)
- Valmeekam et al., "LLMs Still Can't Plan; Can LRMs? A Preliminary Evaluation of OpenAI's o1 on PlanBench" (2024-2025)
- Liu et al., "LLM+P: Empowering LLMs with Optimal Planning Proficiency" (2023, extended)
- Guan et al., "Leveraging Pre-trained LLMs to Construct and Utilize World Models" (NeurIPS 2023)
- Song et al., "LLM-Planner: Few-Shot Grounded Planning for Embodied Agents" (ICCV 2023)
- Yao et al., "Tree of Thoughts" (NeurIPS 2023); Hao et al., "RAP: Reasoning with Language Model is Planning with World Model" (EMNLP 2023)
- Stechly et al., "Self-Verification Limitations of LLMs on Reasoning and Planning Tasks" (2024)
- Gestrin et al., "NL2Plan" (2024); Zhang et al., "PROC2PDDL" (2024)
