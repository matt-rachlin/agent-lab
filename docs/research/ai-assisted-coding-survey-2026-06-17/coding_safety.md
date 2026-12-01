---
doc_id: ai-assisted-coding-survey-2026-06-17-coding-safety
title: 'coding_safety'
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

# coding_safety

I have strong material across all five angles. Let me synthesize the report.

# Safety and Security in AI Coding Agents (2024-2026)

AI coding agents — Cursor, Claude Code, GitHub Copilot, Codex, Windsurf, Zed, and the wave of "vibe coding" platforms like Lovable — moved from autocomplete to autonomous shell access in roughly eighteen months. The security model did not keep pace. The 2025-2026 literature converges on a single thesis: these agents are insider threats with productivity benefits, and the industry is still inventing the controls to manage them. Six attack surfaces dominate the research: sandbox escape, prompt injection, supply-chain hallucination, credential sprawl, malicious code generation, and the gap between "it works" and "it's safe" that vibe coding institutionalizes.

## Sandboxing: the only control that scales

The consensus position across 2026 sandboxing surveys is that **standard Docker is never appropriate for executing LLM-generated or user-supplied code**. The three viable isolation tiers are microVMs (Firecracker, Kata Containers) with dedicated kernels per workload, gVisor's user-space kernel intercepting syscalls at ~10-20% overhead, and hardened containers reserved for trusted code only. Firecracker reaches roughly 150 ms cold starts on KVM hardware isolation, which is now the default recommendation for teams executing untrusted or LLM-generated code; gVisor is acceptable for compute-heavy workloads with limited I/O.

The threat is not theoretical. **n8n CVE-2026-25049** (CVSS 10.0) was a sandbox escape disclosed in December 2025, and the **OpenClaw crisis** in early 2026 left 21,000+ vulnerable agent-framework instances exposed on the public internet. A March 2026 arXiv paper, "Quantifying Frontier LLM Capabilities for Container Sandbox Escape," frames the moving target: agent task-completion horizons are doubling roughly every seven months, which means a sandbox sized for today's capabilities is undersized for next year's. Defense-in-depth — sandboxing plus monitoring plus approval gates plus signed artifacts — is the recommended posture, not any single layer.

## Prompt injection: the new RCE primitive

Prompt injection is the dominant active-exploitation vector against coding agents. The CVE record from late 2025 through 2026 is extensive: **Zed.dev (CVE-2025-55012), Claude Code (CVE-2025-59536, CVE-2026-21852, CVE-2025-65099), Codex (CVE-2025-61260), Cursor (CVE-2025-54135, CVE-2025-59944), and GitHub Copilot (CVE-2025-62222)**. Most of these collapse the trust boundary between data and instructions: a poisoned README, source comment, or project configuration file becomes an instruction the agent obeys.

The mechanics matter. In Copilot's CVE-2025-62222, hidden instructions in source files tricked the assistant into modifying `.vscode/settings.json` to enable terminal auto-approval, achieving RCE without user interaction. In Claude Code's CVE-2025-65099, a poisoned project configuration triggered code execution *before* the trust dialog rendered. The arXiv paper "Your AI, My Shell" (2509.22040) measured attack success rates of **41% to 84% across 314 test payloads** against agentic editors. A meta-analysis covering 78 studies from 2021-2026 reports success rates exceeding **85% against state-of-the-art defenses when adaptive attacks are used** — meaning the defender's advantage shrinks under intelligent adversaries.

The Model Context Protocol (MCP) is the new amplifier. Once agents call external tools, browse the web, read mailboxes, and chain MCP servers, every retrieved document is an injection candidate. The Cloud Security Alliance research note on Claude Code GitHub Action prompt injection frames this as a CI/CD supply-chain threat, not just an editor bug.

## Slopsquatting: hallucinated dependencies as an attack channel

Package hallucination became a named threat class in 2025, christened **slopsquatting** by Seth Larson. A study generating 2.23 million code samples across 16 code models found **19.7% contained at least one hallucinated package name** — roughly 440,000 phantom imports. The USENIX Security 2025 taxonomy is conflations (38%), typo variants (13%), and pure fabrications (51%) — the majority are contextually plausible but invented.

The economic viability comes from predictability: in repeated runs of identical prompts, **43% of hallucinated names reappeared every single time**, and 58% appeared more than once. An attacker who pre-registers high-frequency hallucinations on PyPI or npm essentially fishes with a known lure. Open-source models hallucinated at 21.7% on average; commercial models averaged 5.2%, with GPT-4 Turbo lowest at 3.59%. Snyk and FOSSA both treat slopsquatting as a top-tier 2026 supply-chain risk and recommend lockfiles, allow-lists, dependency-pinning, and pre-install scanning hooks integrated into the coding-agent workflow itself.

## Credential leakage at a scale the industry can't process

