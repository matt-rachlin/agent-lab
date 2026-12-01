---
doc_id: ai-assisted-coding-survey-2026-06-17-when-ai-coding
title: 'when_ai_coding'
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

# when_ai_coding

I have enough material. Let me synthesize.

# A Decision Framework for AI-Assisted Coding: Autocomplete, Chat, Agent, Autonomous

The AI coding tool stack has bifurcated faster than the discourse around it. "Use AI for coding" once meant tab-completing a line; today it spans four qualitatively different interaction modes with different failure surfaces, different evidence bases, and different tasks they fit. The empirical record from 2024-2026 is now strong enough — and contradictory enough — to support an actual decision framework instead of vibes.

## The four modes, defined by what the human gives up

The cleanest taxonomy [comes from Swarmia](https://www.swarmia.com/blog/five-levels-ai-agent-autonomy/) and is echoed in the [MindStudio "agentic levels" framing](https://www.mindstudio.ai/blog/agentic-coding-levels-explained): the modes differ not by model capability but by **how much loop the human is in**.

- **Autocomplete** (Copilot's inline suggestions, Cursor Tab). The model predicts the next token-to-block under the cursor. The human types, reviews, accepts/rejects per-suggestion. No multi-file edits, no shell, no plan. Latency budget: < 200ms.
- **Chat** (Copilot Chat, Cursor's chat pane, Claude in a side panel). The human asks; the model proposes a diff or explanation; the human applies. Multi-turn, but each turn is human-gated. Good for "explain this," "refactor this function," "write a test for X."
- **Agent** (Cursor Composer/Agent mode, Claude Code, Aider). The model plans, edits multiple files, runs shell commands, reads test output, and iterates — but inside a session the human is watching, can interrupt, and reviews the diff before commit. The [working definition](https://www.mindstudio.ai/blog/what-are-ai-coding-agents): "if the tool can run a command in your shell or edit more than one file without your line-by-line approval, it is an agent."
- **Autonomous** (Devin, async background agents, Codex cloud runs). The model is handed a ticket and returns a PR hours later. No supervision during the loop. The human reviews only the final artifact.

Each step up trades human-loop bandwidth for autonomy bandwidth. That trade is not monotonically good.

## What the evidence actually says

### Copilot-era studies (2023-2024): big wins, but narrow tasks

The [GitHub/MIT controlled trial](https://arxiv.org/abs/2302.06590) had developers implement an HTTP server in JavaScript with vs. without Copilot. The treated group finished **55.8% faster** (95% CI: 21-89%). [Follow-up field experiments](https://mit-genai.pubpub.org/pub/v5iixksv) across ~4,867 developers at Microsoft, Accenture, and a Fortune 100 firm showed a **26% increase in completed tasks**, with the largest gains for less experienced developers. The [ANZ Bank trial](https://github.blog/news-insights/research/research-quantifying-github-copilots-impact-on-developer-productivity-and-happiness/) showed 42% faster completion.

These are real numbers, but read the tasks: greenfield HTTP servers, scoped tickets, junior-skewed populations. The Copilot studies measure **autocomplete + light chat on small, self-contained tasks** — and that's exactly where the gains were.

### METR (July 2025): the inverse result that broke the narrative

The [METR randomized controlled trial](https://arxiv.org/pdf/2507.09089) inverted assumptions. 16 experienced open-source developers, each with 5+ years on their assigned project, were timed on real issues in their own codebases with and without Cursor Pro + Claude 3.5 Sonnet. Before: developers predicted **24% speedup**. After: they reported feeling **20% faster**. The data: **19% slower**.

The mechanism, [per METR's analysis](https://newsletter.getdx.com/p/metr-study-on-how-ai-affects-developer-productivity) and [Becker's interview](https://www.infoworld.com/article/4020931/ai-coding-tools-can-slow-down-seasoned-developers-by-19.html):
- High repo familiarity → the human already knows the answer, and review-of-AI-output is slower than just-write-it.
- Large repos (1M+ LOC) exceed what the model can hold in context — suggestions were "directionally correct but not exactly what's needed."
- Acceptance rate was only **44%** of generated fragments; the other 56% was pure overhead.
- Critically: developers kept using Cursor anyway because [it felt easier](https://odsc.medium.com/new-study-finds-ai-tools-slow-experienced-developers-in-familiar-codebases-d92695f23665) — "editing an essay vs. staring at a blank page."

METR was explicit that **the slowdown should not be generalized** to junior engineers or unfamiliar codebases. The two literatures aren't contradictory; they're measuring different points in the same function.

### Autonomous agents (2024-2026): SWE-bench is not the deployment story

[Cognition's Devin reported 13.86% resolution on SWE-bench Lite](https://skywork.ai/blog/devin-cognition-ai-faq-autonomous-ai-software-engineer/) at launch; frontier agents have since pushed SWE-bench Verified past 70%. But [the production reality](https://www.sitepoint.com/devin-ai-engineers-production-realities/) is harsher: Devin "struggles with ambiguous specs, large unindexed codebases, or multi-service changes without strong guidance." Cognition's own deployment guidance is to **size tasks like a junior engineer**: testable in hours, with explicit context and done criteria. [SWE-Bench Pro](https://arxiv.org/pdf/2509.16941) (Sept 2025) added enterprise-grade issues and showed a steep drop from Verified-tier numbers — the gap between benchmark and production is the autonomous-agent gap.

The dominant failure mode: silent infinite loops, where an unsupervised agent re-runs the same failing test or re-reads the same file and there is nobody to interrupt.

## The decision framework

Three axes determine which mode fits a task. Walk them in order.

### Axis 1: Task structure

| Task shape | Best mode |
|---|---|
| Boilerplate, repetitive patterns, mechanical edits | **Autocomplete** |
| "Explain this," "write a test for X," scoped refactor | **Chat** |
| Multi-file change with a clear spec and a fast test loop | **Agent** |
| Scoped ticket with strong CI, you'll do something else for an hour | **Autonomous** |
| Novel architecture, ambiguous spec, cross-service design | **None — think first** |

The autonomous tier is the most overpromised. Use it when the **specification is tighter than your attention** — i.e. you can write the acceptance test but don't want to babysit the implementation. Don't use it when you'd struggle to write that acceptance test yourself; the agent will struggle more.

### Axis 2: Codebase familiarity (the METR axis)

This is the axis the Copilot studies missed and METR isolated.

- **Unfamiliar code, learning a new framework, onboarding**: autocomplete + chat win hard. The Copilot HTTP-server result (55.8% faster) lives here. Use agents to explore — "find where authentication is wired up" — because reading-with-a-guide beats reading-alone.
- **Familiar code, ≤100k LOC**: agent mode is reasonable; the model can hold enough context to be useful.
- **Familiar code, 1M+ LOC**: the METR result applies. Suggestions become "directionally correct" noise. Demote AI to chat-for-rubber-ducking and autocomplete-for-typing-speed. Don't let an agent edit; the review overhead exceeds the write savings.

### Axis 3: Cost of being wrong

| Domain | Implication |
|---|---|
| Throwaway script, exploration, sketch | Autonomous is fine; cost of a bad PR is ~0 |
| Production code with strong CI | Agent works; CI catches the regressions agents reliably introduce |
| Production code with weak CI | Demote to chat; you are the CI |
| Security-sensitive, financial, irreversible | Autocomplete only, or nothing — the [44% acceptance rate from METR](https://arxiv.org/pdf/2507.09089) implies a 56% wrongness tax you can't afford |
| Research / ML experiments where correctness is subtle | Chat for scaffolding, never agent for the science |

### A pragmatic default ladder

For most working developers in 2026:

1. **Default to autocomplete-on, agent-off.** It's the highest signal-to-noise mode and the one with the cleanest empirical wins.
2. **Reach for chat** when you'd otherwise open a browser tab. Faster than docs for "how do I X in library Y."
3. **Escalate to agent** for well-defined multi-file work *with a fast test loop you trust*. Without the test loop, agent mode is just faster ways to break things.
4. **Use autonomous only for ticket-shaped work** where you can write the acceptance test in <10 minutes and you have something else to do for the next hour. Treat the output as a junior PR — review fully, don't merge on green-CI alone.
5. **Turn it all off** for design, novel architecture, and code you'll have to maintain for years in a codebase you already know cold. The [METR finding](https://newsletter.getdx.com/p/metr-study-on-how-ai-affects-developer-productivity) is sharpest here.

## The perception trap

The most actionable finding in the literature isn't about productivity — it's about *measurement*. METR's developers were off by **39 percentage points** on their own speed (predicted +24%, actual −19%). [The Let's Data Science writeup](https://letsdatascience.com/blog/developers-thought-ai-made-them-faster-the-data-said-otherwise) frames this correctly: AI makes coding *feel* faster (less blank-page friction, lower activation energy) while sometimes making it slower in wall-clock. If you're choosing your workflow by feel, you'll over-deploy AI into exactly the situations it hurts you.

The only defense is occasional measurement. Pick a representative task, time yourself with and without AI assistance on a comparable analog, and update your defaults. The Copilot trials and METR can't tell you what works for *your* repo; they can only tell you that the answer is not the same in every repo.

## Closing posture

The 2024-2026 evidence converges on a single uncomfortable picture: **AI coding tools deliver large, real gains for unfamiliar work and scoped tasks, and impose hidden costs on experienced developers in mature codebases — and the developers experiencing those costs cannot feel them**. The four-mode framework is the operational response: don't pick a tool, pick a *level of autonomy* per task, and let the task's structure, your familiarity with the code, and the cost of being wrong determine which level fits.

Sources:
- [METR: Measuring the Impact of Early-2025 AI on Experienced Open-Source Developer Productivity (arXiv 2507.09089)](https://arxiv.org/pdf/2507.09089)
- [DX Newsletter: METR's study on how AI affects developer productivity](https://newsletter.getdx.com/p/metr-study-on-how-ai-affects-developer-productivity)
- [InfoWorld: AI coding tools can slow down seasoned developers by 19%](https://www.infoworld.com/article/4020931/ai-coding-tools-can-slow-down-seasoned-developers-by-19.html)
- [ODSC: New Study Finds AI Tools Slow Experienced Developers in Familiar Codebases](https://odsc.medium.com/new-study-finds-ai-tools-slow-experienced-developers-in-familiar-codebases-d92695f23665)
- [Let's Data Science: AI Coding Tools Made Developers 19% Slower](https://letsdatascience.com/blog/developers-thought-ai-made-them-faster-the-data-said-otherwise)
- [GitHub/MIT: The Impact of AI on Developer Productivity: Evidence from GitHub Copilot (arXiv 2302.06590)](https://arxiv.org/abs/2302.06590)
- [MIT GenAI: The Productivity Effects of Generative AI — Field Experiment with GitHub Copilot](https://mit-genai.pubpub.org/pub/v5iixksv)
- [GitHub Blog: Quantifying GitHub Copilot's impact on developer productivity and happiness](https://github.blog/news-insights/research/research-quantifying-github-copilots-impact-on-developer-productivity-and-happiness/)
- [Swarmia: Five levels of AI coding agent autonomy](https://www.swarmia.com/blog/five-levels-ai-agent-autonomy/)
- [MindStudio: What Is an AI Coding Agent? How They Work and When to Use Them](https://www.mindstudio.ai/blog/what-are-ai-coding-agents)
- [MindStudio: Agentic Coding Levels Explained — From Autocomplete to the Dark Factory](https://www.mindstudio.ai/blog/agentic-coding-levels-explained)
- [SitePoint: Devin Aftermath — AI Engineers in Production](https://www.sitepoint.com/devin-ai-engineers-production-realities/)
- [Skywork: Devin by Cognition AI FAQ — Autonomous AI Software Engineer Explained](https://skywork.ai/blog/devin-cognition-ai-faq-autonomous-ai-software-engineer/)
- [SWE-Bench Pro: Can AI Agents Solve Long-Horizon Software Engineering Tasks (arXiv 2509.16941)](https://arxiv.org/pdf/2509.16941)
