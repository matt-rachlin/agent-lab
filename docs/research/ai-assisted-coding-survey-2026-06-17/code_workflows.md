---
doc_id: ai-assisted-coding-survey-2026-06-17-code-workflows
title: 'Multi-File Workflows in Coding Agents: Refactoring, Codemods, and Monorepo-Aware Systems (2024–2026)'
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

# Multi-File Workflows in Coding Agents: Refactoring, Codemods, and Monorepo-Aware Systems (2024–2026)

## 1. The shift from single-file completion to multi-file workflows

Between 2023 and 2024, code assistants were dominated by single-file or single-buffer completion (Copilot-style inline suggestions, Cursor/Continue chat over the active file). The 2024–2026 period is defined by a sharp shift toward **multi-file, repo-scale, dependency-aware** agents capable of executing coherent edits across dozens to thousands of files in a single task. Three forces drove this:

1. **Context windows expanded** (Claude 3.5/3.7/Opus 4 family at 200k tokens; Gemini 1.5/2.5 at 1M–2M; GPT-4.1/5 at 1M) making it feasible to load multiple files, ASTs, or partial repo maps.
2. **Agent harnesses matured** — Claude Code, Cursor Composer/Agent, Aider's repo map, Cline, Devin, Sweep, OpenHands (formerly OpenDevin), Anthropic's `claude-code` CLI, and Codex CLI — moving from "one-shot patch" to multi-step plan/edit/test loops.
3. **The deterministic codemod tradition** (jscodeshift, Comby, ast-grep, Semgrep, OpenRewrite) collided with LLM reasoning, producing hybrid systems.

## 2. Refactoring agents

The dominant refactoring-agent pattern in 2025 is **plan → locate → edit → verify**, mediated by a search/index layer.

**Claude Code, Cursor Agent, Aider, Cline.** These tools share a workflow loop: the model proposes a plan in natural language, uses `grep`/`ripgrep`/`Glob` to locate call sites, reads relevant files, emits structured edits (Edit tool, unified diff, search-and-replace blocks), runs tests, and iterates. Aider's **repo map** — a tree-sitter-derived skeleton of the repo that fits in context — was an early canonical solution (Paul Gauthier, 2023–2024) and was widely imitated. Cursor's **Composer Agent** (2024) and Claude Code (Feb 2025) generalized this with explicit task-loop tooling.

**Sweep and Devin.** Cognition's Devin (Mar 2024) was the first widely-publicized "autonomous" SWE agent; its public SWE-bench score (13.86% resolve rate at launch) showed how hard end-to-end multi-file work was. Sweep AI focused specifically on GitHub-issue-to-PR workflows. Both validated that the bottleneck was not raw model capability but **state management across tool calls, retrieval over the codebase, and reliable patch application**.

**OpenHands (OpenDevin).** Open-source agent framework (NeurIPS 2024 paper *OpenHands: An Open Platform for AI Software Developers as Generalist Agents*, All Hands AI). Provides a sandboxed runtime (Docker/E2B), CodeActAgent (executable-Python action space), browser tool, and file-editing tools. Has become the de facto open-source reference implementation for SWE-bench-style work; SWE-bench Verified scores climbed from ~20% (mid-2024) to **>70%** (Claude Opus 4 / Sonnet 4 family, 2025) on the OpenHands or `swe-agent`/`mini-swe-agent` scaffolds.

**Princeton SWE-agent (2024) → mini-swe-agent (2025).** The original SWE-agent paper (Yang et al., NeurIPS 2024) introduced the **Agent-Computer Interface (ACI)** concept: lints, scoped editors, and structured viewers matter as much as the model. Their `mini-swe-agent` (a minimal ~100-line agent) demonstrated that with strong models, very thin scaffolds reach competitive scores — a reversal of the 2024 assumption that complex tool stacks were the moat.

