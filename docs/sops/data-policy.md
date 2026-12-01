---
doc_id: sop-data-policy
title: SOP — Data policy on RAID0 + backup expectations
kind: sop
status: active
authored: 2026-06-15
last_verified: 2026-06-15
zone: lab
owner: m
created: '2026-06-15'
last_updated: '2026-06-15'
depends_on:
- kind: doc
  target: adr-024-remove-dvc-favor-minio
- kind: doc
  target: exp-013-r3-hard-n8
- kind: doc
  target: exp-013
- kind: code
  target: scripts/audit-P7.5-archive-sibling-dirs.sh
- kind: code
  target: scripts/backup.sh
---

# Data policy — RAID0 + backups

`/data/lab/` lives on a RAID0 volume (per `~/.claude/CLAUDE.md` "System")
— no redundancy. Per the global instructions: "contents are
re-downloadable" — but only some contents actually are.

This SOP captures which artifacts are RAID0-acceptable as ephemeral vs.
which MUST be backed up.

## RAID0-acceptable (ephemeral)

These can be regenerated cheaply from upstream sources:

- `~/.cache/huggingface/hub` — HF model weights; re-pull from HF.
- `/data/lab/models/{hf,awq}/` — same.
- `/data/lab/containers/storage/` — Podman image layers; re-pull.
- `/data/lab/vendor/` — vendored upstream code; `git clone`.
- `/data/lab/services/{prometheus-data,tempo-data,grafana-data}/` — TSDB
  runtime state; lossy by design.
- `/data/lab/tmp/` — explicitly transient (auto-pruned by `lab-tmpwatch`
  per audit P7.4).
- MLflow run scalars/params/metrics are in Postgres `mlflow` DB which is
  backed up by `just backup`, NOT on RAID0 ephemera.

## REQUIRES backup (non-re-downloadable)

These represent real lab work that cannot be cheaply regenerated:

- `/data/lab/ft/out/` (~30 GB at audit time) — fine-tune artifacts.
  Producing the q4_k_m artifact alone is ~6-10 GPU-hours.
- `/data/lab/ft/data/train_mix.jsonl` (~85 MB) — the EXP-013 training mix.
  Without it, the FT model's training-data provenance is lost.
- `/data/lab/ft/data/lab_trajectories.jsonl` — the lab's rejection-sampled
  SFT corpus.
- `/data/lab/ft/data/*.stats.json` — accompanying per-source / per-reason
  counters.
- `/data/lab/services/minio-data/` — MLflow artifact store, lab corpora
  (`kbs/bash/` per ADR-024), any cached HF datasets we don't want to
  re-pull. Compose stack bind-mount.
- `/data/lab/services/pg-data/` — Postgres on-disk state for `lab` +
  `mlflow` databases. The `just backup` recipe captures PG dumps to
  `/mnt/backup/lab/daily/`.
- `/data/lab/code/.git/` — repo history. Pushed to `origin` (public
  GitHub), but local-only branches are at risk.

## Current backup setup

- **`just backup`** runs `scripts/backup.sh` nightly: 3 PG dumps + 2
  MinIO bucket mirrors + git bundle, to `/mnt/backup/lab/daily/`.
- **FT artifacts are NOT in `just backup`** as of 2026-06-15. The audit's
  one-time recommendation is `rsync /data/lab/ft/out/ <destination>` —
  destination per user (external disk, cloud, off-site MinIO).

## Audit P7.6 — one-time FT backup

The FT artifacts at `/data/lab/ft/out/` represent the lab's strongest
empirical result (EXP-013 / qwen3-4b-ft-toolcall). They are 30 GB of
non-re-downloadable work on a single disk in RAID0.

**Action queued for the user:**

1. Pick a backup destination (one of):
   - `~/backup/ft-out-2026-06-15/` (home dir, NOT RAID0)
   - external USB / network drive
   - MinIO `s3://lab-ft-backups/` (if such bucket exists)
   - `dvc push` to a remote (but ADR-024 retired DVC, so this requires
     re-initializing for ft/ specifically)
2. Run the rsync once:
   ```bash
   rsync -av --progress /data/lab/ft/out/ <destination>/
   ```
3. Update this SOP with the destination + verification command.
4. Add a periodic cadence — every FT run produces new artifacts;
   `just backup` should be extended to capture them too. Open follow-up.

## Audit P7.5 — sibling-dir archive

The portfolio sweep helper at
`scripts/audit-P7.5-archive-sibling-dirs.sh` reports ~530 MB of safe
candidates (bridge-v0, perception). The dry-run records the soft-ref
status for gui, memdom, askdom, harbor-agents, grounding — those need
human review before archive.

## Frequency

- This SOP itself: review quarterly; bump `last_verified`.
- `just backup`: nightly via timer.
- One-time FT backup: every time a non-trivial FT run produces new
  artifacts under `/data/lab/ft/out/`.
