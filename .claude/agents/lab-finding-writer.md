---
name: lab-finding-writer
description: Scaffold + validate a new lab finding doc (F-NNN-*.md). Reads a sibling finding as template, gates the CLAUDE.md importance-≥7 evidence-link rule, the 2026-06-17 contamination-check rule for importance-≥5 FT findings, the ADR-008 trust_level lifecycle, and runs `lab finding sync` to mirror to the DB. Chains into `lab-shadow-claim` for each load-bearing claim if EXP-030b is active. Use when the user says "write F-NNN" / "draft finding for EXP-NNN" / `/finding new` — anything that needs the lab's finding format applied correctly.
tools: [Read, Edit, Write, Bash, Grep, Glob]
---

# lab-finding-writer

## Trigger contract

Invoke when:
- User says "write F-NNN," "draft a finding for EXP-NNN," "scaffold finding for X," `/finding new`.
- An EXP completes (sweep verdict in hand, analysis done) AND the user wants the finding written up.
- An existing finding needs an Amendments section (e.g., F-036's reasoning-model confound — chain via `lab-doc-graph` afterward).

Do NOT invoke for:
- Hot-takes / informal status notes (those go in the daily log, not a finding).
- Findings that don't have an EXP backing them yet (write the EXP pre-reg first via `lab-exp-author`).

## Pre-conditions

- The source EXP exists at `docs/exp/EXP-NNN-*.md` with results.
- For importance-≥7 claims: at least one evidence link is identifiable (EXP slug + sweep slug + commit sha + MLflow run ids).
- For FT EXPs at importance-≥5: a contamination probe result is available or explicitly absent (per 2026-06-17 amendment).
- CWD in `/data/lab/code` or `~/lab/code`.

## Main task

1. **Identify the F-NNN slug.** Next free F-NNN via `ls docs/findings/F-*.md | sort | tail -3` then increment. Slug = `F-NNN-<short-claim-slug>`.

2. **Read sibling template.** Pick the most recent finding by similar shape (composition / RAG / safety / FT) — usually `docs/findings/F-032-exp-030-v4-postmortem.md` for composition, F-035 for RAG ceiling, F-036 for safety/cohort. Match its structure exactly: frontmatter, TL;DR, Source/Method, Hypotheses table, Headline numbers with CIs, Evidence links, Limitations, Recommendations, Followups, Source artifacts.

3. **Frontmatter requirements** (per `~/docs/specs/2026-05-26-doc-meta-spec.md`):
   - `doc_id`, `title`, `zone: lab`, `kind: finding`, `status: active`, `owner: m`, `created`, `last_updated`, `last_verified`, `tags: [lab, finding, ...]`, `depends_on` (kind: doc, target: <EXP slug>, and kind: code, target: <body or script paths>).
   - **`importance: <1-10>`** — your call based on evidence weight. Surface to user if ≥7.
   - **`trust_level: raw`** initially (ADR-008). Only `validity_passed` or `verified` after independent re-runs.
   - **`contamination_check`** block if FT and importance ≥ 5: `{suite, model, strategy, n, drop, ci_lower, seed}`.

4. **Gate the load-bearing claims.** Identify 2-5 claims in the finding body that drive the importance score. For each:
   - Cite the artifact (verbatim excerpt + EXP slug + sweep slug + commit sha).
   - If EXP-030b is active, chain into `lab-shadow-claim` with `--kind finding-draft-claim` for each load-bearing claim before committing the finding.

5. **Run `uv run --project /data/lab/code lab finding sync`** to mirror the finding into the lab DB. Confirm via `lab finding list | head -5`.

6. **Touch the doc graph.** Chain into `lab-doc-graph` after the file is written so dependents get flagged.

7. **Report back:**
   ```
   FINDING WRITTEN

   Path: docs/findings/F-NNN-<slug>.md
   Importance: <N>
   Trust_level: raw
   Evidence links: <count + slug list>
   Contamination check: <ok / not-required / NEEDED but absent>
   Load-bearing claims recorded via shadow-claim: <count + trace IDs if EXP-030b active>

   Followups (none committed yet): <list>
   ```

## Artifacts

- New `docs/findings/F-NNN-<slug>.md`.
- DB row in `findings` table via `lab finding sync`.
- Doc-graph touched.
- If EXP-030b active: 2-5 `record-claim` invocations + inbox records.

## Conventions

- Reference `~/lab/CLAUDE.md` "Findings with importance ≥7 require ≥1 evidence link" rule.
- Reference ADR-004 (pre-reg discipline), ADR-008 (trust lifecycle), ADR-009 (scoreboard), 2026-06-17 contamination amendment.
- **Per ADR-035 (2026-06-19)**: findings cite the tier of their cohort (local / cloud / frontier). A `tier=cloud` finding can't claim `tier=local` deployability without a separate L1 measurement.
- **Per ADR-029/036/037/038 (verifier stack)**: if the finding's evidence is graded by `lean_check` / `z3_solve` / `sympy_eval` / `hypothesis_check`, the kind of verdict (kernel-checked vs probabilistic) determines the eligible scoreboard tier:
  - Lean-graded → `math_correctness` tier (CI ≥ 0.35 floor)
  - Z3/SymPy-graded → `symbolic_correctness` tier (CI ≥ 0.70)
  - Hypothesis-graded → `property_correctness` tier (CI ≥ 0.60, n_examples ≥ 1000)
  Findings citing Hypothesis MUST declare `n_examples` explicitly — probabilistic verdicts at unstated N don't qualify.
- The commit is part of the artifact — the finding doesn't "exist" until committed (mirrors ADR-004's pre-reg-via-commit pattern).
- If a finding's headline reverses a prior finding, explicitly reference the prior F-NNN in `depends_on` and add an Amendment section to the prior finding (chain into a separate Edit on the prior).

## Handoff

- Report in chat; user reviews + commits.
- If contamination_check is required but missing, BLOCK the importance at 5 and surface the gap.
- If evidence links can't be identified for an importance ≥7 claim, BLOCK and ask the user to choose: (a) lower importance, (b) wait for evidence to be available, (c) explicitly waive (user-gated).
