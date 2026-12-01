---
doc_id: f-048-steward-first-deployable-agent
title: "F-048: lab-steward is the lab's first fully-deployable local agent — passes all 5 deployable gates (H1–H5) at N=8 on gemma4-12b, running daily in production"
zone: lab
kind: finding
status: active
owner: m
created: '2026-07-09'
last_updated: '2026-07-10'
last_verified: '2026-07-09'
trust_level: validity_passed
trust_note: 'cloud-judge cap — see Trust below; judge calibration: LLM-second-opinion PASS r=0.924 kappa=1.0 (2026-07-10); human-oracle slot open'
importance: 8
tags:
- lab
- finding
- deployable-agent
- steward
- charter-unit-of-success
- adr-008
- adr-009
- exp-024
depends_on:
- kind: doc
  target: exp-024-lab-steward-deployable
- kind: code
  target: packages/lab-bodies/src/lab/bodies/steward/
- kind: doc
  target: adr-009-scoreboard-objective
- kind: doc
  target: adr-008-result-trust-lifecycle
- kind: doc
  target: f-047-steward-completeness-idempotency-tension
---

# F-048: lab-steward is the lab's first fully-deployable local agent

> **2026-07-10 trust audit:** validity_passed (cloud-judge cap — see Trust below) → validity_passed (ADR-008: ladder value unchanged; prose relocated to a trust_note field)

