---
doc_id: ai-assisted-coding-survey-2026-06-17-repo-understanding
title: 'Repository-Level Understanding for AI Coding Assistants (2024-2026)'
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

# Repository-Level Understanding for AI Coding Assistants (2024-2026)

## The Core Problem

Whole-repository context exceeds LLM context windows by orders of magnitude — a typical production codebase is 1-10M+ tokens, while even frontier models cap usable context at 200K-1M (with effective recall degrading well before the limit). Naive RAG over flat embeddings loses structural signal: a function's meaning depends on its callers, type definitions across files, inheritance chains, and import graphs. Repo-level understanding is the discipline of getting the *right slice* of a repository into context for a given query, fast enough to feel interactive.

## AST Chunking: The Foundation

Token-window chunking (the LangChain default through 2023) splits code mid-function, severing signatures from bodies and breaking embedding quality. **AST chunking** parses source with tree-sitter (or a language-specific parser) and emits chunks bounded by syntactic units: functions, classes, methods, top-level statements.

Key 2024-2026 refinements:

- **Hierarchical chunks** — a class becomes both one chunk (the whole class) and N chunks (each method). Retrieval can hit either granularity. cAST (Code AST Chunking, 2025) formalized this with a split-then-merge algorithm that respects AST boundaries while targeting a token budget, reporting +4-5 points on RepoEval and SWE-bench Lite vs. naive chunking.
- **Signature preservation** — every method chunk carries its enclosing class signature and file-level imports as a header, so the embedding sees `class FooService: def bar(self, x: User) -> Result:` rather than a bare body. Cursor, Cody, and Continue all do variants of this.
- **Sliding-window fallback** — for languages where tree-sitter grammars are weak (older Fortran, niche DSLs), AST chunkers fall back to indentation-aware or token-window chunking. Production indexers (Greptile, Cody) maintain ~30 grammars in 2026.

Aider's `repo_map` took a different route: rather than chunking for retrieval, it builds a *compact textual map* of the repository — for each file, the top-level symbols (classes, functions) with their signatures and a PageRank-weighted selection of which ones to surface. The map fits in the prompt directly (typically <8K tokens for repos up to ~100K LOC) and gives the model structural awareness without needing a vector retrieval step. The PageRank weighting comes from a graph of symbol references built via tree-sitter tags — heavily-referenced symbols rank higher and earn more characters in the map.

## Codebase Indexes: Three Architectures