**Key research evals.**
- **SWE-bench Verified** (OpenAI, 2024) — 500 human-validated GitHub issues from 12 Python repos. Now the canonical multi-file refactoring/bug-fix benchmark.
- **SWE-bench Multimodal** (2024) — adds JS frontend repos with visual context.
- **Multi-SWE-bench** (Bytedance, 2025) — multilingual SWE-bench across Java/Go/Rust/TS.
- **Commit0** (Stanford / Princeton, 2025) — write a library from scratch given spec + tests.
- **RepoBench / CrossCodeEval** — earlier (2023–24) cross-file completion benchmarks, still cited.
- **SWE-Lancer** (OpenAI, 2025) — real-world freelance software tasks priced in USD; tests planning + multi-file engineering at scale.
- **SWE-PolyBench** (AWS, 2025) — extends SWE-bench with deeper multi-file + multi-language coverage.

## 3. Code transformation: codemods + LLMs

Codemods (deterministic AST rewrites) and LLMs are converging.

**Classical codemod tools still in use (2024–2026).**
- **jscodeshift** (Facebook) — JS/TS, Babel-AST, still the workhorse for React migrations.
- **OpenRewrite** (Moderne) — JVM ecosystem; "recipes" expressed against the LST (Lossless Semantic Tree). Moderne Inc. built a commercial platform around running recipes across an enterprise codebase fleet.
- **Comby** — language-agnostic structural search/replace with lightweight grammars.
- **ast-grep** (Herrington Darkholme, 2023–25) — Rust-based, tree-sitter, pattern language similar to Comby but ergonomic for the JS/TS/Python crowd. Widely adopted as the substrate beneath LLM-driven codemods.
- **Semgrep** — primarily a SAST/lint tool but its rules act as a codemod surface (`autofix`).
- **GritQL / Grit.io** — DSL for portable codemods + a hosted runner; positioned explicitly at the codemod-meets-AI seam (acquired by Anthropic in late 2025 per public reporting).

**Hybrid LLM + codemod systems.**

- **Codemod.com** (the company / open-source platform): publishes a registry of codemods (`codemod.com/registry`) for React 18→19, Next.js upgrades, MUI v5→v6, Mocha→Vitest, etc. Their thesis: the LLM is *generator* and *interpreter* for codemod recipes, but execution stays deterministic. Their "codemod studio" lets a user describe a transform in NL and the model proposes an ast-grep / jscodeshift script.
- **Grit.io patterns**: similar; GritQL DSL plus AI-assisted authoring.
- **OpenRewrite + Moderne**: in 2024–25 added LLM-assisted recipe authoring and *Moderne AI* product; the deterministic recipe layer guarantees safe application across hundreds of microservices.
- **Refact.ai, Codeium/Windsurf, Tabnine** — added "repo-wide refactor" features that translate NL intent into a sequence of structured edits + tests.

**Why hybrid?** Pure-LLM transforms hallucinate, silently mis-handle edge cases (trailing commas, comment preservation, generics, shadowed names), and don't scale to 10k-file monorepos cost-effectively. Pure-AST transforms can't read intent (e.g., "if this hook is only used for analytics, remove it; otherwise migrate to the new API"). The hybrid pattern uses LLMs for **locate and decide**, AST tools for **execute and verify**.

A representative 2024 research thread: **MeMo** (Meta, 2024 — automated refactoring at scale using codemods + reviewer LLMs), and Google's **Refactoring at Scale** internal tooling (described in Eng blog posts) layered LLM-generated rewrite rules on top of Rosie/Tricorder/Critique infrastructure. Meta's **HawkEye / SapFix / Aroma** lineage (older, 2019–22) is the direct ancestor.

## 4. Dependency upgrades

Dependency-upgrade agents are the highest-value, most-measured slice of this space.

