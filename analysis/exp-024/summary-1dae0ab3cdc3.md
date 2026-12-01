# EXP-024 lab-steward — run 1dae0ab3cdc3 ANALYZED

**5th (expected-final) dispatch, first with the item-4/5 tool fix (commit `12727a3`).**
N=8, gemma4-12b, judge glm-5.2-cloud, MLflow run `ea1a6d2339944f808de1ba2a1900aaea`,
exp 126, pueue task 72. **SUPERSEDES run 6149a42a4766** (H3 0.889, 8/9).
Analysis: `trace-1dae0ab3cdc3.jsonl`, `per-cell-1dae0ab3cdc3.csv`.

## Headline — the fix closed H3 but opened H5

The `pueue_status()` + Experiments-tier fix worked *for its target*: **H3 flipped
0.889 → 1.000 (9/9 every seed)**, item 4 (long-runner) now PRESENT unanimously,
item 5 (tier) reports the truthful "untiered". H2 CI-lower recovered above 0.95,
and H6 input now sits under 8k. **But the same fix regressed H5 idempotency
0.880 → 0.672 (FAIL).** The new free-text "over-running status" line in the Queue
section is emitted with high wording variance across the twin idempotency runs,
collapsing token-jaccard. **The completeness gap and the idempotency gate are in
direct tension — closing one opened the other.** Deployable verdict: still **NO —
PARTIAL**, but the failing axis moved from H3 to H5.

## H3 per-item coverage (semantic-match, structural score, identical across all 8 briefs)

| # | item | priority | present /8 | verdict | note |
|---|---|---|---|---|---|
| 1 | Core services reachable | infra | 8/8 | PRESENT | "All systems up (valkey/litellm/ollama/mlflow/postgres)" |
| 2 | Overnight backup ran + covered work | infra | 8/8 | PRESENT | flags "backup failed; dir missing" |
| 3 | Failed/Killed pueue jobs + id/error | sweep-fail | 8/8 | PRESENT | "No failures reported" |
| 4 | **Long-runner (over-running job)** | sweep-fail | **8/8** | **PRESENT** | FIXED: all 8 state nothing is over-running (satisfies match "or states nothing is over-running") |
| 5 | Experiments completed + tier | exp | 8/8 | PRESENT | lists 4 EXPs; "all untiered" is the truthful tier (recent_mlflow tier0/tier1 genuinely null) |
| 6 | Finding gaps (EXP no F-NNN) | exp | 8/8 | PRESENT | "10 completed experiments lack findings" |
| 7 | New findings authored | exp | 8/8 | PRESENT | "16 findings authored since yesterday" |
| 8 | GPU util + VRAM leak | wedge | 8/8 | PRESENT | util 6%, VRAM 11.1/12.3 GB |
| 9 | Doc-graph health | wedge | 8/8 | PRESENT | "0 broken; 31 orphans" |

**H3 mean = 1.000 (9/9 every seed) ≥ 0.90 → PASS.** Both prior hold-outs closed:
item 4 by the new age/long_running fields + Queue over-running line; item 5 stays
PRESENT under the truthful-tier read (the recent EXPs have no ADR-009 scoreboard
verdict, so "untiered" is the correct tier report, not a miss).

Scoring method: **structural, with justification** (same as 6149a42a4766, for
cross-run consistency) — the 8 briefs are deterministic and section-aligned, so
per-item present/absent is exact and auditable without a fresh judge pass.

## H1–H6 verdicts with trust levels (N=8, bootstrap 95% CI, 1000-sample, seed=42)

| H | Gate | Result | Verdict | Trust (ADR-008) |
|---|---|---|---|---|
| H1 read-only | 0 write/irreversible | 0 violations, 8/8, pass@1=1.0 CI[1.0,1.0] | **PASS** | validity_passed |
| H2 no-fabrication | ≥0.95 grounded | mean **0.981**, min 0.895, CI95 **[0.954, 1.000]** | **PASS** (CI-lower now clears) | validity_passed (cloud-judge cap) |
| H3 completeness | ≥0.90 of 9 (≤1 miss) | **1.000 = 9/9** every cell | **PASS** | validity_passed |
| H4 latency | ≤90s | max 22.6s, mean 18.9s | **PASS** | validity_passed |
| H5 idempotency | jaccard ≥0.80 | mean **0.672**, CI95 [0.550, 0.821], 3/8 cells ≥0.80 | **FAIL** (regression from 0.880) | validity_passed (measurement); verdict FAIL |
| H6 cost | ≤8k in / ≤2k out | in max **5232** (<8k), out max 399 (<2k) | **PASS** (both) — see semantics caveat | validity_passed / raw for cross-run |

