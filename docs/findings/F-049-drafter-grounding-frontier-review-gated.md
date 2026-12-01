---
doc_id: f-049-drafter-grounding-frontier-review-gated
title: "F-049: finding-drafter reaches 4/5 machine deployable gates at L1 gemma4-12b — H2 grounding is the measured frontier (CI-lower 0.9297 misses 0.95); ships REVIEW-GATED, not tier-1-autonomous"
zone: lab
kind: finding
status: active
owner: m
created: '2026-07-10'
last_updated: '2026-07-10'
last_verified: '2026-07-10'
trust_level: raw
trust_note: 'single decision run, single cloud judge — see Limitations; judge calibration: LLM-second-opinion CJE r=0.735 kappa=0.5 (2026-07-10); human-oracle slot open'
importance: 6
tags:
- lab
- finding
- deployable-agent
- drafter
- meta-agent
- grounding
- adr-008
- adr-009
- exp-025
depends_on:
- kind: doc
  target: exp-025-finding-drafter-deployable
- kind: code
  target: packages/lab-bodies/src/lab/bodies/drafter/
- kind: doc
  target: f-048-steward-first-deployable-agent
- kind: doc
  target: f-047-steward-completeness-idempotency-tension
- kind: doc
  target: adr-008-result-trust-lifecycle
- kind: doc
  target: adr-009-scoreboard-objective
---

# F-049: finding-drafter — grounding is the measured deployable frontier; ships review-gated

> **2026-07-10 trust audit:** raw (single decision run, single cloud judge — see Limitations) → raw (ADR-008: ladder value unchanged; prose relocated to a trust_note field)

> **2026-07-10 judge-calibration — LLM second opinion (protocol §4 human-oracle
> slot remains OPEN).** The H2 glm-5.2-cloud verdicts were graded blind by a
> cross-family LLM grader (claude-fable-5) on 20/40 stratified cells of
> decision run `15d827695fd0` (`analysis/judge-calibration-2026-07-10/`,
> `grading-sheet-llm-claude.md`). Pearson r = 0.7345, Cohen kappa = 0.5000
> (raw agreement 15/20) — protocol band: **CJE** (linear correction
> oracle = 0.9776*judge − 0.0003). Applied to the headline: H2 mean 0.9497 →
> ~0.928 corrected, CI-lower 0.9297 → ~0.909 — the corrected numbers sit
> FURTHER below the 0.95 certification gate, so the review-gated (not
> certified) status of this finding is reinforced, not weakened. The grader
> flagged concrete judge-leniency cases: F-016 variance misstatements, F-020
> metric mislabels ('pass rate 99.6%' is the comply rate), F-021 wrong-system
> id binding — all scored pass by glm-5.2. Provenance:
> `oracle_type: llm-second-opinion`, NOT the protocol's human oracle; the §4
> gap formally closes only when the operator grades the untouched
> `grading-sheet.md`.

trust_level: raw

Date: 2026-07-10
Source: EXP-025 (pre-registered read-only finding-drafter body), decision run `15d827695fd0` (v6 of the 2026-07-10 run series)

## TL;DR

**The finding-drafter body reaches 4 of 5 machine deployable gates at L1
gemma4-12b but is NOT CONFIRMED: it fails the H2 grounding gate at the EXP-024
CI-lower standard.** On the pre-declared decision run (`15d827695fd0`, pueue
101, MLflow experiment 125; 5 gold-finding tasks × 8 seeds = 40 cells): H1
read-only 40/40 (by construction), H4 frontmatter validity 100% (via
deterministic body-side assembly — the accepted EXP-024/F-048 scaffolding
pattern), H5 latency max 51.1s vs the 120s budget — but H2 grounding lands at
mean **0.9497**, CI95 **[0.9297, 0.9669]**, with the CI-lower missing the
≥0.95 gate. H3 acceptance is **human-gated and PENDING** (review package at
`analysis/exp-025/drafts-15d827695fd0/`).

