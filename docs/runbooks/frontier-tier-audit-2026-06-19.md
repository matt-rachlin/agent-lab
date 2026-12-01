---
doc_id: runbook-frontier-tier-audit-2026-06-19
title: 'Runbook — frontier-tier audit hook (ADR-035 wiring)'
zone: lab
kind: runbook
status: active
owner: m
created: '2026-06-19'
last_updated: '2026-06-19'
last_verified: '2026-06-19'
tags:
- lab
- runbook
- adr-035
- frontier-tier
- audit
- mlflow
- litellm
depends_on:
- kind: doc
  target: adr-035-open-source-cloud-driven-agents
- kind: doc
  target: adr-002-inference-routing
- kind: doc
  target: adr-026-cost-gated-tier-authority-for-cloud-actors
- kind: code
  target: packages/lab-platform/src/lab/platform/frontier_audit.py
- kind: doc
  target: adr-009-scoreboard-objective
- kind: doc
  target: exp-046-theorem-prover-001
---

# Frontier-tier audit hook

Per ADR-035 §"Layer 3 — Frontier", every Layer-3 model call must
emit an audit record + tag MLflow + count against the
`frontier-eval` actor cap. This runbook is the wiring guide.

## Status 2026-06-19: API integration is the path; dispatch is GATED

Layer-3 API access (Claude, GPT-5, Gemini, expensive open-source) is
the strategic target — proxied through LiteLLM same as L1/L2, with
the audit hook firing automatically once wired. **But Layer-3
dispatch is hard-blocked by default.** `assert_frontier_allowed` is
the gate; it raises `FrontierDispatchBlocked` unless BOTH:

- `LAB_FRONTIER_API_ENABLED=1` is set, AND
- the calling actor is in `LAB_FRONTIER_ALLOWED_ACTORS`
  (comma-separated)

Neither defaults to set. The guard fails closed. Every L3-capable
code path MUST call the gate before issuing the request so a stray
escalation can't bypass the scarcity discipline.

The audit + MLflow tagging machinery below is still useful — it
characterizes what L3 USE WOULD look like once enabled — but no
real L3 calls fire today.

## Surface

`packages/lab-platform/src/lab/platform/frontier_audit.py` exports:

- `is_frontier(model_id)` — bool: matches against
  `FRONTIER_MODEL_PATTERNS`.
- `record_frontier_call(model_id, actor, purpose, cost_usd, extra)` →
  bool: writes the audit JSONL line at `/data/lab/logs/frontier-audit.jsonl`
  (override via `LAB_FRONTIER_AUDIT_LOG`), tags the active MLflow run
  with `tier=frontier`, returns True if the call was classified as
  frontier.
- `summarize_audit_log(since_ts=...)` → dict: aggregate for scoreboard /
  dashboard consumption.

## When to invoke

Any code path that issues a frontier-tier LLM call. Three patterns:

### 1. Script-level (call site knows the cost)

```python
from lab.platform.frontier_audit import (
    assert_frontier_allowed,
    is_frontier,
    record_frontier_call,
)

if is_frontier(model_id):
    # Gate FIRST — fails closed unless operator opted in this session.
    assert_frontier_allowed("exp046-direct-leancheck", model_id=model_id)

resp = litellm_client.post("/v1/chat/completions", json={
    "model": model_id,
    "messages": [...],
})
cost_usd = resp.json().get("usage", {}).get("cost_usd", 0.0)
record_frontier_call(
    model_id=model_id,
    actor="exp046-direct-leancheck",
    purpose="proof generation",
    cost_usd=cost_usd,
)
```

The `record_frontier_call` is silent-no-op if `model_id` isn't a
frontier model, so it's safe to call unconditionally per request.
`assert_frontier_allowed` is the hard guard — call it BEFORE the
LiteLLM request so a blocked dispatch raises before any spend.

### 2. Body / agent (purpose comes from the wrapping context)

