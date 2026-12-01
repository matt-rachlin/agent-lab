---
doc_id: adr-049-harness-design-discipline
title: 'ADR-049: harness-design discipline — pre-reg, trust ladder, scoreboard,
  tier, and contamination probe for the harness side of the lab'
zone: lab
kind: adr
status: superseded
superseded_by: adr-078-evidence-triggered-harness-ablation
owner: m
created: '2026-06-20'
last_updated: '2026-07-15'
last_verified: '2026-07-15'
tags:
- lab
- adr
- harness
- discipline
- meta-adr
- nygard
- harness-discipline
depends_on:
- kind: doc
  target: adr-004-reliability-discipline
- kind: doc
  target: adr-008-result-trust-lifecycle
- kind: doc
  target: adr-009-scoreboard-objective
- kind: doc
  target: adr-014-composition-multi-agent
- kind: doc
  target: adr-022-lab-bodies-package
- kind: doc
  target: adr-035-open-source-cloud-driven-agents
- kind: doc
  target: adr-039-agent-containerization-invariant
- kind: doc
  target: adr-040-contextual-retrieval
- kind: doc
  target: adr-041-context-recipe-protocol
- kind: doc
  target: adr-042-verifier-grounded-emission
- kind: doc
  target: adr-043-agent-memory
- kind: doc
  target: adr-047-query-rewriting
- kind: doc
  target: adr-044-tool-selection
- kind: doc
  target: adr-045-reflexion-wrapper
- kind: doc
  target: adr-046-mipro-compile-research-assistant
- kind: doc
  target: adr-048-third-party-eval-harness
- kind: doc
  target: adr-002-inference-routing
---
> **SUPERSEDED (2026-07-15).**
> [ADR-078](ADR-078-evidence-triggered-harness-ablation.md) replaces this
> blanket, retrospective discipline with a narrow, evidence-triggered rule.

> **AUDIT NOTE (2026-07-13, ARCH-5).** This ablation discipline is currently
> DOC-ONLY: 0 of the EXP corpus carries the `harness-ablation` tag, harness
> modules declare no trust state, and no tooling surfaces the requirement — yet
> the per-model harness is routed into the production run_agent path for every
> body (effectively deployed un-ablated). Either land the WITH/WITHOUT ablation
> EXPs this ADR mandates, or downgrade the claim to aspirational until tooling
> enforces it. (The BODY side, by contrast, IS genuinely CI-gated.)


# ADR-049: harness-design discipline

Date: 2026-06-20
Status: superseded by ADR-078 (2026-07-15)
Deciders: Matt Rachlin

## Context

The lab has, since the charter, run two sides of the deployable-agent
problem in parallel:

- The **model side**: which checkpoint, which decoding surface, which
  fine-tune, which prompt-format. Concrete artifacts: the inference
  router (ADR-002), the local-vs-cloud tier rule (ADR-035), the trust
  lifecycle that gates a finding by its model run's verification
  (ADR-008), the pre-registration discipline that says "N≥8 seeds +
  pass^k + bootstrap CI or it's not a finding" (ADR-004), the scoreboard
  that defines what "deployable" means as a multi-axis objective
  (ADR-009), and the 2026-06-17 contamination amendment that requires a
  perturbed-twin probe (n≥100 stratified, n=400 ideal) for any FT
  experiment whose eval suite may overlap training mix.
- The **harness side**: everything around the model call that makes a
  body capable of doing real work — the container that isolates tools
  (ADR-039), the retrieval mode and its context recipe (ADR-040 /
  ADR-041), the verifier-grounded emission protocol that prevents the
  model from speaking past its checker (ADR-042), and (in flight from
  the 2026-06-20 parallel author workflow `wpf6ns7fl`) the agent memory
  primitive (ADR-043), query-side rewriting (ADR-047 — distinct file
  from agent-memory, naming collision noted separately), tool selection
  (ADR-044), the reflexion wrapper (ADR-045), MIPRO-compile for
  research_assistant (ADR-046), and the third-party eval harness
  (ADR-048).

