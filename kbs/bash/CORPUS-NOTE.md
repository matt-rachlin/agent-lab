---
doc_id: kbs-bash-corpus-note
title: kbs/bash — corpus tracking note
zone: lab
kind: note
status: active
owner: m
created: '2026-06-15'
last_updated: '2026-06-15'
last_verified: '2026-06-15'
tags:
- lab
- rag
- minio
- reference
depends_on:
- kind: doc
  target: adr-024-remove-dvc-favor-minio
---
# `kbs/bash/` — corpus tracking note

As of 2026-06-15 ([ADR-024](../../docs/adr/ADR-024-remove-dvc-favor-minio.md)),
this corpus is tracked via MinIO + a JSON manifest, not DVC. The legacy
`index.dvc` / `chunks.dvc` pointer files have been removed. The on-disk
`index/` and `chunks/` artifacts are unchanged; provenance lives in
`kbs/bash/manifest.json` (per-file size + sha256 + S3 URL), produced by
the one-time migration helper at
[`scripts/migrate-kbs-bash-to-minio.sh`](../../scripts/migrate-kbs-bash-to-minio.sh).
Future rebuilds re-run that script to refresh the manifest and re-upload
changed files to `s3://lab-corpora/bash/`. See ADR-024 for the rationale
(DVC removed in favor of MinIO + manifest hashes; reproducibility tracking
now lives in `lab.core.manifest` v2).
