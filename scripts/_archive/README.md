These are historical one-shot scripts from wave-1 and wave-2 experiment phases
(EXP-001 through EXP-006, KB schema migration, MLflow backfill, KB enrichment,
and parent-child rebuild). They are preserved here for reproducibility and
audit purposes. New analysis work uses the canonical `lab analyze report <SLUG>`
CLI rather than standalone scripts.

See `docs/sops/SOP-analyzer-stats-reuse.md` for the freeze policy and the
canonical stats-helper imports new analyzers must use.

## Archived analyzers (closed experiments)

| Archived analyzer  | Owning experiment | Finding | Closed date |
|--------------------|-------------------|---------|-------------|
| analyze_exp001.py  | EXP-001           | F-001   | wave-1      |
| analyze_exp001b.py | EXP-001b          | F-001   | wave-1      |
| analyze_exp002.py  | EXP-002           | F-002   | 2026-06-15  |
| analyze_exp002b.py | EXP-002b          | F-008   | wave-2      |
| analyze_exp003b.py | EXP-003b          | F-003   | wave-2      |
| analyze_exp005.py  | EXP-005           | F-006   | wave-2      |
| analyze_exp005_followup.py | EXP-005-local-followup | F-011-supplement-local-arms | wave-2 |
| analyze_exp006.py  | EXP-006           | F-009   | wave-2      |
| analyze_exp006b.py | EXP-006b          | F-010   | 2026-06-15  |
| analyze_exp009.py  | EXP-009           | F-014 (multiseed hard) | 2026-06-15 |
| analyze_exp010.py  | EXP-010           | F-012 (brutal suite)   | 2026-06-15 |
| analyze_exp011.py  | EXP-011           | F-014-cloud-anchor-hard-suite | 2026-06-15 |

The 2026-06-15 entries were moved here by audit P7.9 (per A1 §F15). The
earlier entries were already archived in prior cleanups.
