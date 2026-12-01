---
doc_id: core-agent-capabilities-survey-2026-06-17-action-computer-use
title: 'Computer Use and GUI Agents: State of the Art, 2024–2026'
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

# Computer Use and GUI Agents: State of the Art, 2024–2026

## Executive summary

Between October 2024 and mid-2026, "computer use" agents — systems that perceive a screen, then act through mouse, keyboard, and shell to drive arbitrary software — moved from research demos to a contested commercial category. Anthropic shipped the first frontier-lab computer-use API in October 2024; OpenAI followed with Operator in January 2026; Google, ByteDance, and a wave of open-source projects converged on the same playbook. Headline benchmark numbers on OSWorld climbed from ~14% (Claude 3.5 Sonnet, Oct 2024) to the 40–60% range by mid-2026, against a human ceiling around 72%. Browser-only agents on WebVoyager passed 90% on the easier slice but remain brittle on long-horizon, login-gated, and visually dense tasks. The field's open questions are no longer "can the model click the right button" but reliability under distribution shift, prompt-injection defenses, latency/cost per successful trajectory, and whether vision-only or accessibility-tree-grounded approaches win.

## The 2024 inflection: Anthropic Computer Use

Anthropic introduced **Computer Use** as a public beta in Claude 3.5 Sonnet (new) on October 22, 2024. The API exposes three tools — `computer_20241022` (screenshot + mouse/keyboard), `text_editor_20241022`, `bash_20241022` — and the model emits tool calls in a loop until the task is complete. The reference implementation runs Claude inside a Docker container with a virtual display and noVNC viewer; the model sees screenshots at ~1024×768 and outputs pixel coordinates.

Anthropic published initial results on **OSWorld** (a 369-task benchmark across Ubuntu apps spanning office, IDE, browser, and multi-app workflows) of 14.9% screenshot-only and 22% with extra steps — versus ~72% for humans and ~7% for the prior best. On a shorter screenshot-only variant they reported 14.9%, beating the next-best system at 7.7%. The model was acknowledged as slow, error-prone on scrolling and dragging, and vulnerable to prompt injection from page content. The system card flagged the agent's potential to be redirected by adversarial text on web pages — a recurring theme in the category.

In Claude 3.5 Sonnet (Oct 2024) → Claude 3.7 Sonnet (Feb 2025) → Claude 4 / 4.1 → Claude Opus 4.5 (late 2025), Anthropic iterated the `computer_*` tool versions (`20241022` → `20250124` → `20250429`), adding higher-resolution support, finer click primitives (triple-click, hold modifiers), and improved instruction-following inside long tool-use loops. By the Claude 4 family, internal evals reported OSWorld in the high-30s to mid-40s depending on harness; the model also showed measurably better recovery from misclicks — re-screenshotting and adjusting rather than repeating a failed action.

The Computer Use SDK reference container became the default starting point for third-party agent builds and the de facto benchmark harness for competing labs.

## OpenAI Operator and the CUA model

OpenAI announced **Operator** on January 23, 2026, as a research preview for ChatGPT Pro subscribers in the US, exposed at operator.chatgpt.com. Operator runs a dedicated remote browser; the user delegates a task ("book a table for four at 7pm Saturday", "fill this form from this spreadsheet") and watches the agent operate the page. Under the hood it is powered by **CUA (Computer-Using Agent)**, a GPT-4o-derived multimodal model fine-tuned with reinforcement learning on browser and OS trajectories.

OpenAI reported CUA results of **38.1% on OSWorld**, **58.1% on WebArena**, and **87% on WebVoyager** — placing it ahead of Claude 3.5 Sonnet on OS-level tasks at the time of release and roughly on par with the best browser-only systems. The Operator product layer adds takeover mode (user grabs the mouse to handle CAPTCHAs, logins, payment confirmation), proactive pause-and-ask behavior for sensitive actions, and a "watch mode" that requires confirmation for purchases and emails.

