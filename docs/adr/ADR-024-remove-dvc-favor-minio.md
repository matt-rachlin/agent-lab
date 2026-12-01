---
doc_id: adr-024-remove-dvc-favor-minio
title: 'ADR-024: Remove DVC in favor of MinIO + manifest hashes'
zone: lab
kind: adr
status: accepted
owner: m
created: '2026-06-15'
last_updated: '2026-06-15'
last_verified: '2026-06-15'
tags:
- lab
- adr
- storage
- reproducibility
- accepted
depends_on:
- kind: doc
  target: adr-001-storage-stack
- kind: doc
  target: adr-006-dvc-kb-versioning
supersedes: adr-006-dvc-kb-versioning
---

# ADR-024: Remove DVC in favor of MinIO + manifest hashes

## Status

Accepted — 2026-06-15.

Supersedes [ADR-006: DVC for KB versioning, MinIO remote](ADR-006-dvc-kb-versioning.md).

## Context

DVC was initialized in this repo on 2026-05-27 (ADR-006) to version-control
large lab artifacts against the local MinIO instance. Three weeks of
operation produced a clear picture:

- **Only one artifact family was ever DVC-tracked.** `kbs/bash/{index,chunks}`
  (~180 MB total: ~94 MiB LanceDB index + ~44 MiB chunk JSONL) were the
  sole `.dvc` pointers added to the repo. No second KB was ever onboarded.
- **Every other large artifact bypassed DVC entirely.**
  - `/data/lab/ft/out/` — ~30 GB of fine-tuning outputs.
  - `/data/lab/models/` — ~12 GB of model weights / GGUFs / HF cache.
  - MLflow PostgreSQL database — tracked runs, params, metrics.
  - MinIO buckets (`lab-artifacts`, `lab-corpora`, etc.) — used directly
    by training, eval, and analysis code.
- **Manifest v2 (audit P3.3, 2026-06-15)** in `lab.core.manifest` now
  captures sha256 of `uv.lock`, sweep YAMLs, proxy configs, model pool
  state, and FT data, addressing the reproducibility-tracking gap DVC
  was meant to fill — without any extra tooling layer.
- DVC adds operational complexity: a `dvc-s3` dep tree, `.dvc/` state, the
  `.dvc` pointer-file convention, an extra mental model on top of MinIO,
  and a separate cache (`.dvc/cache/`) that duplicates blobs already
  resident in MinIO.

The cost is paid every session ("is this DVC-tracked? do I `dvc pull` or
`mc cp`?"); the benefit accrues only to one corpus that doesn't change
often. The audit (P3.7) flagged DVC as removable.

## Decision

**Remove DVC. Use MinIO directly as the artifact store, with manifest
hashes recording provenance.**

Specifically:

- Drop `dvc>=3.67.1` and `dvc-s3>=3.3.0` from the `[dependency-groups].dev`
  group in `pyproject.toml`.
- Delete the `.dvc/` directory, `.dvcignore`, and the two `kbs/bash/*.dvc`
  pointer files. Leave the underlying `kbs/bash/index/` and `kbs/bash/chunks/`
  artifacts on disk untouched.
- Migrate the bash corpus to a MinIO-tracked layout via a one-time helper:
  `scripts/migrate-kbs-bash-to-minio.sh`. It uploads to
  `s3://lab-corpora/bash/` and writes `kbs/bash/manifest.json` capturing
  per-file path, size, sha256, and S3 URL.
- New marker doc `kbs/bash/CORPUS-NOTE.md` records the switch.
- Reproducibility tracking continues via `lab.core.manifest` v2 (run-level
  sha256 capture). Per-corpus provenance lives in the per-KB
  `manifest.json` written by the migration script.

The MinIO bucket layer survives — only the DVC tooling on top of it is
removed.

## Consequences

### Positive

- **Simpler stack.** One artifact store (MinIO), not two abstractions
  layered on it. No `.dvc/` to maintain, no pointer files to keep in sync
  with cache state, no `dvc-s3` to keep pinned.
- **Smaller dev surface.** Two fewer top-level dev dependencies; faster
  `uv sync`, smaller wheelhouse.
- **No tracking gap.** Manifest v2 already records the sha256s DVC would
  have provided for run-level reproducibility. Per-corpus content
  addressing moves into `kbs/<name>/manifest.json`.
- **mc-only mental model.** Operators use `mc cp` / `mc mirror` /
  `mc ls` against MinIO, which is the same toolchain used everywhere
  else in the lab.

### Negative

- **Lose DVC's per-file pull-on-demand semantics.** A fresh checkout no
  longer offers `dvc pull <pointer>` to materialize a single artifact.
  Mitigation: `kbs/bash/manifest.json` provides explicit `s3_url` per
  file; `mc cp --recursive lab/lab-corpora/bash/ kbs/bash/` (or a future
  `lab kb pull bash` wrapper) restores the corpus deterministically.
- **kbs/bash migration is one-time work.** The migration script handles
  it idempotently — re-running uploads only changed files and rewrites
  the manifest from scratch. The script defers the actual upload to a
  shell with `mc` configured against MinIO (out of scope for the audit
  shell).
- **ADR-006 is superseded but not redacted.** It remains in the doc
  graph as historical context with a forward link here.

## See also

- [ADR-001](ADR-001-storage-stack.md) — original storage stack pick.
- [ADR-006](ADR-006-dvc-kb-versioning.md) — superseded.
- [`scripts/migrate-kbs-bash-to-minio.sh`](../../scripts/migrate-kbs-bash-to-minio.sh)
  — one-time migration helper.
- [`kbs/bash/CORPUS-NOTE.md`](../../kbs/bash/CORPUS-NOTE.md) — per-corpus
  tracking note.
