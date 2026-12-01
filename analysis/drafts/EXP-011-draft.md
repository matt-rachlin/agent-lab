---
doc_id: f-nnn-exp-011
title: 'F-NNN: Experiment EXP-011 failed to meet tier 1 requirements'
zone: lab
kind: finding
status: draft
owner: m
created: '2026-07-10'
last_updated: '2026-07-10'
last_verified: '2026-07-10'
---

# F-NNN: Experiment EXP-011 failed to meet tier 1 requirements

trust_level: unverified

Date: 2026-07-10
Source: EXP-011

## TL;DR
The experiment EXP-011 (HARD-BENCH-CLOUD-001) is currently marked as "incomplete" for tier 0 and "fail" for tier 1 in the MLflow tracking system. No runs were recorded in the primary database, and analysis reports are unavailable.

## Pre-registered hypotheses
- H1: (unavailable: exp dir not found)
- H2: (unavailable: exp dir not found)

## What this means
The experiment failed to reach its target metrics or completion status as defined by the lab's tiering system. Because no runs were recorded and analysis reports are missing, the specific delta from pre-registered hypotheses cannot be quantified.

## Trust caveats per ADR-008
This finding is currently unverified; it must be flagged with an ADR-008 caveat as it has not passed the verification pipeline.

## Source artifacts
- MLflow Experiment ID: 43
- Database Entry: experiment_db(EXP-011)
- Analysis Report: analyze_report(EXP-011) (unavailable)

## Followups
- Investigate why `analyze_report` failed to connect to the database.
- Verify if any data exists for the "abandoned" status in the experiment DB.