The asymmetry: the model-side stack is a coherent discipline ladder
that every model EXP is graded against. The harness-side stack is a
set of well-justified tactical decisions, each of which is sound in
isolation — but there is no umbrella declaring how a new harness
piece gets pre-registered, when it earns "verified" status, what counts
as a "deployable harness," how harness complexity tiers up, or whether
a harness piece's lift survives perturbation. New harness ADRs land in
varying shapes because no template forces a common discipline.

This asymmetry has practical cost. The 2026-06-20 parallel author
workflow shipped six harness ADRs (043 through 048) in one batch. Each
is locally coherent. None declares its scoreboard axes, its ablation
EXP slug, its contamination posture, or its tier. The trust-curator
tool (`lab finding promote`) has no way to ask "is this harness piece
verified?" because there is no harness-side trust state. The doc graph
cannot surface "harness pieces stuck in `raw` for >14 days" because
there is no harness-side state field.

This ADR closes the asymmetry. It does not introduce new measurement
infrastructure — it declares the discipline that already-existing
infrastructure (pre-reg EXPs, MLflow runs, contamination probes, the
scoreboard) extends to govern. It is a meta-ADR: every future
harness ADR cites it, every existing harness ADR is retroactively
graded against it, and the doc graph gains a `harness-discipline`
tag so harness-side state becomes filterable.

The user confirmed (2026-06-20) that this lands as **one umbrella
ADR** rather than five sub-ADRs. The umbrella is easier to grep,
easier to cite from harness ADRs, and easier to amend coherently.
If downstream application proves cumbersome — for example, if the
contamination-probe concern needs an independent amendment cycle from
the tier discipline — split out at that point. Section 5 of the
Alternatives section documents the trigger.

## Decision

The lab adopts a five-part **harness-design discipline** that mirrors
the model-side discipline stack. Each part below names the model-side
ADR it mirrors so future readers can grep both sides.

### 1. Harness pre-registration — mirrors ADR-004

Every new harness piece (a memory layer, a retrieval mode, a wrapper,
a selector, a context recipe, an eval harness, a compiled body, etc.)
requires an **ablation EXP** that measures the harness piece's effect
**WITH vs WITHOUT** on the same task suite, under matched conditions.

Concrete shape:

- The EXP is pre-registered in `code/docs/exp/EXP-NNN-<slug>.md` per
  the standard convention; the EXP file's commit is the pre-reg
  timestamp. No separate harness numbering — harness EXPs share the
  EXP-NNN space with model EXPs, distinguished by a frontmatter tag
  `harness-ablation`.
- The ablation matches ADR-004's discipline: **N≥8 seeds**, pass^k
  with bootstrap CIs (95% by default), reported as a verdict against
  the pre-registered threshold.
- The "WITHOUT" arm must be a real configuration the harness can run
  in — not a notional baseline. For an agent_memory ablation, this
  means a body variant with the memory layer disabled at the
  configuration level, not a separate codebase fork.
- The "WITH" arm must be the configuration the harness piece will
  actually ship in. Tuning the harness's hyperparameters post-hoc to
  beat the WITHOUT arm is a contamination event — pre-register the
  hyperparameter set or pre-register the search.
- A harness piece without a landed ablation EXP **cannot be cited as
  contributing to a finding above importance 5** (mirrors the
  contamination probe's importance floor).

The intent is to make harness pieces falsifiable on the same terms as
model pieces. A harness piece that cannot specify its WITH-vs-WITHOUT
comparison is a configuration claim, not a measurement.

### 2. Harness trust lifecycle — mirrors ADR-008

Every harness piece has a **trust state**, recorded in the harness
piece's source-of-truth doc (the ADR, the body's module docstring, or
the harness EXP), and surfaced by the trust-curator tooling.

