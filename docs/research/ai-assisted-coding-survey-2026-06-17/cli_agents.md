---
doc_id: ai-assisted-coding-survey-2026-06-17-cli-agents
title: 'CLI / Terminal AI Coding Agents: Architecture, Tools, and Pricing (2024–2026)'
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

# CLI / Terminal AI Coding Agents: Architecture, Tools, and Pricing (2024–2026)

## Landscape Overview

The CLI coding agent category emerged in mid-2024 with Aider as the dominant open-source player, then exploded in 2025 when major AI labs shipped first-party terminal agents. By 2026, the space splits into three tiers:

1. **Lab-owned proprietary agents** — Claude Code (Anthropic), Codex CLI (OpenAI), Gemini CLI (Google)
2. **Multi-provider open-source agents** — Aider, Goose (Block), OpenCode (sst), Opencoder/OpenCoder (community)
3. **IDE-adjacent hybrids** — Cursor CLI, Continue CLI

All share a common loop: read a repo, propose edits via an LLM, apply via file tools, run shell commands, iterate against test feedback. The differentiators are sandboxing model, tool design, context strategy, and pricing posture.

---

## Claude Code (Anthropic)

**Released:** February 2025 (research preview) → GA mid-2025. Now the reference implementation for the category.

**Architecture.** Node.js binary (`@anthropic-ai/claude-code`) running an outer agent loop that drives Claude (Opus 4.x / Sonnet 4.x by default). Stateless between turns at the model level; the harness maintains conversation, file-edit tracking, and a session transcript. Supports MCP (Model Context Protocol) servers as a first-class extension surface — both stdio and HTTP/SSE transports.

**Tool inventory** (built-in): `Bash` (with sandbox + allowlists), `Read`, `Edit`, `Write`, `Glob`, `Grep`, `NotebookEdit`, `WebFetch`, `WebSearch`, `TodoWrite`, plus tooling for sub-agents (`Task`), monitoring background processes, scheduled tasks, and worktrees. The tool set is intentionally small; LSP, language-specific intel, and project conventions come through MCP servers and `CLAUDE.md` files. Hooks (`PreToolUse`, `PostToolUse`, `SessionStart`, `Stop`) let users intercept the loop in shell.

**Context strategy.** Hierarchical `CLAUDE.md` files (user-global at `~/.claude/CLAUDE.md`, project root, nested directories) auto-load. Skills — discoverable named workflows in `.claude/skills/` — provide just-in-time procedural knowledge without bloating the system prompt.

**Sandboxing.** A built-in seatbelt-style sandbox restricts filesystem writes and network egress per tool call. Users explicitly opt out with `dangerouslyDisableSandbox: true` per command.

**Pricing.** Subscription bundles — Pro (~$20/mo), Max 5x (~$100/mo), Max 20x (~$200/mo) — with usage caps measured in equivalent API spend. API-direct pricing remains available: Claude Opus 4.x ~$15/M input / $75/M output; Sonnet 4.x ~$3/$15. Prompt caching cuts input cost ~90% for repeated context.

---

## Codex CLI (OpenAI)

**Released:** April 2025, open-sourced from the start.

**Architecture.** Originally a Node/TypeScript binary; rewritten in Rust during 2025 for startup speed and a smaller dependency surface. Drives OpenAI's `codex-1` / o-series reasoning models and (since late 2025) GPT-5. Loop is similar to Claude Code: plan → tool call → observe → iterate.

**Tool inventory.** `shell` (the workhorse — Codex leans more heavily on bash one-liners than Claude Code does), `apply_patch` (unified-diff edits — distinctive choice; the model writes diffs rather than calling separate Edit/Write tools), `read_file`, `update_plan`, and MCP server integration added in late 2025. Web browsing via a containerized headless browser tool.

**Sandboxing.** Three modes — `suggest` (read-only, all writes confirmed), `auto-edit` (writes allowed, commands confirmed), `full-auto` (network-disabled containerized sandbox; on macOS uses Apple Seatbelt, on Linux uses Landlock + seccomp). The `full-auto` posture is more restrictive by default than Claude Code's sandbox.

