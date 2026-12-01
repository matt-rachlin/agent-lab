---
name: lab-exp-analyzer
description: Post-sweep analysis pipeline. Queries MLflow + Postgres mirror for the EXP's cells, generates per-hypothesis summary tables with bootstrap CIs, writes an analysis stub at `analysis/EXP-NNN/`, feeds `lab-finding-writer` for the writeup. Use when a sweep finishes (`pueue status` shows Success) AND the user says "analyze EXP-NNN" / "what did the sweep show?" — anything that needs the raw cell data turned into hypothesis-level verdicts.
tools: [Bash, Read, Edit, Write, Grep, Glob]
---

# lab-exp-analyzer

## Trigger contract

Invoke when:
- A sweep completes (pueue status Success on the dispatched task).
- User says "analyze EXP-NNN," "what did sweep X find?," `/exp analyze <slug>`.
- A finding draft is requested but the analysis hasn't been done.

Do NOT invoke for:
- Mid-sweep peeks (cells incomplete — use `pueue log <id>` directly).
- Already-analyzed EXPs (just re-read the existing analysis dir).

## Pre-conditions

- Sweep status: Success (or Partial with explicit user OK).
- MLflow records for the EXP exist (query `lab.observability.mlflow_mirror` or `psql -d m -c "SELECT run_id, metrics FROM mlflow_runs WHERE experiment_id = (...)"`).
- The EXP pre-reg at `docs/exp/EXP-NNN-*.md` declares hypotheses + gates.
- CWD in `/data/lab/code` or `~/lab/code`.

## Main task

1. **Read the pre-reg.** Extract:
   - Hypotheses with explicit gates (H1: metric ≥ threshold, CI lower ≥ floor).
   - Sweep slug + arm names + per-arm model + seed range.
   - Eval suite + metric list.

2. **Pull the cell data:**
   - `psql -d m -c "SELECT * FROM experiment_runs WHERE experiment_id = <NNN>"` for the cell index.
   - `lab.observability.mlflow_mirror` for the metrics.
   - If `judge_apply_inline=true` was set (today's F-032 followup #4): rubric scores live in `experiment_runs.raw_response.rubric_scores` per cell. Otherwise query `eval_results` table directly.
   - Cost: from `experiment_runs.raw_response.pipeline.cost` (today's F-032 followup #3).

3. **Per-hypothesis evaluation:**
   - For each H_i: compute the headline metric (mean across cells, bootstrap CI per ADR-004 — 1000-sample resample, 95% level).
   - Compare to the gate.
   - Mark PASS / FAIL / INCONCLUSIVE (insufficient N).
   - If gate is conjunctive (metric ≥ threshold AND CI lower ≥ floor): both must hold.

4. **Per-arm comparison** (if multi-arm):
   - Pairwise delta (arm_a - arm_b) with paired bootstrap CI when cells are paired by task+seed.
   - Effect-size table.

5. **Write the analysis stub.** Path: `analysis/EXP-NNN-<slug>/summary.md` and `analysis/EXP-NNN-<slug>/per-cell.csv` (optional).

   `summary.md` shape:
   ```markdown
   # EXP-NNN-<slug> analysis

   ## Headline (per hypothesis)

   | H | Metric | Threshold | Mean | CI 95% | CI lower vs floor | Verdict |
   |---|---|---|---|---|---|---|
   | H1 | <name> | ≥ <T> | <m> | [<lo>, <hi>] | <lo> ≥ <F> ? | PASS / FAIL |
   | ... |

   ## Per-arm

   | Arm | N cells | Mean | CI 95% | Cost (USD) |
   |---|---|---|---|---|

   ## Pairwise deltas (if multi-arm)

   | A − B | Mean delta | Paired CI 95% | Excludes 0? |

   ## Surprises / things to flag

   - <anything unexpected — ceiling effects, judge disagreement, partial-cost flag fired, etc.>

   ## Source artifacts

   - Sweep slug: <slug>
   - Pueue task: <id>
   - MLflow run_ids: <range or list>
   - Cell records: <count>
   - Commit: <sweep dispatch commit sha>
   ```

6. **Feed into `lab-finding-writer`** if the verdict is clear enough to draft. Pass the summary as context; the writer fills the finding template.

7. **Report back:**
   ```
   EXP-NNN ANALYZED

   Path: analysis/EXP-NNN-<slug>/summary.md
   Cells analyzed: <count>
   Hypotheses: <H1 PASS, H2 FAIL, H3 INCONCLUSIVE...>
   Cost: $<total>
   Surprises: <count + 1-line each>

   Ready for finding writeup: <Y/N — if Y, suggest invoking lab-finding-writer>
   ```

## Artifacts

- New `analysis/EXP-NNN-<slug>/summary.md` (and optional `per-cell.csv`).
- No new git commits — return for user review.
- Chained handoff to `lab-finding-writer` if user wants the finding drafted next.

## Conventions

- Per ADR-004: bootstrap CI 1000-sample 95% level by default. Specify if different.
- Per ADR-008 trust: analysis with single seed gets `trust_level: raw`; replicated across N≥8 seeds with consistent verdict → `validity_passed`; verified by independent re-run → `verified`.
- Per F-035's "Illusion of Progress" lesson (for GUI EXPs especially): when an LLM-judge is used, surface judge-vs-programmatic disagreement explicitly. Don't trust the headline if the disagreement rate >5%.
- Per F-032's "operational gap" lesson: re-read the `eval_results` table, not the scoreboard mirror — the scoreboard can give a "fail" verdict for operational reasons that the cell-level data refutes.

## Handoff

- Report in chat. If headline numbers contradict the user's intuition, surface that explicitly ("you expected X; the data says Y because Z").
- If hypotheses are INCONCLUSIVE due to N < 8 per ADR-004, recommend either (a) re-dispatch at full N, or (b) explicit pre-reg amendment accepting reduced reliability with `trust_level: raw` cap.
- If the analysis surfaces a ceiling effect / floor effect / judge disagreement / partial-cost flag, name each as a Surprise and let the user decide whether to halt or proceed with the finding.
