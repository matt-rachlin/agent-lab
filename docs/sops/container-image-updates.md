---
doc_id: sops-container-image-updates
title: 'SOP: Container image updates (compose.yml)'
zone: lab
kind: sop
status: active
owner: m
created: '2026-06-15'
last_updated: '2026-06-15'
last_verified: '2026-06-15'
tags:
- lab
- sop
- containers
- reproducibility
depends_on:
- kind: doc
  target: adr-015-sglang-serving
- kind: code
  target: scripts/pin-compose-digests.sh
---

# SOP: Container image updates (compose.yml)

**Purpose:** keep `services/compose.yml` reproducible across hosts and
across time. Floating tags (`:latest`, `:main-stable`) are the default
worst-case for reproducibility; this SOP gates every bump on a writeup
plus a sweep replay so we never lose causal chain on a results drift.

Added by 2026-06-15 audit P3.13 — covers F-4 of
`_audit/20260615T164700Z/findings/A3-reproducibility.md`.

---

## Policy (renovate-style, gated)

Every container image bump in `services/compose.yml` — except the
`litellm` service block, which is governed by the POST-SPIKE policy
in `PLAN.md` §P8.3 — requires:

1. **A writeup** in `docs/log/YYYY-MM-DD.md` naming the old and new
   `tag@sha256:` and the upstream changelog link.
2. **A sweep replay** of at least one verified-trust experiment whose
   runtime touches the bumped service (e.g. anything writing artifacts
   to MinIO, anything emitting traces to Tempo). Compare the verdict
   tier; flag any non-trivial delta in the writeup.
3. **The compose.yml change** must use the immutable form
   `tag@sha256:<digest>`, never a bare tag. Use
   `scripts/pin-compose-digests.sh` to capture the currently-pulled
   digest after `podman pull`.

Renovate-style automation is out of scope for the lab; the workflow is
manual but the gate is non-negotiable.

---

## Workflow

```bash
# 1. Pull the new tag manually on the box.
podman pull docker.io/grafana/grafana:v12.1.0

# 2. Edit compose.yml: change the image: line to the new tag (no digest yet).

# 3. Capture digests (rewrites every non-litellm service with current sha256).
bash /data/lab/code/scripts/pin-compose-digests.sh

# 4. Bring services back up and verify health.
just services-down && just services-up
podman ps --filter "label=app=lab"

# 5. Replay a representative sweep; record the verdict-tier delta in
#    docs/log/YYYY-MM-DD.md alongside the upstream changelog link.

# 6. Touch the doc graph so dependents revalidate.
m docs touch sops-container-image-updates
```

---

## Why not just `:latest`?

Floating tags repoint silently. A future audit looking at the lab's
results-of-record cannot tell whether a regression was caused by code,
data, or a transparent grafana/minio/searxng bump that landed on the
same week. Pinning by digest reduces that to: any bump is a deliberate,
logged event, and the lab can always reconstruct what container code
produced what artifact.

---

## Exceptions

- `litellm` — POST-SPIKE per `PLAN.md` §P8.3; do not auto-pin until the
  ADR-015 SGLang spike concludes and PLAN.md is updated.
- One-off debug containers spun up manually outside `compose.yml` —
  not in scope.
