---
doc_id: runbook-episodic-to-semantic-consolidation
title: 'Episodic→semantic memory consolidation: the lab opportunity'
zone: lab
kind: guide
status: active
owner: m
created: '2026-06-17'
last_updated: '2026-06-17'
last_verified: '2026-06-17'
tags:
- lab
- guide
- memory
- consolidation
- f6
- novel-contribution
depends_on:
- kind: doc
  target: adr-014-composition-multi-agent
- kind: doc
  target: adr-026-cost-gated-tier-authority-for-cloud-actors
- kind: doc
  target: exp-018-comp-scout-synth-research
- kind: doc
  target: exp-033-blackboard-vs-supervisor
- kind: doc
  target: exp-033-v3-supervisor-deep-eval
---

# Episodic→semantic memory consolidation: the lab opportunity

**Pattern.** Multi-agent systems accumulate **episodic** memory —
per-run traces, per-cell tool-call sequences, per-session board
entries. The field has converged on a taxonomy (Pink et al. 2026,
Du et al. 2026) but **no published system ships automatic
consolidation** from episodic into **semantic** memory (durable
facts the agent can reuse across sessions) with rigorous eval.

This is among the lab's most defensible original-contribution
opportunities. The pieces exist; the missing artifact is a
consolidation policy + eval suite.

## The published taxonomy in one paragraph

The cognitive-memory analogy (Pink et al. arXiv:2603.18472, May 2026
review): **episodic** = experience-grained (Q "what did the agent do
at 14:32?"), **semantic** = abstracted facts (Q "what does the agent
know about React hooks?"), **procedural** = skills (Q "how does the
agent format a bug report?"). Du et al. (NeurIPS'26
arXiv:2603.20104) classify 47 agent-memory systems against this
taxonomy and find < 10% implement automatic episodic→semantic
distillation; the rest store episodic verbatim forever, or hand-
curate semantic notes outside the agent loop.

## Why no one has shipped automatic consolidation

Three honest reasons:

1. **No clean eval.** "Does the agent now know X" is a counterfactual
   — agent succeeds at task T after consolidation vs would have
   succeeded anyway. Pair-blind eval needs an A/B with held-out
   consolidation deltas, which means a longitudinal benchmark, which
   nobody has built.
2. **Distillation policy is task-specific.** Coding-agent
   consolidation ("this API errors when X") looks different from
   research-agent consolidation ("this domain is a paywall"). A
   one-size policy underperforms hand-curation per Du et al.'s
   ablations.
3. **Capacity-vs-precision trade.** Long-context models make the
   "just keep episodic" approach competitive enough that the
   engineering investment in consolidation hasn't paid off — until
   wall-clock or cost forces the issue.

The lab's deployable-agent regime (capable local models, multi-day
sessions, cost-bound by ADR-026) **breaks all three excuses**:

- (1) The lab already has paired EXPs (researcher arm vs
  composition arm, EXP-018 / EXP-033). A consolidation-A/B fits the
  existing protocol.
- (2) The lab's tasks are dominated by research-style queries
  (`pbs-comp-research-v0.1`), so a single-domain policy is
  appropriate.
- (3) The 12 GB VRAM budget means context-size IS the cost-axis;
  consolidation that shrinks effective context without dropping
  retrieval quality is the win.

## Proposed lab approach

### Components

1. **Episodic store** — already exists implicitly: MinIO trace JSONL
   per run, MLflow run records, `experiment_runs.response_text`.
   No new store needed.
2. **Distillation policy** — a body that scans recent traces and
   emits "semantic candidates" as `{claim, source_run_id,
   confidence}` triples. Start with a simple rule list (claims
   appearing in ≥ 3 separate runs, NLI-consistent across them);
   replace with a learned policy after the rule list saturates.
3. **Semantic store** — a new LanceDB collection, vectorized claim
   text. Already have LanceDB infra from `lab.rag.*`.
4. **Retrieval hook** — at the start of each body's main turn,
   query the semantic store for relevant claims and inject into
   the system prompt. Tiny system-prompt patch, no body refactor.

### Eval plan (the table-stakes claim)

Paired A/B: same 16-task suite, same N=8 seeds, two arms:

- **No-consolidation:** the lab today.
- **With-consolidation:** distillation runs on every prior week's
  traces, semantic store accumulates, retrieval injects.

Run for 4 consecutive weeks (28 days). Hypothesis: pass-rate on the
suite under with-consolidation is monotone increasing across weeks
2-4 (semantic store grows from empty); no-consolidation is flat
modulo noise. Falsification arm: if consolidation arm doesn't beat
control after 4 weeks, publish as a negative result — the lab's
trace volume is below the consolidation threshold.

### Why this is publishable

Combined with [[runbook-authority-union-trust-pattern]] (composition
trust) + [[runbook-composition-attribution-pattern]] (stage
attribution) + [[runbook-contamination-probe-methodology]]
(contamination probe), automatic consolidation rounds out the lab's
four-piece methodology contribution. A workshop paper titled *"From
Episodic to Semantic: A Production Memory Pipeline for Deployable
Local Agents"* at SAGE'26 / RIGEL'26 would be credible.

## Status (2026-06-17)

- **Taxonomy review** — landed in this runbook.
- **Distillation body** — not yet built. Tracked as F6-body
  follow-up; minimal viable starts with rule-list filter (NLI
  consistency across ≥ 3 runs) + LanceDB collection.
- **Retrieval hook** — not yet built. Trivial system-prompt
  splice once the semantic store exists.
- **A/B eval pre-reg** — not yet written. Sized as a 4-week,
  28-day longitudinal EXP; doesn't fit the lab's typical pre-reg
  cadence and would need its own pre-reg template.

## When NOT to pursue this

- **The lab's agent-volume drops below ~50 runs/week.** The
  consolidation pipeline is overkill for sparse episodic data;
  hand-curated notes win.
- **A frontier-model deployment changes the cost structure.** If
  the lab can afford to keep verbatim episodic per call (e.g. moves
  to long-context cloud), consolidation's value-add shrinks. ADR-026
  cap math is the relevant signal.

## Cross-references

- 4-agent literature survey 2026-06-16 → 47-system Du et al.
  catalog gives the published-baseline anchor.
- [[adr-014-composition-multi-agent]] — semantic store fits as a
  fifth composition shape (shared-state-retrieval), per the ADR's
  open list.
- [[runbook-cost-gated-tier-authority]] — consolidation reduces
  context size → reduces token spend → relieves ADR-026 caps.
