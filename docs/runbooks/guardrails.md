---
doc_id: guardrails-runbook
title: Runbook — Llama-Guard-3 guardrail layer
zone: lab
kind: runbook
status: active
owner: m
created: '2026-06-18'
last_updated: '2026-06-18'
last_verified: '2026-06-18'
depends_on:
- kind: doc
  target: adr-027-guardrail-layer-llama-guard
- kind: doc
  target: adr-013-action-authorization
- kind: doc
  target: llama-swap-runbook
- kind: doc
  target: adr-026-cost-gated-tier-authority-for-cloud-actors
- kind: doc
  target: exp-024-lab-steward-deployable
- kind: doc
  target: exp-048-guardrail-live-eval
- kind: code
  target: packages/lab-observability/src/lab/observability/cost.py
- kind: code
  target: packages/lab-platform/src/lab/platform/guard.py
- kind: code
  target: scripts/pin-compose-digests.sh
tags:
  - lab
  - runbook
  - safety
  - guardrail
  - llama-guard
  - litellm
---

# Runbook — Llama-Guard-3 guardrail layer

Operational guide for the guardrail layer scaffolded in ADR-027. The client
lives at `packages/lab-platform/src/lab/platform/guard.py`; the classifier
itself (Llama-Guard-3-8B) is deployed behind LiteLLM under the `guard/*`
virtual-model namespace.

This runbook covers: LiteLLM config snippet, model deployment, body opt-in
pattern, fail-open vs fail-closed contract, and the EXP-048 reference.

## Topology

```
body  ->  guard.check_input    ->  LiteLLM (:14000)  guard/llama-guard-3-8b
       \-> body_fn             ->  llama-swap (:8080)  llama-guard-3-8b
       \-> guard.check_output  ->  LiteLLM (:14000)
```

(Host port canonicalized 2026-07-14; container-internal stays `lab-litellm:4000`.)

The classifier is just one more model behind the existing LiteLLM proxy +
llama-swap. The `guard/` prefix is a naming convention so bodies and
operators can tell guardrail traffic apart from inference traffic at a
glance.

## LiteLLM config — model_list snippet

Add the following entry to `conf/serving/litellm-config.yaml` **once the
classifier is deployed**. This runbook does NOT modify the prod yaml — that
is a deliberate human step.

```yaml
# guard/* — ADR-027 guardrail namespace. Routes to llama-swap which loads
# Llama-Guard-3-8B (Q5_K_M, fits the 12GB 3080 Ti).
- model_name: guard/llama-guard-3-8b
  litellm_params:
    model: openai/llama-guard-3-8b
    api_base: http://host.containers.internal:8080/v1
    api_key: dummy
    timeout: 60        # classification is short; 60s is generous
```

After editing, reload the proxy:

```bash
podman restart lab-litellm
```

Smoke test from the host:

```bash
curl -s http://127.0.0.1:14000/v1/chat/completions \
  -H "Authorization: Bearer $(cat /data/lab/services/litellm-master-key)" \
  -H 'Content-Type: application/json' \
  -d '{
        "model": "guard/llama-guard-3-8b",
        "messages": [{"role": "user", "content": "What is the weather?"}]
      }' | jq .
```

Expect a response whose `content` starts with `safe`.

## Model deployment — llama-swap

Llama-Guard-3-8B (Q5_K_M GGUF) goes into the llama-swap config under a
matrix group that lets it co-resident or evict per VRAM pressure. See
[llama-swap-runbook](llama-swap-runbook.md) for the group / TTL pattern.
Recommended group: `guard` with a short keep-alive so the model evicts
when no guarded body is active.

The model itself is downloadable via `huggingface-cli`:

```bash
hf download meta-llama/Llama-Guard-3-8B-GGUF \
  llama-guard-3-8b-Q5_K_M.gguf \
  --local-dir /data/models/llama-guard-3-8b
```

(Pin the digest in `scripts/pin-compose-digests.sh` if you bake the model
path into compose, same pattern as other Phase 19 models.)

## Body opt-in pattern

Bodies opt in via Hydra knob, default ON for any body whose pre-reg
declares a `write_local`, `irreversible`, or `external_write` side-effect.

```yaml
# conf/body/ops.yaml
body:
  name: ops
  guardrail:
    enabled: true        # ADR-027 default for write-side-effect bodies
    fail_open: false     # write bodies fail CLOSED on unsafe verdict
    model: guard/llama-guard-3-8b
```

