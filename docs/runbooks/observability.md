---
doc_id: observability
title: Runbook — observability layer map (OTel + MLflow + Phoenix + Langfuse)
zone: lab
kind: runbook
status: active
owner: m
created: '2026-06-17'
last_updated: '2026-07-10'
last_verified: '2026-06-17'
tags:
- lab
- runbook
- runbooks
- observability
- tracing
- phoenix
- langfuse
- mlflow
depends_on:
- kind: doc
  target: observability-tracing
- kind: doc
  target: exp-018-comp-scout-synth-research
---

# Runbook — observability layer map

> **Split-doc pair.** This is the *layer map* half (which tool owns which
> signal: OTel + MLflow + Phoenix + Langfuse). Day-to-day *tracing ops*
> (Tempo + OTel queries, span contract) are in
> [observability-tracing.md](observability-tracing.md).

The lab ships four overlapping observability surfaces. They are
complementary, not redundant — each one answers a different question.
This runbook is the map; the per-surface runbooks are the
implementations.

## Which layer covers what

| Layer    | Question it answers                                  | Source of truth | Module |
|----------|------------------------------------------------------|-----------------|--------|
| OTel     | "What spans fired during this call?" (standards-track) | Tempo / Grafana | `lab.observability.tracing` |
| MLflow   | "What did this experiment / run / model look like?"  | Postgres (mirror in MLflow) | `lab.observability.mlflow_mirror` |
| Phoenix  | "Let me click through every span of one call."       | Phoenix collector | `lab.observability.phoenix` |
| Langfuse | "Tag this trace `good`, run an offline eval, score it." | Langfuse server | `lab.observability.langfuse` |

Rule of thumb: **OTel is the canonical span producer**; Phoenix and
Langfuse are additional consumers of those spans. Don't open parallel
SDKs — `lab.observability.tracing.span(...)` already emits the OTel
GenAI semantic-convention keys (`gen_ai.request.model`,
`gen_ai.usage.input_tokens`, ...) that Phoenix's UI lights up on.

## Wiring at app start

```python
from lab.observability.tracing import configure_tracing
from lab.observability.phoenix import init_phoenix
from lab.observability.langfuse import init_langfuse

configure_tracing(service_name="lab-agent")         # OTel + Tempo
init_phoenix(project_name="EXP-018")                # Phoenix sidecar (optional)
init_langfuse()                                     # Langfuse client (optional)
```

Both `init_phoenix` and `init_langfuse` raise `RuntimeError` when their
package isn't installed (the modules import clean). They return `False`
when the package is installed but the backend is unreachable or
unauthenticated — your app keeps running, spans still flow to Tempo.

## Local dev — bringing up the stacks

### Phoenix

```bash
# Single container, no auth, no persistence — pure trace viewer.
docker run -d --name phoenix -p 6006:6006 arizephoenix/phoenix:latest

# Then point the lab at it:
export PHOENIX_COLLECTOR_ENDPOINT=http://localhost:6006
```

Phoenix's UI lives at `http://localhost:6006`. The container ships an
OTLP gRPC receiver on 4317 — if you want Phoenix to consume our existing
OTLP exporter directly, set `LAB_OTEL_EXPORTER_URL=http://localhost:4317`
and skip `init_phoenix` entirely.

### Langfuse

Langfuse needs Postgres + ClickHouse — use the upstream compose file:

```bash
# See https://github.com/langfuse/langfuse for the maintained compose.
# Self-hosted typical layout:
git clone https://github.com/langfuse/langfuse-docker
cd langfuse-docker
docker compose up -d

# Server lives at http://localhost:3000 — create a project in the UI,
# then copy the public + secret keys.
export LANGFUSE_HOST=http://localhost:3000
export LANGFUSE_PUBLIC_KEY=pk-lf-...
export LANGFUSE_SECRET_KEY=sk-lf-...
```

`init_langfuse()` reads the env vars by default; pass `host` / `public_key`
/ `secret_key` kwargs to override.

## Env vars

| Env var                          | Used by   | Default                 | Notes                                   |
|----------------------------------|-----------|-------------------------|-----------------------------------------|
| `LAB_OTEL_EXPORTER_URL`          | tracing   | `http://localhost:4317` | Tempo OTLP. `none` disables export.     |
| `LAB_OTEL_SAMPLE_RATIO`          | tracing   | `1.0`                   | Trace sample ratio in `[0, 1]`.         |
| `LAB_MLFLOW_URL`                 | mlflow_mirror, tracing | unset       | Lab MLflow endpoint.                    |
| `LAB_MLFLOW_TRACE`               | tracing   | `1`                     | `0` disables MLflow trace dual-emit.    |
| `PHOENIX_COLLECTOR_ENDPOINT`     | phoenix   | `http://localhost:6006` | Phoenix UI / collector.                 |
| `PHOENIX_PROJECT_NAME`           | phoenix   | `lab`                   | Phoenix project label.                  |
| `LANGFUSE_HOST`                  | langfuse  | `http://localhost:3000` | Langfuse server.                        |
| `LANGFUSE_PUBLIC_KEY`            | langfuse  | unset                   | Required for any Langfuse write.        |
| `LANGFUSE_SECRET_KEY`            | langfuse  | unset                   | Required for any Langfuse write.        |

## Optional install

Phoenix + Langfuse are declared in
`packages/lab-observability/pyproject.toml` under the `observability`
extras group. From the workspace root:

```bash
uv sync --extra observability
```

Both modules pass `is_available()` only when (a) the package is
installed AND (b) the backend answers a TCP ping AND (c) auth is set up
where the backend needs it. A `False` return is a graceful skip, not an
error.

## Integration sketch — full GenAI call

```python
from lab.observability.tracing import span, current_span_attrs
from lab.observability.langfuse import log_trace

with span(
    "litellm_call",
    **{
        "lab.run_id": run_id,
        "lab.model": model,
        "lab.tokens_in": prompt_tokens,
    },
):
    response = litellm.completion(model=model, messages=msgs)
    current_span_attrs(**{"lab.tokens_out": response.usage.completion_tokens})

    # Best-effort Langfuse mirror: returns trace id, or None when down.
    log_trace(
        name="litellm_call",
        input={"messages": msgs, "model": model},
        output={"choices": [c.message.content for c in response.choices]},
        metadata={"run_id": run_id},
    )
```

Phoenix needs no per-call wiring — its instrumentor attaches at
`init_phoenix(...)` time and consumes every span that flows through the
shared OTel provider.

## Related

* `observability-tracing.md` — OTel + Tempo runbook (the canonical
  span pipeline this layer sits on top of).
* `lab.observability.tracing` — OTel span helpers.
* `lab.observability.mlflow_mirror` — best-effort MLflow mirror.
* `lab.observability.phoenix` — Phoenix wiring (this runbook).
* `lab.observability.langfuse` — Langfuse client (this runbook).