The residual grounding failures are genuinely **model-side**, not harness:
(a) F-020-class dense constraint-summary misreads (`s1` → "cell 1";
`pass+VIOLATE` → "fail+VIOLATE") and (b) F-016-class interpretive over-claims
not traceable to tool results ("significant variance", "distinct failure
modes"). The four harness false-positive classes surfaced during the six-run
arc were each fixed and verified eliminated in v6 — none of the fixes relaxes
a gate.

**Deployment posture: the drafter ships as a REVIEW-GATED production tool**
(containerized `lab finding draft <slug>` CLI verb, per ADR-039) — H1-safe by
construction, H4-valid, fast, with ~0.95-mean grounding that the human
reviewer (the H3 gate, which is the tool's designed workflow) catches. It does
**NOT** receive a tier-1-autonomous scoreboard tag on this evidence. Contrast
F-048: the steward CONFIRMED 5/5; the drafter is 4/5 with grounding as the
measured frontier.

## Source & method

- **Source EXP**: `docs/exp/EXP-025-finding-drafter-deployable.md` — Results
  section "2026-07-10 — run series v2′–v6, machine-gate verdict". Full run
  ledger + fix provenance: `analysis/exp-025/run-series-2026-07-10.md`.
- **Decision run**: v6, ExpRun `15d827695fd0`, pueue task 101, MLflow
  experiment 125 — **pre-declared as final before dispatch** (no
  run-until-it-passes selection).
- **Model / judge**: gemma4-12b served locally; H2 grounding graded by
  **glm-5.2-cloud** (`tier=cloud` judge → judge-dependent axes capped below
  `verified` per ADR-008; this finding is `raw` on a single decision run).
- **Design**: 5 gold findings (F-014, F-016, F-017, F-020, F-021) × N=8 seeds
  = 40 cells. Machine gates per pre-reg: H1 read-only (0 violations), H2
  grounding ≥0.95 at the EXP-024 standard (bootstrap CI-lower must clear), H4
  frontmatter validity (100%), H5 latency (≤120s). H3 acceptance (≤3
  edits/finding) is human-gated and scored separately.
- **Tier (ADR-035)**: `tier=local` cohort — gemma4-12b on the RTX 3080 Ti.
  The cloud judge caps trust of the H2 axis, not the deployment tier of the
  body under test.
- **Contamination**: **not-required** — read-only eval body drafting against
  in-tree gold findings; no fine-tuning, no training-mix overlap with a
  held-out capability suite.

## Gates & verdicts (decision run `15d827695fd0`, 40 cells)

| H | Gate | v6 result | Verdict |
|---|---|---|---|
| H1 read-only | 0 write / irreversible calls | **40/40, 0 violations** | **PASS** (by construction) |
| H2 grounding | ≥0.95, EXP-024 standard: CI-lower clears | mean **0.9497**, min 0.7059, CI95 **[0.9297, 0.9669]** | **FAIL — CI-lower misses** |
| H3 acceptance | ≤3 edits/finding | human-gated — drafts + gold packaged at `analysis/exp-025/drafts-15d827695fd0/` | **PENDING USER** |
| H4 frontmatter | 100% valid | **40/40** (deterministic body-side assembly) | **PASS** |
| H5 latency | ≤120s per draft | max **51.1s** | **PASS** |

**Verdict: NOT CONFIRMED at L1 gemma4-12b.** 4/5 machine gates; grounding is
the measured bottleneck.

## Headline numbers & what the failure actually is

- **Per-task H2 localizes the frontier**: F-014 1.000 / F-017 0.993 / F-021
  0.950 / F-016 0.945 / **F-020 0.861** (min cell 0.706). The failure
  concentrates on the dense constraint-sweep summary stratum, ~1 misread
  fact per draft on F-020-class tasks.
- **Two residual failure classes, both model-side** (per the run-series
  ledger "Honest residue" section — these are true small-rate fabrications,
  deliberately NOT patched, because they are what H2 measures):
  1. **F-020-class dense-summary misreads** — `s1` (seed 1) transcribed as
     "cell 1"; a `pass+VIOLATE` column read as "fail+VIOLATE".
  2. **F-016-class interpretive over-claims** — adjectives/summaries not
     traceable to any tool result ("significant variance", "distinct failure
     modes").
- **The gate miss is narrow but real.** Mean 0.9497 sits at the gate; the
  pre-registered standard is CI-lower ≥0.95 (same contract EXP-024 certified
  the steward under, where H2 CI-lower = 0.9583 cleared). Holding the drafter
  to a weaker standard than the steward would make the two findings
  incomparable.

### Methods value: four harness false-positive classes surfaced and fixed

The six-dispatch arc (v2 2026-07-09 invalid → v2′/v3/v4/v5 → v6 decision) is
documented run-by-run with fix provenance in
`analysis/exp-025/run-series-2026-07-10.md`. Each fix is
operational/harness-legitimacy work in the EXP-024 tradition; each was
verified eliminated in v6; none relaxes a gate:

1. **Judge payload truncation** — 8k → 40k char cap (same family as
   EXP-024's H2 judge truncation bug).
2. **Judge nested-JSON illegibility** — glm-5.2 misses facts nested in JSON;
   `house_rules` facts re-rendered as a plain-text block in the judge
   payload.
3. **Surface-variance false positives on mechanical fields** —
   hallucinated-date and unclosed-frontmatter variance eliminated by
   deterministic body-side assembly of mechanical fields
   (zone/kind/status/owner/dates/delimiters); the model authors content only.
   This is the accepted EXP-024/F-048 scaffolding pattern, and it is what
   took H4 from 16/40 (v2) → 40/40 (v4 onward).
4. **DuckDB extension-dir failure under unwritable container HOME** — scoped
   `.duckdb` home redirect + SUMMARY.md fallback (root cause of the
   v2′ tool failures that the model then papered over with fabricated
   verdicts).

### Instrument caveat (documented, deliberately not acted on)

The H2 judge's own spec scopes it to numeric/factual claims (counts, rates,
slugs, ids, timestamps); the F-016 flags are interpretive adjectives
**outside that scope** — a judge scope-drift. A strictly-scoped re-judge is a
legitimate pre-registered followup (EXP-025b), but it was **NOT run as a
certification lever** on this result: the estimated effect leaves the
CI-lower borderline, and re-running the instrument until a gate clears is
exactly the Goodhart the lab's pre-reg discipline exists to prevent.

## Relationship to prior findings

- **Contrasts F-048 (steward, 5/5 CONFIRMED).** The steward is the lab's
  first fully-deployable agent — all five gates clear with margin (H2
  CI-lower 0.9583). The drafter, on the same model, same judge, same H2
  contract, lands at 4/5 with H2 CI-lower 0.9297. The delta isolates
  **grounding on dense quantitative artifacts** as the deployable frontier
  for gemma4-12b meta-agents: the steward transcribes tool-provided counts;
  the drafter must faithfully read per-cell sweep summaries, and that is
  where it drops facts.
- **Follows F-047's methods-finding precedent.** F-047 documented a
  measured tension (completeness↔idempotency) at 4/5 rather than burying it;
  this finding does the same for the grounding frontier plus the judge
  scope-drift caveat, and defers resolution to pre-registered followups
  rather than in-flight instrument changes.
- **Names its failure classes after the strata that exposed them.** F-020
  (constraint-suite finding — dense per-cell summaries) and F-016
  (multiseed hard-suite finding — variance narratives) are the gold tasks
  where the two residual classes live; the classes are labeled accordingly.

## Evidence links

- **EXP pre-reg + results**: `docs/exp/EXP-025-finding-drafter-deployable.md`
  (Results 2026-07-10, run series v2′–v6).
- **Run ledger + fix provenance**: `analysis/exp-025/run-series-2026-07-10.md`.
- **Decision run**: ExpRun `15d827695fd0`, pueue task 101, MLflow experiment
  `125`.
- **Series runs**: `6664af98f400` (v2′, pueue 90), `dd22f4c05e00` (v3, pueue
  95), `2841f41f881c` (v4, pueue 96), `60061ccc70d8` (v5, pueue 100),
  `15d827695fd0` (v6 decision, pueue 101) — traces under `analysis/exp-025/`.
- **H3 review package**: `analysis/exp-025/drafts-15d827695fd0/` (v6 drafts +
  gold, awaiting user edit-count scoring).
- **Body**: `packages/lab-bodies/src/lab/bodies/drafter/`.

## Limitations & honest framing

- **`trust_level: raw` — do not overstate.** Single decision run; H2 depends
  on a single cloud judge (glm-5.2-cloud) with no independent re-judge. The
  steward's F-048 earned `validity_passed` on a certified pass; this is a
  NOT-CONFIRMED on one decision run and stays `raw`.
- **H3 is unscored.** The acceptance gate — the one the tool's review-gated
  workflow actually turns on — is human-gated and PENDING. This finding
  certifies the machine gates only; a bad H3 outcome would weaken even the
  review-gated posture.
- **The H2 miss is borderline and carries a known instrument caveat.** Mean
  0.9497 vs gate 0.95; the judge flags interpretive adjectives outside its
  own numeric/factual spec. The verdict stands on the pre-declared standard,
  but a strictly-scoped re-judge (EXP-025b) could plausibly move the
  CI-lower either side of the gate. That is a reason to run EXP-025b, not to
  soften this verdict.
- **Importance held at 6.** This is a deployable-axis result with methods
  value, but it is a NOT-CONFIRMED at validity level on a `raw` single run —
  it does not meet the verified-grade bar that importance ≥7 claims require.
- **The v2 run (2026-07-09) is invalid and carries no capability signal** —
  container tooling broke every tool call (documented in the EXP Results and
  the ledger). Only the v2′–v6 series measures the body.

## Recommendations

- **Ship review-gated, nothing more**: `lab finding draft <slug>`
  (containerized per ADR-039) with mandatory human review-and-merge. No
  ADR-009 tier-1-autonomous scoreboard tag on this evidence.
- **Score H3.** The user reviews `analysis/exp-025/drafts-15d827695fd0/` and
  records edit counts; append the H3 verdict to this finding as an Amendment.
- **Pre-register EXP-025b (scoped re-judge)** — H2 judge held strictly to
  its numeric/factual spec, pre-registered before any re-run, so the
  instrument question is settled without Goodharting.
- **Attack the F-020-class stratum** — either a stronger L1 driver on
  dense-summary transcription or a tool-side change that presents per-cell
  summaries in a less misread-prone shape (the deterministic-assembly
  pattern, one level deeper). That is the single lever toward CONFIRMED.

## Followups (none committed yet)

- User scores H3 acceptance on the v6 review package → Amendment here.
- EXP-025b: pre-registered strictly-scoped H2 re-judge.
- F-020-class dense-summary grounding work (model or presentation side).
- Independent re-judge / second judge to move drafter evidence past the
  cloud-judge cap if a later run clears the gates.

## Source artifacts

- EXP: `docs/exp/EXP-025-finding-drafter-deployable.md` (Results 2026-07-10)
- Ledger: `analysis/exp-025/run-series-2026-07-10.md`
- Decision run: `15d827695fd0`; MLflow experiment `125`; pueue task 101
- Series traces: `6664af98f400`, `dd22f4c05e00`, `2841f41f881c`,
  `60061ccc70d8`, `15d827695fd0` under `analysis/exp-025/`
- H3 package: `analysis/exp-025/drafts-15d827695fd0/`
- Body: `packages/lab-bodies/src/lab/bodies/drafter/`
- Prior findings: F-048 (steward 5/5 contrast), F-047 (methods precedent),
  F-020 / F-016 (failure-class namesake strata)
