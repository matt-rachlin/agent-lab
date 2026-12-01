# EXP-072 authoritative readout — orchestrator vs single agent (tightly-coupled multi-file code)

Generated 2026-07-15. Read-only reconciliation. This is the authoritative basis
for any follow-up finding. It does NOT write a finding or promote trust.

Pre-reg: `docs/exp/EXP-072-orchestrator-vs-single-agent-integration.md`.
House stats: `lab.analyze.stats.cluster_bootstrap_ci` (B=5000, cluster over tasks).

## TL;DR

- **Two distinct runs exist** for the same paired GO/KILL claim; they are near-replicas, not the same run.
- The findings lane's "checkpoint shows 0/96 both arms" is a **misread of a null instrumentation field** (`verified_rate`), not a real score. **Refuted.**
- The findings lane's claimed verdict "−33pp, CI[−0.333,−0.333]" has the **right point estimate** but a **degenerate CI** (resampled identical temp-0 seeds). Corrected CI over the proper unit (12 tasks) is **[−0.667, 0.000]**.
- Authoritative metric is `passed` (the agent-invisible integration_pytest gate). **single 5/12 = 0.417, multi 1/12 = 0.083.**
- **Verdict: H1 PASS, H2 KILL, H3 mechanism SUPPORTED. Not VOID.** A KILL finding **can** be honestly written at `trust_level: raw` — but "did not beat / did not earn complexity", NOT "statistically harmful" (CI upper bound touches 0).

## 1. Which artifacts, and are they the same run?

| | run-of-record | corroborating |
|---|---|---|
| ExpRun id | `1ce4091d28ad` | `685238278271` |
| location | `analysis/exp-072/{trace,checkpoint}-1ce4091d28ad.*` | `analysis/exp-072/paired-20260714/*-685238278271.*` |
| started_at | 2026-07-15T00:10:46Z (pueue 333) | 2026-07-14T13:05:56Z |
| wall | 4748 s | 8171 s |
| multi agent_errors | 0 (1 budget_breach) | 3 |
| cells | 192 (8×12×2) | 192 |

**Different runs** (distinct ids, timestamps, wall-times, error counts) with **identical params** and **identical per-task pass patterns**. `1ce4091d28ad` is the cleaner run-of-record; `685238278271` (the morning run in `paired-20260714/`) independently corroborates the direction.

## 2. The conflict, reconciled: `passed` ≠ `verified`

- **`passed`** (in the trace, per cell) = `_eval_integration_pytest(predicate, snapshot) score == 1.0` — the pre-reg's **agent-invisible hidden pytest end-state gate**, i.e. the exact H1/H2 metric. This is authoritative.
- **`verified_rate = 0.0`** (in both checkpoints, and mirrored to MLflow) is a **null bookkeeping artifact**: the driver's `_trace_cell` emits `passed` but **never a `verified` key**; `ExpRun.record_cell` computes `bool(record.get("verified"))` → `None` → `False` for all 192 cells, in every run, unconditionally. It is decoupled from the pytest result.

So the checkpoint's "0/96 both arms" is **not** evidence of a zero-scoring suite; it is an instrumentation gap. The certify-findings lane correctly refused a KILL finding, but for a subtly wrong reason (it read `verified_rate` as the score). The real scores are non-zero and discriminating.

> Caution for downstream: the MLflow scoreboard for this run also shows `verified_rate=0.0`. Do not read it as the headline (F-032 "re-read the cell-level data, not the scoreboard" lesson applies directly).

## 3. Temp-0 determinism (F-025-class)

Every one of the 24 `(arm, task)` groups is **fully seed-identical** across all 8 seeds. The 8 seeds are pure duplication; the independent unit is **12 task clusters**, each a single deterministic Bernoulli outcome. `pass^8` is trivially 0 or 1. The ADR-004 "N≥8 seeds" replication is **nominal only** — there is zero seed-level reliability signal. The findings-lane `CI[−0.333,−0.333]` is exactly the degenerate interval you get by resampling identical seeds; it hid the between-task uncertainty.

## 4. Headline (per hypothesis)

| H | Metric | Gate | single | multi | paired Δ (multi−single) | Verdict |
|---|---|---|---|---|---|---|
| H1 | mean(pass_single) | ≥ 0.40 | **0.417** [0.167, 0.667] | — | — | **PASS** |
| H2 | CI_lower(pass_multi − pass_single) | > 0 → GO | 0.417 | 0.083 [0.000, 0.250] | **−0.333** [−0.667, **0.000**], eff_n=12 | **KILL** (gate not met; prediction confirmed) |
| H3 | dominant multi-fail mode | cross-file incoherence | — | — | see §6 | **SUPPORTED** |

CIs: `cluster_bootstrap_ci` over 12 task clusters, B=5000, seed=72.

## 5. Per-arm

