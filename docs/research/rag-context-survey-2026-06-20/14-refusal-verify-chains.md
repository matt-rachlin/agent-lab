---
doc_id: rag-context-survey-2026-06-20-14-refusal-verify-chains
title: 'Refusal / verify chains'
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
- refusal
- verification
- hallucination
depends_on: []
depends_on:
- kind: doc
  target: rag-context-survey-2026-06-20-index
---

# Refusal / verify chains

## What it is

A "verify chain" is any pipeline that runs the agent's output through a
second, independent check before accepting it — and forces the agent to
refuse (or escalate / retry) when the check fails. The pattern subsumes
Chain-of-Verification (doc 7) but extends to anything that gates *what
gets emitted*, not just *what gets generated*. The 2024-26 literature
identifies three productive flavors:

1. **Self-criticism** — model criticizes its own draft, rewrites.
   CoVe (doc 7) is the canonical instance. Multi-Agent
   [verifier-fault-tolerant frameworks (MDPI 2025)](https://www.mdpi.com/2078-2489/16/7/517)
   extend this to a Plan-Critic-Refine triad.
2. **External-tool verification** — model output is fed to a deterministic
   checker (linter, type-checker, theorem prover, SQL dry-run, unit test).
   On fail, the model gets the error message and retries. This is the
   spine of the lab's verifier battery
   (`lab.bodies.verifier_battery`).
3. **Refusal chain** — when verification fails N times, the agent
   *refuses* (returns "I cannot verify this answer") rather than
   shipping unverified output. The
   [Large Language Models Hallucination survey (arXiv 2510.06265, 2025)](https://arxiv.org/abs/2510.06265)
   notes that hallucination reduction in production correlates with
   increased refusal rates — a feature, not a bug.

## Strongest published numbers

- CoVe (doc 7): 50-70% hallucination reduction on Wikidata list QA and
  longform biography; +23% F1 on closed-book QA
  ([paper](https://arxiv.org/abs/2309.11495)).
- Reflexion (doc 7): HumanEval 91% pass@1 vs 80% base GPT-4 — driven by
  the unit-test verifier signal.
- Multi-agent verify (MDPI 2025): up to 30% reduction in factual errors
  on enterprise QA when using a 3-agent Plan-Critic-Refine pattern with
  GPT-4 tier models.
- Lab-internal: scoreboard property-correctness tier requires CI ≥ 0.60,
  symbolic-correctness CI ≥ 0.70 (ADR-009). These are essentially
  hard-coded verify-chain gates for what counts as "deployable."

## Applicable on a 3080 Ti L1/L2 setup?

Yes — this is the lab's strongest fit area.

- The lab verifier stack (Lean 4 in EXP-029, Z3 in EXP-036, SymPy in
  EXP-037, Hypothesis in EXP-038) is the external-tool verification step,
  ready-made. Wrapping it in a refusal chain ("if Lean rejects the
  proof attempt 3× in a row, refuse and ask for clarification") is the
  natural Phase 2 use.
- Compose with Reflexion (doc 7): verifier output → reflection → next
  attempt. The lab.bodies.verifier_battery is already a Reflexion
  Evaluator under the right wrapper.
- CoVe (factored execution) for the few cases where no deterministic
  verifier exists (synthesis, explanation, summarization). Run as a
  MIPRO-compiled prompt for the critic step (doc 8).
- The refusal step matters operationally — agents that confidently
  produce wrong output cost more than agents that refuse and ask.
  Bake "if verify fails, refuse" into every agent system prompt.

## Caveats

- "Refusal" isn't free — too-conservative agents become useless.
  Calibrate the refusal threshold per task; F-035 paired orig/perturbed
  eval at n≥100 stratified is the right grounding.
- Verifier coverage is the load-bearing assumption. A SymPy "yes" on a
  derivation doesn't mean the derivation is what was asked for — verify
  must check the *right* property.
- Multi-agent verify can produce echo chambers (critic shares the
  generator's blind spots). Use a *different* model for the critic, or
  a deterministic verifier when available.
- F-036/F-037: a reasoning-trained model used as critic can collapse its
  trained surface under a brief-instruction critic prompt. Use a small
  non-reasoning model as judge, or the deterministic verifier.

## Sources

- [Chain-of-Verification (Dhuliawala et al., ACL Findings 2024)](https://aclanthology.org/2024.findings-acl.212/) — see also doc 7
- [Reflexion (Shinn et al., NeurIPS 2023)](https://arxiv.org/abs/2303.11366) — see also doc 7
- [Large Language Models Hallucination: A Comprehensive Survey (arXiv 2510.06265, 2025)](https://arxiv.org/abs/2510.06265)
- [Mitigating LLM Hallucinations Using a Multi-Agent Framework (MDPI Information, 2025)](https://www.mdpi.com/2078-2489/16/7/517)
- Lab ADR-009 scoreboard tier gates (`code/docs/adr/ADR-009*.md`)
