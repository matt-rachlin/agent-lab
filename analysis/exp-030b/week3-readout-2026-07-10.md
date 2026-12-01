---
doc_id: exp-030b-week3-readout-2026-07-10
title: 'EXP-030b week-3 readout (2026-07-10): the drive is VOID per its own pre-registration — stubbed eval tail, provider-pin breach on 100% of days, and an unfired auto-kill on the 06-23..06-25 zero-task gap. Recommend re-run.'
zone: lab
kind: writeup
status: active
owner: m
created: '2026-07-10'
last_updated: '2026-07-10'
last_verified: '2026-07-10'
depends_on:
- kind: doc
  target: exp-030b-deployable-drive-3wk
- kind: doc
  target: exp-030b-monitoring
- kind: doc
  target: lab-master-review-2026-07-10
- kind: doc
  target: f-032-exp-030-v4-postmortem
- kind: code
  target: scripts/exp030b_drive.py
tags:
- lab
- exp-030b
- readout
- deployable
- verifier
- void
- re-run
---

# EXP-030b week-3 readout — 2026-07-10

Companion JSON: `/data/lab/exp030b/eval-results/*.json`,
`/data/lab/exp030b/weekly/week-{1,2,3}.{md,json}`, `/data/lab/exp030b/ABORT.md`.
Raw capture snapshot (off-array): kept in the session scratchpad before retro-processing.

## Bottom line

**The 3-week deployable drive is VOID under the pre-registration's own
rules.** It produced *partial descriptive evidence only* because its entire
evaluation tail was a stub for the whole window. Three independent pre-registered
kill/void conditions are met:

1. **Early-abort fired and was ignored.** The pre-reg's ">2 consecutive days of
   zero real tasks" criterion (`EXP-030b:401`) is met at **2026-06-23 / 24 / 25**
   (3 consecutive zero-task days). Per the pre-reg the drive should have
   auto-killed or been re-designated **on 2026-06-25**; instead `abort-check`
   was a stub (`exp030b_drive.py:626` pre-fix), so the drive ran **15 more days,
   unmonitored, past its own kill rule**.
2. **The eval tail never ran.** `daily-eval`, `weekly-review`, and `abort-check`
   all printed `STUB:` and exited for the full drive. `processed/`,
   `eval-results/`, `weekly/`, `frozen-seed/`, and `contamination/` were empty
   at readout. **H1–H5 were never measured.**
3. **The provider-pin invariant was violated on ~100% of days.** The config pins
   `minimax-m3-cloud` for the v4 body ("must NOT change mid-drive",
   `config.yaml:20`), but the shadow runner called `verify()` with no `model=`,
   so it silently ran the body default `qwen3-4b-ft-toolcall-q4-latest`. Every
   shadow record carries `model_verifier: ""`, `tokens_*: 0`, `cost_usd: null`.
   The shadow arm's outputs are off-protocol and cannot support H6/H7, cost, or
   the model-pin invariant (H8).

