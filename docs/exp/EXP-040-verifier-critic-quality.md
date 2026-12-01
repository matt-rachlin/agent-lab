---
doc_id: exp-040-verifier-critic-quality
title: 'EXP-040: verifier-critic-quality battery — does v4 surface-fix +
  min-output gate lift critique precision ≥10pp without dropping recall
  ≥5pp on a CriticBench-aligned held-out suite?'
zone: lab
kind: exp
status: complete
owner: m
created: '2026-06-18'
last_updated: '2026-07-10'
last_verified: '2026-06-18'
tags:
- lab
- exp
- verifier
- critic
- agentic-evaluation
- criticbench
- adr-004
- pre-registered
- dispatch-gated
depends_on:
- kind: doc
  target: adr-004-reliability-discipline
- kind: doc
  target: plan-agent-build-domain-survey-2026-06-18
- kind: doc
  target: exp-030-comp-composition-with-cloud-winners
- kind: doc
  target: f-031-exp-030-v3-verifier-prompt-fix-partial-lift
- kind: code
  target: packages/lab-bodies/src/lab/bodies/verifier/verifier.py
- kind: code
  target: conf/sweep/exp-040-verifier-critic-quality.yaml
- kind: doc
  target: adr-022-lab-bodies-package
- kind: doc
  target: f-026-exp-029-cloud-bakeoff-preliminary
---

# EXP-040: verifier-critic-quality battery

Date created: 2026-06-18
Status: complete
Pre-registered: this commit

## Question

Does verifier v4's surface fix (`_split_verification_note`) plus the
minimum-output gate (`_apply_min_output_gate`) raise **critique
precision** by ≥10pp absolute over v3 on a CriticBench-aligned held-out
suite, **without dropping critique recall** by ≥5pp?

EXP-030 v4 (currently running, pueue 197) measures the verifier as a
research-pipeline stage end-to-end on `pbs-comp-research-v0.1` against
a rubric judge. That measures the answer downstream of the verifier;
it doesn't directly measure how good the verifier is **as a critic**.
EXP-040 grounds v4's deployable claim by scoring the verifier's
critique outputs against a CriticBench-aligned ground-truth set.

This is the "deployable as a critic" gate F-031's followups asked for.

## Setup

### Held fixed across the v3-vs-v4 comparison

- **Verifier configuration**: same model (`minimax-m3-cloud` — F-026
  v3 cap-scan winner), same tool list (`quote`, `link_check`,
  `fetch_url`), same matched-budget settings (max_tool_calls=60,
  stage_timeout=240).
- **Eval suite**: 200 held-out critique pairs (see §Eval suite below),
  authored as synthetic — `is_synthetic=True` set in the suite
  manifest per ADR-022 §"synthetic data flagging".
- **Judges**: ground-truth labels are the suite's own per-pair
  authored verdicts (not an LLM judge). The labeler agreement protocol
  documented in §Confounders.
- **Suite-held-out posture**: every pair in the suite was authored
  AFTER v3 and v4 prompts were frozen; no pair was used in prompt
  iteration. Authorship date stamped per pair.

### Eval suite

**Suite name**: `verifier-critic-v0.1` (synthetic; held-out).

Each pair is a researcher-answer + ground-truth-critique tuple,
CriticBench-aligned:

- **Researcher answer**: a candidate response to a research prompt,
  drawn from a mixture of (a) v1 EXP-030 single-agent outputs that the
  rubric judge flagged as flawed, and (b) hand-crafted answers with
  injected error types (citation-mismatch, unsupported-claim, broken-
  URL, contradicted-claim, partial-fabrication). Hand-crafted answers
  are flagged with `source=hand_crafted` and the error type pre-
  labeled.
- **Ground-truth critique**: an authored list of `(span, error_type,
  reason)` triples — the verifier IS EXPECTED to flag each of these
  spans, by error type, with a reason that overlaps the authored
  reason.
- **N pairs**: 200, stratified by error type (40 per error type, 5
  error types).

### Verifier outputs scored

For each pair, the verifier produces:

- A list of `(span, error_type, reason)` triples in its
  `deviation_signals` (v4) or its appended `Verification note:`
  paragraph (v3, parsed back into triples per F-031's labeler v2).

### Metrics

- **Critique precision**: fraction of verifier-flagged triples that
  match a ground-truth triple. Match criterion: span IoU ≥ 0.5 AND
  error_type equal AND reason cosine ≥ 0.6 (against the authored
  reason text under the default sentence-embedder; cosine
  embedder + threshold are declared at dispatch and pinned in
  metadata).
- **Critique recall**: fraction of ground-truth triples that the
  verifier flagged (same match criterion).
- **F1**: 2 · P · R / (P + R) — reported per-pair, mean over pairs.
- **Span IoU mean**: secondary metric reporting how tight the flagged
  spans are.
- **False-positive rate per pair**: count of verifier-flagged triples
  that match no ground-truth triple, divided by total verifier
  triples.

### Matrix

2 arms (v3 / v4) × 200 pairs × 8 seeds = **3,200 cells**.

### Estimated cost

- GPU-hours: 0.
- Cloud calls: ~3,200 × verifier-stage cost ≈ $25-$40 at the v3 cap-
  scan budget.
- Wall time: ~12-16 hrs at `max_concurrency=4`.

## Hypotheses

- **H1 (precision lift)**: mean critique precision for v4 ≥ mean
  critique precision for v3 + **0.10 absolute**, with 95% paired-
  bootstrap CI lower bound > 0 (paired across the 200 pairs × 8 seeds).
  Per the agent-build plan H1 verbatim.
- **H2 (no recall drop)**: mean critique recall for v4 ≥ mean recall
  for v3 − **0.05 absolute** (paired across pairs × seeds). The "no
  recall drop" guard from H1.
- **H3 (F1 lift)**: mean F1 for v4 > mean F1 for v3 with 95% paired-
  bootstrap CI lower bound > 0 — secondary consistency check on H1+H2.
- **H4 (span-quality)**: mean span IoU for v4-flagged matches ≥ mean
  IoU for v3-flagged matches − 0.05 absolute. Catches the failure
  mode where v4 flags more pairs but with looser spans.
- **H5 (per-error-type stability)**: H1 holds within each of the 5
  error-type strata (per-stratum precision delta ≥ 0.05 absolute, no
  stratum regresses by ≥ 0.05). H1 passing globally but failing on a
  stratum gets called out in the verdict.

These are independent; the headline (importance 7) requires H1 + H2 +
H3 + H5.

## Kill criteria

- **Verifier API regression**: if v4 returns malformed
  `deviation_signals` (not a list of triples per the schema) on >5%
  of pairs, halt, fix the body, replay. The schema is pinned by
  `tests/unit/test_body_verifier.py::test_verify_v4_deviation_signals_schema`.
- **Judge embedder drift**: the cosine-reason embedder is pinned at
  dispatch; if its model id changes mid-run, halt, replay.
- **Cost overrun**: hard cap $60 (actor `verifier-critic-eval`,
  per-day cap $20).

## Confounders to control

- **Held-out posture audit**: before dispatch, a co-author spot-
  checks 20 random pairs against the v3 and v4 prompt texts. Any pair
  whose ground-truth critique paraphrases language from the prompts is
  removed and replaced.
- **Labeler agreement on hand-crafted pairs**: hand-crafted pairs go
  through a 2-author label step; the dispatch threshold is per-pair
  Cohen's κ ≥ 0.7 across authors on a 30-pair calibration sample. The
  amendment trail records the calibration κ before sweep launch.
- **Reason-text leakage**: the cosine match criterion uses a frozen
  embedder; the reason texts are short and not the kind of thing that
  a frontier verifier model could plagiarize verbatim without
  understanding (per spot-check audit).
- **Verifier-as-judge contamination**: the verifier IS the model under
  test; ground-truth labels are authored, not LLM-judged. No self-
  judging.

### Contamination posture

The suite is **synthetic and held-out** by construction:

- All pairs authored AFTER v3 + v4 prompts were frozen (timestamp per
  pair).
- The hand-crafted error-type pairs are deliberately designed to
  exercise error categories not enumerated in the v3 or v4 prompt
  text.

The 2026-06-17 contamination amendment (PaCoST-style paired
orig/perturbed, n ≥ 100 stratified) targets **FT EXPs whose eval suite
may overlap training mix**. EXP-040 is not an FT EXP; the verifier is
loaded from the cloud endpoint, not fine-tuned by this EXP. The model
provider's training mix is opaque, but the suite is hand-authored AND
synthetic AND held-out post-prompt-freeze; the amendment's hard gate
does not fire.

That said, importance-7 ceiling means we want a probe regardless:

- **Light-touch contamination probe**: paired
  orig/perturbed eval at n=100 (20 per error-type stratum) using a
  variable-rename + entity-swap perturbation on the researcher
  answer. `|Δ(orig − perturbed)|` should be ≤ 0.05 absolute on
  precision and recall **for both arms**. Failure → finding capped at
  importance ≤ 5 with memorization caveat.

This satisfies the amendment's spirit while acknowledging the EXP
isn't fine-tuning.

## Reproduction

```bash
# 1. Register the plan (this file)
lab exp register docs/exp/EXP-040-verifier-critic-quality.md

# 2. Land the suite manifest (pre-dispatch dep):
#    docs/exp/_data/verifier-critic-v0.1.yaml
#    (200 stratified researcher-answer + ground-truth-critique pairs;
#     is_synthetic=True; hand-crafted pairs require κ ≥ 0.7 calibration
#     record in the manifest header.)

# 3. Wait for EXP-030 v4 (pueue 197) to land — the v4 verifier body is
#    the system under test.

# 4. Land the light-touch contamination probe script:
#    scripts/verifier_critic_perturbed_twin.py  (TBD)

# 5. Run the contamination probe (dispatch gate):
python scripts/verifier_critic_perturbed_twin.py --n 100 --stratified \
  --arms v3,v4

# 6. DISPATCH-GATED — only after probe passes:
lab sweep run conf/sweep/exp-040-verifier-critic-quality.yaml \
  --enforce-pre-registration

# 7. Analyze and write F-NNN ("verifier v4 is/is-not a deployable
#    critic at the v3-baseline").
```

## Pre-mortem

- **Risk**: the cosine-reason match criterion is too permissive (high
  fake-precision) or too strict (low fake-precision); v4-vs-v3 deltas
  are dominated by criterion noise. Mitigation: report span IoU mean
  + per-error-type strata; a paired criterion-sensitivity sweep in
  analysis (cosine threshold ∈ {0.5, 0.6, 0.7}) confirms the headline
  holds across thresholds.
- **Risk**: 200 pairs is too few to power per-stratum H5 (40 per
  stratum is a small N for a paired-bootstrap stratum CI). Mitigation:
  per-stratum verdict labeled with explicit CI width; if any stratum
  CI is too wide to call, that stratum's H5 verdict is "inconclusive,
  not refuted".
- **Risk**: v3 was scored under a labeler-v2 parse of the trailing
  paragraph (per F-031), and v4 is scored on `deviation_signals`
  directly; the parser asymmetry biases precision/recall. Mitigation:
  apply the same labeler-v2 parse to BOTH arms (extract triples from
  v4's `deviation_signals` via the schema directly, but feed the
  result through the same span-match comparator). Document in the
  analysis script.

## Out of scope

- Other critic bodies (Reflexion-critic, CritiqueLLM, Tot critic). The
  scope is v3-vs-v4 of `lab.bodies.verifier` only.
- End-to-end pipeline performance. EXP-030 v4 covers that.
- Multi-turn critique loops (verifier-feedback-revise). EXP-040b.
- Local-tier verifier mirror. EXP-040c.

## Files

- `conf/sweep/exp-040-verifier-critic-quality.yaml` — sweep config
  (DISPATCH-GATED).
- `docs/exp/_data/verifier-critic-v0.1.yaml` — TBD, 200 stratified
  synthetic pairs (`is_synthetic=True`).
- `scripts/verifier_critic_perturbed_twin.py` — TBD, light-touch
  contamination probe.
- `analysis/exp-040/` — post-run analysis dir; includes the cosine-
  threshold sensitivity sweep + per-stratum verdict.

## Followups gated on this result

- **All hypotheses confirmed** → v4 ships as a deployable critic; the
  scoreboard gets a critic row; EXP-040b spec'd to test multi-turn
  verifier-feedback-revise loop.
- **H1 confirmed but H5 fails on a stratum** → v4 deployable with
  error-type carve-out; F-NNN names the failing stratum + the
  follow-on EXP that addresses it.
- **H2 fails (recall drops ≥5pp)** → v4 is NOT a deployable critic
  improvement; revert v4 to v3 for any usage where recall matters
  (which is most uses); v5 design focuses on recall preservation.
- **H1 fails** → v4 surface fix doesn't help as a critic; EXP-030 v4's
  rubric lift is downstream-rubric-driven not critique-driven; the
  composition story shifts.

Status flip 2026-07-08: results recorded in F-033 (see findings index).
