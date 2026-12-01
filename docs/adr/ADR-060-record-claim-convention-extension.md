---
doc_id: adr-060-record-claim-convention-extension
title: 'ADR-060: EXP-030b record-claim convention — extended through the re-run window'
zone: lab
kind: adr
status: accepted
owner: m
created: '2026-07-10'
last_updated: '2026-07-14'
tags:
- lab
- adr
- methodology
- exp-030b
- governance
- nygard
depends_on:
- kind: doc
  target: exp-030b-deployable-drive-3wk
---

# ADR-060: EXP-030b record-claim convention — extended through the re-run window

Status: accepted. Accepted 2026-07-14 — already governs the EXP-030b re-run window opened 2026-07-13. (Drafted 2026-07-10, the convention's original expiry date.)

## Context

The record-claim convention (introduced 2026-06-19 alongside EXP-030b, expiry
2026-07-10) required real-workflow task records to be captured with claim-level
provenance so the 3-week deployable drive could grade them. The graduation
decision — make the convention permanent, amend it, or drop it — was due today
on the drive's week-3 evidence.

That evidence does not exist in usable form: the 2026-07-10 readout
(`analysis/exp-030b/week3-readout-2026-07-10.md`) found the drive VOID — the
eval tail was stubbed for the entire window, the pre-registered abort should
have fired on 2026-06-25, and the shadow arm ran an unpinned model on 114/114
cells. The capture front-end, however, worked: 114 real task records across 13
active days were captured under the convention, and the retro-processing showed
the convention's fields were sufficient for the deterministic metrics but
missing gold-rubric fields (`answer_substrings`, `required_citation_domains`,
`forbidden_inventions`) needed by the LLM-judge gates.

Graduating a convention on evidence its own experiment voided would be exactly
the claim/evidence gap the trust ladder exists to prevent. Dropping it would
discard the one capture pipeline that demonstrably works.

## Decision

1. **Extend the convention unchanged through the EXP-030b re-run window
   (2026-07-13 → 2026-07-24, readout 2026-07-27).** The graduation decision is
   re-anchored to the re-run's week-2 readout.
2. **Amend the capture schema before the window opens**: task records gain the
   three gold-rubric fields above (optional, operator-filled at capture time)
   so the judge gates are evaluable in the re-run.
3. The re-run runs on the now-implemented eval tail (daily-eval,
   weekly-review, abort-check are real as of commit `cad7fa4`), with the
   provider pin enforced by the fixed shadow-arm provenance.

## Consequences

- No permanent methodology is minted on void evidence; the decision has a new
  dated deadline (2026-07-27) instead of lapsing silently.
- Capture-time cost rises slightly (three optional rubric fields).
- If the re-run also fails its own gates, the convention is dropped at the
  2026-07-27 readout — that outcome is pre-committed here to prevent a second
  extension by default.
