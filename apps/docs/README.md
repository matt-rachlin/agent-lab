---
doc_id: app-docs
title: docs — doc-graph browser (m docs orphans / gap / verify)
kind: app-readme
status: active
last_verified: 2026-06-15
zone: lab
owner: m
created: '2026-06-15'
last_updated: '2026-06-15'
depends_on:
- kind: doc
  target: apps-readme
  mode: reference
---

# docs

> Browse the lab's doc-graph health: orphans (unreferenced docs), gap
> (missing dependents), lint errors, and re-verification status.
> Frontend to `m docs`.

## What it shows

Four switchable views (`1` / `2` / `3` / `4`):

- **All** — every doc with id, kind, status, last_verified, depends_on.
- **Orphans** — docs no other doc depends on.
- **Gap** — docs whose declared dependencies don't resolve.
- **Lint errors** — frontmatter / link issues from `m docs scan`.

Action keys verify, touch (mark dependents for re-verification), edit
in `$EDITOR`, and show the link graph for the selected doc.

## What it queries

Read-only against the doc-graph SQLite database:

- `~/db/m/docs.db` — opened read-only (`mode=ro` URI). See
  `~/docs/specs/2026-05-26-doc-meta-spec.md` for the schema.

Read-write (action keys):

- Shells out to `m docs verify <id>` and `m docs touch <id>`.
- `e` opens the underlying file in `$EDITOR`.

Note: the `m docs` CLI must be on `PATH`. Per P6.1 audit work, ensure
that's installed.

## Keybindings

| Key | Action |
|-----|--------|
| `1` / `2` / `3` / `4` | All / orphans / gap / lint errors |
| `/` | Filter |
| `esc` | Clear filter |
| `v` | Verify selected doc (`m docs verify`) |
| `t` | Touch selected doc (`m docs touch`) |
| `e` | Edit in `$EDITOR` |
| `l` | Show link graph for selected doc |
| `r` | Refresh |
| `q` | Quit |

## How to launch / relaunch

- Launcher script: `~/scripts/docs` (outside repo).
- Standalone: `cd apps/docs && uv run python -m lab_docs`.
- Composite: own window in the `lab-tui` tmux session — see
  `docs/runbooks/lab-tui.md`.

## Owner

m. Last-verified date in frontmatter.

## When to use this vs. `m docs` CLI

The CLI is right for scripts and grep-piping. **docs** is right when
sweeping for doc-health issues interactively — orphans → fix → re-scan
→ check gap. Filtering by view + selecting + verifying is much faster
than chained CLI calls.
