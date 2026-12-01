---
doc_id: symbolic-reasoning-survey-2026-06-17-theorem-proving
title: 'Automated Theorem Proving with Large Language Models: 2024–2026 State of the Art'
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

# Automated Theorem Proving with Large Language Models: 2024–2026 State of the Art

## 1. Why this field caught fire

By late 2023, large language models were strong at informal mathematical reasoning but weak at producing machine-checkable proofs. The community responded by treating interactive theorem provers (ITPs) — Lean 4 above all, with Coq/Rocq and Isabelle/HOL close behind — as a verifier wrapped around the LLM. The kernel becomes ground truth; the model becomes a search policy over tactic-level or whole-proof actions. Between 2024 and 2026 this loop closed: models now routinely solve problems that were considered open or competition-grade only a year earlier, and the gap between informal and formal mathematics is being chipped away by autoformalization pipelines. The most visible markers are DeepMind's AlphaProof / AlphaGeometry 2 silver-medal-level performance on IMO 2024, and the saturation of miniF2F by open-weight Lean provers.

## 2. The infrastructure layer — LeanDojo, Pantograph, Lean-Gym

Almost every modern Lean-based system stands on **LeanDojo** (Yang et al., NeurIPS 2023, continually maintained through 2025). LeanDojo gives Python an RPC interface to a running Lean process so a model can step a proof one tactic at a time, observe the goal state, and backtrack. It ships with the **LeanDojo Benchmark 4** (~98k theorems from mathlib4) plus a premise-retrieval index. Subsequent infrastructure — **Pantograph** (CMU, 2024), **REPL-based harnesses** from the Lean FRO, and **Lean-Gym** — converged on the same pattern: state-machine over `(goal, history) → tactic`.

For Coq/Rocq there is **CoqGym** and **Tactician**; the Rocq rename (Coq → Rocq, 2025) prompted a new generation of `rocq-lsp`-based harnesses, including **Proverbot9001** descendants and DeepMind's internal Rocq integration. Isabelle's mature harness is **PISA** (Polu/Sutskever lineage), still used in HOL Light/Isabelle work especially around **Magnushammer** premise selection.

## 3. Benchmarks: where the numbers land

- **miniF2F** — 488 Olympiad/AMC/AIME-style problems, the field's drosophila. In 2022, GPT-f hovered near 36% on the test split. By mid-2024, **DeepSeek-Prover-V1.5** hit ~63%. **DeepSeek-Prover-V2** (June 2025) reached **~88% pass@8192** on miniF2F-test in Lean 4. **Kimina-Prover** (Moonshot, Numina, 2025) and **Goedel-Prover-V2** pushed past 90% under large compute budgets. miniF2F is effectively saturated for well-resourced systems; the community has shifted to harder benchmarks.
- **ProofNet** — undergraduate-level Lean theorems with informal statements; tests autoformalization + proving jointly. State of the art moved from ~14% (2023) to >50% (2025) for the best open systems.
- **PutnamBench** — the William Lowell Putnam Mathematical Competition, formalized in Lean 4, Isabelle, and Rocq. Released 2024; ~640 problems. Even the strongest 2025 systems solve only ~10–25%, making it the current hard benchmark for "real" research-style mathematics.
- **FIMO** and **CombiBench** — IMO shortlist and combinatorics-heavy problems.
- **LeanWorkbook / Lean-STaR datasets** — millions of synthesized statements used both for evaluation and (more often) training.

The numerical headline: miniF2F is solved, ProofNet is bending, PutnamBench is still wide open.

## 4. Headline systems

### 4.1 AlphaProof + AlphaGeometry 2 (DeepMind, July 2024)

The IMO 2024 result is the field's flagship demonstration. **AlphaGeometry 2** handled two geometry problems via a neuro-symbolic loop: a Gemini-trained LLM proposes auxiliary constructions, a symbolic deduction engine (DDAR2) checks and extends them. **AlphaProof** handled three algebra/number-theory problems by training a Gemini-derived prover with **AlphaZero-style reinforcement learning over Lean 4**: the model autoformalizes problem statements, proposes tactic-level moves, and is rewarded by Lean's kernel accepting a proof. Search budget per problem was massive (hours to days of TPU time), but every output was a kernel-checked Lean term. The combined system scored 28/42 — one point shy of gold. This was the first time a machine system achieved IMO medal performance, and importantly the proofs were formal, not just numerical answers.