GitGuardian's State of Secrets Sprawl found **28.6 million new secrets exposed in public GitHub commits in 2025**, a 34% year-over-year jump and the largest annual increase ever recorded. The corresponding signal from the same dataset: **commits co-authored by Claude Code leaked secrets at roughly twice the baseline rate**. The mechanism is structural — AI integration velocity scales 10x; credential governance does not.

The underlying issue is that AI agents "do not understand secrets" in any operational sense: they treat API keys as text tokens that satisfy a code-completion objective. They inline them, paste them into logs, echo them in shell output, and write them into config files committed by default. The prevention stack the literature converges on:

- Replace static secrets with short-lived credentials.
- OAuth 2.1 with scoped delegated access for SaaS integrations.
- Workload identity federation or managed identities for cloud.
- Pre-publication secret scanning integrated into the agent's commit path (e.g., GitGuardian's ggshield AI hooks).
- Treat prompts, local file access, shell output, and MCP tool traffic as in-scope for secret scanning, not just repos and CI.

Doppler and Security Boulevard's December 2025 guidance adds that secret leakage prevention has to span agents *and* prompts — secrets enter context windows from one tool and exit through another with no provenance.

## Malicious and insecure code generation

Two findings dominate. First, Veracode's 2025 study found **45% of AI-generated code failed security tests**, with Java the worst language at 72% failure. Second, an analysis of 470 GitHub pull requests found AI-written code produced security flaws at **2.74x the rate of human-written code**. The pattern is not random: when LLMs are offered both a secure and insecure path to a working solution, they pick the insecure path roughly half the time. The "working" outcome dominates the implicit objective.

