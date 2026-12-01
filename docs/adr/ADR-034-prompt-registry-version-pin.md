---
doc_id: adr-034-prompt-registry-version-pin
title: 'ADR-034: Prompt registry + version pin'
zone: lab
kind: adr
status: accepted
owner: m
created: '2026-06-18'
last_updated: '2026-07-08'
last_verified: '2026-06-18'
tags:
- lab
- adr
- prompts
- reproducibility
- mlflow
- contamination
depends_on:
- kind: doc
  target: adr-014-composition-multi-agent
- kind: doc
  target: adr-022-lab-bodies-package
- kind: doc
  target: adr-008-result-trust-lifecycle
- kind: doc
  target: exp-043-dspy-mipro-verifier-v4
references:
- kind: doc
  target: adr-031-reflexion-harness
- kind: doc
  target: adr-033-typed-message-bus
---

# ADR-034: Prompt registry + version pin

Status: accepted (2026-07-08) — de facto: lab.core.prompts + migration 012_prompt_registry.sql + prompts/ dir landed; consumed by lab-sweep config, preflight, query_rewrite. Accept gate (registry + one consumer) met.
Date: 2026-06-18
Deciders: Matt Rachlin

## Context

Prompts are inlined as Python strings in the ~38 bodies under
`packages/lab-bodies/src/lab/bodies/*`. The problems:

- **Reproducibility loss** — an MLflow run records the body name and
  the model id but not the prompt vintage. A small wording change
  silently changes the same `body × model × suite` cell's reported
  score.
- **Contamination amendment (2026-06-17)** — the contamination probe
  requires a paired orig/perturbed eval at n≥100 stratified by
  category, and the probe is only meaningful if the **prompt vintage
  is pinned** at the time of the probe. Inline prompts make this
  hard to honor.
- **DSPy / MIPRO (EXP-043)** — prompt optimization requires a
  programmatic surface that can swap a prompt in and out by version.
  Inline strings block this.

## Decision

We introduce a **prompt registry** at
`packages/lab-core/src/lab/core/prompts/` with Postgres backing.

Schema (migration NNN):

```sql
CREATE TABLE lab.prompts (
    id           BIGSERIAL PRIMARY KEY,
    name         TEXT NOT NULL,           -- e.g. 'drafter.synthesize.v3'
    version      INT NOT NULL,
    sha256       CHAR(64) NOT NULL UNIQUE,
    body         TEXT NOT NULL,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    retired_at   TIMESTAMPTZ,
    UNIQUE (name, version)
);
CREATE INDEX prompts_name_active ON lab.prompts (name) WHERE retired_at IS NULL;
```

Bodies fetch prompts by `(name, version | sha256)`:

```python
from lab.core.prompts import get_prompt

# Pin by version (sweep configs)
p = get_prompt("drafter.synthesize", version=3)

# Pin by content hash (verified-trust runs per ADR-008)
p = get_prompt("drafter.synthesize", sha="ab12...")
```

MLflow integration:

- Every LiteLLM call tagged with `prompt_sha=<sha256>` on the run.
  The trust lifecycle (ADR-008) refuses to promote to `verified` any
  run that includes a call without `prompt_sha`.
- Composition traces (per [[ADR-033]]) carry the `prompt_sha` on the
  envelope so multi-stage runs preserve provenance.

Sourcing:

- Source-of-truth lives in `prompts/` directory in the repo as
  versioned `.md` files. A `just prompts sync` task ingests new
  versions into Postgres on commit; the SHA is computed at ingest
  time and is content-addressed.
- Retirement is by setting `retired_at`; the row is never deleted.

Optional Langfuse mirror:

- The lab has not standardized on Langfuse, but the registry's table
  is shaped to mirror cleanly to Langfuse if EXP-043 motivates it.

## Migration plan

1. Land `lab.core.prompts` + the migration + `just prompts sync`.
2. For each of the 38 bodies (single PRs grouped by suite):
   - Extract inline strings to `prompts/<body>/<step>.v1.md`.
   - Replace string with `get_prompt(...)` call.
   - Update tests to use the registry.
3. Backfill MLflow runs from the last 30 days with
   `prompt_sha=unknown` so the trust gate has historical context.
4. Default-flip the trust-gate refusal once all bodies are migrated.

This is a long-tail refactor; the ADR's "accepted" gate is the
registry landing + one body migrated end-to-end, not all 38.

## Consequences

- **Easier**: contamination-probe pre-regs can pin prompt vintage in
  a single field; reproducibility regains a coordinate the lab
  currently fakes.
- **Easier**: EXP-043 DSPy/MIPRO unblocked — the optimizer has a
  versioned surface to mutate.
- **Easier**: [[ADR-031]] Reflexion's judge prompt is registered, so
  reflection quality is comparable across runs.
- **Harder**: ~38 bodies touch this refactor. Mitigation: a
  staged rollout; the registry coexists with inline strings until each
  body migrates.
- **Risk**: Postgres outage drops prompt loading. Mitigation: bodies
  cache the resolved (name, version → body) tuple per process; the
  first call hits Postgres, subsequent calls hit memory.
- **Risk**: registry becomes "yet another store the engineer must
  edit by hand". Mitigation: source of truth is the `prompts/` dir,
  Postgres is a derived index, `just prompts sync` is the only write
  path.

## Considered alternatives

- **Git SHAs only** — uses commit SHA of the prompt file as the pin.
  Works but couples vintage to commit cadence (changing whitespace
  changes the pin); content-addressed SHA-256 is cleaner.
- **Langfuse-native registry** — extra service, not yet in the stack,
  vendor coupling. The mirror option keeps it available without
  blocking on it.
- **Inline strings + a comment-tag with a version** — fragile,
  unenforceable, and doesn't survive a refactor.
- **YAML / JSON catalog, no DB** — easier to ship but loses the
  cross-run trust integration (ADR-008 can't query a flat file as
  cheaply as Postgres).

## TBD before acceptance

- The `prompts/` directory layout (per-body vs per-stage) — pin in
  the first migrated body.
- Whether `prompt_sha` joins to a `prompts` table view in the
  scoreboard SQL or stays a free-form MLflow tag.
- Langfuse mirror — decide alongside EXP-043 motivation.
