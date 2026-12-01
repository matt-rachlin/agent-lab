---
doc_id: symbolic-bdi-llm-architectures-survey-2026-06-17-constraint-csp
title: 'constraint_csp'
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

# constraint_csp

I have enough to synthesize a thorough report.

# LLMs + Constraint Satisfaction and Optimization: 2024–2026 Research Landscape

## Framing: solver, formalizer, or co-designer?

The 2024–2026 literature has converged on a clear taxonomy of roles an LLM can play with respect to a constraint/optimization solver: **LLM-as-solver** (the model directly produces variable assignments via chain-of-thought), **LLM-as-formalizer** (the model translates natural language into a declarative model fed to a sound solver), and **LLM-as-co-designer** (the model writes or evolves solver code, heuristics, or search neighborhoods). A representative systematic evaluation by Pan et al. (2025, arXiv 2505.13252) compares six LLMs including four large reasoning models (DeepSeek-R1, Qwen3-32B, o3-mini-high, GPT-5) as both solvers and formalizers on real-life CSPs — calendar scheduling, trip planning, meeting planning, and logic-grid puzzles. Their headline result is that **LLM-as-formalizer reaches parity with LLM-as-solver in raw accuracy while gaining verifiability, interpretability, and graceful scaling** with problem complexity; solvers leak reasoning tokens and emit hard-coded solutions as problems grow. This finding underlies most of the architectural choices below.

## CSP and logic-puzzle pipelines

Two influential 2024–2025 lines establish how to make the formalizer route work in practice.

**SATLM** (Ye et al., 2023, foundational for this wave) pioneered declarative prompting: the LLM emits a first-order specification, an SMT solver discharges the search. SATLM beat program-aided LM baselines on eight datasets, with +23% on a hard GSM subset and SoTA on LSAT/BoardgameQA. **Logic.py** (arXiv 2502.15776) extended this to a purpose-built Python-flavored DSL that compiles to a C harness consumed by a symbolic engine; on ZebraLogicBench it produced **a 65-point absolute jump over Llama-3.1-70B**, hitting >90% accuracy. The lesson — repeated by Bonlarron et al. at IJCAI 2025 (GenCP+MLM) and the EMNLP-2025 **ConstraintLLM** — is that the LLM should not search; it should *commit to a logical surface* and let a CP/SMT engine handle backtracking.

ConstraintLLM (Shi et al., EMNLP 2025) is the first LLM specifically fine-tuned for CP modeling. It pairs multi-instruction SFT with a Constraint-Aware Retrieval Module embedded in a Tree-of-Thoughts loop with guided self-correction, and ships **IndusCP**, a 140-task industrial benchmark on which it doubles the baseline solving accuracy. CP-Bench (arXiv 2506.06052) is the parallel evaluation effort: 101 problems from CSPLib/MiniZinc, tested across OR-Tools (low-level Python), CPMpy (high-level Python), and MiniZinc. Their finding — **Python-based modeling frameworks beat domain-specific MiniZinc for current LLMs**, and repeated sampling plus self-verification adds ~10 points — has been replicated by Song & Cohen's CP-SynC (arXiv 2605.01675) and the follow-up "Formalize, Don't Optimize" paper (arXiv 2605.12421), which shows that on CP-SynC-XL across GPT-5.3-Codex, Gemini 3.1 Pro, and DeepSeek-V3.2, **Python + OR-Tools attains the highest correctness on every LLM**, while heuristic-guided prompts can regress sharply on weaker models — a "surface-fluency bottleneck" rather than a back-end gap, since both paradigms share CP-SAT.

A nuance worth carrying: Yin et al. (arXiv 2512.03272) studied **when** symbolic delegation actually helps. The integration only wins when problems have **shallow implicit reasoning but large search spaces** — the classic CSP shape with repeated backtracking. For deductive problems with low depth, plain long-CoT often matches or beats the formalized route.

## Integer programming and operations research

The OR side is the most mature subfield, driven by NL4Opt, MAMO, IndustryOR, OptiBench (816 instances), ComplexOR, WIQOR, OptMATH-Bench, and the LogiOR/Bench4Opt/Text2Zinc/CP-Bench additions of 2025. The systematic survey by the LLM4OR group (arXiv 2508.10047, with cleaned leaderboards at llm4or.github.io) is the canonical entry point.

Four representative architectures span the design space:

- **OptiMUS** (Teshnizi et al.) — multi-agent pipeline where one agent extracts the data, another writes the math, another emits Gurobi code, with iterative debugging. Scales to 269 problems with MILP-grade outputs.
- **ORLM** (Huang et al.) — open-source fine-tuned 7B–8B model trained on OR-Instruct synthetic data; SoTA on NL4OPT/MAMO/IndustryOR, **+42% micro / +55% macro over GPT-4 standard prompting** on its own benchmark, while being fully open. Released paired with IndustryOR.
- **LLMOPT** (Jiang et al., ICLR 2025) — introduces a "five-element formulation" as a universal definition spanning LP, NLP, MILP, multi-objective, and combinatorial problems; multi-instruction tuning plus alignment plus self-correction yields **+11.08% solving accuracy** averaged across six problem types.
- **Solver-Informed RL (SIRL)** — uses RL with **verifiable rewards extracted from `.lp` files** (objective value, optimization direction, count of binary/integer variables, instance-level consistency) as the reward signal. SIRL-32B surpasses DeepSeek-V3 and OpenAI o3 on most public OR benchmarks. The `.lp` artifact is the load-bearing piece: it gives the RL loop solver-grade ground truth without LLM judge dependence.

Adjacent threads: **OptMATH** (ICML 2025) is a bidirectional synthesis framework — start from math formulations, generate problem data with controlled complexity, back-translate to NL, then forward-model and reject-sample — producing training data that lets 0.5B–32B models beat their parameter class on NL4OPT/MAMO. **Autoformulation** (Astorga, ICML 2025) pairs LLMs with MCTS over hierarchical formulation choices, with symbolic pruning of equivalent branches and LLM-based partial-formulation valuation. **OptiTree** (arXiv 2510.22192) achieves >10% improvement by recursively decomposing problems into stored subproblem patterns. **CHORUS** (LION 2025) shows that RAG over Gurobi documentation plus a cross-encoder reranker lets open-source Llama-3.1-8B and Qwen2.5-Coder-32B match GPT-4 on NL4Opt-Code.

The newest entrant, **FrontierOR** (arXiv 2605.25246), raises the bar significantly: 180 tasks derived from top OR venues, hidden expert-verified evaluation, with the explicit ask that LLMs go beyond *formulation* to **design scalable algorithms that exploit structure**. The headline: **the strongest one-shot model beats Gurobi in only 31% of cases, even strong coding agents with test-time evolution top out at 50%** on hard tasks. Translating problems is mostly solved; producing competitive algorithms is not.

## SAT, theoretical grounding, and code-level co-design

SAT serves three distinct roles in the recent literature: as a target for LLM reasoning, as a probe of LLM capability, and as a code-generation target for LLM-evolved solvers.

On the **theoretical** side, Pan et al. (ICML 2025, "Can Transformers Reason Logically?") prove by construction that **decoder-only Transformers can decide 3-SAT** via CoT-driven backtracking and deduction — needing only 7 layers, 5 heads, O(p²) parameters, and up to p·2^(p+1) CoT steps. Their PyTorch realization (PARAT) trains on algorithmic traces and shows strong out-of-distribution generalization within trained problem sizes, with the expected weakness on length generalization. The companion phase-transition study (arXiv 2504.03930) shows all LLMs — including R1 — exhibit the **easy-hard-easy SAT difficulty curve**, with hard-region accuracy collapsing to ~10%, though R1's hard-region accuracy exceeds the easy-region performance of other models. SATURN (NeurIPS 2025) flips this into an RL signal: SAT instances are scalable, verifiable, and difficulty-controllable, so SAT-curriculum RL produces SATURN-1.5B and SATURN-7B that generalize gains to math and programming benchmarks.

On the **co-design** side, two systems stand out. **AutoModSAT** (arXiv 2507.22876) uses LLMs to evolve solver heuristics inside a modular SAT-solver architecture with a (1+λ) evolutionary algorithm — coder + evaluator + repairer agents — yielding **40% improvement over the baseline and 30% over Kissat/CaDiCaL** across 11 benchmark datasets. **SolSearch** (arXiv 2502.14328) is plug-and-play: it iteratively modifies CaDiCaL, Kissat-SC2024, and Z3 with LLM-generated patches under a curriculum, improving Z3's PAR-2 by 11% on the Knights Tour benchmark. **LLM-LNS** (ICML 2025) brings this to MILP: a dual-layer self-evolutionary LLM agent learns Large Neighborhood Search neighborhood-selection policies from small instances and generalizes to ultra-large problems, beating FunSearch, EOH, ML-LNS like CL-LNS, and outperforming Gurobi and SCIP on the targeted problem classes. **StreamLLM** (arXiv 2408.10268) uses LLMs to propose *streamlining* constraints in MiniZinc, validated by quick empirical tests; runtime reductions reach 99%.