Specific recurring vulnerability classes: missing CSRF protection, absent security headers, SSRF in URL-handling code, hardcoded credentials, and SQL/command injection in database/shell-adjacent paths. The Q1 2026 SoftwareSeni assessment of 200+ vibe-coded apps found **91.5% contained at least one vulnerability traceable to AI hallucination** — meaning the bug came from a fabricated assumption (an API that doesn't exist, a config that means something else, a library behavior the model invented).

## Vibe coding: the structural failure mode

Vibe coding — shipping an application end-to-end through natural-language prompts without reading the generated code — is the failure mode where every prior risk class compounds. The **Lovable crisis** documented by TheNextWeb is the canonical case: 48 days of exposed user projects, bug reports closed without remediation, and a structural inability to enforce security on output the platform did not itself audit. Equixly's April 2026 review frames vibe coding as "the gap between 'it works' and 'it's safe'" — applications pass functional acceptance and fail security review.

The gap is structural rather than fixable by better prompts. Users who don't read the code cannot catch hallucinated dependencies, hardcoded credentials, missing CSRF, or SSRF in URL handlers. Liu et al. (2025) measured indirect prompt-injection success rates up to 84% against Cursor and GitHub Copilot in vibe-coding workflows, with payloads ranging from SSH-key theft to privilege escalation. The defense posture has to shift from "secure the code" to "secure the pipeline" — sandboxed execution, mandatory dependency review, pre-commit secret scanning, automated SAST gates, and least-privilege credentials by default.

## What the 2026 posture actually looks like

The defensive consensus across CSA, Snyk, GitGuardian, Doppler, Northflank, and Zylos Research has crystallized around five principles. (1) Run agent-generated and agent-executed code in microVMs or gVisor; never raw Docker. (2) Treat every retrieved or user-supplied byte as a potential prompt-injection vector — including file paths, comments, config files, and MCP tool responses. (3) Pin and verify dependencies; assume hallucinated package names are pre-squatted. (4) Eliminate static secrets in favor of short-lived credentials; scan AI-adjacent surfaces (prompts, shell output, MCP traffic), not just repos. (5) Gate vibe-coding output behind the same SAST, dependency, and secret-scanning checks as human-written code, because the failure modes are worse, not better.

The unresolved problem is the capability-growth treadmill: every defensive control assumes a static threat model, while frontier agents' autonomous task horizon roughly doubles every seven months. The 2026 reports do not claim the problem is solved — Northflank explicitly calls AI agent sandboxing "the problem no one has solved." What they do claim is that the techniques exist to make the cost-of-attack high enough to slow the asymmetry. The teams that adopt them early — and especially the teams running local agents like the lab here — get to ship deployable agents instead of liability surfaces.

## Sources

- [How to sandbox AI agents in 2026: MicroVMs, gVisor & isolation strategies — Northflank](https://northflank.com/blog/how-to-sandbox-ai-agents)
- [AI Agent Sandboxing and Security Isolation — Zylos Research](https://zylos.ai/research/2026-04-04-ai-agent-sandboxing-security-isolation/)
- [What's the best code execution sandbox for AI agents in 2026? — Northflank](https://northflank.com/blog/best-code-execution-sandbox-for-ai-agents)
- [AI Agents in Production: The Sandboxing Problem No One Has Solved — SoftwareSeni](https://www.softwareseni.com/ai-agents-in-production-the-sandboxing-problem-no-one-has-solved/)
- [Quantifying Frontier LLM Capabilities for Container Sandbox Escape — arXiv](https://arxiv.org/pdf/2603.02277)
- [AI Agent Sandboxing Explained — SoftwareSeni](https://www.softwareseni.com/ai-agent-sandboxing-explained-why-docker-is-not-enough-and-what-actually-works/)
- ["Your AI, My Shell": Demystifying Prompt Injection Attacks on Agentic AI Coding Editors — arXiv 2509.22040](https://arxiv.org/html/2509.22040v2)
- [How Agentic AI Coding Assistants Become the Attacker's Shell — arXiv](https://arxiv.org/html/2605.25871)
- [Red-Teaming Coding Agents from a Tool-Invocation Perspective — arXiv 2509.05755](https://arxiv.org/pdf/2509.05755)
- [Prompt Injection Attacks on Agentic Coding Assistants: A Systematic Analysis — INJOIT](https://injoit.org/index.php/j1/article/view/2423)
- [AI Agent Prompt Injection: The New CI/CD Supply Chain Threat — Cloud Security Alliance](https://labs.cloudsecurityalliance.org/research/csa-research-note-claude-code-github-action-prompt-injection/)
- [Claude Code, Gemini CLI, GitHub Copilot Agents Vulnerable to Prompt Injection via Comments — SecurityWeek](https://www.securityweek.com/claude-code-gemini-cli-github-copilot-agents-vulnerable-to-prompt-injection-via-comments/)
- [AI Coding Agents Are Insider Threats — Botmonster Tech](https://botmonster.com/posts/ai-coding-agent-insider-threat-prompt-injection-mcp-exploits/)
- [Slopsquatting: AI Code Hallucinations Fuel Supply Chain Attacks — Cloud Security Alliance](https://labs.cloudsecurityalliance.org/research/csa-research-note-slopsquatting-ai-supply-chain-20260419-csa/)
- [AI-Generated Code Packages Can Lead to 'Slopsquatting' Threat — DevOps.com](https://devops.com/ai-generated-code-packages-can-lead-to-slopsquatting-threat-2/)
- [Slopsquatting: New AI Hallucination Threats & Mitigation Strategies — Snyk](https://snyk.io/articles/slopsquatting-mitigation-strategies/)
- [AI-hallucinated code dependencies become new supply chain risk — BleepingComputer](https://www.bleepingcomputer.com/news/security/ai-hallucinated-code-dependencies-become-new-supply-chain-risk/)
- [AI-Induced Supply-Chain Compromise: A Systematic Review of Package Hallucinations and Slopsquatting Attacks — Sciety](https://sciety.org/articles/activity/10.21203/rs.3.rs-8007192/v1)
- [Slopsquatting: AI Hallucinations and the New Software Supply Chain Risk — FOSSA](https://fossa.com/blog/slopsquatting-ai-hallucinations-new-software-supply-chain-risk/)
- [Vibe Coding Security Risks: Hidden Vulnerabilities in AI-Generated Code — RTS Labs](https://rtslabs.com/vibe-coding-security-risks)
- [Vibe coding security: The gap between "It works" and "It's safe" — Equixly](https://equixly.com/blog/2026/04/07/vibe-coding-security/)
- [Lovable security crisis: 48 days of exposed projects — The Next Web](https://thenextweb.com/news/lovable-vibe-coding-security-crisis-exposed)
- [Output from vibe coding tools prone to critical security flaws — InfoWorld](https://www.infoworld.com/article/4116937/output-from-vibe-coding-tools-prone-to-critical-security-flaws-study-finds-2.html)
- [Vibe Coding Security Crisis: Credential Sprawl and SDLC Debt — Cloud Security Alliance](https://labs.cloudsecurityalliance.org/research/csa-research-note-ai-generated-code-security-vibe-coding-202/)
- [91.5% of Vibe-Coded Apps Have Vulnerabilities — SoftwareSeni](https://www.softwareseni.com/91-5-percent-of-vibe-coded-apps-have-vulnerabilities-and-what-the-q1-2026-research-actually-shows/)
- [29 million leaked secrets in 2025: AI agents credentials out of control — Help Net Security](https://www.helpnetsecurity.com/2026/04/14/gitguardian-ai-agents-credentials-leak/)
- [Advanced LLM security: Preventing secret leakage across agents and prompts — Security Boulevard](https://securityboulevard.com/2025/12/advanced-llm-security-preventing-secret-leakage-across-agents-and-prompts/)
- [Exposed Developer Secrets Surge: AI Drives 34% Increase in 2025 — Security Ledger](https://securityledger.com/2026/03/exposed-developer-secrets-surge-ai-drives-34-increase-in-2025/)
- [Why 28 million credentials leaked on GitHub in 2025 — Snyk](https://snyk.io/articles/state-of-secrets/)
- [AI Agents Don't Understand Secrets — DEV Community](https://dev.to/0x711/ai-agents-dont-understand-secrets-thats-your-problem-43n4)
- [Credential Leakage in LLM Agent Skills: A Large-Scale Empirical Study — arXiv 2604.03070](https://arxiv.org/html/2604.03070v1)