The four states:

- **`raw`** — authored, design decision made, no ablation EXP has
  produced a measurement. A piece in `raw` may be integrated into
  experimental bodies for further measurement, but cannot be cited as
  evidence for a finding.
- **`ablated`** — an ablation EXP per §1 has landed, the WITH-vs-WITHOUT
  lift has been measured with N≥8 seeds + bootstrap CI, the verdict is
  recorded. May be cited as evidence at importance ≤5.
- **`verified`** — integrated into **≥1 production body** (one of
  `lab.bodies.*` that is in active use, not a smoke harness), AND a
  perturbed-suite contamination probe per §5 has been passed (the
  lift did not collapse on the perturbed twin). May be cited as
  evidence at any importance level.
- **`deployed`** — the harness piece is the **default** in ≥1
  production body (not opt-in), AND the body's scoreboard tier per
  §3 / §4 clearance has been cleared with the piece active. Cited in
  the scoreboard as part of the deployable surface.

Promotion rules, explicit:

- `raw → ablated`: ablation EXP per §1 has landed in tree with a
  verdict.
- `ablated → verified`: integration commit lands AND perturbed-suite
  probe per §5 passes (lift drop ≤5pp on the perturbed twin).
- `verified → deployed`: the body's scoreboard run with the piece
  active clears the deployable bar per ADR-009.

Demotion is allowed and expected. A piece can be demoted from
`verified` to `ablated` if a re-run on a refreshed task suite shows
the lift no longer holds. The trust state is the current best
estimate, not a one-way ratchet.

### 3. Harness scoreboard — mirrors ADR-009

Every harness piece declares its expected impact on **five axes**:

1. **`accuracy_lift`** — pre-registered lift in the task suite's
   primary metric (pass@1, pass^k, or task-specific), expressed in
   percentage points.
2. **`latency_cost`** — expected change in wall-clock end-to-end
   latency for the body's median request, expressed as a percentage
   delta vs the WITHOUT configuration.
3. **`context_cost`** — expected change in prompt tokens (input +
   intermediate context) for the body's median request, expressed
   as a percentage delta. Captures the "this wrapper just added
   2000 tokens of memory" failure mode.
4. **`reliability`** — change in the body's tail-failure rate
   (timeout, exception, malformed output, verifier-fail), expressed
   as percentage points. Always strict — see tolerance below.
5. **`verifier_coverage`** — change in the fraction of the body's
   outputs that have a verifier-grounded signal per ADR-042. A
   harness piece that produces more outputs the verifier can grade
   is more "deployable" even if accuracy is flat.

The **deployable-harness definition**: a piece is deployable if it
lifts ≥1 axis by its pre-registered threshold AND regresses no axis
beyond the stated tolerance for that axis.

Default tolerances (overridable per-EXP with written justification):

- `latency_cost`: **+50% allowed** if `accuracy_lift ≥ 10pp`.
- `context_cost`: **+30% allowed** if `accuracy_lift ≥ 5pp`.
- `reliability`: **strict — no regression allowed**, ever. A piece
  that makes the body more likely to crash or return malformed
  output cannot be deployed even if accuracy lifts.
- `verifier_coverage`: no default tolerance — a regression here must
  be justified per-piece.
- `accuracy_lift`: no tolerance — accuracy is the thing being lifted;
  a non-positive lift is the WITHOUT-arm win.

Authors override a tolerance only by stating the override in the
ablation EXP's pre-reg with a one-paragraph justification. The
trust-curator tooling reads the tolerance from the EXP, not from a
global default, so overrides are visible.

### 4. Harness tier discipline — mirrors ADR-035 (model L1/L2/L3 tiers)

The harness has its own tier ladder, ordered by complexity. A body
declares its tier in its module docstring AND in its container spec
metadata (the `# CONTAINER_SPEC:` line per ADR-039 gains a sibling
`# HARNESS_TIER: H<N>` line).

