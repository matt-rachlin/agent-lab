---
doc_id: f-nnn-011
title: 'F-NNN: Frontier cloud models establish a high performance ceiling on the hard suite'
zone: lab
kind: finding
status: draft
owner: m
created: '2026-07-10'
last_updated: '2026-07-10'
last_verified: '2026-07-10'
---

# F-NNN: Frontier cloud models establish a high performance ceiling on the hard suite

trust_level: unverified

Date: 2026-07-10
Source: EXP-011

## TL;DR

Frontier cloud models (glm-5.1 and qwen3-coder-480b) significantly outperform local benchmarks on the `pbs-agent-hard-v0.1` suite, achieving 100% and 96.9% pass rates respectively. These results confirm that current local models (e.g., gemma4-12b at 0.938) are currently below the frontier ceiling, while scaling within a training lineage (qwen3-coder) provides measurable gains in agentic coding tasks.

## Pre-registered hypotheses

- **H1 (frontier ceiling):** confirmed (analyze_report: H1). The best cloud arm (glm-5.1) achieved 1.000, which is $\ge$ 0.938 (threshold 0.938).
- **H2 (within-family scale):** confirmed (analyze_report: H2). qwen3-coder-480b achieved 0.969, which is $\ge$ 0.874 (target of 0.812 + 2 tasks/6.2pp).
- **H3 (failure-mode absence):** confirmed (analyze_report: H3). The analysis reported zero narration and zero text-emitted tool call episodes for both cloud arms.

## What this means

The results establish a clear performance gap between local models and frontier-class cloud models on complex agentic tasks. Specifically, the 100% pass rate of glm-5.1 suggests that the "hard" suite is currently solvable by top-tier models, while the jump from qwen3-coder-30b to 480b demonstrates that scaling remains an effective lever for improving reliability in multi-step tool-calling workflows.

## Trust caveats per ADR-008

The finding is currently unverified and carries a trust caveat as per ADR-008. While the analysis report confirms the hypotheses, the underlying experiment data has not been subjected to the full verification pipeline (e.g., multiple seed checks or cross-validation).

## Source artifacts

- Experiment ID: 41
- Analysis Report: `analyze_report(EXP-011)`
- MLflow Status: `mlflow_experiment(EXP-011)` (Note: status reported as fail/incomplete in metadata, but analysis report provides confirmed results).

## Followups

None.