| Arm | Tasks passed | Mean | CI 95% | eff_n (tasks) | n_obs | mean tokens_out | mean tool_calls |
|---|---|---|---|---|---|---|---|
| single | 5/12 | 0.417 | [0.167, 0.667] | 12 | 96 | 383 | 6.7 |
| multi | 1/12 | 0.083 | [0.000, 0.250] | 12 | 96 | 3109 | 4.0 |

single passes: field-currency, field-priority, interface-notifier, invariant-merge-order, schema-version-bump (matches the pre-reg qwen3-8b 5/12 calibration exactly).
multi passes: only signature-return-item — a task single **fails**. Multi passes **none** of single's 5 solvable tasks and burns ~8× the tokens doing it.

## 6. H3 mechanism — genuine incoherence, not empty diffs

Sampled multi failures on tasks single solves are **real partial-integration failures**, not lost/empty patches:

- `field-currency`: output `pen: 150` vs required `pen: 150 USD` — currency not threaded through to the boundary.
- `interface-notifier`: `ImportError` collecting the contract test — a change left another file non-importable.
- `schema-version-bump`: `SCHEMA_VERSION == 1` (needed 2), wire still v1 — bump not propagated across files.

These are locally-plausible-globally-wrong changes = the **predicted cross-file-incoherence** mechanism. H3 is supported.

**Scaffold-tax caveat (pre-reg-anticipated):** the conductor degrades from **5/12 solo → 1/12 orchestrated**. Beyond genuine incoherence, the hand-scripted 2-tier scaffold clearly imposes a large capability tax (deliberation/relay overhead; ~8× tokens for fewer committer edits). A KILL of *this scaffold in this regime* is sound; a claim about *orchestration in general* is broader than the evidence.

## 7. GO / KILL / VOID verdict

**KILL.** The H2 GO gate requires `CI_lower(multi−single) > 0`; actual `CI_lower = −0.667`. The pre-registered prediction (`mean(pass_multi) ≤ mean(pass_single) + 0.05`) is **confirmed** (0.083 ≤ 0.467). Multi-agent did not earn its complexity in the hostile regime → do not build G4/G5/G6.

**Not VOID.** VOID (suite miscalibration) requires *both* arms ~0. single is a healthy 0.417 mid-band. The checkpoint that appeared to show "both arms 0" was the null `verified` field (§2). H1 passes; the suite discriminates.

## 8. Can a KILL finding be honestly written?

**Yes — at `trust_level: raw`**, with exactly these numbers and claim:

> Multi-agent (2-tier qwen3-8b conductor + qwen3-8b committer + minimax-m3 read-only planner) **did not beat** a single qwen3-8b agent at equal compute on tightly-coupled multi-file integration: **5/12 (0.417) vs 1/12 (0.083)**; paired per-task Δ = **−0.333**, cluster-over-tasks 95% CI **[−0.667, 0.000]** (12 task clusters, B=5000). GO gate `CI_lower > 0` **not met** → **KILL** the tiered-orchestration harness program.

Constraints on the claim:
- **Trust cap `raw`** (ADR-008): temp-0 makes the 8 seeds non-independent (one deterministic observation per task); the seed-replication apparatus is hollow. Actionability rests on **run-level replication** (two independent dispatches, identical per-task pattern), not seed variance.
- **Do NOT claim "significantly worse / harmful."** The paired CI upper bound is **exactly 0.000** — statistical harm is not established at 95%. The honest claim is "did not beat / did not earn complexity," which is the pre-registered *primary expected result*.
- **Name the scaffold-tax confound** (§6): the KILL is of this hand-scripted scaffold, corroborated by genuine incoherence failures.

**Re-run needed?** Not to act on the KILL (don't build the infra — the GO gate fails by a wide, run-replicated margin). A re-run **is** needed only if a stronger "MAS is harmful" claim is wanted: that requires **temp > 0** (real seed variance) and/or a **wider task suite** to tighten [−0.667, 0.000]. More temp-0 seeds add nothing.

## 9. Does ADR-070's default-single design depend on this?

**No.** ADR-070 §Status: the DEFAULT-SINGLE doctrine is defined "**independent of that outcome**"; EXP-072 only bounds how far the multi branch may travel outside an experiment. The doctrine stands on **F-030 gate #5** (single-agent strong baseline before MAS) + **F-027** + **F-040** — "every measured equal-compute MAS comparison the lab has run lost to a single strong agent." This KILL **reinforces** default-single (a third equal-compute loss) but is not load-bearing for the router design. Confirmed: the latter.

## Source artifacts

- Run-of-record: ExpRun `1ce4091d28ad`, pueue 333, `trace-1ce4091d28ad.jsonl` (192 cells), `checkpoint-1ce4091d28ad.json`.
- Corroborating: ExpRun `685238278271`, `paired-20260714/trace-685238278271.jsonl`.
- Driver: `scripts/exp072_orchestrator_integration.py` (`passed = score == 1.0` at L351/L574; `_trace_cell` L667 emits no `verified`).
- Metric artifact source: `packages/lab-platform/src/lab/platform/exp_persistence.py` L300 (`bool(record.get("verified"))`).
- Machine-readable: `analysis/exp-072/readout.json`.