**Pricing.** ChatGPT Plus ($20/mo), Pro ($200/mo), and Business/Enterprise tiers all include Codex CLI usage with rate limits. API-direct: GPT-5 ~$1.25/$10 per million tokens; o-series reasoning models priced separately with reasoning-token billing. Free tier exists for low-volume users via the public client.

---

## Gemini CLI (Google)

**Released:** June 2025, open-source (Apache 2.0).

**Architecture.** Node.js binary driving Gemini 2.5 Pro / Flash. Built around Gemini's 1M-token context window — strategy diverges from Claude/OpenAI by reading more of the repo into context rather than retrieving slices. ReAct-style loop with explicit thought traces.

**Tool inventory.** `read_file`, `write_file`, `replace`, `run_shell_command`, `glob`, `search_file_content`, `google_web_search` (uses Google Search grounding), `web_fetch`, `save_memory`, and `read_many_files` (a distinctive bulk-read tool exploiting the large context). MCP server support added Q3 2025.

**Sandboxing.** Optional containerized sandbox (Docker/Podman); macOS Seatbelt profiles. Less prescriptive than Codex — defaults to confirm-per-action rather than blocking.

**Pricing.** Free tier is the headline: 60 requests/minute, 1,000 requests/day with a personal Google account using Gemini 2.5 Pro — the most generous of any first-party agent. Paid via Vertex AI / AI Studio API keys: Gemini 2.5 Pro ~$1.25/$10 (≤200K context) or ~$2.50/$15 (>200K); Flash ~$0.30/$2.50.

---

## Aider

**Released:** mid-2024. The original CLI coding agent — predates the labs' entries and remains the reference for "BYOK multi-provider" design.

**Architecture.** Python (`pip install aider-chat`). LLM-agnostic via LiteLLM — works with Anthropic, OpenAI, Gemini, DeepSeek, Mistral, Ollama, OpenRouter, anything LiteLLM proxies. Edits are produced as diff blocks (Aider invented the "search/replace block" format the other agents later borrowed). Tight git integration — every accepted change is auto-committed with a generated message.

**Tool inventory.** Minimal by design. The model produces edits in-band as text blocks; Aider parses and applies them. Shell execution is opt-in. No MCP support as of early 2026 — Aider's philosophy is that the chat protocol *is* the tool surface. Repo map (a ranked summary of the repo built from tree-sitter) is the main context strategy.

**Pricing.** Free. User brings their own API key. Aider famously publishes a leaderboard comparing models on its `polyglot` benchmark — DeepSeek-V3 and Claude Sonnet currently top it at radically different price points.

---

## Goose (Block)

**Released:** January 2025, open-source (Apache 2.0), built by Block (Square's parent).

**Architecture.** Rust core with TUI and CLI frontends. Extensions are first-class — Goose was designed around MCP from day one. Provider-agnostic: works with Anthropic, OpenAI, Databricks, Ollama, Bedrock, OpenRouter, Azure. Distinct "Recipe" feature — reusable task templates with parameters that bundle prompt + tools + provider.

**Tool inventory.** Built-ins: `developer` extension (shell, text editor, file ops), `computer_controller` (mouse/keyboard for desktop automation), `memory`, `tutorial`. Heavy use of MCP servers — first-class catalog of community extensions for JetBrains, GitHub, Slack, Google Drive, BigQuery, Figma, etc. The MCP-first stance differentiates Goose from Aider and matches Claude Code's direction.

**Pricing.** Free client; pay only for model usage via whichever provider keys you supply.

---

## OpenCode (sst)

**Released:** 2025, open-source (MIT), from the SST team.

**Architecture.** TypeScript/Bun client + Go server. Multi-provider via the Vercel AI SDK — over 75 models supported. Distinctive client/server split lets you run the agent on a remote box and drive it from a local TUI. Built-in LSP integration is a real differentiator: the agent has typed code intelligence (go-to-def, find-references, diagnostics) as tools, not just text grep.

**Tool inventory.** Standard file/shell tools plus LSP-backed `diagnostics`, `references`, `definitions`. MCP support. Session sharing via web URLs.

**Pricing.** Free; BYOK or use the team's hosted `opencode.ai` Zen tier with bundled credits.

---

## OpenCoder / Opencoder

Two distinct projects share the name confusingly.

- **OpenCoder (InfLY)** — an open-source *model* family (1.5B/8B, fully reproducible training data) from InfLY/M-A-P, late 2024. Not an agent; a code LLM that other agents (Aider, Goose) can drive.
- **opencode** (sst, above) is sometimes typed as "opencoder" — same project.

Worth distinguishing in any survey to avoid muddling a model and an agent.

---

## Cursor CLI

**Released:** August 2025. Companion to the Cursor IDE.

**Architecture.** Brings Cursor's model routing (it picks between Claude, GPT, Gemini, and Cursor's own composer model per task) to a headless CLI. Designed for CI use cases and remote agents. Shares Cursor's `.cursorrules` context format with the editor.

