---
doc_id: rag-context-survey-2026-06-20-13-agent-eval-harnesses
title: 'Agent eval harnesses (SWE-bench Verified, GAIA, BFCL v3, OSWorld)'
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
- agent-eval
- swe-bench
- gaia
- bfcl
- osworld
depends_on: []
depends_on:
- kind: doc
  target: rag-context-survey-2026-06-20-index
---

# Agent eval harnesses (SWE-bench Verified, GAIA, BFCL v3, OSWorld)

## What it is

The four benchmarks that "carry the signal" for deployed agents in 2025-26
(per [marktechpost roundup](https://www.marktechpost.com/2026/04/26/top-7-benchmarks-that-actually-matter-for-agentic-reasoning-in-large-language-models/)
and [agent benchmarks 2026 guide](https://decodethefuture.org/en/ai-agent-benchmarks-2026/)):

- **[SWE-bench Verified](https://www.swebench.com/)** — 500 hand-verified
  Python GitHub issues; agent must produce a patch that passes the hidden
  test suite. Real-world software engineering signal.
- **[GAIA](https://huggingface.co/spaces/gaia-benchmark/leaderboard)** —
  466 real-world assistant questions requiring multi-step reasoning, web
  browsing, file manipulation, code execution. Level 1-3 difficulty tiers.
- **[BFCL v3 (Berkeley Function Calling Leaderboard)](https://gorilla.cs.berkeley.edu/leaderboard.html)** —
  ~1000 cases across single-call, multi-call, parallel-call, multi-turn,
  long-context, missing-function categories. State-based evaluation
  (checks resulting system state, not the call string).
- **[OSWorld](https://os-world.github.io/)** — 369 cross-app tasks
  inside a real Ubuntu VM (Chrome, VSCode, LibreOffice, ...). Tests
  computer use end-to-end including GUI manipulation.

Tau²-Bench, WebArena, and METR HCAST + Time Horizons round out the 2026
"top six" but the four above are sufficient for a lab agent's gating.

## Strongest published numbers (end of 2025)

- **SWE-bench Verified**: 74.4% top score (frontier model, full agent harness).
- **GAIA**: 90% top score (frontier model with browse + code-exec tools).
- **BFCL v3**: 77.5% top score; multi-turn subset is notably lower (~50%).
- **OSWorld**: ~50% top score; ~60-point gap between human and best AI at
  launch, narrowing but still wide.

All four have public leaderboards updated continuously; treat the published
SoTA number as a moving target.

## Applicable on a 3080 Ti L1/L2 setup?

Yes, with tier-by-tier scoping:

- **SWE-bench Verified**: runs in our container (ADR-039) with Lean/Z3
  stack inactive (it's pure-Python). A subset (~50 issues) is the right
  scale for an L1 Qwen3-32B-AWQ agent eval — full 500 is L2-cloud
  territory due to per-issue context. The lab scoreboard (ADR-009)
  symbolic-correctness tier doesn't subsume SWE-bench — different signal.
- **GAIA**: requires web browsing + code exec tools — already in
  `lab.agent.tools.*`. Run on L2 cloud models for top-tier scores; L1 can
  attempt Level 1 questions only.
- **BFCL v3**: pure tool-calling eval — the closest match for our 19
  MCP tools. Highly recommended as a regression suite for any tool
  changes. The multi-turn subset is the most relevant to our agent
  patterns (doc 12).
- **OSWorld**: out-of-scope until we add a GUI-agent surface.

All evals should produce pre-registered N≥8-seed runs with pass^k +
bootstrap CIs per ADR-004. Single-seed eval-leaderboard numbers are a
ship-blocker per the lab spine.

## Caveats

- Public leaderboards are contaminated. F-035 paired orig/perturbed
  eval applies: held-out perturbed variants must show comparable
  scores or the public number is a contamination artifact.
- F-037 retraction note: brief-instruction baselines on reasoning
  models can collapse and produce artificially low scores. Calibrate
  decoding surface per-model before believing a low number.
- ADR-008 trust gate: a benchmark number is raw → validity_passed →
  verified. Don't cite SWE-bench % from a single run.

## Sources

- [SWE-bench Verified leaderboard](https://www.swebench.com/) — official site
- [GAIA benchmark leaderboard (HuggingFace Space)](https://huggingface.co/spaces/gaia-benchmark/leaderboard)
- [Berkeley Function Calling Leaderboard V4 (Gorilla)](https://gorilla.cs.berkeley.edu/leaderboard.html)
- [OSWorld benchmark site](https://os-world.github.io/)
- [Top 7 Benchmarks That Actually Matter for Agentic Reasoning (MarkTechPost 2026)](https://www.marktechpost.com/2026/04/26/top-7-benchmarks-that-actually-matter-for-agentic-reasoning-in-large-language-models/)