Of note: **DiLA** (arXiv 2402.11903) inserts a differentiable MaxSAT layer between the LLM and final output, reaching 100% on logic-deduction/SAT/graph-coloring benchmarks and **65× speedup over SATLM**, and converging in <300 s on industrial instances where Z3/Kissat time out at 10,000 s.

## SMT-backed planning and policy verification

SMT (Z3 in nearly every paper) is the workhorse for multi-constraint planning. The flagship result is **Hao et al. (NAACL 2025)**: TravelPlanner moves from 0.6% (GPT-4 direct) and 10% (o1-preview direct) to **93.9% with formal verification**, plus 78–85% across an international travel extension. The framework also returns **unsat cores** to suggest user-facing query modifications — a critical UX property the pure-LLM route cannot match. **LLMFP** (arXiv 2410.12112) generalizes this into zero-shot planning across domains by emitting Z3 SMT programs.

The agent-safety literature uses the same machinery: **SMT-backed tool-use policy enforcement** (arXiv 2603.20449) translates policies into SMT-LIB constraints, intercepts planned tool calls, blocks violators, and reduces violations on τ-bench while preserving accuracy. **NSVif** (arXiv 2601.17789) formalizes instruction-following verification as a CSP with Z3 as the unifying solver atop generated per-constraint checkers. **FormalJudge** (arXiv 2602.11136) compiles user intent into Dafny via LLM, then proves agent trajectories via Boogie+Z3 — the "Formal-of-Thought" architecture confines neural reasoning to atomic fact extraction. The MCTS-driven SMT-code workflow of Zhang et al. (DOI 10.1145/3788731.3788734) couples Z3 feedback as MCTS reward, with actions like `Refine_Syntax`, `Logic_Rewrite`, `Backtrack` — a clean MDP formulation worth borrowing.

## Cross-cutting findings

Synthesizing across the corpus, several robust conclusions emerge:

1. **The formalizer path is now the default architecture.** Where a problem admits clean declarative encoding, hand the search to a solver. The LLM's job is fluent translation, not backtracking.
2. **Python-API frameworks (OR-Tools, CPMpy, Gurobipy) currently beat domain-specific languages (MiniZinc, PyCSP3) for LLM generation** because models are far more fluent in Python; this is a training-data gap, not a fundamental architectural fact.
3. **Verifiable, structural reward signals (`.lp` files, SMT sat/unsat, solver execution) consistently beat LLM-judge rewards** for RL fine-tuning. SIRL, SATURN, and ORLM all build on this.
4. **The hard frontier has shifted from formulation to algorithm design.** FrontierOR demonstrates that beating commercial solvers like Gurobi remains rare even for the strongest agents.
5. **Multi-agent decomposition by structure beats monolithic prompting.** Whether decomposing by global constraint type (CP-SynC, Global Constraint LLM Agents), by modeling subproblem (OptiTree), or by solver-feedback role, every recent SoTA system is multi-agent.
6. **The pre-registration / contamination concern matters here too:** SATBench, CPEVAL paraphrases, and Bench4Opt explicitly probe data-memorization bias, and all report measurable degradation on paraphrased versions — relevant for any lab eval that touches these benchmarks.
7. **Active community venue:** LLM-Solve 2026 (co-located with FLoC/CP'26 in Lisbon, July 2026) is the dedicated workshop for this intersection.

For a lab focused on deployable local agents on a single 12 GB GPU, the most directly transferable patterns are: SIRL-style verifiable-reward RL on small fine-tuned models, ORLM-style 7B-class CP/OR fine-tunes (ORLM-LLaMA-3-8B is the current open SoTA), SATURN-style SAT curricula for general reasoning gains, and SMT-backed verification layers (TravelPlanner pattern, NSVif, tool-use policy enforcement) for agent reliability. The FrontierOR result is the cautionary note: formulation is mostly tractable now; producing genuinely competitive solver algorithms is still mostly out of reach.