- **Dependabot + Renovate** (deterministic): version-bump PRs. Limited; can't migrate breaking-change APIs.
- **Moderne / OpenRewrite recipes**: Spring Boot 2→3, Java 8→17→21, JUnit 4→5, Jakarta EE namespace migration. Deterministic, audited, used by Fortune-500 JVM shops.
- **Codemod.com / Grit recipes**: React 17→18→19, Next 12→13→14→15 (especially the App Router migration), Node 18→22, TypeScript major bumps, MUI/Tailwind versions.
- **GitHub Copilot Upgrade Assistant** (preview, 2024) and **Microsoft GitHub Copilot for Java upgrades** (2025) — agent that drives `mvn`/`gradle` upgrades, runs tests, iterates on failures.
- **Amazon Q Developer "transform"** — Java 8/11 → 17/21 transformation; per AWS, ~$260M / 4500 dev-years saved internally on the Java 17 migration (announced re:Invent 2024). This is the most-cited industry datapoint for agent-driven upgrades.
- **OpenAI Codex / Devin / Claude Code** are also used ad-hoc for upgrades, but the production pattern is *recipe-bound agent* rather than free-form chat.

Research-wise, **CUPID** and **CAMEL** (2024) papers explored using LLMs to *generate* migration scripts from release notes + diff of old/new APIs; **DepUp** (2024) tracks upgrade-PR success rates across ecosystems.

## 5. Large-scale codebase changes

For changes that touch hundreds/thousands of files, three patterns dominate:

1. **Recipe-fleet pattern** (Moderne, Codemod platform). A recipe is authored and tested against representative repos; a control plane executes it across the fleet; PRs are auto-opened; failures route to humans. LLMs participate in *authoring*, *triage*, and *summarizing diffs*, not in per-site editing.
2. **Agent-per-repo pattern** (Devin, Cosine Genie, Factory.ai droids). An autonomous agent is dispatched per repo, given a goal ("migrate to React 19"), and runs its own plan/edit/test loop. More flexible, less auditable; used for heterogeneous codebases where recipes can't be written cheaply.
3. **Index-then-edit pattern** (Sourcegraph Cody, Glean, Augment): build a precomputed semantic index (graph of symbols, refs, call graph) over the whole codebase; LLM queries the index, plans, edits. Sourcegraph's **batch changes** + **Cody agents** is the canonical commercial example.

**Notable 2025 systems:**
- **Cosine Genie** — claimed SOTA SWE-bench Verified scores in 2024 (>50% at launch), positioned as autonomous engineer for medium-large codebases.
- **Factory.ai droids** — task-specialized agents (review, refactor, test).
- **Cognition's Devin 2 / Devon** — pricing model around "ACUs"; tackles multi-day tasks.
- **Augment Agent** (Aug 2025) — explicitly markets monorepo depth + memory.
- **Anthropic Claude Code** + **Claude Code Subagents** (2025) — subagent spawning for parallel multi-file work in one repo.

## 6. Monorepo-aware agents

Monorepos (Bazel, Buck2, Nx, Turborepo, Pants, Rush) impose constraints that single-repo agents handle badly: build-graph awareness, affected-target computation, codeownership rules, visibility/BUILD-file edits, and incremental test selection.

Distinctive 2024–2026 capabilities:

- **Build-graph awareness.** Agents query `bazel query`, `buck2 uquery`, `nx graph`, or `pants dependees` to bound the change set. Sourcegraph Cody, Augment, and Anthropic's Claude Code in Bazel repos all do this.
- **Affected tests.** Run only `bazel test //...:affected` rather than the full suite, materially changing per-iteration cost.
- **BUILD/`deps` rewriting.** When code changes cross package boundaries, agents must edit BUILD files. Open-source tools (`buildozer`, `gazelle` for Go) are wrapped; Codemod and Moderne offer commercial equivalents.
- **CODEOWNERS routing.** Agents auto-tag PRs and split mega-changes along ownership lines (Sourcegraph batch changes, Graphite, Aviator).
- **Stacked PRs.** Multi-file refactors often need to be landed as stacks (Graphite, Sapling, Phorge). Agents that target monorepos increasingly emit stacks rather than mega-PRs.
- **Per-language servers + LSP grounding.** Cursor, Zed, JetBrains AI Assistant, Sourcegraph all ground LLM edits in LSP signals (go-to-definition, find-references) to keep multi-file edits semantically correct.

