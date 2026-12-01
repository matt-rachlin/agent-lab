---
doc_id: rag-context-survey-2026-06-20-07-reflexion-cove
title: 'Reflexion / Chain-of-Verification (CoVe)'
zone: lab
kind: note
status: active
owner: m
created: '2026-06-20'
last_updated: '2026-06-20'
last_verified: '2026-06-20'
tags:
- lab
- research
- rag
- reflexion
- chain-of-verification
- self-criticism
depends_on: []
depends_on:
- kind: doc
  target: rag-context-survey-2026-06-20-index
---

# Reflexion / Chain-of-Verification (CoVe)

## What it is

Two complementary self-improvement patterns:

- **[Reflexion (Shinn et al., NeurIPS 2023)](https://arxiv.org/abs/2303.11366)**
  is verbal reinforcement learning. An Actor agent attempts a task, an
  Evaluator scores the trajectory (unit test, LLM judge, or task heuristic),
  and a Self-Reflection module writes a free-text post-mortem into an
  episodic memory buffer. The next trial sees the reflection in the prompt.
  No weight updates.
- **[Chain-of-Verification (Dhuliawala et al., ACL Findings 2024)](https://aclanthology.org/2024.findings-acl.212/)**
  is a single-shot self-criticism pattern: (1) draft answer; (2) plan
  verification questions about claims in the draft; (3) answer each
  question in *isolation* (factored execution — no leakage from the draft);
  (4) rewrite the answer using only verified facts.

The two compose: CoVe is the per-turn fact-checker, Reflexion is the
across-turn learner.

## Strongest published numbers

- **Reflexion on HumanEval**: 91% pass@1, vs 80% for the same base GPT-4 —
  Reflexion was SoTA on HumanEval at publication ([paper §5](https://arxiv.org/abs/2303.11366)).
- **Reflexion on AlfWorld**: 130/134 tasks solved after 12 trials vs 108/134
  for ReAct baseline, a 22-point absolute lift.
- **Reflexion on HotPotQA**: +20% over CoT baseline.
- **CoVe** ([paper](https://arxiv.org/abs/2309.11495)): hallucination
  reduction of 50-70% on Wikidata list QA and longform biography
  generation; F1 on closed-book QA 0.39 → 0.48 (+23%). Factored variant
  beats joint variant — preventing the draft from leaking into the
  verification step is load-bearing.

## Applicable on a 3080 Ti L1/L2 setup?

Yes — both patterns are well-suited to our verifier-rich stack.

- **Reflexion** maps cleanly onto our verifier battery
  (lab.bodies.verifier_battery): Lean/Z3/SymPy/Hypothesis already produce
  binary pass/fail signals that can drive the Evaluator step. The lab is
  unusually well-positioned to use Reflexion *with real verifiers*, not
  just LLM-as-judge.
- **CoVe** is a free composition with our existing tool-calling agents.
  The factored-execution requirement (verification questions independent of
  draft) is a pure prompt change. Pairs well with the F-033 finding that
  MIPRO-compiled critics measurably beat hand-written critics.
- Cost: Reflexion's trial loop is ~3-10× single-shot token cost. CoVe is
  ~2-4× (draft + ~5 questions + rewrite).

## Caveats

- Reflexion's gains shrink when the Evaluator signal is weak (LLM judge with
  no verifier). On open-ended generation it's basically self-talk; on
  verifier-backed tasks it's real signal. The lab tasks (math, code) are in
  the right regime.
- CoVe's factored variant is what produces the 50-70% number. The "joint"
  variant where verification questions see the draft loses much of the
  benefit.
- F-036/F-037 calibration applies: a reasoning-trained Evaluator can collapse
  the trained surface and produce noisy pass/fail signal — use a smaller
  non-reasoning model as judge, or just use the real verifier output.

## Sources

- [Reflexion: Language Agents with Verbal Reinforcement Learning (Shinn et al., NeurIPS 2023)](https://arxiv.org/abs/2303.11366)
- [Chain-of-Verification Reduces Hallucination (Dhuliawala et al., ACL Findings 2024)](https://aclanthology.org/2024.findings-acl.212/) — [arXiv version](https://arxiv.org/abs/2309.11495)
- [Reflexion ICLR/NeurIPS code release on GitHub](https://github.com/noahshinn/reflexion)