Six tiers:

- **H1** — single LLM call. No harness. Direct `lab_completion(...)`
  call with a prompt and a parsed response. Example: a one-shot
  classifier.
- **H2** — H1 + one tool round-trip. The model produces a structured
  call, the harness invokes a tool (e.g. `lean_check`), the result
  returns to the model for a final answer. Single tool, single
  round.
- **H3** — single body — retrieve → answer. A standard
  retrieval-augmented body: query → retrieval → context-assembly →
  generate → return. No memory across turns, no selection, no
  reflexion. Example: today's `lab.bodies.research_assistant`
  skeleton.
- **H4** — H3 + memory + selection. A body that maintains
  cross-turn memory (per ADR-043 agent_memory) AND chooses among
  multiple tools or context recipes (per ADR-044 tool_selection).
  Example: `research_assistant` after the O1+O2 merges land.
- **H5** — H4 + reflexion loop. The body executes, evaluates its own
  output against a verifier (per ADR-042), and either retries with
  a revised plan (per ADR-045 reflexion_wrapper) or returns. Bounded
  loop with a max-iter cap pre-registered.
- **H6** — multi-body orchestration. A planner body that dispatches
  multiple specialist bodies, aggregates their outputs, and returns a
  composed result. Per ADR-014's composition rules. Example: a
  research-and-write workflow where one body retrieves, a second
  drafts, a third critiques.

**Justification rule**: HN may only be used for a task if a
measurement has shown H(N-1) is insufficient for that task. The
measurement is the ablation EXP per §1 — the WITHOUT arm runs at
H(N-1), the WITH arm runs at HN, the lift must exceed the threshold.

This prevents premature complexity. A task that an H3 body can
handle should not be served by an H5 body just because the H5 body
is more recently authored. The rule applies per-task, not per-body:
a single body may run at H3 for simple tasks and H5 for hard tasks
if its dispatcher is configured to tier up.

The tier is also a budget signal — H5 and H6 bodies pay
order-of-magnitude more in latency_cost and context_cost than H1
and H2. The scoreboard tolerances in §3 implicitly accept this if
the accuracy lift earns it.

### 5. Harness contamination probe — mirrors the 2026-06-17 amendment

Any harness piece whose ablation EXP claims **importance ≥ 5** must
pass a **perturbed-suite probe** before promoting from `ablated` to
`verified`.

The probe protocol mirrors F-035 and the 2026-06-17 amendment:

- Run the WITH vs WITHOUT comparison on the **original** task suite
  AND on a **perturbed twin** of the suite. The twin applies
  entity-rename + synonym paraphrase per the F-035 protocol, at
  **n≥100 stratified by task category** (n=400 ideal).
- Measure the harness lift on both suites.
- If the WITH-arm lift on the perturbed twin **drops by >5pp** vs the
  lift on the original, the harness piece is over-fit to surface
  form — it stays at `ablated`, cannot reach `verified`, and the
  ablation EXP records the perturbation-collapse verdict.
- If the lift holds within 5pp, the contamination probe is passed
  and the piece may promote per §2.

The probe is most load-bearing for harness pieces that touch surface
form directly — query rewriters (ADR-047 query-rewriting), context
recipes (ADR-041), memory layers that summarize prior turns
(ADR-043 agent-memory). It is least load-bearing for pieces that
operate on structured signals — verifier-grounded emission
(ADR-042), tool-selection (ADR-044 when the tool is e.g.
`lean_check` whose output is a binary verdict). Authors may justify
a probe waiver for the structurally-signaled cases, in writing, in
the EXP pre-reg.

### Cross-reference table

| Concern | Model side | Harness side (this ADR) |
|---|---|---|
| Pre-reg | ADR-004 | §1 above |
| Trust ladder | ADR-008 | §2 above |
| Scoreboard | ADR-009 | §3 above |
| Tier discipline | ADR-035 (L1/L2/L3) | §4 above (H1–H6) |
| Contamination probe | 2026-06-17 amendment | §5 above |

