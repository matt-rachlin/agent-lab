---
doc_id: model-gpt-oss-20b-cloud
title: ollama / gpt-oss 20b
zone: lab
kind: card
status: active
owner: m
created: '2026-05-25'
last_updated: '2026-05-26'
last_verified: '2026-07-09'
tags:
- lab
- card
- model-cards
depends_on:
- kind: doc
  target: exp-001
- kind: doc
  target: exp-002
- kind: doc
  target: exp-003b
- kind: doc
  target: f-003-12gb-agent-v0-1
- kind: doc
  target: report-exp-002-verdicts
- kind: doc
  target: f-006-rag-hybrid-wins-locals-need-kb
---

<!-- BEGIN AUTOGEN -->
# ollama / gpt-oss 20b

`litellm_id`: `gpt-oss-20b-cloud` · backend: `ollama-cloud` · vram_gb: `n/a` · context_max: `n/a`

## Usage

Most-used in (last 30d, top 3):
- `EXP-001` — 192 run(s)
- `EXP-002` — 96 run(s)
- `EXP-003b` — 48 run(s)

## Performance (lifetime aggregate)

- runs: 337 (done=336, error=1)
- mean latency: 5237.2 ms
- mean tokens_in: 96.6
- mean tokens_out: 341.4
- mean cost: n/a

## References

- [F-003](../findings/F-003-12gb-agent-v0.1.md) — F-003: The 12 GB Agent v0.1 — three of four pre-registered hypotheses refuted
- [F-003](../findings/F-003-12gb-agent-v0.1.md) — EXP-001 verdicts — 144 cells, computed automatically
- [F-005](../findings/F-005-12gb-agent-v0.2-tool-use.md) — F-005: The 12 GB Agent v0.2 — local tool-call is real; end-state difficulty is the binding constraint
- [F-005](../findings/F-005-12gb-agent-v0.2-tool-use.md) — EXP-002 verdicts — 480 cells (480 done, 0 error)
- [F-006](../findings/F-006-rag-hybrid-wins-locals-need-kb.md) — F-006: The lab RAG stack v0.1 — hybrid retrieval beats endpoints, locals depend on kb_query more than cloud

<!-- END AUTOGEN -->

## Description

<!-- BEGIN HAND -->
family=gptoss fmt=
<!-- END HAND -->

## Known issues

<!-- BEGIN HAND -->
_Hand-curated list. Add entries as they're discovered._
<!-- END HAND -->
