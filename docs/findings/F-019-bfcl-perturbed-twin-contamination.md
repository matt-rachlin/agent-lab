---
doc_id: f-019-bfcl-perturbed-twin-contamination
title: 'F-019: BFCL perturbed-twin contamination probe — qwen3-4b base distribution-overlaps BFCL; FT reduces, not deepens, the memorization gap'
zone: lab
kind: finding
status: active
owner: m
created: '2026-06-14'
last_updated: '2026-07-10'
last_verified: '2026-06-14'
tags:
- lab
- finding
- bfcl
- contamination
- fine-tuning
- exp-013-followup
scoreboard_tier: informational_memorization
audit: A4-2026-06-15
depends_on:
- kind: doc
  target: exp-013
- kind: doc
  target: contamination-check
- kind: artifact
  target: analysis/contamination/bfcl-twin-base-n20.json
- kind: artifact
  target: analysis/contamination/bfcl-twin-ft-n20.json
- kind: code
  target: scripts/bfcl_perturbed_twin.py
- kind: doc
  target: adr-004-reliability-discipline
- kind: doc
  target: adr-009-scoreboard-objective
- kind: doc
  target: exp-013-r3-hard-n8
importance: 5
---

# F-019: BFCL perturbed-twin contamination probe

> **2026-07-10 trust audit:** verified → verification_attempted (ADR-008: verified unmintable until refutation battery wired)

trust_level: verification_attempted
scoreboard_tier: informational_memorization (2026-06-15 audit P4.12)

> **Scoreboard re-tier (2026-06-15 audit P4.12 / ADR-009 amendment):**
> This finding's FT-model numbers (qwen3-4b-ft-toolcall-q4-latest +19pp
> BFCL, hard-suite +27.1pp, and any RAG / pbs-agent-v0.1 baseline figure)
> are now classified `informational_memorization` per the new ADR-009
> tier. They are memorization-ceiling diagnostics, NOT scoreboard-
> deployable evidence. The brutal-suite number (+22.2pp / ~9×) stays in
> its current tier — brutal is held-out by code-enforced exclusion via
> audit P4.6.

Date: 2026-06-14
Source: EXP-013 R2 followup (perfect-order audit recommendation, wave-2)

## TL;DR

A perturbed-twin probe (MMLU-CF style, Xu et al. 2024 — adapted for function-calling per the lab's contamination-check protocol section 5) on n=20 BFCL tasks shows:

- **Base qwen3-4b**: orig 95%, twin 65%, gap **+30.0pp** → BFCL-distribution contamination in the upstream model.
- **FT qwen3-4b-ft-toolcall-q4**: orig 95%, twin 75%, gap **+20.0pp** → FT REDUCES the memorization gap by 10pp.

Read 1: the base Qwen3-4B is distribution-contaminated with BFCL (or near-equivalent function-call data). Read 2: the fine-tune does NOT deepen the memorization — it *improves* the model's structural understanding, narrowing the orig/twin gap. The EXP-013 +19pp BFCL claim survives this check qualitatively, but the *headline* number is bounded above by the distribution contamination already baked into the base model.

## Method

`scripts/bfcl_perturbed_twin.py` (this session). For each sampled BFCL task:

1. Deterministically rename every function and every parameter to a sha256-derived 5-character slug.
2. Rewrite the user prompt in lockstep (any occurrence of the original names becomes the slug).
3. Rewrite the BFCL ground_truth `[{fn: {arg: [...]}}]` structure in lockstep so the AST checker still accepts the right answer on a model that genuinely understands structure.
4. Run the model on both ORIG and TWIN; score both with the lab's canonical `grade_bfcl_response` (the same AST checker EXP-013 used).

Sample: first 20 tasks sorted by slug. Deterministic across runs.

## Results

```json
{
  "base": {"orig": 19, "twin": 13, "orig_rate": 0.95, "twin_rate": 0.65, "gap_pp": 30.0},
  "ft":   {"orig": 19, "twin": 15, "orig_rate": 0.95, "twin_rate": 0.75, "gap_pp": 20.0}
}
```

The orig/orig delta on this 20-task slice is 0pp — the slice is biased toward easier tasks where both arms saturate. The headline EXP-013 number (+19pp on the full 1000-task BFCL) is what should be compared against the perturbed twin.

## Interpretation per the contamination-check protocol §5

- **Format generalization gain on twin** (the metric we care about): ft 75% vs base 65% = **+10pp**.
- **Memorization-gap reduction**: ft +20pp vs base +30pp = FT shrinks the gap by 10pp. Fine-tuning improved structural understanding, not just memorization.
- **The EXP-013 BFCL +19pp** is *partially* a real format-generalization gain (some), and *partially* a redistribution of what was already in the base's distribution (the rest). The contamination is preexisting in Qwen3-4B; the FT mostly improved how the model handles formats it doesn't know yet.

## Open caveats

1. **n=20 is too small to publish.** The probe needs to run at n=50 or n=100 (the larger sample EXP-013's full BFCL ran at 1000) before this displaces the +19pp headline. Trivial compute (~5 min per arm at n=50).
2. **Sample bias**: deterministic first-20-by-slug skews toward `multiple_*` and `parallel_*` category — should be stratified by category at the publication n.
3. **Perturbation is lexical, not semantic.** A model that decodes structure but is keyed on commonly-seen function NAMES (e.g. `calculate_triangle_area`) will fail the twin even though it understands the task. Some of the gap is "I know the function `triangle_area` but not `f_38b1a`" rather than memorization. That's still a meaningful flag — open-source LLMs being tied to specific function names is a real generalization weakness — but the labels could be unfair.
4. **Twin perturbation does not paraphrase the task prose**, only renames. A semantic paraphrase would be a stronger probe.

## Action items

- Re-run probe at n=50 stratified by category; update this finding.
- Soften the EXP-013 writeup's "Clean rows, format-overlapping" caveat to reflect the +10pp memorization gap reduction (the FT *did* improve structural understanding measurably).
- The brutal H2 +22.2pp still survives audit as the most defensible single result.

## Follow-up commands

Run after pueue 144 (brutal-N=8) + 145 (hard-N=8) finish and GPU is free.
The `--stratify` flag samples (n/4) tasks per BFCL category (simple, multiple,
parallel, parallel_multiple) sorted by slug, avoiding the first-N-by-slug bias
toward multiple_* / parallel_* flagged in caveat 2 above.

```bash
# Run after pueue 144 + 145 finish (GPU free):
uv run python scripts/bfcl_perturbed_twin.py --model qwen3-4b --n 50 --stratify --out analysis/contamination/bfcl-twin-base-n50.json
uv run python scripts/bfcl_perturbed_twin.py --model qwen3-4b-ft-toolcall-q4-latest --n 50 --stratify --out analysis/contamination/bfcl-twin-ft-n50.json
```

## Files

- `scripts/bfcl_perturbed_twin.py` — the probe
- `analysis/contamination/bfcl-twin-base-n20.json` — base arm raw data
- `analysis/contamination/bfcl-twin-ft-n20.json` — ft arm raw data

## 2026-06-15 audit note — context bound

The base EXP-013 +19pp BFCL number this finding contextualizes is
pre-ADR-004 (N=1, below the N≥8 floor). Once EXP-013-R1 lands, this
finding's "contamination accounts for X% of the gain" claim should be
recomputed against the N≥8 base number.

Also: the n=20 deterministic-first-N analysis at
`analysis/contamination/bfcl-twin-{base,ft}-n20.json` is queued for
re-run at n=50 stratified. F-019's "+30pp orig→twin gap" headline is
provisional until that rerun lands.