## Consequences

### Positive

- The harness side gains a coherent discipline ladder. Future
  harness ADRs land in a common shape (pre-reg an ablation EXP,
  declare scoreboard axes, declare tier, declare contamination
  posture, name the promotion path).
- Trust-curator tooling can grade harness pieces on the same terms as
  model pieces. `lab finding promote --axis harness` becomes a
  meaningful command (see below).
- The doc graph can surface harness-side state. Tag
  `harness-discipline` on this ADR + `harness-pre-reg`,
  `harness-trust`, `harness-scoreboard`, `harness-tier`,
  `harness-contamination` on the relevant subsections of downstream
  ADRs lets `m docs status` filter by harness concern.
- Premature complexity is bounded. The H1–H6 ladder + the
  justification rule means a body cannot reach for H5 just because
  the wrappers are available — the wrappers must earn their tier
  per-task.

### Negative

- Every in-flight ADR (043–048) and shipped harness ADR (039–042) is
  retroactively a pre-reg target. They each need an ablation EXP
  authored at some point. The 2026-06-20 parallel author workflow
  shipped six ADRs in one batch; the matching ablation EXPs are not
  yet authored. This is a debt the discipline creates the day it
  lands. See "Action items" below.
- The contamination probe (§5) adds n≥100 stratified perturbed-suite
  runs to any harness piece claiming importance ≥5. For a memory
  layer or query rewriter this is a real cost (perturbing the
  retrieval corpus or the eval task descriptions is not free). The
  rule is intentional — surface-form sensitivity is the failure mode
  this catches.
- The H1–H6 tier rule may surface "tier creep" in the existing
  research_assistant — once O1+O2+O3 land it is H5, but the
  justification rule requires showing H4 (memory + selection without
  reflexion) was insufficient first. If that measurement wasn't run,
  the body is at H4 by default until the H4→H5 ablation lands.

### Neutral / TBD

- The third-party eval harness (ADR-048) is itself a harness piece,
  which means this ADR's discipline applies to it. An ablation EXP
  for the eval harness's own correctness (compared to a known-good
  reference) is implied. Whether the eval harness must pass §5
  contamination is open — its job is to grade, not to lift accuracy
  on the suite, so the scoreboard axes apply differently. Will
  address in the first ADR-048-derived EXP.
- The harness pieces in `lab.platform.*` (e.g. `agent_runtime`,
  `dispatch`) are arguably harness — they govern how a body runs —
  but they do not directly affect accuracy on a task suite. The
  pragmatic line: a piece is in scope of this ADR if it touches the
  model's prompt, the model's tool surface, or the body's
  control-flow over multiple model calls. Pure infrastructure
  (containerization invariant, dispatch gate, scoreboard tooling) is
  governed but not graded.
- The `lab finding promote` tool currently has no `--axis harness`
  mode. Adding it is a follow-up; the trust state for harness
  pieces lives in the ADR / EXP frontmatter in the interim and is
  read by hand.

### Action items (concrete, tracked separately)

- For each of ADR-039 through ADR-048: identify whether an ablation
  EXP has been pre-registered. If not, schedule it. Each ADR's first
  amendment after this ADR lands gains a `## Harness discipline
  posture` section that names the EXP slug, the trust state, the
  scoreboard-axis declarations, the tier, and the contamination
  posture.
- The 2026-06-20 parallel-workflow EXPs (EXP-054 through EXP-058 if
  they exist) need their pre-regs reviewed against §3 (scoreboard
  axes declared in pre-reg?) and §5 (contamination probe declared
  if importance ≥5?). Where missing, amend the EXP pre-reg before
  any dispatch.
