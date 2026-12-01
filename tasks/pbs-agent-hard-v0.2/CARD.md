---
doc_id: pbs-agent-hard-v0-2-card
title: pbs-agent-hard-v0.2 — task suite
zone: lab
kind: card
status: active
owner: m
created: '2026-07-10'
last_updated: '2026-07-10'
last_verified: '2026-07-10'
tags:
- lab
- card
- tasks
- pbs-agent-hard-v0.2
---

## Purpose

<!-- BEGIN HAND -->
A fresh, disjoint successor to `pbs-agent-hard-v0.1`. It retains the
four decision-relevant categories and the tool-loop shape of its predecessor,
but has 52 new tasks (13 each in `code`, `data`, `multi`, and `shell`) rather
than reusing its 32 task bodies or IDs. Every task is `hard`, requires several
dependent operations, supplies all fixture material within the sandbox, and
ends in a deterministic workspace-file predicate. The category mix deliberately
covers code repair/analysis, event and business-data reconciliation, multi-hop
or multi-file workflows, and shell-first operational forensics.

All tasks use `system_prompt_id: tool_use_system_v2`. HTTP exercises use only
offline fixtures under `_http_fixtures/` and reserved `example.com`,
`example.org`, `example.net`, or `example.edu` hosts. The suite contains no
network dependency, credentials, or imports from external datasets.
<!-- END HAND -->

<!-- BEGIN AUTOGEN -->

## Categories

- `code` — 13 task(s)
- `data` — 13 task(s)
- `multi` — 13 task(s)
- `shell` — 13 task(s)

## Difficulty distribution

- hard: 52

## Tools used (union across tasks)

- `fs_grep`
- `fs_read`
- `fs_write`
- `http_fetch`
- `python_eval`
- `shell_exec`

## Budgets

- max_turns: 12–18
- tool_budget: 15–22

## Pre-reg shape

- success_predicate types:
  - `workspace_file_contains` — 46 task(s)
  - `all_of` — 6 task(s)

## Experiments using this suite

- (none yet)

## Findings citing this suite

- (none yet)

<!-- END AUTOGEN -->

## Provenance and sizes

<!-- BEGIN HAND -->

- Authoring source: lab-authored synthetic operational, codebase, and data
  fixtures; no benchmark examples or production records were copied.
- Version relationship: v0.2 is a fresh task set modeled on v0.1's schema,
  category balance, difficulty tier, and datasheet format. v0.1 remains sealed
  and byte-untouched.
- Size: 52 tasks in four YAML files, 13 tasks/category. There are 13 code
  repairs/implementations, 13 data pipelines, 13 multi-stage integrations,
  and 13 shell-led forensics tasks.
- Contamination status: `not_run` / `none`, recorded in every task YAML. It is
  an honest untested status, not a claim that the suite is clean.
<!-- END HAND -->

## Known limitations

<!-- BEGIN HAND -->

- End-state predicates verify output artifacts, not the full method. A model
  can sometimes derive an answer with a different tool sequence than the task
  narrative anticipates.
- The suite has not yet been calibrated against live models, so turn budgets
  and discrimination at the frontier remain hypotheses until an evaluation.
- The compact self-contained fixtures are necessarily smaller than real
  production datasets. They target branching, ordering, joins, malformed or
  stale records, and state transitions rather than scale or throughput.
- `workspace_file_contains` permits extra surrounding content. Consumers that
  need strict-output guarantees should additionally inspect trajectories or
  migrate individual predicates to exact file equality.
<!-- END HAND -->
