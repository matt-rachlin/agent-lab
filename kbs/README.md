---
doc_id: kbs-overview
title: kbs/ — MinIO-tracked knowledge bases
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
- reference
depends_on:
- kind: doc
  target: code-readme
  mode: reference
- kind: doc
  target: adr-024-remove-dvc-favor-minio
---
# `kbs/` — MinIO-tracked knowledge bases

Knowledge bases (KBs) feed `lab.rag` retrieval. Each KB has heavy artifacts
(LanceDB index, chunk JSONL) that don't belong in git. Since
[ADR-024](../docs/adr/ADR-024-remove-dvc-favor-minio.md) (2026-06-15) we track
them **directly in MinIO** with a per-corpus `manifest.json` recording
per-file size + sha256 + S3 URL. DVC (ADR-006) has been removed — there are no
`.dvc` pointer files, no `.dvc/` cache, and `dvc`/`dvc-s3` are gone from
`pyproject.toml`.

## Layout per KB

```
kbs/<name>/
├── index/            # NOT git-tracked (LanceDB); lives in MinIO
├── chunks/           # NOT git-tracked (JSONL); lives in MinIO
├── .gitignore        # git-tracked; ignores index/ + chunks/
├── manifest.json     # git-tracked; per-file size + sha256 + S3 URL (content address)
├── manifest.yaml     # convenience symlink → ~/db/kb/<name>/manifest.yaml (build manifest)
├── CORPUS-NOTE.md    # marker recording the MinIO tracking switch (per ADR-024)
├── README.md         # human notes for this KB (git-tracked)
└── CLAUDE.md         # agent-facing notes (git-tracked)
```

`~/db/kb/<name>/index` and `~/db/kb/<name>/chunks` are symlinks pointing back
into this repo so existing consumers (`lab.rag`, integration tests) keep
working unchanged. (Production KBs that live wholly under `~/db/kb/` — e.g.
`lab-papers`, `mathlib4` — instead carry their own `manifest.json` in that
directory, written by `scripts/kb_manifest.py`.)

## Two manifests, two jobs

| File | Written by | Records |
|---|---|---|
| `manifest.yaml` (build manifest) | the KB builder (`scripts/build_*_kb.py`) | embedding model, chunker config, doc/chunk counts, build budget |
| `manifest.json` (content manifest) | `scripts/kb_manifest.py` | per-file path, byte size, sha256, and (when uploaded) `s3_url` + an `upload` block |

The content manifest is what replaces DVC's per-file hashing. It is the source
of truth for "do the local files match what's in MinIO."

## What we track vs. don't

| Tracked in MinIO (`s3://lab-corpora/<name>/`) | Not tracked |
|---|---|
| `kbs/<name>/index/` (LanceDB index, ~90 MiB+) | `~/db/kb/<name>/sources/` (refetchable from URLs in the build manifest) |
| `kbs/<name>/chunks/*.jsonl` (chunked + embedded text) | `~/db/kb/<name>/build.log`, `agent-trace/` (transient) |
| `kbs/<name>/manifest.json` (content address, in git) | `~/db/kb/<name>/sources/normalized/*.md` (derived) |

We deliberately do not version the raw sources — the build manifest records
each source URL + sha256, and rebuilding the KB regenerates the same chunks.

## Adding a new KB

1. Copy `_template/` to `kbs/<new-name>/` and fill in `README.md` + `CLAUDE.md`.
2. Build the KB the usual way (`scripts/build_<name>_kb.py` or equivalent),
   producing `~/db/kb/<new-name>/index/` and `~/db/kb/<new-name>/chunks/`.
3. Move the data into the repo and symlink it back:
   ```bash
   mv ~/db/kb/<name>/index   kbs/<name>/index
   mv ~/db/kb/<name>/chunks  kbs/<name>/chunks
   ln -s /data/lab/code/kbs/<name>/index   ~/db/kb/<name>/index
   ln -s /data/lab/code/kbs/<name>/chunks  ~/db/kb/<name>/chunks
   ln -s ../../../../../home/user/db/kb/<name>/manifest.yaml \
         kbs/<name>/manifest.yaml
   ```
4. Publish to MinIO (uploads `index/` + `chunks/` to `s3://lab-corpora/<name>/`
   and writes `kbs/<name>/manifest.json` with the upload recorded):
   ```bash
   just kb-publish <name>
   ```
5. Commit the content manifest + gitignore:
   `git add kbs/<name>/manifest.json kbs/<name>/.gitignore`.

## Refreshing an existing KB

After rebuilding the index/chunks, re-publish (re-uploads changed files and
rewrites the manifest) and commit:

```bash
just kb-publish <name>
git commit -m "kb(<name>): refresh ($(date +%Y-%m-%d))"
```

## Verifying / pulling

```bash
just kb-list                 # KBs that carry a manifest.json
just kb-status               # compare on-disk sha256 against manifest.json
just kb-pull <name>          # mc cp lab/lab-corpora/<name>/ → kbs/<name>/
```

Regenerate a content manifest for any KB directory directly:

```bash
# Local-only (no upload): production KBs under ~/db/kb/
uv run python scripts/kb_manifest.py ~/db/kb/<name>

# Recording a completed MinIO upload:
uv run python scripts/kb_manifest.py kbs/<name> --bucket lab-corpora --prefix <name> --uploaded
```

## Cross-machine reproducibility

```bash
git clone <repo> /path/to/lab-code
cd /path/to/lab-code
mc alias set lab http://localhost:9000 <ACCESS_KEY> <SECRET_KEY>   # MinIO creds
just kb-pull <name>
```

After the pull, each file's sha256 must match its `manifest.json` entry
(`just kb-status` checks this).

## See also

- [ADR-024](../docs/adr/ADR-024-remove-dvc-favor-minio.md) — DVC removed in favor of MinIO + manifest hashes (supersedes ADR-006)
- [ADR-006](../docs/adr/ADR-006-dvc-kb-versioning.md) — superseded (historical)
- [`justfile`](../justfile) — `kb-publish`, `kb-pull`, `kb-list`, `kb-status`
- [`scripts/kb_manifest.py`](../scripts/kb_manifest.py) — content-manifest generator
- [`_template/`](_template/) — starter files for a new KB