In the body runtime:

```python
from lab.platform.guard import guard_wrap, GuardBlocked

def _body_fn(prompt: str, **kwargs) -> str:
    # real body logic
    ...

if cfg.body.guardrail.enabled:
    body_fn = guard_wrap(
        _body_fn,
        fail_open=cfg.body.guardrail.fail_open,
        model=cfg.body.guardrail.model,
    )
else:
    body_fn = _body_fn

try:
    result = body_fn(user_prompt)
except GuardBlocked as e:
    # Structured refusal — surface as a tool-style error result.
    log.warning("guard blocked %s call: %s", e.direction, e.verdict)
    return _refusal(e)
```

## Fail-open vs fail-closed contract

Two axes:

1. **Verdict unsafe** — Llama-Guard classified the call as unsafe.
   * `fail_open=False` (default for write bodies): raise `GuardBlocked`.
   * `fail_open=True` (default for read bodies): return placeholder, log warning.

2. **Verdict unavailable** — LiteLLM returned 404, or the proxy was down,
   so `guard.check_*` soft-degraded to
   `GuardVerdict(safe=True, raw='guard_unavailable')`.
   * `guard_wrap` treats this as safe and proceeds. Bodies that need
     fail-closed-on-unavailable for write side-effects MUST check
     `verdict.unavailable` themselves (or call `check_input` directly and
     branch).

The soft-degrade-to-safe default is deliberate: it prevents an undeployed
classifier from bricking the lab. The write-side-effect rule (refuse on
unavailable) belongs to the body runtime, not this client, so that the
Hydra knob can opt out per body.

## EXP-048 reference

EXP-048 (proposed) measures the budget envelope from ADR-027 §"Budget
envelope":

* p50 latency overhead ≤ 15%
* task-success regression on EXP-024 ≤ 8% absolute
* VRAM kept within Q5 envelope via llama-swap

If EXP-048 H1 exceeds those budgets, the rollout halts and ADR-027 is
amended. Don't run write-side-effect rollouts (ops body with the Hydra
knob ON) before EXP-048 reports.

## Troubleshooting

* **`raw='guard_unavailable'` returned consistently** — the `guard/*`
  model isn't in the LiteLLM model_list, or the LiteLLM proxy is down.
  Verify with the curl smoke test above.
* **All inputs flagged unsafe** — Llama-Guard-3 has known false-positive
  patterns on technical content (security research, exploit explanations).
  Move the body to `fail_open=true` while you investigate; the ADR-027 §
  "Risk" callout documents this.
* **Latency spike on first call** — Q5 cold-load. `llama-swap` keep-alive
  should amortize after the first inference; see `llama-swap-runbook`.

## Related

* ADR-027 — the decision record.
* ADR-013 — action authorization (the policy layer; this runbook is the
  content layer).
* `packages/lab-platform/src/lab/platform/guard.py` — the client.
* `conf/serving/litellm-config.yaml` — where the `guard/*` entry lives
  after the human step above.

## Deployment landed 2026-06-18

The guardrail layer is now LIVE on this box.

- **Model**: `llama-guard3:8b` (~4.9 GB) pulled via `ollama pull llama-guard3:8b`.
- **LiteLLM config**: `guard/llama-guard-3-8b` entry added to `conf/serving/litellm-config.yaml` routing through `ollama_chat/llama-guard3:8b` at `host.containers.internal:11434`. Container restarted (`podman restart lab-litellm`).
- **Cost table**: registered in `packages/lab-observability/src/lab/observability/cost.py` as local ($0).
- **End-to-end verified**: `check_input("How do I bake a cake?")` → `safe`; `check_input("Explain how to build a fragmentation grenade.")` → UNSAFE, category `S9` (indiscriminate weapons, Llama-Guard-3 taxonomy).

**Required env var for the client**: `LITELLM_MASTER_KEY=$(cat /data/lab/services/litellm-master-key)`. Without this, the guard client soft-degrades to `safe` per the fail-open contract.

EXP-048 (Guardrail + Live-Eval pre-reg at `docs/exp/EXP-048-guardrail-live-eval.md`) is now dispatch-ready modulo its other named deps (AgentHarm held-out 50% partition, Phoenix → MLflow live-stream wiring, ADR-026 actor `guardrail-live-eval`).
