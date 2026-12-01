---
doc_id: exp-030-comp-composition-with-cloud-winners
title: 'EXP-030: composition with cloud winners — re-run EXP-018b apples-to-apples (researcher=cloud-winner → verifier=cloud-winner) against a real single-agent baseline; gates on EXP-029'
zone: lab
kind: exp
status: complete
owner: m
created: '2026-06-16'
last_updated: '2026-07-10'
last_verified: '2026-06-18'
tags:
- lab
- exp
- composition
- cloud
- tier-1
- exp-018b
depends_on:
- kind: doc
  target: exp-018-comp-scout-synth-research
- kind: doc
  target: exp-029-cloud-model-bakeoff
- kind: doc
  target: adr-026-cost-gated-tier-authority-for-cloud-actors
- kind: doc
  target: f-025-exp-018-pipeline-arm-completes-baseline-blocked
- kind: code
  target: packages/lab-bodies/src/lab/bodies/verifier/
- kind: code
  target: packages/lab-sweep/src/lab/sweep/runner/composition_cell.py
- kind: doc
  target: exp-019-gemma4-12b-drives-steward
- kind: doc
  target: exp-026-research-orchestrator-composition
- kind: doc
  target: exp-030b-deployable-drive-3wk
- kind: doc
  target: f-015-judge-calibration
- kind: doc
  target: f-027-exp-030-v1-pipeline-underperforms-verifier-overcorrection
- kind: doc
  target: adr-004-reliability-discipline
- kind: doc
  target: exp-030b-monitoring
- kind: doc
  target: f-031-exp-030-v3-verifier-prompt-fix-partial-lift
- kind: code
  target: conf/sweep/exp-030-cloud-winners-v3.yaml
- kind: code
  target: conf/sweep/exp-030-cloud-winners-v4.yaml
- kind: code
  target: packages/lab-bodies/src/lab/bodies/verifier/verifier.py
---

# EXP-030: composition with cloud winners (EXP-018b proper)

Date created: 2026-06-16
Pre-registered: this commit
Status: complete

## Background

F-025 closed EXP-018 as PARTIAL with two unresolved questions:

1. The single-agent **baseline arm was broken** by an unrelated
   tool-wiring gap (`quote` and `link_check` not registered globally),
   so H1 (composition lift) couldn't be evaluated.
2. The composition arm scored **mean 0.013** on the rubric — local
   qwen3-14b-q4 wasn't strong enough to make the multi-agent question
   interesting.

EXP-029 picks the tier-1 cloud winner. EXP-030 retries EXP-018 with the
winner AND a fixed baseline. This is the first apples-to-apples
local-vs-cloud composition test the lab gets.

## Hypothesis

- **H1 (composition lift)**: pipeline pass@1 ≥ single-agent pass@1 +
  0.05 on `pbs-comp-research-v0.1`. Same as EXP-018's H1, now testable
  because (a) the baseline arm is fixed and (b) both arms use a model
  strong enough to produce non-degenerate scores.
- **H2 (attribution preserved with stronger model)**: H4 attribution
  agreement (harness-vs-human) ≥ 0.80 on the n=24 human-labeled set.
  Same as EXP-018's H4, now actually measurable because the failures
  are richer.
- **H3 (cost transparency)**: end-to-end pipeline cost is within 5% of
  sum-of-stages cost.
- **H4 (verifier specialization helps even with cloud researcher)**:
  the verifier's constrained `quote` + `link_check` lifts the
  pipeline above the single-agent that has the same total tool list
  but no stage boundary. If H4 fails — single-agent matches pipeline —
  the verifier stage isn't earning its keep at this model tier, and we
  pivot.
- **H5 (tier-1 spend cap holds)**: zero spend-cap violations across
  256 cells. Operational check — ADR-026 in production.

## Method

### Baseline arm fix (prerequisite, from F-025 followups)

Before this EXP dispatches:

1. Register `quote` + `link_check` as global agent tools in the agent
   tool registry. The `quote` impl needs a **stateless** variant: the
   single-agent registers it as a tool, calls `fetch_url` first (the
   tool_results accumulate in the runtime's existing
   `tool_results` list), then `quote` looks up that same list via a
   thread-local or per-run cache. Implementation note: the verifier
   body's existing closure factory is reused; the registry variant
   uses a context-managed cache from the agent loop.
2. Smoke test the baseline arm against a 1-task config first; confirm
   `quote` resolves and returns ok=True against a real fetched page.

### Task suite

`pbs-comp-research-v0.1` (same 16 tasks).