- Existing bodies (today: `lab.bodies.research_assistant`) get a
  tier label in their module docstring and in their container spec
  metadata: `# HARNESS_TIER: H3` today, `H4` after the O1+O2 merge,
  `H5` after the O3 merge — each tier-up gated on the
  H(N-1)-insufficient measurement per §4.
- `lab finding promote` gains a `--axis harness` mode in a future
  CLI patch.
- The doc-graph schema gains tags `harness-discipline`,
  `harness-pre-reg`, `harness-trust`, `harness-scoreboard`,
  `harness-tier`, `harness-contamination` so the harness-side state
  is independently filterable.

## Alternatives considered

### Alternative A: Five sub-ADRs (049 pre-reg / 050 trust / 051 scoreboard / 052 tier / 053 contamination)

Rejected for now. With one author, the umbrella is easier to grep
("the harness discipline ADR"), easier to cite from downstream
harness ADRs (a single number), and easier to amend coherently (the
five concerns are coupled — a change to the contamination probe
threshold in §5 changes the promotion rule in §2). Split out only if
a sub-concern needs an independent amendment cycle — for example, if
the contamination probe protocol gains a major revision (n≥400
becomes mandatory, perturbation protocol changes) while the trust
ladder stays stable, the contamination concern can promote to its
own ADR with a "supersedes ADR-049 §5" header. Trigger for the
split: any single subsection accumulates ≥3 amendments while the
others stay stable.

### Alternative B: Retroactively amend ADR-004 / ADR-008 / ADR-009 / ADR-035 to cover harness

Rejected. Mixing model + harness concerns in the same ADR makes the
contamination amendment story messier (the 2026-06-17 amendment is
specifically about FT eval overlap; bolting harness contamination
onto it dilutes both). It also breaks the existing model-side
ADR ledger's narrative — those ADRs document the model-side
discipline as it was developed and accepted; retroactive harness
content would be revisionist. Cleaner to add a parallel
harness-side ADR ledger that cross-references the model-side.

### Alternative C: Pure documentation (charter doc, no ADR)

Rejected. The harness discipline is a decision with consequences
that constrain future work (every new harness piece needs an
ablation EXP; the H1–H6 ladder constrains tier-up; the contamination
probe gates promotion). Decisions of this shape belong in the ADR
ledger so they are citable, supersedable, and visible in the doc
graph. A charter doc would be a guide, not a binding decision.

## Status

`accepted` — this is a discipline declaration, not a proposal whose
acceptance is conditional on a measurement. The discipline
immediately governs ADRs 043 through 048 (in-flight from the
2026-06-20 parallel author workflow) and all future harness ADRs.
Existing shipped harness ADRs (039 through 042) are graded against
this discipline retroactively per the action items above.

## References

- `code/docs/adr/ADR-004-reliability-discipline.md`
- `code/docs/adr/ADR-008-result-trust-lifecycle.md`
- `code/docs/adr/ADR-009-scoreboard-objective.md`
- `code/docs/adr/ADR-014-composition-multi-agent.md`
- `code/docs/adr/ADR-022-lab-bodies-package.md`
- `code/docs/adr/ADR-035-open-source-cloud-driven-agents.md`
- `code/docs/adr/ADR-039-agent-containerization-invariant.md`
- `code/docs/adr/ADR-040-contextual-retrieval.md`
- `code/docs/adr/ADR-041-context-recipe-protocol.md`
- `code/docs/adr/ADR-042-verifier-grounded-emission.md`
- `code/docs/adr/ADR-043-agent-memory.md`
- `code/docs/adr/ADR-047-query-rewriting.md`
- `code/docs/adr/ADR-044-tool-selection.md`
- `code/docs/adr/ADR-045-reflexion-wrapper.md`
- `code/docs/adr/ADR-046-mipro-compile-research-assistant.md`
- `code/docs/adr/ADR-048-third-party-eval-harness.md`
- `code/CLAUDE.md` — 2026-06-17 contamination amendment text
- F-035 — perturbed-twin protocol origin
