---
doc_id: f-nnn-011
title: 'F-NNN: Frontier cloud models establish a performance ceiling on the hard suite'
zone: lab
kind: finding
status: draft
owner: m
created: '2026-07-10'
last_updated: '2026-07-10'
last_verified: '2026-07-10'
---

# F-NNN: Frontier cloud models establish a performance ceiling on the hard suite

trust_level: unverified

Date: 2026-07-10
Source: EXP-011

## TL;DR

Frontier cloud models (glm-5.1 and qwen3-coder-480b) achieve near-perfect performance on the `pbs-agent-hard-v0.1` suite, establishing a clear ceiling above current local model capabilities. Specifically, glm-5.1 achieved 1.000 pass@1, while qwen3-coder-480b achieved 0.969 (outperforming its 30b counterpart by 15.7pp). Both models successfully avoided common agentic failure modes like narration-instead-of-action.

## Pre-registered hypotheses

- **H1 (frontier ceiling):** the best cloud arm scores ≥ 0.938, i.e. ties or beats gemma4-12b — the suite's top local score is not above frontier level.
  - **confirmed (analyze_report: H1)** (measured: 1.000; threshold: 0.938)
- **H2 (within-family scale):** qwen3-coder-480b beats qwen3-coder-30b (0.812 in HARD-BENCH-002) by ≥ 2 tasks (≥ 6.2pp) — scale helps agentic coding within one training lineage.
  - **confirmed (analyze_report: H2)** (measured: 0.969; threshold: 0.874)
- **H3 (failure-mode absence):** neither cloud arm exhibits the F-012 failure modes — zero episodes with text-emitted tool calls and zero narration-instead-of-action episodes across all 64 trajectories.
  - **confirmed (analyze_report: H3)**

## What this means

The results confirm that the `pbs-agent-hard` suite effectively differentiates between local models and frontier cloud models, while also demonstrating that scaling within a model family (Qwen) provides significant gains in agentic reliability. The absence of "narration" errors in the larger models suggests that higher parameter counts or better training data for these specific capabilities are necessary to reach the 0.95+ pass rate threshold.

## Trust caveats per ADR-008

This finding is currently `unverified` and carries an ADR-008 trust caveat as it has not yet passed the formal verification pipeline.

## Source artifacts

- **Experiment ID:** 41 (MLflow: 43)
- **Analysis Report:** analyze_report(EXP-011)
- **Pre-registration:** exp-011

## Followups

None identified from current analysis.