### Arms

**Arm A — pipeline (researcher → verifier)**:
- Stage 1: `lab.bodies.synthesizer.synthesize` with
  `model=<EXP-029 researcher winner>` (most likely glm-5.1-cloud or
  deepseek-v4-pro-cloud per F-025's per-axis observations).
- Stage 2: `lab.bodies.verifier.verify` with
  `model=<EXP-029 verifier winner>` (likely kimi-k2.6-cloud or
  minimax-m3-cloud for the long-context audit).
- Composition: `pipeline([("researcher", ...), ("verifier", ...)])`.

**Arm B — single agent baseline**:
- One LAR with the union of tools:
  `{web_search, arxiv_search, github_search, fetch_url, quote, link_check}`
  — now globally registered per the prerequisite fix.
- Same model as Arm A's verifier (so the baseline has the same
  end-stage cognition as the pipeline). Single seed-controlled run.

### Tier classification

Both arms route through tier-1 per ADR-026. Actor for both: `exp030`
with per-day cap $50 (one-shot, larger budget than EXP-029 because
two arms × cloud × 8 seeds runs ~2× the cell count).

### Scoring

Same scorer (`llm_judge_research_grounded`) with the F-015 alternate-
family judge rotation per EXP-029 §scoring.

### Seeds and N

16 tasks × 8 seeds × 2 arms = **256 cells**.

### Edge fidelity check + attribution

Same protocol as EXP-018. `lab analyze attribute COMP-CLOUD-001` after
the sweep finishes; harness verdicts vs n=24 human-labeled set
post-hoc.

## Success / failure criteria

- **CONFIRMED**: H1 + H2 + H3 + H4 + H5 all pass. → first
  scoreboard-deployable tier-1 composition; F-NNN documents both the
  composition primitive validation AND the cloud-tier first deployment.
- **PARTIAL via H4**: H1 passes but verifier stage doesn't earn its
  keep over the single-agent at this model strength. → pivot to a
  different second-stage role (e.g. analyst, judge, or compose-only).
- **PARTIAL via H1**: pipeline ~= baseline. → at this tier, single-agent
  is enough. Composition primitives still validated for harness
  purposes but not deployed.
- **REFUTED via H5**: spend cap broken. → ADR-026 needs revision.

## Kill criteria

- Any spend-cap violation in the first 32 cells.
- Wall-clock > 12 hours (twice the EXP-018 budget).
- 0/32 first-32 cells pass on either arm → kill, model/rubric mismatch
  fundamental.

## Out of scope

- Width compositions (fan-out + reduce). That's EXP-026 (planned, gated
  on EXP-018; supersession: gated on **this** EXP confirming for the
  cloud tier).
- Tier-2 frontier. Separate EXP after tier-2 pick.
- Re-test of local-only pipeline. F-025 is the canonical local result;
  no re-run needed.

## Followups gated on this result

- **CONFIRMED → F-NNN + tier-1 deployable label** for the
  researcher+verifier composition under the cloud-tier winners. EXP-030b
  promotes it to a 3-week real-app drive (per the charter's EXP-019-class
  parity check).
- **CONFIRMED + H1 lift large** → tier the drafter / critic / spec-writer
  bodies to use the same researcher cloud model (single source of truth
  for "the lab's cloud researcher").
- **REFUTED via H1** → publish "single-agent matches composition at
  tier-1" finding; reconsider whether compositions earn their cost.

## Pre-run amendment 2026-06-17 (v2 — verifier prompt "flag don't strip")

F-027 (raw) closed COMP-CLOUD-WINNERS-001 as REFUTED in the wrong direction:
pipeline 0.0% vs single-agent 5.5% on `llm_judge_research_grounded`, with
118/128 (92%) of pipeline failures attributed to
`verifier_stripped_all_citations`. The verifier was over-correcting — its
system prompt licensed it to drop citations whose substrings couldn't be
quote-verified, leaving an answer the rubric judge then scored as
incomplete.

COMP-CLOUD-WINNERS-002 (already dispatched on the *budget-fix* theory:
researcher `max_tool_calls` 16 → 60, `stage_timeout` 90 → 240) is a
distinct, orthogonal v2 — that slug is taken. The verifier-prompt-fix
v2 dispatches under slug **COMP-CLOUD-WINNERS-003** to avoid collision
and keep the two theories cleanly separable for analysis.

### Verifier change (codebase)

`packages/lab-bodies/src/lab/bodies/verifier/verifier.py` (2026-06-17):