OpenAI also shipped the **Responses API** with `computer-use-preview` as a model option, exposing the underlying CUA to developers in early 2026. The API takes a screenshot input and emits structured `computer_call` actions (click, type, scroll, keypress, drag, screenshot). The pricing and rate limits flagged it as an "early preview" — the company explicitly told developers not to put it on the critical path of production workflows yet.

Operator's safety posture is more interventionist than Anthropic's by default: it pauses for confirmation on logins, never stores card details, and refuses categories outright (financial transactions above thresholds, gambling, certain forms of automated outreach).

## Browser-Use and the open-source surge

**Browser-Use** (browser-use/browser-use on GitHub) emerged in late 2024 as the dominant open-source browser-agent framework, crossing 30k+ stars by mid-2025. The architecture is distinct from pixel-based computer use: it builds a DOM-derived "interactive element tree" with index numbers overlaid on each clickable region, then feeds that structured representation plus a screenshot to an LLM. The model emits high-level actions (`click_element_by_index: 14`, `input_text: "..."`, `extract_content: ...`) rather than pixel coordinates.

This hybrid (vision + structured grounding) is meaningfully more reliable than pure screenshot-coordinate approaches on the open web. Browser-Use reported **89% on WebVoyager** with GPT-4o, and the framework became the default substrate for a wave of vertical agents (form-fillers, scrapers, QA bots). It supports any LLM via LangChain bindings — GPT-4o, Claude, Gemini, DeepSeek, local models via Ollama.

Adjacent open-source projects in the same window: **OpenInterpreter** (local LLM + OS shell, less GUI-focused), **Skyvern** (vision + DOM browser agent, YC-backed), **Self-Operating-Computer** (HyperWriteAI, original screenshot-coordinate demo from 2023 that predated Anthropic by a year), **Agent-S** (Simular, scored 20.6% on OSWorld in late 2024 then iterated to **Agent-S2** at ~34% by mid-2025).

ByteDance released **UI-TARS** in January 2025 — a 7B/72B open-weights model trained end-to-end on GUI screenshots with native action outputs. UI-TARS-72B reported 24.6% on OSWorld and 46.6% on AndroidWorld, notable because it required no separate planner/grounder pipeline. UI-TARS-1.5 in mid-2025 pushed OSWorld to ~42% and was widely adopted as the open-weights baseline.

## Benchmarks: what the numbers mean

Four benchmarks dominate the conversation, each measuring something different:

- **OSWorld** (Xie et al., NeurIPS 2024) — 369 tasks across real Ubuntu apps (LibreOffice, GIMP, VS Code, Thunderbird, Files, Chrome, terminal). Tasks have programmatic completion checks. Human success ~72.4%. Trajectory length: dozens to hundreds of steps. This is the hardest of the four and the field-standard for "OS-level" agents.

- **WebArena** (Zhou et al., 2024) — 812 tasks across self-hosted Reddit/GitLab/Shopping/CMS/Maps replicas. Static, reproducible. Original GPT-4 baseline: 14%. CUA (Operator) 58.1%. Human ~78%.

- **VisualWebArena** — WebArena variant with image-heavy tasks (classifieds, shopping with photos). Tests visual grounding specifically.

- **WebVoyager** (He et al., 2024) — 643 tasks on 15 live websites (Amazon, GitHub, Google Flights, etc.). Live web makes it noisier but more representative. Top systems clear 87–90%.

Reported headline numbers (best public, as of mid-2026, approximate because harnesses vary):

