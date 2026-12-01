---
doc_id: sop-adr-triage
title: ADR triage cadence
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
  target: sops-index
---

# SOP: ADR triage cadence

ADRs that linger in `draft`/`proposed` pile up as decision debt. This SOP
keeps the queue drained on a weekly rhythm.

## Weekly triage (Friday)

1. List ADRs with `status: draft` or `status: proposed` whose `created`
   date is more than **14 days** ago:

   ```bash
   for f in /data/lab/code/docs/adr/ADR-*.md; do
     status=$(awk '/^---/{c++; next} c==1 && /^status:/{print $2; exit}' "$f")
     created=$(awk '/^---/{c++; next} c==1 && /^created:/{print $2; exit}' "$f")
     case "$status" in
       draft|proposed)
         age_days=$(( ( $(date +%s) - $(date -d "${created//\'/}" +%s) ) / 86400 ))
         (( age_days > 14 )) && echo "$age_days  $(basename $f)  $status"
         ;;
     esac
   done | sort -rn
   ```

2. For each row, force a disposition. The only legal outcomes are:

   | Outcome | Frontmatter change |
   |---|---|
   | Accept | `status: accepted` |
   | Reject | `status: rejected` (plus reason in `## Status` body) |
   | Supersede | `status: superseded-by-ADR-NNN` |
   | Park | `status: parked` (one-line "why still proposed" note) |
   | Extend | bump `created:` is NOT allowed; instead add a `kill_date:` ≤14 days out |

3. **Extension cap.** An ADR can carry an explicit `kill_date:` at most
   **twice**. On the third Friday in a row that the ADR still does not
   have a final disposition, it auto-kills: set `status: rejected` with
   a note "auto-killed by ADR triage SOP after 3 extensions."

## Watchdog scope extension — EXP docs

Per audit P6.7, the same Friday loop also catches experiment docs that
have lingered in `Status: planned` for more than **7 days**. The
triage owner (m) decides per-experiment whether to:

- run it,
- move it to `Status: deferred` with a one-line reason, or
- close it as cancelled (`Status: cancelled`).

EXP docs do not get the 14-day grace ADRs do, because experiments have
seasonality (they get harder to start the longer they sit).

## Output artefacts

Each triage Friday produces a short-lived
`/data/lab/code/docs/adr/_triage-YYYY-MM-DD.md` capturing the table
that was triaged and what was decided. These docs are deleted when the
next triage's queue is empty (typically two Fridays later).

## Pointers

- Reference: `_audit/20260615T164700Z/fixes/A7-docs-continuity.md`
  R-A7-05 (first-pass triage 2026-06-15).
- Reference: `_audit/20260615T164700Z/fixes/A8-*.md` Fix 5 (watchdog).
- First-pass triage doc: `docs/adr/_triage-2026-06-15.md`.
- Nygard template: `docs/adr/_templates/adr.md`.