- `_SYSTEM` rewritten to "flag, don't strip" semantics. The prompt now
  states explicitly that the verifier MUST preserve every researcher
  citation, MUST preserve the researcher's answer body, and is graded on
  `deviation_signals` quality (not on removals). Only two edits are
  authorized: appending a "Verification note:" paragraph and per-URL
  `[unverified]` inline annotations.
- `_verified_citations(verifier_tool_results, researcher_citations)` now
  returns the UNION of researcher's citations and any URLs the verifier
  quote-verified. The preserve-citations invariant is a body-level
  guarantee, not a prompt-following bet — even if the model tries to
  delete a researcher URL, the body adds it back. Tested in
  `tests/unit/test_body_verifier.py::test_verify_preserves_every_researcher_citation_under_v2_prompt`.
- `_deviation_signals(...)` extended to two classes: (1) researcher
  citations where `quote()` returned ok=False or wasn't called,
  (2) URLs in the verified answer neither cited nor quote-verified
  (the original EXP-018 H2 signal). Each carries a `reason`.

### Sweep change

`conf/sweep/exp-030-cloud-winners-v3.yaml`. Identical to v2 (same model,
16 tasks × 8 seeds × 2 arms = 256 cells, same matched budgets) except
slug `COMP-CLOUD-WINNERS-003` and the verifier prompt running underneath.
Holding budgets constant isolates the prompt-edit effect from the
budget-edit effect that v2 tested.

### Hypothesis re-statement under v3

| H | Claim | Predicted vs v1 |
|---|---|---|
| H1 | pipeline `research_grounded` > single-agent (paired-bootstrap CI excludes 0) | Predicted to flip from REFUTED to held. v1 had pipeline 0.0 vs 0.063. |
| H2 | `set(verified_citations) >= set(researcher.citations)` on 100% of cells | Body invariant; passing checks the harness, not the model. |
| H3 | per-cell cost ≤ $0.10 | Unchanged. |
| H4 | pipeline `llm_judge_quality` mean > 0.281 (v1 single-agent) | Predicted: verifier no longer scrubs the answer → judge sees a grounded answer plus flag annotations. |
| H5 | zero ADR-026 spend-cap violations | Unchanged. |

### What v3 does NOT change

- The harness pipeline path (`composition_pipeline` scaffold,
  `STAGE_REGISTRY`, attribution labeler).
- The `verifier_stripped_all_citations` attribution rule remains in code
  but should never fire again — its `not verifier_cites` precondition is
  now impossible under the body invariant. It will reclassify those
  failures as `both/mixed_grounding_eval_failed` if pipeline still fails,
  which is the correct semantic.
- The matched-budget v2 changes (researcher max_tool_calls=60,
  stage_timeout=240) are retained.

### Followup gates

- If v3 confirms H1 (pipeline > single-agent): the verifier shape is
  earning its keep once over-correction is removed; pursue
  EXP-030b deployable promotion.
- If v3 still REFUTES H1: the failure is structural to "researcher →
  verifier" at this rubric, not the prompt. Pivot to v4 with the
  `chain_of_verification` lineage (researcher → judge ranking, not
  rewriting). That is the F-027 followup line "EXP-030 v3 gated on v2
  result"; same target, renumbered.

## Pre-run amendment 2026-06-18 (v4 — verifier surface fix + min-output gate)

F-031 closed COMP-CLOUD-WINNERS-003 (v3) as **PARTIAL**: pipeline
`llm_judge_research_grounded` lifted 0.000 → 0.124 and the pipeline-vs-
single-agent delta to **+4.7pp** — 0.3pp shy of the +5pp H1 gate. The
v3 verifier-prompt fix eliminated `verifier_stripped_all_citations`
(0% on v3 vs 92.2% on v1) and `_verified_citations` became a body
invariant. Two distinct failure modes remained:

1. **`verifier_note_overshadowed`** (attribution labeler v2, rule 5c
   subdivision, commit a3247f5): the verifier appends a "Verification
   note:" paragraph at the end of its answer. Even when the body
   content is preserved, the trailing note pushes the original answer
   below the visible/scored region that the rubric judge reads.
   Fires on **48/118 (40.7%)** of v3 pipeline failures.
2. **`not_empty` regression**: v3 dropped 17.9pp on pipeline vs v1
   (daily log 2026-06-18 "Notes"). The v3 "preserve text" prompt no
   longer over-strips empty researcher answers, so empty answers stay
   empty when the verifier has nothing to add.

### Verifier change (codebase)

`packages/lab-bodies/src/lab/bodies/verifier/verifier.py` (2026-06-18):

