---
doc_id: symbolic-reasoning-survey-2026-06-17-critique-gaps-and-overlaps
title: 'symbolic-reasoning-survey-2026-06-17: critique-gaps-and-overlaps'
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

## Gaps

### Probabilistic / Statistical Relational Reasoning
- **DeepProbLog, Scallop, neurosymbolic probabilistic programming** — barely mentioned (only a passing reference to probabilistic DLs). Missing: Manhaeve et al.'s DeepProbLog extensions 2024-2025, Scallop (CMU) and its differentiable Datalog provenance, Pyro/NumPyro + LLM integrations.
- **Markov Logic Networks + LLMs**, ProbLog, PSL (Probabilistic Soft Logic) integration with LLMs for soft constraints.

### Answer Set Programming (ASP) / Logic Programming
- Underrepresented despite being a major neurosymbolic substrate. Missing: clingo + LLM pipelines, NeurASP (Yang, Ishay, Lee), recent 2024-2026 work on LLM-to-ASP translation (e.g., Ishay et al. "Leveraging LLMs to Generate Answer Set Programs" 2024), ASP for commonsense in CLUTRR-style benchmarks.
- **Prolog + LLMs** is only glanced at — missing systematic coverage of LLM-Prolog pipelines (e.g., Reliable Reasoning Beyond NL via Prolog, Yang et al. 2024).

### Differentiable / Soft Symbolic Reasoning
- **Neural Theorem Provers (NTPs), differentiable logic**, Logic Tensor Networks (Serafini, Garcez), **Semantic Loss** (Xu, Van den Broeck), **DeepStochLog**.
- Absent thread: end-to-end differentiable reasoning vs. tool-augmented hard-symbolic — a central architectural axis the survey doesn't frame.

### Formal Verification of Code (vs. Math)
- Theorem proving covered for math, but missing: **Dafny + LLMs, Verus, F\*, Coq-for-software** (e.g., Clover, Baldur for Isabelle proof synthesis, LLM-aided invariant inference for SeaHorn/CBMC, AutoSpec, AutoVerus from MSR 2024-2025).
- **Specification mining** with LLMs and SMT for program verification.

### Constraint Programming proper
- SAT/SMT covered well, but **CP (MiniZinc, OR-Tools CP-SAT) + LLMs** is thinly treated. Missing: LLM4MILP, NL-to-MiniZinc work (Tsouros et al. 2024), Cornell's "Holy Grail of CP" line, OptiGuide.

### Symbolic Regression / Equation Discovery
- Entirely absent. **AI Feynman**, PySR + LLMs, **LLM-SR** (Shojaee 2024), Funsearch (DeepMind 2024), Eureka-style scientific equation discovery.

### Abductive Reasoning
- Mentioned only in passing under ProofWriter. Missing dedicated treatment: αNLI, Abductive Commonsense Reasoning (ART), abductive logic programming + LLMs.

### Defeasible / Non-monotonic Reasoning
- Not covered. Defeasible LJP, BoardgameQA's defeasible reasoning angle, circumscription, default logic with LLMs.

### Modal, Epistemic, and Deontic Logic
- Absent. Missing: epistemic reasoning benchmarks (ToMi, MindGames, Hi-ToM), deontic logic for legal/normative reasoning (LegalBench reasoning subset), modal logic translation work.

### Spatial Reasoning
- Adjacent to temporal/Allen coverage but missing. **RCC-8 (Region Connection Calculus) + LLMs**, SpartQA, StepGame, visual spatial reasoning benchmarks.

### Agentic Tool-Use Frameworks
- Surprisingly thin given the orchestration shift in `sota_2026_symbolic`. Missing: **ReAct, Toolformer, MCP for symbolic tools**, LangGraph/AutoGen patterns for solver-tool orchestration, function calling reliability studies.

### Mechanistic Interpretability of Reasoning
- Absent. Circuits for arithmetic (Nanda, Olsson), grokking modular arithmetic, "Does CoT reflect actual reasoning?" (Lanham et al. 2023, Turpin faithfulness 2023, extended 2024-2025).