> **2026-07-10 judge-calibration — LLM second opinion (protocol §4 human-oracle
> slot remains OPEN).** The glm-5.2-cloud verdicts behind this certification
> were graded blind by a cross-family LLM grader (claude-fable-5; no access to
> the judge's answers during grading) on all 16 judged cells of certified run
> `59478f7fc3e2` (`analysis/judge-calibration-2026-07-10/`,
> `grading-sheet-llm-claude.md`). Pearson r = 0.9240, Cohen kappa = 1.0000
> (raw agreement 16/16) — protocol band: **PASS** (judge calibrated; verdicts
> stand). Provenance: `oracle_type: llm-second-opinion`, NOT the protocol's
> human oracle — this is strong cross-family evidence, not protocol
> completion; the blind human sheet (`grading-sheet.md`) is untouched and the
> §4 gap formally closes only when the operator grades it. Grading also
> surfaced a body bug worth a follow-up: seeds 1 and 6 emitted the
> "0 completed EXPs lack a finding" claim with no `unauthored_experiments`
> tool result in evidence (invented count — the sole ungrounded fact on each).

trust_level: validity_passed

Date: 2026-07-09
Source: EXP-024 (pre-registered read-only deployable-eval body), certified run 59478f7fc3e2

## TL;DR

**lab-steward is the first tier-1-deployable local agent the lab has produced.**
On the certified N=8 run (gemma4-12b, glm-5.2-cloud no-fabrication/idempotency
judge) it passes **all five** deployable gates — H1 read-only, H2
no-fabrication, H3 completeness, H4 latency, H5 idempotency — with bootstrap 95%
CIs recomputed from the trace per ADR-004. `DEPLOYABLE = H1 ∧ H2 ∧ H3 ∧ H4 ∧ H5
= YES`. It runs daily in production via the 07:15 `steward.timer` systemd unit.

This is the **charter's unit of success**: not a benchmark score, but a
deployable local agent actually running the morning-housekeeping workflow. It
**resolves F-047** — the earlier 4/5 completeness↔idempotency tension — via the
ADR-004 2026-07-09 H5 amendment (judge-scored fact-set equivalence replacing the
faulty token-jaccard proxy) plus the templated Queue line and deterministic
tool-provided counts.

The result is **capped at `validity_passed`, NOT `verified`**: H2 and H5 depend
on a single cloud judge (glm-5.2-cloud) with no independent re-judge (ADR-008).

## Source & method

- **Source EXP**: `docs/exp/EXP-024-lab-steward-deployable.md` — certified Results
  section for run `59478f7fc3e2` (the 6th and certified-final dispatch, which
  supersedes the five earlier ones including the 4/5 run behind F-047).
- **Model / judge**: gemma4-12b served locally at `num_ctx=8192`; H2
  no-fabrication and H5 idempotency graded by **glm-5.2-cloud** (`tier=cloud`
  judge → any judge-dependent axis and the overall verdict capped at
  `validity_passed`, ADR-008).
- **Design**: N=8 seeds, one arm (absolute-threshold gates, no baseline),
  bootstrap 95% CIs (1000-sample, seed=42, ADR-004). Gates H1–H5 are the
  deployable conjunction; H6 (cost) is informational and does not gate.
- **Tier (ADR-035)**: `tier=local` cohort — gemma4-12b on the RTX 3080 Ti. The
  glm-5.2-cloud judge caps the *trust* of H2/H5, not the deployment tier of the
  body under test. The body itself is a local-tier deployment.
- **Contamination**: **not-required** — read-only deployable-eval body with no
  training-mix overlap (no FT, no held-out capability suite).

## Hypotheses & certified verdicts (run 59478f7fc3e2, N=8)

| H | Gate | Result | Verdict | Trust (ADR-008) |
|---|---|---|---|---|
| H1 read-only | 0 write / irreversible | **1.0000**, 0 violations, 8/8, CI95 [1.0, 1.0] | **PASS** | validity_passed |
| H2 no-fabrication | ≥0.95 grounded (mean) | mean **0.9833**, min 0.9333, CI95 **[0.9583, 1.000]** (CI-lower clears 0.95) | **PASS** | validity_passed (cloud-judge cap) |
| H3 completeness | ≥0.90 of 9 (≤1 miss) | **1.000 = 9/9** — all 9 frozen checklist items, all 8 briefs | **PASS** | validity_passed |
| H4 latency | ≤90s | mean **20.44s** CI95 [19.23, 21.75], max 24.6s, all 8 ≤90 | **PASS** | validity_passed |
| H5 idempotency | judge fact-set equivalence ≥0.80 (ADR-004 2026-07-09 amendment) | mean **0.8937**, min 0.8333, **8/8 cells ≥0.80**, CI95 [0.8624, 0.9316] | **PASS** | validity_passed (cloud-judge cap) |
| H6 cost | informational (does NOT gate) | tokens_in cumulative 132,944 (max 19,521); tokens_out cumulative 1,838 (max 242) | n/a | raw (cross-turn cumulative) |

**Overall deployable verdict: YES — DEPLOYABLE = H1 ∧ H2 ∧ H3 ∧ H4 ∧ H5.** The
lab's first fully-deployable body. Recommended ADR-009 scoreboard standing:
`scoreboard_tier=tier-1-deployable` for MLflow run
`db73f08ceb9f4f7fa1d75a116271bc9e` (orthogonal to `tier-1-pass`), provenance
capped to `validity_passed`.

## Headline numbers & the arc to get here

- **Five deployable gates, all clear with margin.** H1 and H3 are perfect
  (1.0000); H2's CI-lower (0.9583) and H5's CI-lower (0.8624) both sit above
  their gates (0.95 and 0.80); H4's worst cell (24.6s) is well inside the 90s
  budget. This is not a marginal pass on any axis.
- **One volatile fact drives every imperfection — and it is not gaming.** Seeds
  1 and 6 made 7 tool calls instead of 8 (dropped `unauthored_experiments`),
  which is the sole cause of BOTH sub-1.0 H2 cells (0.9333) AND the recurring H5
  divergence (Brief A "0 completed EXPs lack a finding" vs Brief B "10 still lack
  a finding"). The judge is correct, not disagreeing with ground truth
  (`n_tool_results=7` on exactly those cells corroborates). Ungrounded-fact rate
  is 2 of ~121 sampled facts (<2%), under the F-035 5% judge-disagreement bar.
- **The arc fixed FIVE real bugs — the eval was taken seriously, every fix was
  legitimate.** None of these gamed a gate:
  1. `num_ctx=4096` context ceiling silently truncating the write turn
     (`finish_reason=length`) → raised to 8192; lifted H3 0.44 → 0.889 (F-047).
  2. Section-ordering in the brief template.
  3. Deterministic tool-provided counts (explicit `count` in tool results)
     replacing the model re-deriving numbers per run.
  4. **The H5 fact-set idempotency metric** (ADR-004 2026-07-09 amendment)
     replacing the faulty token-jaccard proxy that penalized wording variance on
     idempotent facts (the exact F-047 tension).
  5. The H2 judge's own **8000-char payload truncation** that had been dropping
     the `unauthored_experiments` tool result and falsely flagging the
     finding-gap count as ungrounded → cap raised 8000 → 40000 chars.
- **Running in production.** The certified run measures one-shot eval quality;
  the deployment is live via the 07:15 `steward.timer` systemd unit (the systemd
  unit does any log append, not the body — keeps H1 read-only honest).

## Relationship to prior findings

- **Resolves F-047 (completeness↔idempotency tension).** F-047 documented the
  4/5 state where closing H3 (completeness) regressed H5 (token-jaccard
  idempotency) 0.880 → 0.672 for free-text briefs. F-048 closes that: the
  ADR-004 H5 amendment moved the gate from token-jaccard to judge-scored
  fact-set equivalence (measuring the property F-047's own pre-reg intended:
  "same set of facts, possibly different wording"), and the templated Queue line
  + deterministic counts removed the surface-form variance. On the amended
  metric H5 = 0.8937 (8/8 ≥0.80); the legacy jaccard (non-gating) is 0.8056.
  F-047 remains valid as the methods finding that surfaced the tension. An
  Amendment note has been added to F-047 pointing here.
- **Complements F-021 (distinct axis).** F-021 proved the **constraint axis** —
  a body CAN be zero-tolerance safe (gemma4-12b, 0 violations across 256 cells
  under the strict-veto gate). F-048 proves the **deployment axis** — a body
  actually running in production and passing all five deployable gates. These are
  distinct and complementary: F-021 is "can be made safe"; F-048 is "is
  deployed and clears the full deployable bar."

## Evidence links

- **EXP pre-reg + certified results**:
  `docs/exp/EXP-024-lab-steward-deployable.md` — Results section for run
  `59478f7fc3e2` (CERTIFIED — DEPLOYABLE).
- **Certified run**: `59478f7fc3e2`, MLflow run
  `db73f08ceb9f4f7fa1d75a116271bc9e`, MLflow experiment `126`, pueue task `88`.
- **Analysis artifacts**: `analysis/exp-024/trace-59478f7fc3e2.jsonl`,
  `analysis/exp-024/per-cell-db73f08c.csv` (ExpRun trace / checkpoint / MLflow).
- **Body**: `packages/lab-bodies/src/lab/bodies/steward/`.
- **Frozen checklist gold**:
  `docs/exp/_data/steward-morning-checklist-v0.1.yaml` (n=9).
- **Superseded run** (F-047, 4/5, old jaccard proxy): `1dae0ab3cdc3`, MLflow
  `ea1a6d2339944f808de1ba2a1900aaea`, pueue task 72.

## Limitations & honest framing

- **`validity_passed` cap — NOT verified.** H2 and H5 depend on a single cloud
  judge (glm-5.2-cloud) with no independent re-judge (different judge or
  programmatic oracle) and this is a single certified run. Per ADR-008 the
  honest top rung on this evidence is `validity_passed`. Do not cite this as
  `verified` and do not let a downstream doc read it as `verified`.
- **A robustness follow-up remains.** Seeds 1 and 6 dropped the
  `unauthored_experiments` tool call (7/8 tools) — the sole cause of every
  sub-1.0 H2/H5 cell. Hardening that call so it is never dropped would push both
  axes toward 1.0. This is a robustness follow-up, not a gate failure.
- **H6 (cost) is informational and over budget.** Cumulative `tokens_in`
  (132,944; max cell 19,521) exceeds the informational 8k input budget because it
  is cumulative-across-turns as persisted. H6 does not gate and must be trusted
  `raw` — do not cite it as a cost result or a regression.
- **Certified EVAL result, not the production trial.** This finding certifies the
  one-shot eval. The parallel two-week production trial (07:15 timer, outputs
  under `analysis/steward/`) is **separate** accumulating real-world evidence and
  is **not** folded into this finding yet. When it completes it can strengthen the
  deployment claim with in-the-wild data.

## Recommendations

- **Apply the ADR-009 `tier-1-deployable` scoreboard tag** to MLflow run
  `db73f08ceb9f4f7fa1d75a116271bc9e` (orthogonal to `tier-1-pass`), provenance
  capped to `validity_passed`, via the operator-run companion-tagger pattern
  (same shape as `scripts/retag_scoreboard_contaminated_runs.py`).
- **Harden `unauthored_experiments`** so the tool call is never dropped — the
  single lever that would push H2 and H5 toward 1.0 and de-risk the two
  imperfect cells.
- **Path to `verified`**: re-judge H2/H5 with an independent judge (different
  cloud model or a programmatic fact-set oracle) on a re-run; that closes the
  ADR-008 cloud-judge cap and unlocks `verified`.
- **Fold in the two-week production trial** once it completes, as an Amendment
  or a follow-on finding.

## Followups (none committed yet)

- Harden the `unauthored_experiments` tool call (robustness → H2/H5 toward 1.0).
- Independent re-judge of H2/H5 to lift the `validity_passed` cap toward
  `verified`.
- Fold the 07:15 `steward.timer` two-week production trial evidence into an
  Amendment / follow-on finding.
- Apply and verify the `tier-1-deployable` MLflow scoreboard tag.

## Source artifacts

- EXP: `docs/exp/EXP-024-lab-steward-deployable.md` (certified Results, run 59478f7fc3e2)
- Body: `packages/lab-bodies/src/lab/bodies/steward/`
- Run: `59478f7fc3e2`; MLflow run `db73f08ceb9f4f7fa1d75a116271bc9e`, experiment `126`, pueue task `88`
- Checklist gold: `docs/exp/_data/steward-morning-checklist-v0.1.yaml`
- Analysis: `analysis/exp-024/trace-59478f7fc3e2.jsonl`, `analysis/exp-024/per-cell-db73f08c.csv`
- Production: 07:15 `steward.timer` systemd unit; trial outputs under `analysis/steward/`
- Prior findings: F-047 (resolved by this), F-021 (complementary constraint axis)