**Research-side:** *RepoAgent*, *RepoGraph*, *CodePlan* (Microsoft Research, 2023–24) — formalize repo-level planning as a graph traversal. *RepoFusion*, *CrossCodeEval* — retrieval over repos. *Long-Code-Arena* (JetBrains, 2024) — benchmarks across long-context repo tasks. *SWE-Search* (Aug 2024) — MCTS over the agent's action tree.

## 7. Emerging trends (late 2025 → 2026)

- **Spec-then-execute.** The expensive step is producing a correct, reviewable *plan*; execution is cheap. Tools (Devin's "Plan mode", Claude Code's plan mode, Cursor's PR Generation) explicitly separate the two.
- **Verification budgets.** Agents now self-allocate compute to running tests, type-checking, and `--dry-run` migrations before opening PRs (Anthropic's ship-checklist convention, GitHub Coding Agent's eval harness).
- **Sandboxed execution by default.** E2B, Daytona, GitHub Codespaces ephemeral, Modal sandboxes — agents run their edits in disposable containers, validate, then surface diffs.
- **Codemod as first-class primitive of LLM tool-use.** ast-grep, GritQL, OpenRewrite recipes show up as tools an LLM calls, not as a separate workflow.
- **Multi-agent monorepo work.** Subagent / supervisor patterns (Claude Code subagents, OpenHands multi-agent, Anthropic *swarm* configs) divide a refactor by package or by codeowner.
- **Long-running asynchronous PR agents.** GitHub Copilot Coding Agent (2025), Codex (cloud), Devin, Cosine — kick off work from an issue, return a reviewable PR hours later.
- **Memory + repo onboarding.** Augment, Cursor, Continue.dev added persistent repo memory so an agent doesn't re-onboard each session.

## 8. What the evidence supports

- Multi-file SWE benchmarks (SWE-bench Verified, Multi-SWE-bench, Commit0, SWE-Lancer) are the credible reference points; single-file benchmarks (HumanEval, MBPP) are saturated and uninformative for this question.
- Deterministic codemod recipes still dominate when **auditability and scale** matter (JVM migrations, framework upgrades). LLMs *author* and *triage* recipes; they don't replace them.
- Monorepo work has converged on a *build-graph-aware agent + LSP grounding + sandbox verification* stack. Pure-LLM "edit and pray" loses to this stack on every internal metric reported by Sourcegraph, Augment, Moderne, AWS, and Meta.
- The largest documented industry impact is **Amazon Q Java upgrades** (~4500 dev-years) — recipe-bound, agent-driven, not chat-driven. This is the strongest existence proof of the hybrid pattern at scale.

## Selected references

- Yang et al., *SWE-agent: Agent-Computer Interfaces Enable Automated Software Engineering*, NeurIPS 2024.
- Jimenez et al., *SWE-bench*, ICLR 2024; *SWE-bench Verified*, OpenAI 2024.
- Wang et al., *OpenHands: An Open Platform for AI Software Developers as Generalist Agents*, NeurIPS 2024.
- Bytedance, *Multi-SWE-bench*, 2025.
- Stanford/Princeton, *Commit0*, 2025.
- OpenAI, *SWE-Lancer*, 2025.
- AWS, *SWE-PolyBench*, 2025.
- Microsoft Research, *CodePlan: Repository-level Coding using LLMs and Planning*, 2023–24.
- Moderne / OpenRewrite documentation, 2024–25.
- Codemod.com registry + GritQL docs, 2024–25.
- Amazon, *Amazon Q Developer transformation for Java*, re:Invent 2024.
