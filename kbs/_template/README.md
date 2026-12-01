---
doc_id: kbs-template
title: kbs/_template — starter for a new KB
zone: lab
kind: readme
status: active
owner: m
created: '2026-05-27'
last_updated: '2026-07-10'
last_verified: '2026-07-10'
tags:
- lab
- rag
- minio
- _templates
depends_on:
- kind: doc
  target: kbs-overview
---
# `kbs/_template/` — starter for a new KB

Copy this directory to `kbs/<new-name>/`, fill in the slots below, build the
index/chunks, then run `just kb-publish <new-name>`. See
[`kbs/README.md`](../README.md) for the full post-ADR-024 (MinIO) workflow.

## Slots to fill in `<new-name>/README.md`

- **Name** — slug used everywhere (must match directory)
- **Intent** — one paragraph describing what queries this KB should answer
- **Sources of authority** — primary docs, manpages, canonical repos
- **Out of scope** — what NOT to crawl
- **Refresh cadence** — when do we rebuild

## Slots to fill in `<new-name>/CLAUDE.md`

Agent-facing notes:
- What to retrieve when the KB is queried
- Known gaps or stale areas
- Preferred citation style in answers

## Required files after `just kb-publish <new-name>`

- `index/` — LanceDB index dir (git-ignored; uploaded to `s3://lab-corpora/<name>/index/`)
- `chunks/` — chunk JSONL (git-ignored; uploaded to `s3://lab-corpora/<name>/chunks/`)
- `.gitignore` — ignores `index/` + `chunks/`; commit it
- `manifest.json` — content manifest (per-file size + sha256 + S3 URL), written
  by `just kb-publish` via `scripts/kb_manifest.py`; **commit it**
- `manifest.yaml` — symlink to `~/db/kb/<new-name>/manifest.yaml` (build manifest)
- `CORPUS-NOTE.md` — marker recording the MinIO tracking switch (copy from `kbs/bash/`)
- `README.md` — human notes (this file, customized)
- `CLAUDE.md` — agent notes

There are **no** `.dvc` pointer files — DVC was removed by
[ADR-024](../../docs/adr/ADR-024-remove-dvc-favor-minio.md).
