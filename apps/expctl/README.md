---
doc_id: app-expctl
title: expctl — experiments + findings + ADRs browser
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

# expctl

> Three-tab browser over the lab's research docs: experiments (`EXP-NNN`),
> findings (`F-NNN`), and architecture decisions (`ADR-NNN`).

## What it shows

Single window with three switchable views (`1` / `2` / `3`):

- **Experiments** — slug, title, status, importance, last_updated, and
  whether the experiment is pre-registered per ADR-004.
- **Findings** — F-NNN newest-first with importance + claim summary.
- **ADRs** — number, title, status (proposed / accepted / superseded).

Filtering, edit-in-`$EDITOR`, and a shortcut to jump to today's daily
log.

## What it queries

Read-only filesystem walk under `/data/lab/code/docs/`:

- `docs/exp/EXP-*.md` — frontmatter parsed via `yaml.safe_load`.
- `docs/findings/F-*.md`
- `docs/adr/ADR-*.md`
- `docs/log/YYYY-MM-DD.md` (for the daily-log shortcut)

No DB hits. Pure markdown + frontmatter. Edit action shells out to
`$EDITOR` against the underlying file — that's the only write path.

## Keybindings

| Key | Action |
|-----|--------|
| `1` / `2` / `3` | Switch view: experiments / findings / ADRs |
| `/` | Filter the visible list |
| `esc` | Clear filter |
| `e` | Edit selected doc in `$EDITOR` |
| `l` | Open today's daily log |
| `r` | Refresh (re-walk docs) |
| `q` / `ctrl+c` | Quit |

## How to launch / relaunch

- Launcher script: `~/scripts/expctl` (outside repo).
- Standalone: `cd apps/expctl && uv run python -m expctl`.
- Composite: bottom-left pane of the `ops` window in the `lab-tui` tmux
  session — see `docs/runbooks/lab-tui.md`.

## Owner

m. Last-verified date in frontmatter.

## When to use this vs. `runs`

Use **expctl** when reasoning about the *design* of a campaign — what
the experiment claims, which finding it produced, which ADR it cites.
Use **runs** when reasoning about *executions* — which MLflow run scored
what, metrics over time, run-id-level diff. expctl reads markdown,
runs reads MLflow; they describe different layers of the same work.