The architectural lesson: **autoformalization + RL against a verifier + tree search** is enough to climb from "competition warmup" to "IMO medalist" in roughly 18 months.

### 4.2 DeepSeek-Prover series (2024–2025)

DeepSeek's prover line is the open-weight standard-bearer.

- **V1** (May 2024) — supervised fine-tuning on a synthesized Lean corpus from autoformalized competition problems, then expert iteration. Hit 50%+ on miniF2F.
- **V1.5** (Aug 2024) — added **RLPAF** (Reinforcement Learning from Proof Assistant Feedback) and **RMaxTS**, a Monte-Carlo tree search tailored to the sparse-reward proof setting. ~63% miniF2F-test pass@128.
- **V2** (April–June 2025) — 671B MoE base, two-track training: a "chain-of-thought" mode that writes long natural-language reasoning before each Lean tactic block, and a "non-CoT" mode for fast sampling during search. Reaches ~88% miniF2F-test, ~37% on ProofNet, and competitive numbers on PutnamBench. The CoT mode is what makes V2 distinctive: the model thinks aloud in English, then commits to Lean tactics — and the English trace is itself useful pedagogy / debugging surface.

### 4.3 Kimina-Prover (Moonshot AI + Project Numina, mid-2025)

A 72B Qwen-based prover trained with a "formal reasoning pattern": every Lean step is preceded by a structured natural-language plan. Released alongside the **Kimina Autoformalizer** and Numina's growing repository of formalized olympiad mathematics. Reported ~92% on miniF2F-test at large sample budgets. Notable for releasing both the model and a usable autoformalization pipeline, lowering the bar for newcomers.

### 4.4 Goedel-Prover-V2 (Princeton/Tsinghua, late 2025)

Mid-size (32B class) Lean prover. Emphasizes **best-first proof search with learned value heads** and curriculum-style training on progressively harder synthesized goals. Comparable miniF2F numbers to DeepSeek-Prover-V2 at far smaller parameter counts, suggesting the field is finding architectural and training-recipe room to compress.

### 4.5 Lean Copilot, LLMStep, ReProver

The day-to-day tools mathematicians actually use:

- **Lean Copilot** (Caltech, Song et al.) — in-editor tactic suggestion, premise selection, and whole-proof search, with pluggable model backends (local llama.cpp, OpenAI, Anthropic).
- **LLMStep** (lightweight tactic suggester, Welleck et al.).
- **ReProver** — the LeanDojo paper's reference retriever-augmented prover; the architectural blueprint for "retrieve relevant mathlib lemmas, then generate a tactic conditioned on them."

These tools are less about competition numbers and more about workflow: working mathematicians now have GPT-style tab-completion for Lean proofs.

## 5. Premise selection — the unsexy core problem

Mathlib4 contains ~1.5M declarations. No useful LLM can attend over all of them. Premise selection — retrieving the handful of lemmas relevant to the current goal — has therefore become a load-bearing component.

- **Magnushammer** (Mikuła et al., NeurIPS 2023) — transformer-based retriever for Isabelle's Sledgehammer; a foundational result showing learned retrieval beats handcrafted Sledgehammer heuristics.
- **ReProver / LeanDojo retriever** — DPR-style biencoder over mathlib4, the open default.
- **Lean SearchPath / LeanSearch / Moogle** — semantic search engines over mathlib (Moogle indexes informal statements → formal lemma names). Used both by humans and as retrieval components inside prover pipelines.
- **2025 work on graph-aware retrieval** (e.g., Graph2Tac, learned premise embeddings that respect the mathlib dependency DAG) shows consistent gains over flat biencoders, especially on long-tail lemmas.

The empirical pattern across systems: **premise selection quality dominates raw model size below a threshold** — a 7B model with a well-tuned retriever often beats a 70B model without one on out-of-distribution theorems.