| System | OSWorld | WebArena | WebVoyager |
|---|---|---|---|
| Human baseline | 72.4 | ~78 | ~88 |
| Claude 3.5 Sonnet (Oct '24) | 14.9 | — | — |
| Claude 3.7 / 4 family | 30–40s | — | — |
| OpenAI CUA / Operator | 38.1 | 58.1 | 87.0 |
| Browser-Use + GPT-4o | — | — | 89.1 |
| UI-TARS-72B (Jan '25) | 24.6 | — | — |
| UI-TARS-1.5 (mid '25) | ~42 | — | — |
| Agent-S2 | ~34 | — | — |
| Gemini 2.5 Computer Use (late '25) | mid-30s | — | high-80s |

The headline trend: OSWorld doubled in 18 months and is still ~30 points below human; web benchmarks are near-saturated on the easy slice but the hard tail (login flows, multi-step purchases, anti-bot challenges) remains painful.

## Architectural patterns that converged

By 2026 the design space had narrowed to three live archetypes:

1. **Pure vision + coordinates** — Anthropic Computer Use, OpenAI CUA. Model sees a screenshot and outputs pixel coordinates. Generalizes across any app including native desktop and games. Brittle to resolution, scrolling state, and dynamic layouts. Slower per step (each loop iteration costs a full screenshot encode).

2. **Vision + structured grounding** — Browser-Use, Skyvern, Anthropic's web-specific harnesses. Model sees a screenshot annotated with indexed boxes from the DOM/accessibility tree, then emits index-based actions. Faster, more reliable, but limited to platforms where structured access exists (web, some native apps via OS accessibility APIs).

3. **Native end-to-end action models** — UI-TARS, OS-Atlas, Aguvis. Smaller models specialized for GUI action prediction, trained on millions of (screenshot, action) pairs. Open-weights, deployable locally on consumer GPUs, but capability ceiling below frontier-API agents.

A common scaffolding pattern in production builds: **planner → grounder → actor**, where a frontier LLM does multi-step planning, a specialized grounding model (UI-TARS, OmniParser, SeeClick) maps element descriptions to coordinates, and a simple executor issues the input events. This decomposition reduced both latency and cost per task vs. monolithic computer-use loops in head-to-head reports.

## Where it still breaks

- **Prompt injection.** Anthropic's own system card warns that page content can hijack the agent. Indirect injection through email subjects, document content, and search results was demonstrated repeatedly during 2025. Defenses (content sanitization, separate planner privileges, human confirmation on sensitive actions) are partial.

- **Long-horizon reliability.** Per-step accuracy of 95% is great until you need 50 sequential steps; success drops to 8%. OSWorld trajectories regularly exceed 50 steps. Recovery from errors mid-trajectory is the central reliability problem.

- **Login and identity.** Operator pauses for the user to authenticate. Claude's recommended pattern is the same. No production-acceptable solution exists for "fully unattended" login flows; persistent browser sessions with stored cookies are the workaround.

- **CAPTCHAs and anti-bot.** Every browser-agent vendor explicitly tells the model to hand off when it sees a CAPTCHA. Cloudflare's bot management and similar systems detect agent behavior at the network/timing layer regardless of how human-like the cursor movement is.

- **Latency and cost.** A full OSWorld task can take 20+ minutes and dollars of API spend. The economic question — is the agent's success rate × value-per-success > cost × failure-rate-of-recovery — is unresolved for most real workflows.

- **Native desktop coverage.** Most evaluation is on browser; OS-level work outside the browser (IDEs, design tools, complex spreadsheets) lags. OSWorld is the only widely-used benchmark that tests this; numbers are still in the 30–40% range.

## Practical guidance, mid-2026

If picking a stack today: **Browser-Use** for browser-only workflows where structured DOM access is available — highest reliability, lowest cost, open source. **Anthropic Computer Use** (Claude Opus 4.5 + `computer_20250429`) for cross-app desktop work where pure-vision coordinate grounding is required. **Operator / Responses API CUA** for end-user-facing browser automation where OpenAI's safety scaffolding (takeover mode, payment confirmation) is a feature. **UI-TARS-1.5** for offline / on-device / cost-sensitive deployments where 12 GB VRAM is the constraint.

For evaluation, OSWorld is the right benchmark if the deliverable is "agent that drives real software"; WebVoyager is the right one if the deliverable is "agent that completes tasks on the live web." Avoid benchmarking against WebArena alone — the static replica environments overstate capability on dynamic sites.

For deployment, every production computer-use deployment in 2025–2026 that survived contact with real users converged on the same operational pattern: human-in-the-loop confirmation on irreversible actions, narrow scope per agent, persistent identity managed outside the agent, and aggressive timeout/budget caps per task. The frontier-lab pricing models (Anthropic's per-token, OpenAI's per-action) make these caps non-optional.