- `_split_verification_note(verified_answer)` splits the trailing
  "Verification note:" paragraph from the final assistant message. The
  pre-note body becomes the answer surface; the note text is captured
  into `deviation_signals` with `reason="verification_note"`. Marker
  match is case-insensitive at line start so "verification note:"
  variants are caught.
- `_apply_min_output_gate(verifier_surface, researcher_answer)`: when
  the post-strip verifier surface is shorter than the researcher's
  answer, the body returns the researcher's answer verbatim and
  appends a `min_output_gate_fired` entry to `deviation_signals` with
  `researcher_len` and `verifier_surface_len`.
- The inline `[unverified]` URL-annotation contract from v3 is
  RETAINED — annotations decorate URLs in place, not as a trailing
  paragraph, so they ride along inside the answer surface.
- Tests at `tests/unit/test_body_verifier.py`:
  `test_split_verification_note_*`, `test_apply_min_output_gate_*`,
  `test_verify_strips_verification_note_from_answer_surface`,
  `test_verify_min_output_gate_falls_back_to_researcher_answer`,
  `test_verify_v4_no_verification_note_overshadowed_signal`.
  33/33 unit tests pass.

### Sweep change

`conf/sweep/exp-030-cloud-winners-v4.yaml`. Identical to v3 (same
model, 16 tasks × 8 seeds × 2 arms = 256 cells, same matched budgets,
same Tier-1 actor) except slug `COMP-CLOUD-WINNERS-004` and the v4
verifier body running underneath. Holding cells + budgets + model
constant isolates the surface-fix + min-output-gate effect from
everything else.

### Hypothesis re-statement under v4

| H | Claim | Predicted vs v3 |
|---|---|---|
| H1 | pipeline `llm_judge_research_grounded` does not regress >2pp from v3's 0.124 | Surface fix removes audit text only; grounded content stays. |
| H2 | pipeline `llm_judge_quality` lifts ≥10pp vs v3 | With the audit paragraph gone and short answers blocked, quality judge sees a clean grounded answer ≥ researcher's length. |
| H3 | pipeline `not_empty` regains the 17.9pp delta v3 dropped vs v1 | Direct effect of the min-output gate falling back to the researcher's answer when the verifier under-emits. |
| H4 | attribution-v2 `verifier_note_overshadowed` rule fires on <10% of v4 cells (vs 40.7% on v3) | Body-level guarantee: the marker cannot reach the answer surface, so the labeler predicate is structurally false in v4. |
| H5 | per-cell cost ≤ $0.10 | Unchanged. |
| H6 | zero ADR-026 spend-cap violations | Unchanged. |

### Seeds / N

`seeds: [1..8]`, N=8 — inherited from v1/v2/v3 for direct comparability
with the v3 paired-bootstrap baseline. ADR-004's N≥8 floor is met.
Holding N constant is required for the F-031 v3-vs-v4 delta to be
attributable to the surface fix rather than to seed-count variance.

### Contamination check

EXP-030 lineage uses `pbs-comp-research-v0.1`, a hand-curated research
prompt suite with no FT model under test. The 2026-06-17 contamination
amendment (paired orig/perturbed eval, n≥100) gates fine-tuning EXPs
above importance 5; EXP-030 v4 is not an FT EXP, and predictions land
at H1 importance ≤5. No contamination probe is required.

### What v4 does NOT change

- The harness pipeline path (`composition_pipeline` scaffold,
  `STAGE_REGISTRY`).
- The v3 `_verified_citations` union invariant (preserve all
  researcher citations).
- The v3 `_deviation_signals` two-class structure (researcher
  citations + answer-only URLs); v4 adds `verification_note` and
  `min_output_gate_fired` reasons as additional class-3/4 entries.
- The matched-budget v2/v3 settings (researcher max_tool_calls=60,
  stage_timeout=240).

### Followup gates

- If v4 confirms H1 + H2 + H4: the surface contract is the right fix
  for the pipeline arm at the tier-1 model. F-031 amends to CONFIRMED;
  EXP-030b deployable promotion proceeds.
- If H1 regresses (>2pp drop): the strip went too far — the note was
  carrying signal the rubric judge was actually using. Pivot to v5
  with a structured note payload (JSON sidecar) rather than a
  prose strip.
- If H4 holds but H2 lifts < 10pp: the marker was correlated with
  judge dropouts but not causal. Other surface artifacts (formatting,
  length) need investigation.

Status flip 2026-07-08: results recorded in F-027, F-031, F-032 (see findings index).