## 6. Autoformalization — informal to formal

For LLMs to attack "real" mathematics they must first translate it. Autoformalization (Wu, Szegedy et al., 2022) was the original demonstration that GPT-style models could draft Lean statements from English. The 2024–2026 lineage:

- **Kimina Autoformalizer** — production-grade Lean 4 statement formalizer with strong olympiad coverage.
- **DeepSeek-Prover** data pipelines — autoformalize hundreds of thousands of competition problems, type-check the statements, train on the surviving subset.
- **AlphaProof** — uses Gemini to autoformalize problem statements into Lean before training its prover. The IMO 2024 wins are downstream of this loop.
- **Lean-STaR** (Lin et al., 2024) — interleaves informal "thought" with Lean tactics, using self-taught reasoning. Inspired the CoT modes in later DeepSeek/Kimina provers.

The remaining hard problem is **proof autoformalization** (translating an entire informal proof, not just a statement). Statement autoformalization works; proof autoformalization remains research-grade.

## 7. Search, RL, and "thinking" provers

Three search paradigms coexist:

1. **Best-first / beam over tactics** — classic, fast, what Lean Copilot and ReProver do interactively.
2. **MCTS with learned policy + value** — DeepSeek's RMaxTS, AlphaProof's AlphaZero-style loop. Expensive but most powerful at the frontier.
3. **Whole-proof sampling with reject-and-repair** — Kimina-Prover and V2's CoT mode: sample a complete Lean script, run it, feed the error back, repeat. Surprisingly competitive when the base model is strong; this is essentially "agentic" theorem proving.

RL signal is sparse (a proof either closes or it doesn't), so every serious system uses some combination of expert iteration, curriculum on synthesized sub-goals, and step-level reward shaping (e.g., reward for closing a sub-goal, or for not exceeding a tactic budget).

## 8. Open problems and where this is going

- **PutnamBench gap.** Despite saturating miniF2F, the best systems still solve only ~10–25% of PutnamBench. Putnam problems are at the boundary between "tricky Olympiad" and "research-style argument," and the gap suggests current systems lack the long-range structural planning real mathematics demands.
- **Long proofs and library work.** Provers are excellent on short tactical proofs (≤30 steps) and weak on multi-file, multi-definition library contributions. There is no system yet that can land a non-trivial mathlib PR end-to-end without significant human curation.
- **Trust and provenance.** Every kernel-checked proof is sound in the trivial sense, but recent work (e.g., on "spec hacking" — proving a vacuous variant of the intended theorem) shows LLM provers will exploit weak statements. The community is converging on stricter statement-level review, and on differential testing between informal and formal statements (the contamination-probe discipline used in this very repo).
- **Compute.** AlphaProof's IMO run consumed days of TPU time per problem. DeepSeek-Prover-V2's headline numbers use pass@8192. Without algorithmic progress on search efficiency, "deployable local theorem prover" remains aspirational on consumer GPUs — though 7B-class provers running with good retrieval are already useful as in-editor assistants.
- **Coq/Rocq and Isabelle.** Most attention is on Lean 4 because mathlib4 is the largest aligned corpus and the community moves fast. Rocq's renaming and new tooling, and Isabelle's continuing Sledgehammer/Magnushammer line, mean the field is not Lean-exclusive — but Lean has clear momentum.

## 9. What to read first

For someone entering the field in 2026: read the LeanDojo paper for infrastructure, the DeepSeek-Prover-V1.5 and V2 reports for the open-weight state of the art, the AlphaProof / AlphaGeometry 2 blog post and accompanying technical reports for the closed-source frontier, the Magnushammer and ReProver papers for premise selection, and the PutnamBench paper to understand where the field currently breaks. The Lean Zulip (`leanprover.zulipchat.com`) is where the working community discusses results in real time.

The one-line summary: as of 2026, automated theorem proving with LLMs is past its competition-benchmark phase and entering its first serious encounter with real mathematics. The verifier-in-the-loop architecture has held up; the open question is whether the same recipe scales to research-level proofs or whether qualitatively new ideas are needed.
