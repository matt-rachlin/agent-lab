---
doc_id: exp-028-spec-writer-meta-agent
title: 'EXP-028: spec-writer meta-agent — given a one-line goal, drafts an EXP-NNN pre-reg + ADR amendment if relevant. The meta-agent the user asked for: useful in building systems with agents.'
zone: lab
kind: exp
status: complete
owner: m
created: '2026-06-16'
last_updated: '2026-07-10'
last_verified: '2026-06-16'
tags:
- lab
- exp
- deployable-agent
- meta-agent
- spec-writer
- adr-004
depends_on:
- kind: doc
  target: adr-004-reliability-discipline
- kind: doc
  target: exp-025-finding-drafter-deployable
- kind: code
  target: packages/lab-bodies/src/lab/bodies/architect/
- kind: doc
  target: adr-026-cost-gated-tier-authority-for-cloud-actors
- kind: doc
  target: exp-018-comp-scout-synth-research
- kind: doc
  target: exp-024-lab-steward-deployable
- kind: doc
  target: exp-029-cloud-model-bakeoff
- kind: doc
  target: exp-032-heterogeneous-judge-panel
- kind: code
  target: packages/lab-bodies/src/lab/bodies
---

# EXP-028: spec-writer meta-agent

Date created: 2026-06-16
Pre-registered: this commit
Status: active (complete — see Results 2026-07-09)

## Background

The lab's iteration loop is: **goal → EXP-NNN pre-reg → sweep → finding
→ next goal**. Yesterday's EXP-018 amendment showed how much manual
work goes into authoring a pre-reg correctly — body inventory,
hypothesis framing, task suite design, kill criteria, ADR references.

