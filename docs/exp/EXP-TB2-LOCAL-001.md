---
doc_id: exp-tb2-local-001
title: 'EXP-TB2-LOCAL-001: TB2 viability for local 12B agents (retroactive record)'
zone: lab
kind: exp
preregistered: false
backfilled: 2026-06-15
authored: 2026-06-15
related:
- findings/F-018-tb2-local-non-viable.md
status: complete
depends_on:
- kind: doc
  target: f-018-tb2-gemma4-terminus2-1800s-not-viable
- kind: doc
  target: adr-004-reliability-discipline
- kind: doc
  target: adr-008-result-trust-lifecycle
- kind: doc
  target: exp-007
- kind: doc
  target: exp-008
- kind: doc
  target: exp-013-r3-hard-n8
- kind: doc
  target: exp-013
tags:
- lab
- exp
- terminal-bench
- tb2
- gemma4
- agentic
- retroactive
- backfill
owner: m
created: '2026-06-15'
last_updated: '2026-07-10'
last_verified: '2026-07-09'
---

# EXP-TB2-LOCAL-001: TB2 viability for local 12B agents

Date created: 2026-06-15 (run executed 2026-06-13)
Status: complete
Pre-registered: **NO — retroactive record.** This run was an unplanned
viability probe of Terminal-Bench 2.0 against a local 12B agent during
the post-EXP-013 queue drain. No `EXP-NNN-*.md` was written before the
run; F-018 was filed off the daily log entry, leaving the finding with
only the log as evidence (audit A7 F11). This doc closes the gap by
recording the run inputs and outcome in the standard EXP shape, with
F-018 as the result.

Pattern-matches against the [EXP-007](EXP-007-coder-bench.md) and
[EXP-008](EXP-008-hard-bench.md) retroactive records.

## Background

EXP-013 / FT-TOOLCALL-001 confirmed that a 4B model fine-tuned on
tool-call data (qwen3-4b-ft-toolcall) substantially closes the agentic
tool-use gap on the lab's hard and brutal suites (H1 BFCL +19.0pp, H2
brutal +22.2pp / ~9×, H3 hard +27.1pp, all from the 2026-06-13 daily
log). Separately, the roadmap (2026-06) targets Terminal-Bench 2.0 as
the external agentic anchor.

The open question heading into 2026-06-13 was whether a local 12B
generalist (gemma4-12b) on the existing terminus-2 scaffold could
produce *any* TB2 signal inside a finite GPU budget, ahead of running
the same suite under the cloud anchor lane. The answer would decide
whether the local lane stays open for TB2 or whether TB2 anchoring
runs cloud-only and local agentic measurement stays on the lab's own
shorter suites (hard / brutal).

## Run configuration

| Knob | Value |
|---|---|
| Model | gemma4-12b (local, served via litellm proxy on the 3080 Ti) |
| Scaffold | terminus-2 (litellm SDK adapter; provider-prefix stripped) |
| Suite | Terminal-Bench 2.0, full corpus (89 trials) |
| Concurrency | serial (`-n 1`) |
| Per-trial cap | 1800s (30-minute wall-clock budget per trial) |
| Routing | model_pool warm; gemma4-12b lane resident throughout the kill window |

Quoting from `docs/log/2026-06-13.md` (TB2-LOCAL-001 section): "terminus-2 +
gemma4-12b through the litellm proxy, full TB2 (89 trials, -n 1 serial),
1800s/trial agent cap."

## Result

**17/17 completed trials errored with `AgentTimeoutError`** — every
trial exhausted the 1800s wall-clock budget mid-LLM-call before
producing a reward. The run was killed at trial 18 (pueue task 112) to
avoid burning tens of GPU-hours serial for a known all-zero outcome.

Mechanism (per the log): TB2 tasks require many agent turns over long
terminal-output contexts. Cumulative inference across a long multi-turn
episode on a local 12B model on a 3080 Ti cannot complete inside 30
minutes. Single proxy calls to gemma4-12b are fast — the bottleneck is
the multi-turn episode budget, not per-call latency. Not a routing
failure.

Full claim and three untested levers (cap, scaffold, smaller FT model)
in [F-018](../findings/F-018-tb2-gemma4-terminus2-1800s-not-viable.md).

## Why retroactive

Unplanned exploration: the TB2 viability probe was a single decision
point inside a queue-drain session focused on EXP-013 follow-ups. The
plan-shape ("does any local 12B agentic run produce TB2 signal in a
finite cap?") was implicit, not written down. The finding was
narrow enough (one model × one scaffold × one cap) that the cost of
writing a pre-registration document up-front would have rivaled the
cost of the run itself.

F-018 was filed against the daily log alone, which the 2026-06-15 audit
flagged as A7 F11 (spirit-vs-letter gap: ADR-008's trust-lifecycle and
ADR-004's reliability discipline both treat experiments as the primary
artifact, with findings citing them). This document is the retroactive
EXP record so F-018 has a proper experiment-shaped evidence link
alongside the daily-log pointer.

## What did not run end-to-end

- Trials 18–89 of the TB2 suite (killed after 17 timeouts).
- Any per-trial cap above 1800s.
- Any scaffold other than terminus-2.
- Any sub-12B model (including the qwen3-4b-ft-toolcall from EXP-013).

These are the three levers F-018 explicitly flags as untested. The
"local agentic on TB2" question is therefore narrowed, not closed.
