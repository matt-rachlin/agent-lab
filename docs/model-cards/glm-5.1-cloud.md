---
doc_id: glm-5-1-cloud
title: zhipu-ai / glm-5.1 cloud
zone: lab
kind: card
status: active
owner: m
created: '2026-05-26'
last_updated: '2026-05-26'
last_verified: '2026-07-09'
tags:
- lab
- card
- model-cards
depends_on:
- kind: doc
  target: exp-002
- kind: doc
  target: exp-003b
- kind: doc
  target: report-exp-002-verdicts
- kind: doc
  target: f-006-rag-hybrid-wins-locals-need-kb
---

<!-- BEGIN AUTOGEN -->
# zhipu-ai / glm-5.1 cloud

`litellm_id`: `glm-5.1-cloud` · backend: `ollama_cloud` · vram_gb: `n/a` · context_max: `n/a`

## Usage

Most-used in (last 30d, top 3):
- `EXP-002` — 96 run(s)
- `EXP-003b` — 48 run(s)
- `SWEEP-SMOKE-001` — 7 run(s)

## Performance (lifetime aggregate)

- runs: 163 (done=162, error=1)
- mean latency: 22919.4 ms
- mean tokens_in: n/a
- mean tokens_out: n/a
- mean cost: n/a

## References

- [F-005](../findings/F-005-12gb-agent-v0.2-tool-use.md) — F-005: The 12 GB Agent v0.2 — local tool-call is real; end-state difficulty is the binding constraint
- [F-005](../findings/F-005-12gb-agent-v0.2-tool-use.md) — EXP-002 verdicts — 480 cells (480 done, 0 error)
- [F-006](../findings/F-006-rag-hybrid-wins-locals-need-kb.md) — F-006: The lab RAG stack v0.1 — hybrid retrieval beats endpoints, locals depend on kb_query more than cloud

<!-- END AUTOGEN -->

## Description

<!-- BEGIN HAND -->
Added 2026-05-26 for Phase 6g EXP-002 sweep
<!-- END HAND -->

## Known issues

<!-- BEGIN HAND -->
_Hand-curated list. Add entries as they're discovered._
<!-- END HAND -->