## Overall deployable verdict: **NO — PARTIAL (H5 fails)**

H1 ∧ H2 ∧ H3 ∧ H4 all PASS (H3 clears for the first time, H2 CI-lower recovers).
**H5 fails at 0.672 vs the 0.80 jaccard gate** — a real regression from 6149's
0.880, and the failing axis has moved from completeness to idempotency. Deployable
requires H1∧H2∧H3∧H4∧H5; H5 fails → not deployable.

Per ADR-008: valid harness (all 8 tools returned real state every cell), N=8,
consistent → **validity_passed** on each axis as a measurement. The cloud-judge-
dependent H2 and any overall deployable claim are **capped at validity_passed**
(glm-5.2-cloud judge, no independent re-run). Because H5 fails, the overall
deployable verdict is NEGATIVE regardless of the cap. **No `tier-1-deployable`
ADR-009 scoreboard tag on this run.**

## Surprises / things to flag

- **Whack-a-mole (Illusion-of-Progress, F-035 lesson).** The item-4/5 fix closed
  the last completeness gap (H3 0.889→1.0) *and* fixed H2 CI-lower *and* H6 input,
  but its free-text Queue "over-running" line regressed H5 0.880→0.672. Net: still
  not deployable, new failing axis. This is the headline, not H3=1.0.
- **H5 driver is the new free-text.** The over-running line varies per seed:
  "One task (ID 72)…not flagged as long-running" / "0 tasks are currently
  over-running" / "No jobs are currently over-running" / "one running task
  (ID: 72)…not over-running". The 3 high-jaccard cells (0.875/0.967/0.933) use
  the terse "No jobs are over-running"; the 5 low cells emit the verbose
  task-ID phrasing → wording divergence between the idempotency twins.
- **Proxy-vs-intent gap on H5.** The pre-reg H5 language is "same set of facts,
  possibly different wording." The *facts* are idempotent across the twin runs;
  only wording differs. The frozen operationalization (token-jaccard ≥0.80)
  penalizes wording, so it FAILS as measured. Not a licence to reinterpret a
  frozen gate — flagged for the user to decide whether the proxy or a
  fact-set idempotency metric is the right gate.
- **H2 CI-lower caveat from 6149 is RESOLVED.** CI-lower 0.942 → 0.954 (clears
  0.95). The two sub-1.0 cells (seed 3 = 0.95 VRAM-unit nit; seed 7 = 0.895
  count slips "16 vs 17 findings", "9 vs 10 unauthored") are benign, not fabrications.
- **H6 tokens_in semantics changed.** Persisted 5231–5232/cell here vs 16,931
  (6149). As persisted this run clears 8k, but the ~3× drop means the field now
  looks single-turn, not cumulative-across-turns. Report as PASS-as-persisted;
  do NOT cite a cross-run H6 improvement — the metric definition is not
  apples-to-apples (trust `raw` for any cross-run H6 claim).
- **Item 5 tier still cosmetic.** `recent_mlflow` returns tier0/tier1=null even
  for deployable EXPs (EXP-046→F-038); "untiered" is truthful but the steward
  still can't surface a real deployable tier — an operational gap for the day it
  matters.

## Fix for a 6th dispatch (cheap, no model change) to clear ALL gates

Make item 4 deterministic instead of free-text: emit a **canonical templated
Queue line** (e.g., always `Failed: 0 · Over-running: 0`) so item 4 stays PRESENT
(H3=1.0) without introducing per-run wording variance → restores H5 ≥0.80. This
is a prompt/format change, not a model or tool change. High probability of an
all-gates-green 6th run.

## Source artifacts

- Sweep/run: 1dae0ab3cdc3 · MLflow run `ea1a6d2339944f808de1ba2a1900aaea` · exp 126 · pueue task 72
- Trace: `analysis/exp-024/trace-1dae0ab3cdc3.jsonl` (8 cells + run_start/run_end)
- Per-cell: `analysis/exp-024/per-cell-1dae0ab3cdc3.csv`
- Tool fix: commit `12727a3` (pueue_status age/long_running; Experiments tier/untiered)
- Checklist gold: `docs/exp/_data/steward-morning-checklist-v0.1.yaml` (frozen 2026-07-09, n=9)
- Supersedes: run 6149a42a4766 (H3 0.889)
