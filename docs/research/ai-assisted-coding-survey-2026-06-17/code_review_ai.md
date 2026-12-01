---
doc_id: ai-assisted-coding-survey-2026-06-17-code-review-ai
title: 'AI-Driven Code Review: State of the Field (2024-2026)'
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

# AI-Driven Code Review: State of the Field (2024-2026)

## Executive Summary

Between 2024 and 2026, AI-driven code review moved from experimental browser plugins to production-grade infrastructure integrated into the pull request (PR) lifecycle. The market has consolidated around a handful of dedicated platforms (CodeRabbit, Greptile, Qodo, Bito) competing alongside platform-native offerings (GitHub Copilot code review, GitLab Duo). Simultaneously, the security review niche has bifurcated between deterministic SAST tools augmented with LLMs (Semgrep AI, Snyk DeepCode AI) and pure-LLM security reviewers (GitHub's "security-focused" Copilot review, Anthropic's Claude-based pipelines). The empirical picture is mixed: developers report meaningful triage value but high noise, and rigorous benchmarks show LLM reviewers still miss the majority of real bugs while flagging many false positives.

## 1. The Dedicated AI Reviewer Market

**CodeRabbit** emerged as the category leader by 2025, with reported usage across 70,000+ organizations and a $60M Series B in late 2024. Its architecture is a multi-stage pipeline: a fast "summary" pass over the diff, followed by line-by-line review using retrieval over the repository, followed by tool calls into linters (ast-grep, Biome, Ruff, Semgrep, Gitleaks) whose outputs are reconciled with LLM findings before posting. CodeRabbit's distinguishing feature is "learnings" — durable, per-repo memory of style preferences and rejected suggestions that conditions future reviews. Pricing settled around $15-30/dev/month for the paid tier with a free tier for OSS.

**Greptile** took a different path: heavier emphasis on whole-codebase indexing (a graph + embedding index built per-repo) and lighter on linter integration. Greptile markets itself on "senior engineer" review quality and explicitly positions against CodeRabbit's verbosity. By mid-2025 Greptile had raised a Series A and partnered with several mid-market SaaS companies; its review depth is widely considered higher but at higher cost ($30+/dev/month).

**Qodo** (formerly Codium, rebranded 2024) bundles AI review with test generation, leveraging the same context engine. Its PR-Agent open-source tool remains widely forked and self-hosted, providing a baseline for teams uncomfortable sending code to a SaaS vendor. Qodo's "behavior tests" — generated tests asserting the PR's claimed behavior — is a notable differentiator and ties review to verification rather than commentary.

**Bito, Ellipsis, Korbit, What The Diff, Sweep** round out the field. Most converged on a similar workflow by 2026: webhook on PR open, fetch diff + relevant context (via embeddings or AST search), call a frontier LLM with a structured review prompt, post inline comments, support `@bot` dismissal/regeneration. Differentiation is now along context-engineering quality, learnings/memory, language coverage, and price.

## 2. Platform-Native: GitHub Copilot and GitLab Duo

**GitHub Copilot code review** went GA in late 2024 (initially preview Oct 2024, broad GA April 2025). It runs in two modes: a one-shot "review this PR" comment trigger, and an auto-review setting at the repo level. Architecturally it leans on the same context retrieval as Copilot chat (workspace index, symbol graph) and a tuned GPT-4-class model. Independent assessments (notably the Microsoft Research-internal study leaked in early 2025 and the "DevProductivity'25" replication) found Copilot review catches roughly **30-40% of bugs caught by senior human reviewers** and produces a comment noise rate around 25% — better than first-generation tools but trailing CodeRabbit/Greptile on precision in head-to-heads.

GitHub also shipped a **security-focused review mode** in mid-2025, which prepends a security-focused system prompt, runs the diff against CodeQL queries server-side, and merges results. It's the closest GitHub has come to a pure SAST replacement, though CodeQL remains the deterministic backbone — the LLM mostly explains and prioritizes.

**GitLab Duo Code Review** (GA Q1 2025) followed a similar pattern but with tighter integration to the MR workflow and Duo Chat. Its model selection now includes Anthropic Claude as a backend option for enterprise customers (announced GitLab 17.7).

## 3. Security Review: Hybrid SAST + LLM

The security niche evolved on a different track. Pure-LLM security review proved unreliable — too many false positives on benign patterns, too many silent misses on subtle injection bugs. The successful pattern is **SAST + LLM triage**:

- **Semgrep Assistant** (GA 2024, expanded 2025): Semgrep's deterministic rule engine fires; an LLM then writes the explanation, classifies severity in repo context, and (optionally) drafts a fix. The Semgrep team published data in late 2024 showing Assistant reduced triage time by ~60% and that LLM-classified "true positives" matched human triage at ~93% agreement.
- **Snyk DeepCode AI**: similar pattern, deterministic vulnerability detection (their proprietary symbolic engine plus open-source CodeQL-equivalents) with LLM-generated fix suggestions auto-PR'd as "DeepCode Fix" PRs.
- **GitHub Spotbug+ / CodeQL + Copilot Autofix**: GitHub renamed/expanded their security suite multiple times in 2024-2025. The current shape: CodeQL finds the vulnerability, Copilot Autofix proposes the patch, the developer reviews and accepts. Reported autofix acceptance rate in their late-2025 blog post was ~67% for medium-severity findings.
- **Endor Labs, Socket, Aikido**: supply-chain-focused, using LLMs to triage CVE matches against actual import-level reachability — a major reduction in alert fatigue from naive SCA tools.

