---
doc_id: symbolic-reasoning-survey-2026-06-17-first-order-logic
title: 'first_order_logic'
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

# first_order_logic

I have sufficient material. Let me compose the research report.

# First-Order Logic + LLMs: Research Landscape 2024–2026

## 1. Why the problem matters

Large language models excel at fluent surface-level reasoning but degrade as deductive chain length grows. First-order logic (FOL) is the natural antidote: it offers a formal substrate where validity is decidable in well-defined fragments, quantifier scope is explicit, and an external solver can certify a conclusion. The contemporary research program around "FOL + LLMs" has therefore split into three intertwined threads: (1) **benchmarking** native logical reasoning ability, (2) **neurosymbolic offloading** where the LLM translates to FOL and a solver decides, and (3) **autoformalization** where the LLM moves natural-language mathematics into a verified formal system like Lean or Isabelle. The 2024–2026 literature has clarified what works, what is brittle, and where the field is moving next.

## 2. FOLIO and the benchmark frontier

The FOLIO benchmark (Han, Schoelkopf et al., originally 2022, with the canonical version published at EMNLP 2024) remains the most-cited test of natural-language FOL reasoning. It contains 1,430 human-annotated examples drawn from 487 premise sets, where each conclusion is paired with a hand-written FOL formalization that an inference engine has machine-verified. This dual NL+FOL annotation is what makes FOLIO distinctive — it doubles as a translation benchmark and a reasoning benchmark.

The headline 2024 result is that GPT-4 reaches roughly 64% accuracy on FOLIO, compared with expert human performance of ~96% — a 32-point gap. Performance also degrades sharply with reasoning depth: GPT-4 answers questions requiring 1–5 reasoning steps reliably, gets about half right at 6–10 steps, and fails almost entirely once the required chain exceeds 16 steps. This degradation curve has motivated most of the subsequent work, including **P-FOLIO** (arXiv 2410.09207), which augments FOLIO with abundant human-written reasoning chains to support both evaluation and supervised fine-tuning of step-level reasoning.

ProofWriter (Tafjord et al., ACL Findings 2021) remains the synthetic counterpart. It supplies a theory of natural-language rules and facts, a query, a True/False/Unknown answer, and — crucially — explicit proofs and abductive explanations. ProofWriter is parameterized by inference depth, so it lets researchers isolate compositional generalization from surface pattern matching. A T5 model fine-tuned on ProofWriter generates proofs at depth 5 with ~95% accuracy, but transfer to FOLIO-style heterogeneous premises is notoriously weak — the kind of evidence that pushed the field toward neurosymbolic methods.

## 3. The neurosymbolic pivot: Logic-LM and LINC

**Logic-LM** (Pan, Albalak, Wang, Wang; EMNLP Findings 2023) crystallized the dominant 2024–2026 architecture. An LLM acts as a semantic parser, translating the natural-language problem into a symbolic formulation; a deterministic solver (Pyke, Prover9, Z3, or an LP solver depending on the task) executes deduction; and a self-refinement loop feeds solver error messages back to the LLM to repair malformed formulas. Across ProofWriter, PrOntoQA, FOLIO, LogicalDeduction, and AR-LSAT, Logic-LM beat standard prompting by 39.2 points and chain-of-thought by 18.4 points on average.

**LINC** (Olausson et al., EMNLP 2023, arXiv 2310.15164) is the closely-related contemporary approach. The LLM emits FOL formulas for both premises and conclusion; the formulas go to **Prover9**, a resolution-based first-order theorem prover; and the prover returns True, False, Uncertain, or a syntax error. The MIT team showed that augmenting StarCoder+ (15.5B) with LINC outperformed GPT-3.5 and GPT-4 with CoT on ProofWriter by 38 and 10 absolute points respectively — strong evidence that for purely deductive tasks, solver-grounded smaller models beat much larger free-form reasoners.

Recent extensions push on weaknesses Logic-LM and LINC exposed:

- **Logic-LM++** (arXiv 2407.02514) adds multi-step refinement specifically for symbolic formulation errors, which dominate residual failures on FOLIO.
- **CLOVER / Divide and Translate** (ICLR 2025, arXiv 2410.08047) parses sentences into logical dependency structures, translates atomic sub-sentences, and uses a SAT solver to compare candidate FOL parses for semantic equivalence. This compositional approach reaches state-of-the-art on seven reasoning benchmarks by addressing the dominant Logic-LM failure mode — quantifier scope and predicate-arity mistakes in long sentences.
- **FoVer** (TACL 2025) takes FOL one step further: it uses FOL-derived correctness signals to verify each step of a CoT trace by translating to Z3.

A consistent finding across these works: most errors are **translation errors**, not solver errors. The solver is reliable; getting from English to a well-typed FOL formula with the right quantifier scope is the hard part.

## 4. Autoformalization: from FOLIO to Lean

Autoformalization (Wu, Jiang, Li, Rabe, Staats, Jamnik, Szegedy; NeurIPS 2022, arXiv 2205.12615) is the harder cousin of FOL translation. The target is not first-order Horn clauses but full higher-order proof-assistant syntax — Isabelle/HOL, Lean 4, Coq. Wu et al. showed that few-shot prompted Codex could produce 38/150 perfect Isabelle formalizations of competition mathematics, and that training a neural theorem prover on autoformalized statements lifted MiniF2F proof rates from 29.6% to 35.2%. This planted the flag for the entire 2023–2026 line of work.

The 2025–2026 literature has moved beyond single-shot translation to **agentic, multi-step formalization pipelines**:

- **Aria** (arXiv 2510.04520) is a retrieval-and-iterative-formalization agent that maintains a dependency graph of Mathlib lemmas and iterates between proposing formal statements and verifying them.
- **MASA** (arXiv 2510.08988) is a multi-agent system where specialized LLM agents (drafter, retriever, prover, critic) cooperate on MiniF2F → Lean 4 translation.
- **ProofBridge** (arXiv 2510.15681) learns joint embeddings of NL proofs and Lean tactics to align retrieval with formalization.
- **FormaRL** (OpenReview 2025) applies RL with prover-feedback rewards to autoformalization without labeled NL–formal pairs.

The convergence of these systems is striking: compact ~7B models, fine-tuned once on high-quality synthetic traces and equipped with prover feedback at inference time, now saturate Pass@1 on MiniF2F and ProofNet. This is a step-function change from Wu et al.'s 25% number three years ago, and it tracks the broader shift in 2025 from "bigger model" to "model + scaffolded tool use."

## 5. Where it breaks: brittleness and trust

The 2025 literature has matured into a phase of stress-testing. **"Robustness of Neurosymbolic Reasoners on First-Order Logic Problems"** (arXiv 2509.17377) shows that LLM-based FOL translators are brittle under counterfactual perturbations of FOLIO premises — relying on spurious surface patterns more than logical structure. Neurosymbolic methods are more robust than purely neural ones but still lag pure CoT in raw accuracy on perturbed inputs, which means the field still trades coverage for soundness.

**VeriCoT** (arXiv 2511.04662) and the broader CoT-validation literature have documented that DeepSeek-R1 and o1-class reasoning models frequently produce correct final answers via logically invalid intermediate steps. In high-stakes domains (biomedical, legal), where the path matters as much as the conclusion, this is disqualifying. The argument for FOL-grounded reasoning has shifted from "improve accuracy" to **"produce auditable proofs"** — the solver's output is the certificate, not the answer.

A second persistent failure mode is **quantifier scope ambiguity**. Compositional translators (CLOVER, Draft-and-Prune at arXiv 2603.17233) help, but no current system reliably handles the "every-some" alternation that distinguishes "every student read some book" from "some book was read by every student" without explicit scope-disambiguation prompting. This is the empirical FOL analogue of the long-standing semantic parsing problem.

## 6. The contamination dimension (relevant to lab practice)

