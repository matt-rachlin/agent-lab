# Campaign user decisions (defaults apply until answered; answers flip lanes)

Per plan §8 (docs/plans/plan-audit-remediation-campaign-2026-07-14.md).

| # | decision | default in effect | status |
|---|---|---|---|
| D1 | EXP-014 resurrect-or-kill | RESOLVED-INTERIM 2026-07-14: gate refused (registration slug-split) + discovery of unanalyzed 2026-06-13 legacy run (185/192 cells). Park extended to 07-21; legacy readout in campaign-2 decides resurrect-or-kill. record-claim ep4-20260714T232916Z-2daa | interim-recorded |
| D2 | L-1 FT-flywheel resurrect/kill (gates DPO/RM-trainer/verl lanes) | build deferred to campaign 3; ungated forgetting check runs in campaign 2 | OPEN |
| D3 | ADR-052 web-operator: land 191k-line branch vs downgrade status | downgrade status text now; branch NOT landed; stranded work inventoried first | OPEN — default executing |
| D4 | EXP-053f spend | gated on review of landed EXP-053c/F-051 | OPEN |
| D5 | EXP-050b GUI-Owl Q4 (80-130 GPU-h) | NOT auto-scheduled; needs explicit sign-off | OPEN |
| D6 | origin push cadence | push at every checkpoint + every 2c queue item | OPEN — default executing |

Answer by editing this file or telling any lab session; the orchestrator ledger
records the flip.

## Human-owed actions (agent cannot perform)
| action | why | command |
|---|---|---|
| Demote 616 EXP-078 cells validity_passed→raw | decode-surface void; ADR-008 forbids non-human backward transition | documented in F-063 Data-integrity block (record_transition is_human=True loop over exp 198 validity_passed run_ids) |
