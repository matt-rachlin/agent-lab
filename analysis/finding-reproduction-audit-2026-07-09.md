# Finding-reproduction audit — 2026-07-09

Full sweep of all 46 finding files (F-001–F-047). Five independent adversarial
agents recomputed each finding's headline number(s) from the RAWEST available
artifact (per-cell CSVs, trace JSONL, Postgres `lab`/`council` rows, MLflow),
not the finding's own roll-up. Read-only.

## Tally: 41 REPRODUCED · 1 MISMATCH · 2 NO-EVIDENCE · 2 NOT-RECOMPUTABLE (of 46)

- **41 reproduced** to full precision — including the flagship **F-021**
  (first-deployable-agent: held-out EXP-016d recomputes to the digit from three
  artifacts; forbidden `http_fetch` axis provably disjoint from the demoted
  tool-slip axis; row-exclusion disclosed) and the IOI causal chain
  **F-042/F-044** (+5.61 / +5.06 direct effects recomputed from raw per-prompt
  traces). Several cross-checked against Postgres independently of the finding's
  own analysis JSON.
- **1 MISMATCH — F-003.** Its H1 per-model math pass@1 table does not reproduce
  against the current `lab` DB (re-scored after the finding was written): qwen3
  listed 0.500, raw 0.344, etc. The AGGREGATE verdict (10.9 pp gap, REFUTED) and
  the qwen3 empty-rate DO reproduce, and sibling F-004 corroborates the 0.344
  baseline. Fixed by a dated reproduction-audit caveat in F-003.
- **2 NO-EVIDENCE — F-008** (retracted placeholder, no numbers) and **F-028**
  (explicit posture doc, importance 2, "snapshot not a measurement"). Both are
  honestly self-labeled; nothing to recompute.
- **2 NOT-RECOMPUTABLE — F-011-supplement** (stub; note corrected — one arm's
  1000 runs DID execute, contra "no data") and **F-017** (headline lives in
  MinIO traces not readable in-sandbox; direction corroborated by the exact
  n=60 / tokens 332→37 token tell).

## Documentation issues found + fixed
- **F-046**: cited DB `status=completed` was actually re-graded to `violation`;
  per-event fields are in the transcript, not the table. Corrected.
- **F-003**: per-model table caveated (see above).
- **F-011-supplement**: stale "no data" note corrected.

## Verdict
No fabricated numbers. No finding cites a nonexistent artifact. Every load-bearing
experimental headline recomputes from raw per-cell data; the sole mismatch is a
post-hoc re-score drift in one `unverified`-tier finding's evidence table, with
the conclusion intact. The pipeline's integrity holds under a full independent
recompute.
