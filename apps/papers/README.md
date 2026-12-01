---
doc_id: app-papers
title: papers — reading queue for ~/lab/papers/ (launcher is `paperq`)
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

# papers

> Reading queue for `~/lab/papers/*.md`: status (queued / reading /
> done), priority, arxiv URL launch, and scaffold-from-arxiv-id.

Launcher binary is named `paperq` (not `papers`) to avoid clashing
with GNOME's `papers` PDF viewer on Fedora.

## What it shows

- List of paper notes under `~/lab/papers/*.md` with frontmatter:
  status, priority, title, arxiv id, last_updated.
- Four status filter views (`1` / `2` / `3` / `4`):
  all / queued / reading / done.
- New-from-arxiv flow that scaffolds a markdown note from an arxiv id
  or URL.

## What it queries

Read-only:

- Filesystem walk of `~/lab/papers/*.md` with `yaml.safe_load`
  frontmatter.

Read-write:

- `n` shells out to fetch arxiv metadata via `httpx.get(...)` against
  the arxiv API, then writes a new `~/lab/papers/<slug>.md` with
  pre-filled frontmatter.
- `s` rewrites a paper's `status` frontmatter field (queued ↔ reading
  ↔ done cycle).
- `e` opens the file in `$EDITOR`.
- `o` opens the arxiv URL in the default browser (`xdg-open`).

## Keybindings

| Key | Action |
|-----|--------|
| `1` / `2` / `3` / `4` | Filter status: all / queued / reading / done |
| `/` | Filter by title |
| `esc` | Clear filter |
| `n` | New paper from arxiv id / URL |
| `s` | Cycle status (queued → reading → done) |
| `e` | Edit in `$EDITOR` |
| `o` | Open arxiv URL |
| `r` | Refresh |
| `q` | Quit |

## How to launch / relaunch

- Launcher script: `~/scripts/paperq` (outside repo). The launcher is
  `paperq` (not `papers`) to avoid GNOME's PDF viewer of the same name.
- Standalone: `cd apps/papers && uv run python -m papers`.
- Composite: own window in the `lab-tui` tmux session (window name
  `paperq`) — see `docs/runbooks/lab-tui.md`.

## Owner

m. Last-verified date in frontmatter.

## When to use this vs. just `vim ~/lab/papers/<paper>.md`

Direct edit is right when you know the paper. **papers** is right
when triaging the queue — what's queued, what's mid-read, scaffolding
a new note from an arxiv URL without leaving the TUI. Status filtering
makes "what should I read next" a 2-keystroke question.
