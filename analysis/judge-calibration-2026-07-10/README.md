# Judge-calibration grading package — EXP-024 / EXP-025 (built 2026-07-10)

Closes the gap flagged in the 2026-07 review (Part 4, ML methodology finding
5): **F-048** (EXP-024 steward, certified run `59478f7fc3e2`) and **F-049**
(EXP-025 drafter, decision run `15d827695fd0`) were certified on
glm-5.2-cloud judge verdicts with **no oracle calibration**, which
`docs/protocols/judge-calibration.md` §4 requires for any sweep where a judge
result drives a claim. The oracle here is **you** (the human operator).

Estimated grading time: 30-60 minutes for 36 items.

## What is in the package

| File | Purpose |
|---|---|
| `grading-sheet.md` | 36 items to grade. Fill the two integer fields per item. |
| `answers.json` | The judge's verdicts, kept out of the sheet for **blind** grading. **Do not open until you have filled the sheet.** |
| `scripts/judge_calibration_score.py` | Computes Pearson r, Cohen's kappa, n_oracle, protocol verdict, and prints the text to append to F-048 / F-049. |

## Sample

| Experiment | Population | Sampled | Method |
|---|---|---|---|
| EXP-024 (F-048) | 16 verdicts on the certified run: 8 x H2 grounding + 8 x H5 idempotency | **16** (census) | Protocol minimum (20) exceeds the population, so every verdict is graded. |
| EXP-025 (F-049) | 40 H2 grounding verdicts on the decision run (5 tasks x 8 seeds) | **20** (50%) | Stratified 4 seeds per task, sampling seed `random.Random(42)`. |

Source traces: `analysis/exp-024/trace-59478f7fc3e2.jsonl`,
`analysis/exp-025/trace-15d827695fd0.jsonl`. Builder provenance is recorded
in `answers.json` (`sampling` block).

## The gates being calibrated

- **EXP-024 H2 (no fabrication)** — fraction of load-bearing facts in the
  morning brief grounded in the raw tool results. Per-cell threshold 0.95.
- **EXP-024 H5 (idempotency)** — fraction of material facts equivalent across
  two back-to-back briefs, ignoring wording and volatile live metrics
  (GPU %, VRAM, temperature, timestamps). Per-cell threshold 0.80.
- **EXP-025 H2 (grounding)** — fraction of numeric/factual claims in the
  finding draft supported by the tool results. Per-cell threshold 0.95.

Each item in the sheet restates the exact criterion (the judge's
pre-registered rubric, so you and the judge grade the same contract).

## How to grade

1. Open `grading-sheet.md`. Work top to bottom. **Do not look at
   `answers.json`** — the judge's verdicts and its flagged examples live
   there precisely so your grading is blind.
2. For each item, read the artifact (brief / brief pair / draft), unfold the
   evidence block, and apply the stated criterion: enumerate the checkable
   facts (cap 24) and count how many are grounded (H2) or equivalent (H5).
3. Fill the two integers on the same line after the colon, e.g.
   `- operator_grounded: 14` / `- operator_total: 15`. Your fact
   segmentation will not match the judge's exactly — that is fine; the
   calibration compares the **ratios** and the **pass/fail** derived from
   them, not the raw counts.
4. Run the scorer:

   ```bash
   cd /data/lab/code/analysis/judge-calibration-2026-07-10
   uv run python scripts/judge_calibration_score.py
   ```

   It refuses to score until every item is filled, then prints per
   experiment: Pearson r, Cohen's kappa, n_oracle, the §4 decision-rule
   verdict, and a ready-to-paste blockquote for F-048 / F-049.

## Decision rule (protocol §4)

- r >= 0.80 **and** kappa >= 0.60 → judge calibrated; certified verdicts stand.
- r >= 0.60 **and** kappa >= 0.40 → CJE-style linear correction (the scorer
  prints the (a, b) coefficients); recompute the affected gate means.
- Below → the cloud-judge verdicts cannot support the claims; the affected
  gates must be re-judged by an oracle (per protocol) and the findings
  re-certified.

Whatever the outcome, append the printed note to **F-048** and **F-049**
(replacing their "Calibration pending operator grading" notes) and report
**all** of r, kappa, n_oracle per the protocol — hide nothing.

## Caveats

- EXP-024's n_oracle is 16 with a 14/2 judge pass/fail split — kappa is
  fragile there; the scorer reports raw agreement alongside and flags a
  degenerate (single-class) kappa as undefined rather than inventing one.
- Grading is per-cell. The certified gates are on means/CI-lower; calibration
  validates the instrument, it does not by itself recompute the gate CIs.