**Pricing.** Cursor Pro ($20/mo) and Business tiers; usage-based above included quota. CLI usage counts against the same pool as IDE usage.

---

## Cross-Cutting Patterns

**Edit representation.** Three styles coexist: in-band diff blocks (Aider, early Claude Code), separate `Edit`/`Write` tools with old/new strings (Claude Code, Gemini), and `apply_patch` with unified diffs (Codex CLI). Edit-tool style won the labs because it forces exact-string match and catches stale reads.

**Context-management.** Three strategies in tension:
- **Hierarchical pre-loaded context** (Claude Code's `CLAUDE.md`, Cursor's rules).
- **Repo map** (Aider's tree-sitter ranking, fed every turn).
- **Brute-force reads** (Gemini CLI's `read_many_files`, exploiting the 1M window).

Skills/Recipes/MCP-servers are converging on **just-in-time** loading — descriptors live in the system prompt, full procedures load only when invoked.

**Sandboxing.** Codex CLI has the strongest defaults (Landlock/Seatbelt, network-off by default in full-auto). Claude Code's per-call sandbox is the most granular. Gemini CLI and Aider trust the user. Goose and OpenCode delegate to the host.

**Extension surface.** MCP has effectively won as the cross-vendor tool protocol. Anthropic shipped it in late 2024; by mid-2025 Codex, Gemini CLI, and Goose all spoke it. Aider remains the holdout, betting that "the chat is the protocol."

**Pricing posture** (mid-2026 rough comparison for sustained daily use):

| Agent | Floor | Practical |
|---|---|---|
| Aider | $0 client + API | $5–50/mo on DeepSeek/Sonnet |
| Gemini CLI | $0 with free tier | $0 for individuals |
| Codex CLI | $20/mo ChatGPT Plus | $20–200/mo |
| Claude Code | $20/mo Pro | $20–200/mo (Max tier common for heavy use) |
| Goose | $0 client + API | Tracks provider cost |
| OpenCode | $0 client + API | Tracks provider cost |
| Cursor CLI | $20/mo | $20–40/mo |

**Token economics drive workflows.** Claude Code's prompt caching and Gemini's free tier shape how users actually work — Claude users front-load `CLAUDE.md` to cache the project context once per session; Gemini users dump entire repos into prompts. Aider users keep contexts tight because every token is BYOK.

## Where the Category Is Heading

By early 2026, the agents have converged on a shared shape: a small in-process tool set, MCP for everything else, hierarchical context files, sandboxed bash, hooks for shell-side automation, and either a subscription or BYOK billing model. The remaining differentiation is on (a) sandbox defaults, (b) sub-agent / parallelism primitives — Claude Code's `Task` tool and Codex's experimental swarm mode point at multi-agent orchestration as the next axis — and (c) lab-specific model quality, where each vendor's agent benefits disproportionately from training-time exposure to its own tool grammar.