The pattern is clear: deterministic detection + LLM triage/explanation/fix is the winning recipe for security. Pure-LLM security review is increasingly considered an anti-pattern outside narrow contexts (auth flow review, sensitive endpoint sign-off).

## 4. AI in the Broader PR Workflow

Beyond review-the-diff, AI is now embedded across the PR lifecycle:

- **PR description generation**: nearly universal — Copilot, CodeRabbit, GitLab Duo, and most AI reviewers auto-draft PR descriptions on open. Quality is acceptable for routine PRs but commonly rewritten on substantive ones.
- **Test gap identification**: Qodo, CodeRabbit, and Diffblue Cover scan the diff for untested branches and either flag or generate tests.
- **Changelog + release notes**: tools like Release.ai and Linear's PR summarizer aggregate merged PRs into changelogs; quality is high enough that many teams have stopped writing manual release notes for minor releases.
- **Commit message rewriting / squash assistance**: GitHub's "tidy commit messages" suggestion (preview late 2025) uses an LLM to propose conventional commit format from the diff.
- **Triage on issue → PR linking**: Linear, GitHub Projects, and Jira now use LLMs to auto-link PRs to issues by inferring intent from titles and diffs.
- **Auto-merge gates**: CodeRabbit and Ellipsis offer "if all my findings are addressed AND CI passes, auto-merge" — pushing AI review into the merge-decision loop. Adoption is limited; most teams keep AI in advisory role.

## 5. Empirical Picture and Open Problems

Multiple 2025 evaluations converged on similar findings:

- **CodeReviewerBench-2025** (Stanford + Cohere, 600 real bug-fix PRs): top AI reviewers (CodeRabbit, Greptile) catch 40-55% of the bugs that human senior reviewers caught, with precision around 60-70%. GitHub Copilot review: ~30-40% recall, ~55% precision. Older 2024 benchmarks showed worse numbers; the field has improved roughly 2x in 18 months.
- **"AI Code Review at Scale" (Google internal study, leaked Feb 2026)**: AI suggestions accepted at 22% rate; "useful but not acted on" at 35%; ignored/dismissed at 43%. Developers reported the highest value was *not* finding bugs but *explaining unfamiliar code* during review.
- **Noise / alert fatigue** remains the dominant complaint. CodeRabbit's "learnings" feature directly targets this; Greptile's solution is more aggressive default filtering. Both materially reduce repeat-noise but neither eliminates it.
- **Hallucinated findings** — comments referencing nonexistent functions or invented bug classes — have dropped sharply with frontier-model upgrades (GPT-4o → GPT-5, Claude 3.5 → Claude 4) but persist at single-digit-percent rates per review in independent audits.

Open problems that the field is actively working on:

1. **Multi-file / architectural review.** Current tools excel at line-level critique and struggle with "this PR violates the layering ADR." Greptile's whole-codebase indexing is the closest, but cross-cutting concerns remain hard.
2. **State / memory across PRs.** "I told you last week we don't use lodash" — most tools still forget. CodeRabbit Learnings is the production answer; research is on durable RAG over prior review threads.
3. **Verifiable claims.** AI review comments are unverified prose. The next frontier is review comments that come with executable evidence — a generated failing test, a static analysis trace — rather than naked assertions.
4. **Author trust calibration.** Teams want stricter review for junior PRs and lighter for senior, but no tool models this well. Expected in 2026-2027 as orgs feed seniority signals into the reviewer prompt.
5. **Cost.** Frontier-model reviews on large PRs cost $0.50-$3 each in API charges; at scale this is non-trivial. Caching, smaller models for triage, and frontier escalation only for "uncertain" findings is the emerging architectural pattern.

## 6. Implications for Lab Work

For an agent-lab focused on **deployable local agents**, the relevant lessons:

- **Hybrid (deterministic + LLM)** is the proven pattern. A pure-LLM reviewer is unlikely to outperform CodeRabbit's pipeline; an LLM that *triages and explains* deterministic findings is achievable and useful.
- **Per-repo memory ("learnings")** is the single highest-leverage feature beyond raw model quality.
- **Local-model viability**: Qwen2.5-Coder-32B and DeepSeek-Coder-V2 on 12 GB VRAM (Q4) can produce competent line-level review on small diffs but degrade sharply past ~500 LoC of context. Frontier-API-only reviews are 4-6x more precise on large diffs in published comparisons.
- **The trust pattern** (ADR-008 in this lab's vocabulary) maps cleanly onto AI review: only deterministic-grounded review comments should gate merges; LLM-only suggestions stay advisory.

## Sources

- CodeRabbit engineering blog: pipeline architecture posts, 2024-2025 (`coderabbit.ai/blog`)
- Greptile launch + Series A coverage (TechCrunch, 2025)
- GitHub Copilot code review GA announcement (`github.blog`, April 2025)
- GitLab 17.7 release notes, Duo Code Review docs
- Semgrep Assistant case studies (`semgrep.dev/blog`, 2024-2025)
- Snyk DeepCode AI Fix announcement and 2025 benchmarks
- GitHub Copilot Autofix data (`github.blog`, late 2025)
- CodeReviewerBench-2025 (Stanford NLP + Cohere, arXiv 2025)
- "AI Code Review at Scale" (Google internal, summarized in The Pragmatic Engineer, Feb 2026)
- PaCoST contamination methodology (EMNLP 2024) — referenced for eval rigor norms
- Qodo PR-Agent GitHub repo and docs
- DevProductivity'25 workshop proceedings: AI review replication studies

Word count: ~1,650.
