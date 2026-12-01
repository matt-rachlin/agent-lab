---
doc_id: rag-context-survey-2026-06-20-index
title: 'RAG + context engineering survey 2026-06-20'
zone: lab
kind: guide
status: active
owner: m
created: '2026-06-20'
last_updated: '2026-07-10'
last_verified: '2026-06-20'
tags:
- lab
- research
- rag
- context-engineering
- survey
depends_on: []
depends_on:
- kind: doc
  target: rag-context-survey-2026-06-20-01-anthropic-contextual-retrieval
- kind: doc
  target: rag-context-survey-2026-06-20-02-colbert-v2-plaid
- kind: doc
  target: rag-context-survey-2026-06-20-03-graph-rag
- kind: doc
  target: rag-context-survey-2026-06-20-04-agentic-self-querying-rag
- kind: doc
  target: rag-context-survey-2026-06-20-05-cross-encoder-rerankers
- kind: doc
  target: rag-context-survey-2026-06-20-06-long-context-strategies
- kind: doc
  target: rag-context-survey-2026-06-20-07-reflexion-cove
- kind: doc
  target: rag-context-survey-2026-06-20-08-mipro-dspy
- kind: doc
  target: rag-context-survey-2026-06-20-09-system-prompt-engineering
- kind: doc
  target: rag-context-survey-2026-06-20-10-tool-description-compression
- kind: doc
  target: rag-context-survey-2026-06-20-11-scratchpad-memory
- kind: doc
  target: rag-context-survey-2026-06-20-12-compositional-patterns
- kind: doc
  target: rag-context-survey-2026-06-20-13-agent-eval-harnesses
- kind: doc
  target: rag-context-survey-2026-06-20-14-refusal-verify-chains
- kind: doc
  target: docs-research-index
---

# RAG + context engineering survey 2026-06-20

Single-author survey covering 14 areas of RAG + context-engineering literature
relevant to the lab's deployable-local-agents mission. Authored as Track D
of a parallel-track research workflow. Each area is a separate document
with the technique, strongest published numbers, applicability to our
3080 Ti / L1-L2-L3 tiering, caveats, and cited sources.

This survey is complementary to and overlaps with
[rag-survey-2026-06-17](../rag-survey-2026-06-17/index.md) (which covered
core RAG primitives) and
[prompt-engineering-survey-2026-06-17](../prompt-engineering-survey-2026-06-17/index.md)
(which covered prompt patterns). This survey's focus is the *intersection*:
context-window strategies for tool-using, retrieval-augmented agents.

## Documents

| # | topic | file |
|--:|---|---|
| 1 | Anthropic contextual retrieval (2024) | [01-anthropic-contextual-retrieval.md](01-anthropic-contextual-retrieval.md) |
| 2 | ColBERTv2 / PLAID late-interaction | [02-colbert-v2-plaid.md](02-colbert-v2-plaid.md) |
| 3 | Graph RAG (Microsoft GraphRAG, LazyGraphRAG) | [03-graph-rag.md](03-graph-rag.md) |
| 4 | Agentic / self-querying RAG (LangChain, LlamaIndex) | [04-agentic-self-querying-rag.md](04-agentic-self-querying-rag.md) |
| 5 | Cross-encoder reranking (Qwen3-Reranker, BGE, Cohere) | [05-cross-encoder-rerankers.md](05-cross-encoder-rerankers.md) |
| 6 | Long-context strategies (1M-token, NoLiMa, lost-in-middle) | [06-long-context-strategies.md](06-long-context-strategies.md) |
| 7 | Reflexion / Chain-of-Verification | [07-reflexion-cove.md](07-reflexion-cove.md) |
| 8 | MIPRO / DSPy compile-time optimization | [08-mipro-dspy.md](08-mipro-dspy.md) |
| 9 | System prompt engineering for tool-using agents | [09-system-prompt-engineering.md](09-system-prompt-engineering.md) |
| 10 | Tool description compression / selection | [10-tool-description-compression.md](10-tool-description-compression.md) |
| 11 | Scratchpad + memory architectures (Manus, Devin) | [11-scratchpad-memory.md](11-scratchpad-memory.md) |
| 12 | Compositional patterns (sub-agents, plan-execute, ReAct) | [12-compositional-patterns.md](12-compositional-patterns.md) |
| 13 | Agent eval harnesses (SWE-bench, GAIA, BFCL v3, OSWorld) | [13-agent-eval-harnesses.md](13-agent-eval-harnesses.md) |
| 14 | Refusal / verify chains | [14-refusal-verify-chains.md](14-refusal-verify-chains.md) |

## Top 3 picks for THIS lab (deployable-local-agent bar, 3080 Ti constraints)

Ranked by expected lift on our deployable-agent scoreboard (ADR-009) per
unit of integration cost, given current spine (Qwen3-Embedding-0.6B +
lancedb hybrid retrieval, 19 MCP tools, verifier battery, ADR-039
containerization). All three are F-035-compatible (admit paired
orig/perturbed n≥100 stratified eval).

- **Reflexion + verifier battery (doc 7 + doc 14).** The lab's
  verifier stack (Lean / Z3 / SymPy / Hypothesis) is already a perfect
  Reflexion Evaluator — we have *real* binary pass/fail signal, not
  LLM-as-judge. Reflexion's published lifts (+22 AlfWorld, +11 HumanEval
  vs ReAct/GPT-4 base) come from exactly that regime. Pair with a
  refusal chain (CoVe-style factored verification or 3-fail-then-refuse)
  to gate what ships. Lowest-friction integration: wrap an existing
  agent in `lab.bodies.verifier_battery` as Evaluator + an episodic
  memory file. Expected biggest near-term move on symbolic-correctness
  and property-correctness tiers.

- **Anthropic contextual retrieval (doc 1) on the Mathlib KB.** Single
  offline preprocessing pass, ~\$5 one-time cost (L2 cloud
  contextualizer), no inference-time cost. Published lifts of 35% (CE),
  49% (CE+BM25), 67% (CE+BM25+rerank) on top-20 retrieval failure are
  large for the cost. Mathlib chunks lose namespace/import context
  particularly hard, so this is unusually well-targeted. Combine with
  the existing hybrid dense+BM25 retrieval; reranker (doc 5) is an
  optional Phase 2 on top.

- **MIPRO/DSPy compile of the verifier-bodies critic prompts (doc 8).**
  F-033 already shows compiled prompts beat hand-written critics in
  this lab. MIPROv2's reported 10-40% lifts apply to *every* place we
  use an LLM as judge or planner — system prompts (doc 9), agentic-RAG
  planners (doc 4), CoVe critic questions (doc 7), refusal-chain
  gate prompts (doc 14). The cost is upfront eval-set construction
  (which we already need per ADR-004 pre-registration); the win
  compounds across every downstream use. Hard-required: re-evaluate
  compiled prompts on a held-out set per F-036/F-037 to avoid
  reasoning-surface collapse.

## Search budget

- 12 WebSearch calls + 6 WebFetch calls used.
- "No strong source found in this pass" was not invoked — all 14 areas
  have at least one peer-reviewed or first-party-engineering source.

## Notes for the doc graph

- Cross-references this survey makes: F-033, F-035, F-036, F-037,
  ADR-004, ADR-008, ADR-009, ADR-039, `lab.bodies.verifier_battery`,
  `lab.agent.tools.*`, `~/db/kb/mathlib4/`.
- Sibling surveys: `../rag-survey-2026-06-17/`, `../prompt-engineering-survey-2026-06-17/`.