### 1. Cursor's local index (embedded codebase index)
Cursor builds a local index of each open workspace: tree-sitter chunks per file, embedded with a Cursor-hosted embedding model, stored in a per-workspace vector DB. The `@codebase` and `@file` commands query this index; `@web` and `@docs` use separate retrievers. Updates are incremental on file save. The index lives client-side (paths and chunk metadata stay local; only embeddings transit to Cursor's servers for similarity search in their managed vector store, per their 2025 privacy docs).

The retrieval flow during a chat: the model emits a search query (or several, via tool use), the client queries the vector store, top-K chunks come back ranked, and the model decides whether to follow up with a more targeted read. Reranking is done by a smaller model before the chunks hit the main context.

### 2. Sourcegraph Cody's hybrid (graph + embeddings)
Cody combines a *code graph* (precise symbol references, definitions, implementations from LSIF/SCIP indexes) with embeddings (semantic similarity). For "find the implementation of `UserService.authenticate`", Cody uses the graph — it's exact and cheap. For "where do we handle rate-limit retries?", embeddings win because the relevant code may not share vocabulary with the query. The 2024 "context fetchers" architecture lets each provider (graph, embeddings, recent files, open editor tabs, git history) contribute candidates that get merged and reranked.

Enterprise Cody uses Sourcegraph's existing SCIP index, which they already build for code navigation across hundreds of languages — that's their structural moat. The embedding index is bolted on top, and they've been clear in eng blog posts (2024-2025) that for repos with good SCIP coverage, graph signals often beat embeddings for code questions.

### 3. Greptile's graph-first index
Greptile (YC W24) made repo-level Q&A its core product. Their pitch: traverse the AST + call graph to answer questions, treating embeddings as a fallback rather than the primary retriever. They build a code knowledge graph (functions, files, modules, with edges for calls, imports, inheritance) and walk it for the query. Their 2025 benchmarks claimed wins over embedding-only retrieval on multi-hop questions ("which functions might be affected if I change the signature of `parse_config`?"), where flat similarity search fails because intermediate hops don't share surface vocabulary.

## File-Relevance Retrieval

A separate research thread targets the file-selection problem directly: given a natural-language task (issue, PR description), which files do you open?

- **CodeRAG-Bench (2024)** standardized evaluation for retrieval-augmented code generation, measuring whether retrievers surface the files actually needed to solve SWE-bench tasks. Embedding-only retrieval scored poorly on multi-file tasks; structural augmentation helped consistently.
- **SWE-Llama / SWE-agent (2024-2025)** showed that giving the agent file-listing + targeted-read tools (rather than retrieving up front) often outperforms RAG: the model navigates the repo iteratively, opening files based on what it learns. This shifted some momentum away from precompute-heavy indexing toward agentic exploration with good `ls`, `grep`, and `read` primitives.
- **CodePlan (2024)** and **RepoCoder (2024)** used iterative retrieval: generate a draft, retrieve again conditioned on the draft, refine. Especially effective for completion tasks where the model needs to learn project conventions on the fly.

The agentic vs. precomputed-index debate isn't settled. The pragmatic 2026 consensus: precomputed indexes win on cold-start latency and on questions where the user expects an immediate answer ("where is X defined?"); agentic exploration wins on complex multi-file edits where the optimal context can't be predicted from the prompt alone. Cursor, Cody, and Aider all ship both modes.

## What Production Tools Actually Do (2026)

- **Cursor** — local AST-chunked embedding index, incremental updates, model-driven tool use to query the index during chat. Composer (agent mode) layers iterative exploration on top.
- **Sourcegraph Cody** — SCIP code graph + embedding index + context fetcher pipeline; reranking before the model. Strongest on enterprise polyrepos.
- **Greptile** — graph-first index with embedding fallback; targets repo Q&A and code review more than IDE completion.
- **Continue.dev (open source)** — pluggable retrievers (local embeddings via LanceDB/Chroma, ripgrep, LSP, web), explicit `@codebase` invocation. The de facto reference architecture for self-hosted.
- **Aider** — tree-sitter repo map with PageRank symbol weighting, no vector store. Map regenerated each turn from git state. Particularly strong on small-to-medium repos where the full map fits in context.
- **Cody, Cursor, Windsurf, Zed AI** — all converged on tree-sitter for chunking and on hybrid retrieval (graph + embeddings + recent-edit signals + open-tab signals).
- **GitHub Copilot Workspace / Copilot Chat** — uses a mix of LSP signals, semantic search across the repo (introduced 2024), and a project-level index for Enterprise. Less public detail on the index architecture.

## Open Problems Driving 2025-2026 Research

1. **Index freshness vs. cost** — large monorepos (Google, Meta scale) can't re-embed on every commit. Incremental indexing with content-addressed chunks, plus invalidation propagated through the import graph, is now standard but expensive at scale.
2. **Cross-repo context** — most indexes are single-repo. Polyrepo orgs need shared embeddings across services without merging code. Cody Enterprise and Sourcegraph's owned product solve this with workspace-level indexes; few others do.
3. **Long-context vs. retrieval** — Gemini 1.5/2.x and Claude with 1M-token windows raised the question of whether retrieval is needed at all for small-to-mid repos. The empirical answer through 2025 has been: long-context helps, but recall still degrades meaningfully past ~200K tokens, and cost scales linearly. Retrieval remains cheaper and more reliable for production agents; long-context is the escape hatch.
4. **Structural reranking** — vanilla cross-encoder rerankers (bge-reranker, Cohere Rerank) treat code as text. Code-aware rerankers that consider graph distance from already-retrieved chunks are an active area; nothing dominant yet.
5. **Eval beyond SWE-bench** — RepoEval, CrossCodeEval, RepoBench, and SWE-bench Verified are the workhorse benchmarks. None fully capture the "developer iterating on a real change with the tool over an hour" loop.

## Pragmatic Takeaway

For a local lab agent on a single RTX 3080 Ti, the cheap-and-effective stack in 2026 is: tree-sitter AST chunking, a local embedding model (bge-code-v1, jina-code-v2, or similar), LanceDB or Qdrant for the vector store, ripgrep as a deterministic fallback retriever, and an Aider-style repo map for structural orientation. Layer agentic file-reading tools on top — the model will navigate when needed. Heavyweight graph indexing (SCIP/LSIF) is worth it only for cross-file refactoring tasks and polyrepo navigation; for single-repo Q&A and edits, AST chunks + ripgrep + a repo map cover most of the value.