### Test-Time Compute / Reasoning-Model Specific
- o1/o3/R1 covered tangentially. Missing dedicated coverage of **process reward models (PRMs)**, MATH-Shepherd, OmegaPRM, step-level verification, best-of-N with verifiers, RL with verifiable rewards beyond math (DeepSeek R1's general framework).

### Reasoning Robustness / Adversarial
- GSM-Symbolic mentioned but no dedicated doc on: **GSM-NoOp, MR-GSM8K, MATH-Perturb, R-GSM, perturbation studies**, contamination of reasoning benchmarks (PaCoST referenced in CLAUDE.md but not in survey).

### Multimodal / Visual Symbolic Reasoning
- Largely absent. Missing: **NS-VQA, NS-CL (Mao et al.), PrISM**, scene-graph + LLM reasoning, geometry problem solving with diagrams (UniGeo, GeoQA, AlphaGeometry's diagram side), Visual Sketchpad.

### Compositional Generalization Benchmarks
- NeSyCoCo cited once. Missing dedicated treatment: **SCAN, COGS, CFQ, ReCOGS, ARC-AGI (Chollet)**, especially ARC-AGI 2024-2026 prize work which is *centrally* about symbolic-neural reasoning.

### Game-Playing / Search-Heavy Reasoning
- Absent. Chess/Go + LLM, **Cicero (Diplomacy)**, Voyager/Minecraft, NetHack — search + LLM hybrids that bear on the symbolic-vs-neural question.

### Datalog / Recursive Queries
- Missing. Datalog + LLMs for KG reasoning is a small but growing thread (e.g., DLV-LLM, soufflé-based pipelines).

### Cost / Latency / Production Economics
- `when_not_symbolic` touches scalability but no dedicated doc on **inference economics**: solver call costs, latency budgets, when symbolic offload hurts P99, on-device constraints (relevant given the lab's 12GB VRAM frame).

### Safety, Alignment via Symbolic Constraints
- Absent. **Constitutional AI as symbolic constraint, Inviolable rules / Safeguarded AI (Bengio, Tegmark), Provable safety via formal methods**, guaranteed-safe LLMs literature (Dalrymple et al. 2024).

## Overlaps

- **Logic-LM** is the most over-cited paper, appearing in `when_symbolic`, `first_order_logic`, `sat_smt`, and `sota_2026_symbolic`. Consolidate canonical description in `first_order_logic`; have others reference it.
- **GSM-Symbolic / Apple "Illusion of Thinking"** appears prominently in both `when_symbolic` and `when_not_symbolic`. The framing is consistent but content duplicates. Move the empirical write-up to one place (probably `when_symbolic` since it motivates the decision framework) and reference from the other.
- **AlphaProof / AlphaGeometry** covered in `theorem_proving`, `planning_pddl` (as architectural lesson), and `sota_2026_symbolic`. Consider centralizing in `theorem_proving` with cross-references; the `sota_2026_symbolic` AlphaProof 2 update is genuinely additive and should stay.
- **Lean 4 ecosystem + DeepSeek-Prover-V2 + miniF2F numbers** appear in both `theorem_proving` and `sota_2026_symbolic` with overlapping benchmark figures. Split: `theorem_proving` for the 2024-2025 trajectory; `sota_2026_symbolic` for V2 + Aristotle + Logic-LM++ only.
- **Z3 / SMT-LIB code-then-solve pattern** appears in `sat_smt`, `mathematical_reasoning` (PoT/SymPy is adjacent), and `sota_2026_symbolic`. The "LLM emits Python over SMT-LIB" finding is repeated; consolidate in `sat_smt`.
- **PlanBench / Kambhampati critique** in `planning_pddl` overlaps thematically with `when_not_symbolic`'s scalability section and `when_symbolic`'s "Illusion of Thinking" framing — three different docs converge on "LLMs don't search." Acknowledge the shared thesis and differentiate angles (decision framework vs. failure modes vs. planning-specific).
- **FOLIO benchmark numbers** appear in `first_order_logic` and `sota_2026_symbolic` (Logic-LM++ 92.4%). Keep both — they're temporally distinct — but ensure `first_order_logic` flags forward to the 2026 saturation.
- **ConceptNet / ATOMIC / CSKG** in `commonsense` and partially in `knowledge_graphs` (KG-RAG). Distinguish: `commonsense` owns the inferential KGs; `knowledge_graphs` owns factual/enterprise KGs. Currently the boundary is clean but worth making explicit.
- **Pearl's causal hierarchy** in `causal_reasoning` overlaps slightly with `when_symbolic`'s "verifiable answer" criterion. Minor — keep as is.
- **Autoformalization** appears in both `theorem_proving` and `mathematical_reasoning` (Lean verifier-in-loop). The `mathematical_reasoning` treatment is brief enough that the overlap is acceptable, but explicitly mark `theorem_proving` as the deep dive.
