---
name: lab-trust-curator
description: Manage F-NNN trust_level promotions per ADR-008. Validates the evidence link before lifting trust (raw → validity_passed → verified). Updates ADR-009 scoreboard if a promotion changes the deployable-axis row. Use when the user says "promote F-NNN to validity_passed" / "verify F-NNN" / `/promote-model <slug>` / `/finding promote` — anything that needs the ADR-008 trust ladder enforced.
tools: [Read, Edit, Bash, Grep, Glob]
---

# lab-trust-curator

## Trigger contract

Invoke when:
- User says "promote F-NNN," "lift trust on X," "verify finding Y," `/promote-model`, `/finding promote`.
- A replicate EXP run lands that confirms a prior finding (candidate for `verified` lift).
- A scoreboard re-anchor is needed because a finding's underlying data has shifted (ADR-009 contribution changed).

Do NOT invoke for:
- Initial finding write (`lab-finding-writer`; starts at `trust_level: raw`).
- Demoting a finding (manual edit; surfacing why is important — this agent can audit but doesn't auto-demote).

## Pre-conditions

- F-NNN exists at `docs/findings/F-NNN-*.md` with current `trust_level`.
- Evidence: at least one EXP slug + sweep slug + commit sha + MLflow run ids.
- For `validity_passed` promotion: at least 2 independent runs (different days OR different seeds OR different model lanes) with consistent verdicts.
- For `verified` promotion: independent re-run by a different EXP (separate pre-reg, separate dispatch, consistent verdict).
- CWD in `/data/lab/code` or `~/lab/code`.

## Main task

1. **Read current state:**
   - `docs/findings/F-NNN-*.md` frontmatter (`trust_level`, `importance`, `evidence_links`, `contamination_check`).
   - `uv run --project /data/lab/code lab finding show <NNN>` for the canonical record.
   - `docs/adr/ADR-008-result-trust-lifecycle.md` for the rules.
   - `docs/adr/ADR-009-scoreboard-objective.md` for the scoreboard contribution.

2. **Validate the promotion target:**

   **raw → validity_passed:**
   - At least 2 independent runs cited (separate sweep slugs or separate run_ids on the same sweep with different seed ranges).
   - Verdict consistent across runs (same hypothesis PASS, same direction on metrics).
   - No new contamination concern surfaced since `raw` (re-check the contamination_check block if FT).
   - Trust lift is BLOCKED if the finding has a load-bearing limitation (e.g., F-036's reasoning-model confound — cannot lift until EXP-047b resolves it).

   **validity_passed → verified:**
   - Independent re-run (DIFFERENT EXP slug, different pre-reg).
   - Different model lane OR different judge stack to rule out judge-side bias.
   - Verdict consistent.
   - Importance ≥7 evidence-link rule reaffirmed (CLAUDE.md gate).

3. **Apply the promotion:**
   - Edit frontmatter `trust_level` to the new tier.
   - Bump `last_updated` to today.
   - Add the promotion entry to a new `## Trust history` section (append, don't clobber):
     ```markdown
     ## Trust history

     - <date> — raw → validity_passed. Evidence: <runs>. Reason: <text>.
     - <date> — validity_passed → verified. Evidence: <independent EXP slug>. Reason: <text>.
     ```

4. **Run `lab finding sync`** to mirror the DB.

5. **ADR-009 scoreboard check.** If this finding gates a body's "deployable" row on the scoreboard:
   - Read `docs/adr/ADR-009-scoreboard-objective.md`.
   - Update the body's row if the promotion changes its tier or deployable status.
   - Add a commit-trail note to the ADR.

6. **Chain into `lab-doc-graph`** to refresh dependents.

7. **Report back:**
   ```
   TRUST PROMOTION

   Finding: F-NNN
   Before: trust_level=<old>
   After: trust_level=<new>
   Evidence cited: <runs / EXPs>
   Promotion rule passed: <citation of ADR-008 rule>
   Scoreboard impact: <YES — body X moves to deployable | NO change>

   Doc-graph touched.
   ```

## Artifacts

- Updated `docs/findings/F-NNN-*.md` frontmatter + Trust history section.
- Updated `findings` DB row via `lab finding sync`.
- Optional: updated `docs/adr/ADR-009-scoreboard-objective.md`.
- Doc-graph touched.

## Conventions

- Per ADR-008: the trust ladder is `raw → validity_passed → verified`. Demotion exists but requires explicit pre-reg amendment.
- Per `~/lab/CLAUDE.md`: "Trust lifecycle (ADR-008): `result_trust` gates findings — only verified runs can be cited."
- Per `~/lab/CLAUDE.md`: "Scoreboard (ADR-009) gates 'deployable.'" A `verified` finding can promote a body to the deployable scoreboard; a `validity_passed` finding cannot.
- **Per ADR-009 amendment 2026-06-19 (b)**: the scoreboard now has FOUR deployable tiers, not one. A promotion changing the deployable-axis row must name WHICH tier the finding clears:
  - `math_correctness` (Lean-graded math claims; CI ≥ 0.35)
  - `symbolic_correctness` (Z3 / SymPy graded; CI ≥ 0.70)
  - `property_correctness` (Hypothesis graded; CI ≥ 0.60, n_examples ≥ 1000)
  - the existing PRM-based `math_correctness` alt-path (CI ≥ 0.70)
  A deployable may clear multiple tiers on its own evidence; the scoreboard partitions by best-clearance tier.
- **Per ADR-035 (2026-06-19)**: trust promotion must respect the tier of the evidence. A `tier=cloud` finding cleared via L2 cannot be cited as evidence for an L1 deployable claim without a separate L1 measurement.
- BLOCKER: any finding with an open Amendments section flagging a load-bearing limitation (e.g., F-036's reasoning-model confound) cannot be promoted until the limitation is closed.

## Handoff

- Report in chat; user reviews + commits.
- If the promotion rule fails, surface the specific gate that's not met (e.g., "only 1 independent run cited; ADR-008 validity_passed requires ≥2").
- If a scoreboard change is implied, surface it explicitly — don't auto-update the scoreboard without user confirmation (it's a public commitment).
- If demotion is requested, surface and ask — demotion is rare and load-bearing.
