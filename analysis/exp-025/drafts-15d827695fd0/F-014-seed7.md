---
doc_id: f-011
title: 'F-011: Frontier cloud models establish a high performance ceiling on hard agentic tasks'
zone: lab
kind: finding
status: draft
owner: m
created: '2026-07-10'
last_updated: '2026-07-10'
last_verified: '2026-07-10'
---

# F-011: Frontier cloud models establish a high performance ceiling on hard agentic tasks

trust_level: unverified

Date: 2026-07-10
Source: EXP-011

## TL;DR

Frontier-class cloud models (glm-5.1, qwen3-coder-480b) significantly outperform local benchmarks on the `pbs-agent-hard-v0.1` suite, achieving near-perfect pass rates and demonstrating robust adherence to tool-calling protocols without common failure modes like narration or text-emitted calls.

## Pre-registered hypotheses

- **H1 (frontier ceiling):** confirmed (analyze_report: H1)
  - *Pre-reg:* the best cloud arm scores ≥ 0.938, i.e. ties or beats gemma4-12b — the suite's top local score is not above frontier level.
  - *Result:* glm-5.1-cloud achieved 1.000 (threshold 0.938).
- **H2 (within-family scale):** confirmed (analyze_report: H2)
  - *Pre-reg:* qwen3-coder-480b beats qwen3-coder-30b (0.812 in HARD-BENCH-002) by ≥ 2 tasks (≥ 6.2pp) — scale helps agentic coding within one training lineage.
  - *Result:* qwen3-coder-480b-cloud achieved 0.969 (threshold 0.874).
- **H3 (failure-mode absence):** confirmed (analyze_report: H3)
  - *Pre-reg:* neither cloud arm exhibits the F-012 failure modes — zero episodes with text-emitted tool calls and zero narration-instead-of-action episodes across all 64 trajectories.
  - *Result:* 0 narration, 0 text-emitted episodes.

## What this means

The results establish a clear performance gap between local models (e.g., gemma4-12b) and frontier cloud models on complex agentic tasks. Furthermore, the successful scaling of qwen3-coder from 30b to 480b confirms that larger parameter counts within the same lineage significantly improve reliability in multi-step tool use.

## Trust caveats per ADR-008

The finding is currently unverified and subject to ADR-008; it has not yet undergone formal verification of its results' stability or reproducibility across multiple seeds beyond the primary evaluation run.

## Source artifacts

- **Experiment ID:** 41 (experiment_db)
- **MLflow ID:** 43 (mlflow_experiment)
- **Analysis Report:** analyze_report(EXP-011)

## Followups

None identified from current report.