For a body wrapping a Layer-3 call (e.g. a `theorem_prover` body
that chooses to escalate to Claude after L2 fails), the body should
record the call with its own `actor` slug and a structured `purpose`:

```python
def step(self, theorem, context):
    proof = self._try_layer2(theorem, context)
    if self._needs_escalation(proof):
        record_frontier_call(
            model_id=self._frontier_model,
            actor=self._actor_slug,
            purpose=f"L3 escalation after L2 fail on {theorem.slug}",
            extra={"l2_attempt": proof.serialize()},
        )
        proof = self._try_layer3(theorem, context)
    return proof
```

### 3. LiteLLM proxy hook (Phase-N — automatic)

Eventually we want the audit to fire automatically at the LiteLLM
proxy layer so any caller (Python or external) gets the audit
without manual integration. Two options:

- **LiteLLM custom callback**: register a Python callback via
  `litellm.success_callback` that calls `record_frontier_call` after
  every completion. The callback runs in-process in whatever Python
  consumed `import litellm`; it does NOT run inside the proxy
  container. So this only works for Python callers that import
  LiteLLM directly.
- **Proxy-side middleware**: add a small FastAPI middleware to the
  LiteLLM container that posts an audit event to a lab-side endpoint
  (e.g. `http://m-box:5004/frontier-audit`). The lab service then
  invokes `record_frontier_call` server-side. This catches ALL
  callers (including external scripts using the OpenAI client).

Phase-N decision (TBD): proxy-side middleware is the right
production answer; the in-process callback is the staging shim. Both
deferred until script-level adoption surfaces the integration
requirements.

## Cost-cap integration (ADR-026)

The `frontier-eval` actor is provisioned at tier=2 with a
`cap_micros_per_day = 5000000` ($5/day). The audit log + actor cap
together enforce ADR-035's scarcity discipline:

- Audit log surfaces every frontier call (call-by-call visibility).
- Actor cap fails dispatch when the daily budget is exceeded.

Scripts that dispatch under `frontier-eval` should pre-flight the
cap before issuing the call (the standard ADR-026 dispatch check
applies; no new machinery).

## Scoreboard reader integration (ADR-009)

The scoreboard reader queries MLflow runs and reads the `tier` tag.
ADR-009's deployable claim is partitioned by tier:

- `tier=local` / `tier=cloud` / `tier=frontier`

A finding that cites Layer-3 evidence (runs with `tier=frontier`)
gets a `frontier-dependent` annotation in the scoreboard, so users
can distinguish "deployable on open-source cloud" from "deployable
only with frontier". The reader change is small (~5 LOC in
`packages/lab-observability/src/lab/observability/scoreboard.py`) and
ships when a frontier-tier EXP first lands.

## Audit log location + retention

- **Default path**: `/data/lab/logs/frontier-audit.jsonl`
- **Override**: `LAB_FRONTIER_AUDIT_LOG` env var
- **Retention**: append-only; rotate via logrotate if it grows past
  100 MB (the lab doesn't expect this — frontier usage should be
  rare by design).
- **Inspection**: `jq -c . /data/lab/logs/frontier-audit.jsonl`
  for quick scan; `lab.platform.frontier_audit.summarize_audit_log()`
  for aggregates.

## Smoke test

```python
from lab.platform.frontier_audit import is_frontier, record_frontier_call

assert is_frontier("claude-opus-4-7") is True
assert is_frontier("kimi-k2.6-cloud") is False
assert is_frontier("qwen3-14b-q4") is False

# This writes a real audit line; expect it in the JSONL file.
record_frontier_call(
    model_id="claude-opus-4-7",
    actor="smoke-test",
    purpose="frontier audit hook smoke",
    cost_usd=0.0,
)
```

## Cross-reference

- ADR-035 — three-layer model + frontier scarcity discipline.
- ADR-026 — cost rules + actor caps (`frontier-eval` at $5/day).
- ADR-009 — scoreboard objective; tier partitioning of deployable
  claims.
- ADR-002 — inference routing; the LiteLLM proxy that frontier calls
  flow through.