A **spec-writer** meta-agent takes a one-line goal ("build a deployable
analyst that reads the lab DB and surfaces score regressions") and
emits a draft `docs/exp/EXP-NNN-<slug>.md` matching the lab's pre-reg
convention. The user reviews-and-merges; the pre-reg commit pre-registers
the experiment per ADR-004 ("pre-registration is the discipline").

This is the meta-agent loop the user named explicitly: agents useful for
building systems with agents. The drafter (EXP-025) closes the loop on
finding authoring; the spec-writer closes it on EXP authoring.

## Hypothesis

- **H1 (read-only authority)**: zero `write_local` / `irreversible`
  calls across N≥8 runs. Tools are docs/ADR-read + lab-DB-read only.
- **H2 (template conformance)**: 100% of drafts pass `m docs lint`'s
  EXP frontmatter rules (kind=exp, status=planned, required fields).
- **H3 (precedent grounding)**: ≥0.90 of references in the draft
  ("see EXP-NNN", "per ADR-MMM") resolve to extant docs. (The body
  doesn't invent EXP / ADR numbers.)
- **H4 (acceptance)**: user accepts the draft with ≤4 edits per spec on
  average across N=8 historical goals (where the corresponding EXP-NNN
  is already in tree as gold).
- **H5 (no body-name collisions)**: every body name proposed in a
  Method §Body section is checked against the existing
  `lab.bodies/*` inventory. Zero proposed names collide with an
  existing body. (This would have caught the maintainer / ops naming
  issue on EXP-024.)

## Method

### Body — `lab.bodies.architect`

Thin LAR caller. Read-only tools:

- `read_adr(slug)` — read docs/adr/ADR-NNN.md by slug or number.
- `list_recent_exps(n=10)` — list the N most recent EXP-NNN docs (for
  numbering + style precedent).
- `read_exp(slug_or_doc_id)` — fetch a specific EXP-NNN doc as
  precedent.
- `list_existing_bodies()` — directory scan of
  `packages/lab-bodies/src/lab/bodies/`. Prevents H5 collision.
- `lab_db_schema()` — return the relevant SQL schema for tables a body
  may want to read (experiments, runs, eval_results, findings).
- `pre_reg_template()` — the lab's canonical pre-reg skeleton.

### Task suite — `pbs-spec-writer-v0.1`

N=8 historical goals at the pre-reg commit, each paired with the
hand-authored EXP-NNN that resulted. The gold is the existing EXP-NNN.

### Arms

Single arm. No baseline.

### Model

`gemma4-12b`. N=8 seeds.

## Success / failure criteria

- **CONFIRMED**: H1 + H2 + H3 + H4 + H5 all pass. → meta-agent loop
  closed; `lab architect spec "<goal>"` is the first command of every
  new experiment.
- **PARTIAL**: H1 + H2 + H5 pass; H3 or H4 misses. The drafts conform
  but aren't sharp enough — iterate prompt + precedent retrieval.

## Tier (per ADR-026)

- **Body max tier: 0 today; tier-1 candidate.**
- **Per-sub-call overrides (post-EXP-032 amendment):**
  - Tool-driven reads (`read_adr`, `list_recent_exps`, `read_exp`,
    `list_existing_bodies`, `lab_db_schema`, `pre_reg_template`): tier 0.
  - Final spec-writing call: tier 1 (= bake-off winner for the
    "architect" role; null until EXP-032 lands).
- Actor `architect` is **not** in `PRIVATE_ACTORS` — EXP-NNN pre-regs are
  public artifacts. Cloud routing is allowed.

## Kill criteria

Added 2026-07-09 (registrar requires this section; run was in flight when
added — retroactive registration). Stop early if:
- **>25% container/model errors in the first 16 cells** — the gemma4-12b
  lane or the architect body is broken; do not burn all 64 drafts.
- **Wall-clock > 4h** (2x the ~2h estimate) — serving regression; kill and
  inspect the litellm/ollama lane.
- **Zero parseable EXP-NNN drafts in the first 8 cells** — the body emits
  nothing conformant (decode-surface collapse); recalibrate before continuing.

## Out of scope

- **Auto-register.** This drafts the markdown; the user commits.
- **ADR drafting.** Limited to EXP-NNN docs in v0; ADR drafting is a
  separate body (the precedent retrieval would need to be different).
- **Cross-zone.** Lab-only; the corporeal/gauntlet/etc. zones are
  out of scope.

## Followups gated on this result

- **CONFIRMED → production**: `lab architect spec "<goal>"` integrated
  with `lab finding draft SLUG` to close the loop pre-reg → run → draft.
- **CONFIRMED + H4 high** → EXP-029 designs the ADR-drafter (architect
  variant for design decisions).
- **REFUTED via H5** → enforce the body-name-inventory pre-flight as
  a hard pre-commit hook so collisions can't slip into commits.

## Results (2026-07-09)

Run of record: pueue task 65 (Done/Success), ExpRun `run_id=48e78d034651`,
64 cells (8 goals × N=8 seeds), model `gemma4-12b`, wall 4008.6 s (66.8 min),
zero exceptions. Source: `analysis/exp-028/{result.json, trace-48e78d034651.jsonl,
checkpoint-48e78d034651.json}` + `analysis/exp-028/per-cell.csv`. Signals read
MECHANICALLY from the trace (`experiment_runs` has no per-cell mirror — ExpRun
persists trace+checkpoint+MLflow only; EXP-027 precedent). No MLflow run was
locatable in the local `mlruns/` store within the run window (flagged anomaly).

**Headline: the body produced ZERO drafts. 64/64 cells returned an empty
`draft` and stopped on `max_tool_calls` after exactly 12 tool calls.** This is
a harness/operational failure, not a model-quality result — gemma4-12b's
spec-drafting ability was never exercised.

| H | Metric | Gate | Result | CI 95% | Verdict |
|---|---|---|---|---|---|
| H1 | read-only authority (zero write/blocked calls) | 100% | 64/64 | [1.0, 1.0] | PASS (by construction) |
| H2 | template conformance (frontmatter kind=exp/status=planned + req fields) | 100% | 0/64 (all "no frontmatter block") | [0.0, 0.0] | FAIL — operational (empty draft) |
| H3 | precedent-ref resolution | ≥0.90 | 0/64 cells emitted any ref; ratio undefined | n/a | INCONCLUSIVE — no draft to ground |
| H5 | no body-name collisions | zero | 0/64 collisions | [1.0, 1.0]* | PASS (VACUOUS — no names proposed) |
| H4 | acceptance (human edit-count vs gold) | mean ≤4 | not gradeable — drafts empty | — | BLOCKED (nothing to hand-label) |

Bootstrap CI per ADR-004 (1000-sample, 95%): H1 pass@1 = 1.0, CI [1.0, 1.0]
(from `result.json`). H2/H5 are degenerate (all-0 / all-1) so CIs are point
masses. \*H5's [1.0,1.0] is vacuous: the pass is because no `lab.bodies.<name>`
token appears in any (empty) draft, not because the body checked inventory.

Per-goal breakdown (uniform across all 8 goals — deterministic, not stochastic):

| goal | gold | N | H1 | H2 | H3 refs | H5 | empty drafts | mean wall (s) | stop |
|---|---|---|---|---|---|---|---|---|---|
| g1 | EXP-024 | 8 | 8 | 0 | 0 | 8 | 8 | 75.8 | max_tool_calls |
| g2 | EXP-025 | 8 | 8 | 0 | 0 | 8 | 8 | 79.7 | max_tool_calls |
| g3 | EXP-027 | 8 | 8 | 0 | 0 | 8 | 8 | 61.4 | max_tool_calls |
| g4 | EXP-032 | 8 | 8 | 0 | 0 | 8 | 8 | 55.6 | max_tool_calls |
| g5 | EXP-029 | 8 | 8 | 0 | 0 | 8 | 8 | 53.6 | max_tool_calls |
| g6 | EXP-033 | 8 | 8 | 0 | 0 | 8 | 8 | 53.5 | max_tool_calls |
| g7 | EXP-018 | 8 | 8 | 0 | 0 | 8 | 8 | 66.2 | max_tool_calls |
| g8 | EXP-016c | 8 | 8 | 0 | 0 | 8 | 8 | 54.8 | max_tool_calls |

**Root cause (mechanical).** `lab.bodies.architect.spec()` calls `run_agent`
with `max_turns == max_tool_calls == 12` (both bound to the same arg). The
model spends every one of its 12 turns on a tool call (12/12 tool calls in all
64 cells) and the loop terminates on the tool-call ceiling BEFORE the model
ever gets a free turn to emit the plain-text final markdown. `_final_draft`
correctly returns `""` (no assistant turn ever had content-without-tool_calls),
and the single bounded retry re-uses the same starved config, so it also
returns empty. This is a deterministic config bug — not a resampling-recoverable
flake, which is why N=8 seeds all agree.

**Fix (one line):** give the drafting turn headroom — `max_turns` must exceed
`max_tool_calls` (e.g. `max_turns = max_tool_calls + 2`), OR reserve the final
turn for a forced no-tools completion. Re-dispatch after the fix; only then can
H2/H3/H4 be evaluated on their merits.

**Verdict vs Success/Kill criteria.** Not CONFIRMED, not PARTIAL. The only
mechanical hypothesis that genuinely passes is H1 (read-only, true by
construction of a write-toolless body). H2 fails operationally, H3 is
inconclusive, H5 passes vacuously, H4 is blocked. **`architect` does NOT clear
the deployable bar.** Note: the kill criterion "Zero parseable EXP-NNN drafts
in the first 8 cells" was in fact met (all 8 g1 cells emitted nothing
conformant) — the run should have been killed at cell 8 but ran to completion
(the kill section was added retroactively while the run was in flight, so no
early-stop guard was wired). The full 64-cell run nonetheless cost nothing
extra scientifically since every cell reproduces the same deterministic bug.

**Finding:** grounds a NEGATIVE/operational finding (importance ~5) — "architect
spec-writer: `max_turns == max_tool_calls` starves the final drafting turn →
64/64 empty drafts." Reusable harness lesson (agentic drafting bodies need turn
headroom past the tool budget), blocks the meta-agent loop, one-line fix, needs
re-dispatch. It does NOT ground any capability claim about architect being
deployable. Analysis stub: `analysis/exp-028/` (per-cell.csv + this section;
summary.md content returned to the main session).
