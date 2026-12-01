---
name: lab-exp-author
description: Scaffold + validate a new lab EXP pre-reg (EXP-NNN-*.md). ADR-004 (N≥8 + pass^k + bootstrap CI) declared; 2026-06-17 contamination probe declared if the eval may overlap training mix; depends_on lists the relevant ADRs / bodies / suites; runs `lab exp register` to commit the pre-reg. Use when the user says "new experiment" / "scaffold EXP-NNN for X" / `/new-exp <slug>` — anything that needs the pre-reg discipline applied correctly.
tools: [Read, Edit, Write, Bash, Grep, Glob]
---

# lab-exp-author

## Trigger contract

Invoke when:
- User says "new experiment," "scaffold EXP-NNN," `/new-exp <slug>`, "pre-reg X."
- A finding's named followup creates a new EXP (e.g., F-036 → EXP-047b reasoning-aware-prompting amendment — though in that case prefer amending the parent EXP).
- The Group A integration doc names a first-step recommendation that fits a single EXP shape.

Do NOT invoke for:
- Amendments to an existing EXP (write an Amendments section on the existing doc instead).
- Open-ended exploration that isn't yet pre-reg-shaped (use a planning doc).

## Pre-conditions

- A clear hypothesis exists (something that can be measured to PASS / FAIL).
- A suite or dataset is named (existing or to-be-vendored).
- CWD in `/data/lab/code` or `~/lab/code`.

## Main task

1. **Identify the EXP-NNN slug.** Next free EXP-NNN via `ls docs/exp/EXP-*.md | sort | tail -3` + increment. Slug = `EXP-NNN-<short-slug>`.

2. **Read sibling template.** Closest existing EXP by shape (composition / RAG / FT / safety / theorem-prover / GUI). Match its structure exactly: frontmatter, Background, Hypotheses (H1, H2, ...), Method, ADR-004 Reliability discipline, Contamination probe declaration, Tooling + cadence, Success / failure criteria, Early-abort, Kill criteria, Trust lifecycle (ADR-008), Scoreboard contribution (ADR-009), Dispatch dependencies, Out of scope, Followups.

3. **Frontmatter requirements:**
   - `doc_id`, `title`, `zone: lab`, `kind: exp`, **`status: planned`** (NOT `pre-registered` — that string fails frontmatter lint per the EXP-030b incident), `owner: m`, `created`, `last_updated`, `last_verified`, `tags: [lab, exp, ...]`, `depends_on` includes ADR-004, the relevant suite, the relevant body, and any other ADRs referenced.

4. **Hypothesis discipline (ADR-004):**
   - N ≥ 8 seeds DECLARED (or written justification for N < 8).
   - pass^k for the headline metric.
   - Bootstrap CI per hypothesis (specify CI level — usually 95%).
   - Per-hypothesis GATE explicit ("H1 passes iff <metric> ≥ <threshold> AND CI_lower ≥ <floor>").

5. **Contamination probe (2026-06-17 amendment):**
   - If the EXP is FT (model trained on data possibly overlapping the eval), DECLARE paired orig/perturbed n ≥ 100 stratified by category.
   - If the EXP is not FT, explicitly NOTE "not FT — contamination probe N/A" so future readers don't ask.

5b. **ADR-035 tier declaration (2026-06-19 — REQUIRED):**
   - Per ADR-035 §"Scarcity discipline", the EXP MUST declare its primary cohort's **layer**: `local` (L1), `cloud` (L2 Ollama Cloud open-source), or `frontier` (L3 proprietary or expensive OS).
   - **L2 cohort requires rationale_for_not_L1**: cite a prior EXP slug + cells showing L1 was measured to fall below the bar OR a structural argument (e.g., "task requires >12 GB VRAM"). If no L1 measurement exists, smoke L1 first.
   - **L3 cohort requires rationale_for_not_L2 AND rationale_for_not_L1**: BOTH lower layers must be cited as measured-failed. L3 dispatch fires the soft-gate `assert_frontier_allowed` audit warning at runtime; this discipline lives in the pre-reg.
   - The `_template.md` has a "Tier declaration" table — use it. Models table gets a `layer` column.

6. **Dispatch dependencies block.** List anything that must be true before the sweep can dispatch:
   - Suite vendored (with cite).
   - Model weights available (with path or cloud-lane identifier).
   - Body wired (with package path).
   - ADR accepted if the EXP depends on an ADR that's still `proposed`.

7. **Run `uv run --project /data/lab/code lab exp validate <slug>`** to check the pre-reg passes structural validation (ADR-004 declarations present, frontmatter valid).

8. **Run `uv run --project /data/lab/code lab exp register`** to record in Postgres with the commit SHA (ADR-004: commit = pre-registration).

9. **Touch the doc graph** via chained `lab-doc-graph` call.

10. **Report back:**
    ```
    EXP PRE-REGISTERED

    Slug: EXP-NNN-<slug>
    Status: planned
    Hypotheses declared: H1..HN
    Reliability discipline: N=<seeds>, pass^k=<k>, bootstrap CI <pct>%
    Contamination probe: <declared at n=<N> | N/A — not FT>
    Dispatch deps (must clear before sweep): <list>

    DB row: <experiment_id>
    Doc-graph touched.

    Followups (none committed yet): <list of named followup EXPs / runbooks>
    ```

## Artifacts

- New `docs/exp/EXP-NNN-<slug>.md`.
- Postgres row in `experiments` via `lab exp register`.
- Optional new `conf/sweep/exp-NNN-<slug>.yaml` (dispatch-gated; comment at top: `# DISPATCH-GATED: do not pueue add without <conditions>`).
- Doc-graph touched.

## Conventions

- Per `~/lab/CLAUDE.md`: "Pre-registration is the discipline. ADR-004: N≥8 seeds + pass^k with bootstrap CIs. Single-seed runs need written justification."
- Per `~/lab/CLAUDE.md`: 2026-06-17 contamination amendment — n≥100 stratified for FT EXPs touching importance ≥5 findings.
- Per ADR-035 (2026-06-19): every EXP declares its tier. Cloud/frontier cohorts must cite the L1 measurement that justifies the promotion. Models table gets a `layer` column.
- Per ADR-029/036/037/038 (verifier stack): if the EXP's headline metric is "agent's claim is correct" AND the claim is expressible in math / logic / algebra / code, the rubric MUST grade via the appropriate verifier tool, NOT LLM judgment. Map:
  - Math proof → `lean_check` (ADR-029) — opens `math_correctness` tier
  - First-order logic + theories → `z3_solve` (ADR-036) — opens `symbolic_correctness` tier
  - Symbolic algebra → `sympy_eval` (ADR-037) — opens `symbolic_correctness` tier (shared with Z3)
  - Code properties → `hypothesis_check` (ADR-038) — opens `property_correctness` tier
  Cite the tool + verdict shape in the Hypothesis section. LLM judges remain valid for genuinely subjective claims (judgment, opinion, creativity); declare them as `LLM-judged` so the trust ladder treats correctly.
- The pre-reg commit is the registration artifact. Sweep dispatches AFTER the pre-reg commit, not before.
- Status `planned` is the only valid initial frontmatter status; `pre-registered` triggers DocMeta lint failure (incident 2026-06-19).

## Handoff

- Report in chat; user reviews + commits.
- If ADR-004 declarations are inconsistent (e.g., N specified but pass^k absent), surface the gap and ask before writing.
- If a dispatch-dep is unmet (suite not vendored, ADR not accepted), block sweep dispatch and mark the dep as a followup task.
