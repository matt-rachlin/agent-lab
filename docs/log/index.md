---
doc_id: log-index
title: 'Daily logs index'
zone: lab
kind: guide
status: active
owner: m
created: '2026-05-25'
last_updated: '2026-06-15'
last_verified: '2026-06-15'
tags: [lab, log, index]
depends_on:
- kind: doc
  target: lab-docs-index
---
# Daily logs

One file per day. The daily log is the working ledger — what was
intended, what got done, where the day got stuck, what's left for
tomorrow. It is the source-of-truth narrative thread that ADRs, EXP
docs, and findings later get harvested from.

The directory is a flat list of `YYYY-MM-DD.md` files plus this index
and (occasionally) `_reconstruction-*.md` docs that summarise windows
where no daily logs were written. The auto-listing from
`mkdocs-awesome-pages-plugin` renders the files newest-first; always
have today's open.

## Entry shape

Each daily log follows the five-section template:

| Section | Purpose |
|---|---|
| `## Intent` | what I'm trying to get done today |
| `## Did` | what actually landed |
| `## Stuck on` | what's blocking; gets harvested into experiment docs and ADRs |
| `## Notes` | observations that don't fit elsewhere |
| `## Tomorrow` | rolling handoff to the next session |

One to three paragraphs per section. Verbatim quotes from terminal
output and link references are welcome — the log is for the future
reader (often me), not a polished writeup.

## Conventions

| Field | Shape | Notes |
|---|---|---|
| `doc_id` | `log-YYYY-MM-DD` | matches filename |
| `kind` | `daily-log` | (the index itself is `kind: guide`) |
| `status` | `active` | logs stay active forever; never archived |
| `created` / `last_updated` / `last_verified` | YYYY-MM-DD | usually same date as filename |

## How to add a log entry

```bash
lab today           # opens today's log, scaffolds if missing
# or:
lab log new         # explicit scaffold-only
```

The scaffold creates `docs/log/<today>.md` from the template if it
doesn't exist; if it does, it just prints the path. Lowers friction
without blocking commits.

## Cross-links

- Charter: [`../charter.md`](../charter.md)
- Roadmap: [`../roadmap-2026-06.md`](../roadmap-2026-06.md)
- Operating manual: [`../../CLAUDE.md`](../../CLAUDE.md) §"Session protocol"
- Daily log composer TUI: `today` (see CLAUDE.md §"TUI suite")