For evaluation, FOLIO ships with a known cross-contamination risk: the dataset has been on the public web since 2022 and is plausibly in every major foundation-model training mix. The PaCoST-style paired-perturbation contamination probe (EMNLP 2024) is the current rigor bar — sample n≥100 stratified items, perturb predicates or constants while preserving FOL validity, and compare paired pre/post accuracy. Any FOL-finetuning experiment that wants to ground a strong claim on FOLIO needs this check; results without it should be treated as upper bounds.

## 7. What the next 18 months look likely to deliver

Three trends are converging:

1. **Compact verified reasoners.** 7–14B models fine-tuned on solver-verified FOL traces, with Z3/Prover9 inference-time grounding, are already matching frontier models on FOLIO-class benchmarks at a fraction of the cost. Local deployment is realistic on a single 12 GB GPU.
2. **End-to-end NL → Lean pipelines.** The Aria/MASA/ProofBridge line of work is closing the gap to full autoformalization of competition mathematics. The next milestone is reliable formalization of *informal proofs*, not just statements.
3. **Audit-grade CoT.** VeriCoT-style logical-consistency checking is moving from research to production, driven by regulatory pressure in legal and clinical settings.

The unifying lesson: in 2026, "FOL + LLMs" is no longer about whether LLMs can do logic — they cannot, reliably — but about how cheaply and tightly an LLM can be coupled to a solver so that the joint system can. The deployable artifact is the loop, not the model.

## Sources

- [FOLIO: Natural Language Reasoning with First-Order Logic (EMNLP 2024)](https://aclanthology.org/2024.emnlp-main.1229/)
- [FOLIO arXiv 2209.00840](https://arxiv.org/abs/2209.00840)
- [P-FOLIO: Evaluating and Improving Logical Reasoning](https://arxiv.org/pdf/2410.09207)
- [Logic-LM (Pan et al., EMNLP Findings 2023)](https://aclanthology.org/2023.findings-emnlp.248/)
- [Logic-LLM GitHub](https://github.com/teacherpeterpan/Logic-LLM)
- [LINC (Olausson et al., EMNLP 2023)](https://aclanthology.org/2023.emnlp-main.313/)
- [LINC arXiv 2310.15164](https://arxiv.org/abs/2310.15164)
- [Logic-LM++ Multi-Step Refinement](https://arxiv.org/pdf/2407.02514)
- [Divide and Translate / CLOVER (ICLR 2025)](https://arxiv.org/abs/2410.08047)
- [FoVer: First-Order Logic Verification (TACL 2025)](https://direct.mit.edu/tacl/article/doi/10.1162/TACL.a.41/133797/FoVer-First-Order-Logic-Verification-for-Natural)
- [ProofWriter (Tafjord et al., ACL Findings 2021)](https://aclanthology.org/2021.findings-acl.317.pdf)
- [Autoformalization with LLMs (Wu et al., NeurIPS 2022)](https://proceedings.neurips.cc/paper_files/paper/2022/hash/d0c6bc641a56bebee9d985b937307367-Abstract-Conference.html)
- [Autoformalization arXiv 2205.12615](https://arxiv.org/abs/2205.12615)
- [Autoformalization in the Era of LLMs: Survey (2025)](https://arxiv.org/pdf/2505.23486)
- [Aria: Retrieval and Iterative Auto-Formalization](https://arxiv.org/pdf/2510.04520)
- [MASA: Multi-Agent Systems for Autoformalization](https://arxiv.org/pdf/2510.08988)
- [ProofBridge: NL Proofs in Lean](https://arxiv.org/html/2510.15681v1)
- [Robustness of Neurosymbolic Reasoners on FOL](https://arxiv.org/html/2509.17377)
- [VeriCoT: Neuro-symbolic CoT Validation](https://arxiv.org/pdf/2511.04662)
- [Draft-and-Prune: Auto-formalization for Logical Reasoning](https://arxiv.org/pdf/2603.17233)
- [Empowering LLMs with Logical Reasoning: A Survey](https://arxiv.org/pdf/2502.15652)