**Recommendation: declare EXP-030b VOID and re-run a clean 2-week drive** (per
master-review action #12) after the fixes below land and the timers are verified
firing. The capture front-end works and the eval tail now runs end-to-end over
the salvaged data — the machinery is real; the drive that generated the data was
not measured.

## What was salvageable (retro-processed 2026-07-10)

The capture front-end (`record-claim`) worked: **114 well-formed real-task
records** across **13 active days** of the 22-day window. The now-implemented
`daily-eval` + `weekly-review` were run over all captured days (no verifier
re-calls — verifier-dependent metrics are marked unavailable for the historical
window).

- Task kinds: `qa-query` 58, `finding-draft-claim` 56, `daily-log-claim` 0.
- Claude verdicts: grounded 111, uncertain 1, ungrounded 2 (mean confidence 0.927).
- v4 verdicts (OFF-PROTOCOL): ungrounded 65, uncertain 41, grounded 8.
- `not_empty` = 1.000 — but measured on the *echoed* v4 surface (the min-output
  gate fell back to the researcher answer we fed in), **not admissible** as body
  evidence.
- `artifact_grounding` (deterministic sha-match of the cited artifact vs its
  recorded hash) = 0.425 over 106 cells (8 unknowable). Descriptive only:
  reflects that the cited docs kept evolving after capture.
- Provenance: `model_pin_ok` **0/114**, `tokens_recorded` **0/114**, cost **0/114**.

## Cadence / abort audit (fully evaluable — the salvage's strongest evidence)

Per-day real-task counts, 2026-06-19 .. 2026-07-10 (22 days):

```
06-19:17  06-20:2  06-21:0  06-22:7  06-23:0  06-24:0  06-25:0  06-26:6
06-27:0   06-28:4  06-29:1  06-30:0  07-01:4  07-02:0  07-03:0  07-04:11
07-05:5   07-06:0  07-07:15 07-08:18 07-09:6  07-10:18
```

- Total 114 tasks / 22 days = **5.18 tasks/day average** — clears the ≥3/day
  *average* designation floor.
- **9 of 22 days had zero tasks.** Longest consecutive-zero run = **3 days
  (06-23..06-25)** → trips the ">2 consecutive zero-task days" abort. A second
  2-day run (07-02..07-03) sits at the threshold and does not fire.
- Below-floor (<3-task) active days: 06-20 (2), 06-29 (1).

`abort-check --as-of 2026-07-10` now writes `/data/lab/exp030b/ABORT.md` and
exits non-zero. Had the abort-check timer fired the real action on 2026-06-25,
the drive would have halted on day 7.

## Hypothesis-by-hypothesis verdicts

| H | claim | verdict | why |
|---|---|---|---|
| **H1** | research_grounded ≥ 0.246 weekly on real-task arm | **UNEVALUABLE** | eval tail stubbed; no LLM judge ran; real-app tasks carry no gold rubric to grade against; shadow arm off-protocol |
| **H2** | not_empty = 100% every week | **UNEVALUABLE (as body evidence)** | the 1.000 was measured on the echoed off-protocol surface, not the pinned v4 output |
| **H3** | no >5pp regression vs the EXP-030 v4 sweep | **UNEVALUABLE** | needs the gold-rubric judge stack + baseline; never ran |
| **H4** | verifier_note_overshadowed < 10% weekly | **UNEVALUABLE** | the v2 attribution labeler was never applied; off-protocol outputs carry no usable signal |
| **H5** | frozen-seed research_grounded within the v4 sweep CI | **UNEVALUABLE** | the frozen-seed arm never ran (0 files); requires a live pinned-model sweep, not run for salvage |
| **H6** | shadow agreement with Claude ≥ 0.80 | **REPORTABLE-INVALID** | raw cumulative agreement = **0.088**, but the v4 side ran the wrong unpinned model with the min-output gate firing on echoed inputs — reflects a broken harness, not the body |
| **H7** | ≥30% of v4 disagreements are catches | **UNEVALUABLE** | requires the user's weekly-review adjudication of each disagreement; the weekly review never ran |
| **H8** | 21/21 valid days, zero contaminated/off-protocol days | **REFUTED** | 0 days formally discarded for reverse-contamination, BUT the model-pin invariant (load-bearing part of the shadow protocol) was violated on ~100% of days |

Net: **0 of 8 hypotheses are confirmable**; H1–H5 and H7 are unevaluable due to
the stub period, H6 is invalid due to the provenance breach, and H8 is refuted
by that same breach.

## Success/failure mapping to the pre-reg

- Not CONFIRMED (H1+H2+H3+H4+H5+H6 cannot all pass — they cannot even be measured).
- Not a clean PARTIAL — the PARTIAL branches presuppose the real-task and
  frozen-seed arms were *measured*; neither was.
- The correct designation is **VOID / needs re-run**: the pre-reg's own
  early-abort rule fired on day 7 and the protocol's load-bearing model-pin
  invariant did not hold for the entire window.

## Fixes landed this session (make the re-run possible)

In `scripts/exp030b_drive.py`:

- `daily-eval` — real join + deterministic scoring (`not_empty`,
  `artifact_grounding`, `paired_agreement`) + provenance audit; writes
  `eval-results/<date>.json`. Gold-rubric LLM-judge metrics are reported
  `unavailable` (real-app tasks carry no gold rubric) rather than fabricated.
- `weekly-review` — 7-day aggregation, percentile bootstrap 95% CIs, reads the
  frozen-seed/contamination arm outputs if a live sweep produced them, evaluates
  the H1–H8 gates, writes `weekly/week-N.{md,json}`.
- `abort-check` — real early-abort evaluation (>2 consecutive zero-task days,
  <3/day floor, >1% empty rolling); writes `ABORT.md`, exits non-zero on fire.
- **Provenance fix**: `verify()` is now called with the config-pinned model;
  `model_verifier`, per-leg tokens (int + dict shapes), and `cost_usd` (from the
  price table) are recorded; `_classify_v4_verdict` writes a real rationale from
  `deviation_signals` instead of the echoed answer surface.

## Re-run recommendation

Re-run a **clean 2-week drive** after ALL of:

1. The now-real eval tail (this session) — verify daily-eval/weekly-review/
   abort-check on a live day before starting the clock.
2. The model-pin fix (this session) — confirm the first live shadow record shows
   `model_verifier: minimax-m3-cloud` and non-zero tokens/cost.
3. **Wire the three systemd timers to the real actions** and verify first-fire in
   the journal (the timers existed but drove stubs).
4. A designated workflow that sustains **≥3 tasks/day with no >2-day gaps** — the
   06-19 window failed this on 9 of 22 days.
5. **Gold-rubric capture at `record-claim` time** so the real-task judge stack is
   actually evaluable (H1/H3 are otherwise unmeasurable even with a perfect tail —
   the current records carry no `answer_substrings` / `required_citation_domains`
   / `forbidden_inventions`).
6. The **frozen-seed + contamination live arms** (16×8 sweep + n≥100 perturbed
   twin) wired to write `frozen-seed/week-N/` and `contamination/week-N/`.

Proposed re-run window: 2 weeks starting the first Monday after the timers are
verified firing (**2026-07-13 → 2026-07-24**, readout 2026-07-27).
