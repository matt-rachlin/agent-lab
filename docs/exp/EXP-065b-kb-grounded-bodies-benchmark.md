---
doc_id: exp-065b-kb-grounded-bodies-benchmark
title: 'EXP-065b: KB-grounded body cluster — light-pass capability benchmark'
zone: lab
kind: exp
status: complete
owner: m
created: '2026-07-05'
last_updated: '2026-07-10'
last_verified: '2026-07-05'
tags:
- lab
- exp
- agent
- kb-grounded
- retrieval
- reliability
- pass-caret-k
- portfolio-benchmark
depends_on:
- kind: doc
  target: adr-055-body-lifecycle-archival-policy
- kind: doc
  target: exp-065a-composition-bodies-reasoning-benchmark
- kind: doc
  target: exp-053-research-assistant-mvp
- kind: doc
  target: adr-042-verifier-grounded-emission
- kind: doc
  target: adr-004-reliability-discipline
- kind: doc
  target: adr-039-agent-containerization-invariant
- kind: code
  target: scripts/exp065b_kb_grounded_bodies_benchmark.py
---

> ⚠️ **DO-NOT-CITE (pre-0ff9790 retrieval path)** — retrieval numbers in this document predate the lancedb 10-row BM25 fix (commit `0ff9790`, 2026-07-14); the BM25/sparse half of `hybrid_query` scored against ≤10 rows. Source run for F-043 retrieval-dependent cells. Disposition ledger: [`analysis/retrieval-evidence-audit-2026-07-16.md`](../../analysis/retrieval-evidence-audit-2026-07-16.md).

# EXP-065b: KB-grounded body cluster — light-pass capability benchmark

Date created: 2026-07-05
Status: results landed 2026-07-05 (see § Results)
Pre-registered: this commit (ADR-004, reduced N — see § Method).

## Question

Phase A of the portfolio review (ADR-055) archived 17 bodies by static
inspection. The remaining 40 need real capability evidence before any
further keep/archive call. EXP-065a covered the largest cluster (8
reasoning/composition bodies). This EXP covers the KB-grounded cluster:
3 bodies that answer a question by RETRIEVING from the lab's real
`lab-self` knowledge base rather than reasoning closed-form —
`research_assistant`, `synthesizer`, `research_pipeline`.

Unlike EXP-065a's synthetic puzzles, a "sensible test" for a retrieval
body is a real, checkable fact about the lab's own documented state:
retrieve the right doc, ground the answer in it, emit the fact. So the
suite is 5 real questions about THIS lab (ADRs / EXPs), each with a gold
answer verified against the source doc before freezing (§ Suite).
Contamination is not the concern here (these are the lab's own docs, and
the point is precisely that the body retrieves them) — verifiability
against a real, checkable source is.

## Method

**Suite** (5 items, real lab facts, one per source doc so the run is not
recall of a single obscure fact; each gold verified by reading the cited
doc before freezing):

| id | question | gold (substring) | verified against |
|---|---|---|---|
| adr004_metric | "According to ADR-004, what reliability metric did the lab adopt as its default — the metric giving the probability that all k attempts succeed?" | pass^k | `docs/adr/ADR-004-reliability-discipline.md` (title: "N ≥ 8 seeds + pass^k as the reliability discipline"; § Decision) |
| adr055_archive_vs_delete | "Under ADR-055's body-lifecycle policy, when a body is retired from the active portfolio, is it deleted or archived?" | archive | `docs/adr/ADR-055-body-lifecycle-archival-policy.md` § Decision ("Archive, don't delete.") |
| exp053_subject_body | "Which body is the subject of experiment EXP-053?" | research_assistant / research assistant | `docs/exp/EXP-053-research-assistant-mvp.md` (title + § Question: the `research_assistant` body) |
| adr042_verdict_tags | "In ADR-042's verifier-grounded emission contract, what tag does a body assign to a load-bearing claim that could not be matched to a verifier tool?" | unverified | `docs/adr/ADR-042-verifier-grounded-emission.md` (claims not matchable to a verifier are tagged `unverified`) |
| adr039_invariant | "What does ADR-039 make a non-negotiable invariant for any code that gives a model access to tools?" | containeriz | `docs/adr/ADR-039-agent-containerization-invariant.md` (title: "agents MUST always be containerized") |

**Adapters** map each body's actual signature to `(question) -> answer_text`:
`research_assistant(question=...)` → `.draft` (the free-form draft answer;
the verifier-graded `.claims` list is a separate emission surface not
scored here), `synthesize(question=...)` → `["answer"]`,
`research_pipeline.answer(question=...)` → `.answer`. Each body is called
with its default model/config so the benchmark measures the body as it
ships, not a tuned variant.

**Retrieval**: all three bodies retrieve from the sealed `lab-self` KB via
`kb_query(kb_name="lab-self", ...)`. `kb_query` resolves its root from the
`LAB_KB_ROOT` env var (default `~/db/kb`). The assigned container spec
mounts the host KB read-only at `/db/kb` but — unlike
`research-assistant.yaml` — does NOT set `LAB_KB_ROOT`, so the driver sets
`LAB_KB_ROOT=/db/kb` when that mount is present (a real env override still
wins; on the host `/db/kb` is absent so the `~/db/kb` default is preserved).
Without this, every retrieval would soft-degrade to zero hits.

**Grading**: substring match (case-insensitive) against the gold answer(s)
in the body's answer text. **Stats**: `lab.analyze.stats.pass_at_1` +
`bootstrap_ci` (the existing, shared module) computed per body across all
cells, plus `pass_hat_k` (fraction of the 5 questions where ALL seeds
passed) per body.

**Depth**: N=3 seeds (light pass, per the portfolio-review plan) × 5
questions × 3 bodies = 45 cells. `text-only-litellm-with-lab.yaml`
container spec (the lab's standard profile for LiteLLM-completion-only
experiments with lab code + Redis + KB mount).

**Known body state (recorded, not a defect of this EXP)**: at this commit
`research_assistant`'s `_draft` / `_claim_extract` steps are Phase 1
skeletons that raise `NotImplementedError` (gated on EXP-053
pre-registration; see EXP-053 § "Un-met dispatch dependencies" #9). The
driver's per-cell `try/except` records that error and scores the cell
`fail` rather than crashing the run — which is exactly the honest signal
the portfolio review wants: a body that does not yet answer end-to-end
scores near-zero and is flagged for Phase C review. `synthesizer` and
`research_pipeline` are full implementations and are expected to answer.

## Hypotheses

- **H1 (per-body signal, not a pass/fail gate at this N):** report pass@1
  + bootstrap CI per body. No fixed threshold — the point of this pass is
  establishing which bodies retrieve + ground a real answer vs which fail
  the retrieval path entirely (a stronger red flag than "never
  benchmarked").
- **H2 (outlier detection):** any body scoring near-zero across all 5
  questions at light N is a strong archive candidate for Phase C review,
  regardless of code volume or design intent. (`research_assistant` is
  expected here at this commit — its answer path is an unimplemented
  skeleton; the near-zero score is the portfolio evidence that its EXP-053
  follow-on commit never landed.)
- **H3 (retrieval actually fires):** on questions whose gold fact lives in
  a single lab doc, the full-implementation bodies (`synthesizer`,
  `research_pipeline`) should surface the fact — if they score near-zero,
  either the KB mount / `LAB_KB_ROOT` wiring is wrong (infra) or the
  retrieval-to-answer path is broken (body), and the per-cell `error`
  field distinguishes the two.

## Results

Dispatched 2026-07-05 alongside 6 sibling Phase-B clusters. `synthesizer`'s
first-pass numbers were partly ReadTimeout-poisoned by that concurrency (2/15
cells); it was re-dispatched alone and the result below is the clean re-run
(45+15=60 cells total; `research_assistant`/`research_pipeline` numbers are
from the original concurrent pass — their error profile was not
timeout-shaped, see below, so no re-run was needed for them).

| body | pass@1 | 95% CI | pass^k (k=5) |
|---|---|---|---|
| research_pipeline | 0.20 | [0.00, 0.40] | 0.20 |
| synthesizer (re-run) | 0.20 | [0.00, 0.40] | 0.20 |
| research_assistant | 0.00 | [0.00, 0.00] | 0.00 |

**H1/H2** — all three bodies score at or near zero; this cluster is the
clearest archive/needs-repair signal in Phase B so far. Two distinct root
causes, not one:

- **research_assistant — infra bug, not the pre-registered explanation.**
  The pre-reg (§ Method) expected `_draft`/`_claim_extract`
  `NotImplementedError` per EXP-053's Phase-1-skeleton note. That is
  **not** what happened: all 15 cells raised
  `ValueError: Table 'chunks' was not found` from the KB retrieval layer
  (`lab.rag.index`). `lab.rag.__init__`'s own docstring for `kb_query`
  states retrieval should "soft-degrade" (`{"hits": [], "kb_status":
  ...}`) on a missing/empty KB rather than raise — so this is either a
  real bug in that soft-degrade path, or `research_assistant._retrieve`
  resolves a different `kb_dir` than `synthesizer`/`research_pipeline` do
  (both of which retrieved successfully — `research_pipeline` and
  `synthesizer` each answered `adr055_archive_vs_delete` correctly 3/3,
  proving the KB mount + `LAB_KB_ROOT` fix from § Method works for at
  least two of the three bodies). **This needs root-causing before Phase
  C** — a live KB-access bug is a different, more fixable finding than
  "unimplemented skeleton," and could change `research_assistant`'s
  keep/archive call.
- **synthesizer / research_pipeline — real, replicated weak signal, not
  infra.** Both land at pass@1=0.20, both only via
  `adr055_archive_vs_delete` (3/3), both wrong on the other 4/5. Reading
  `synthesizer`'s raw answers (e.g. `adr004_metric`): the model attempts a
  **web search** rather than its own `kb_query` tool, the container's
  default-deny network egress correctly blocks that, and the body
  honestly reports "not available through the current sources" rather
  than hallucinating — a real tool-selection weakness (reaching for web
  search over local KB retrieval), not a hallucination risk, and not
  contamination-poisoned (confirmed identical 0.20 across two independent
  dispatches).

H3 is answered: the KB mount / `LAB_KB_ROOT` wiring itself works
(`research_pipeline`/`synthesizer` both retrieved and answered one
question correctly); the near-zero scores are two distinct body-level
issues (a KB-access bug in `research_assistant`, a tool-selection bias in
the other two), not an infra failure of this EXP's harness.

### `research_assistant` bug — root-caused, fixed, and re-confirmed

Root-caused via a live in-container debug call (traceback, not
speculation): `kb_query()`'s own `count_rows(kb_dir)` call
(`packages/lab-agent/src/lab/agent/tools/kb_query.py`) is wrapped in
`except PermissionError` only. A LanceDB `table_names()`/`open_table()`
inconsistency — the table is listed by `table_names()` but
`open_table()` still raises `ValueError: Table 'chunks' was not found`
— escapes that narrow catch and violates `kb_query`'s own documented
"never raise" contract. `synthesizer`/`research_pipeline` never hit this
because they call `kb_query` as a `Tool` through the agent runtime's
tool-calling loop, which catches exceptions from tool execution
generically; `research_assistant._retrieve` calls `kb_query()` directly
with nothing to catch it.

**Fix**: widened the catch around `count_rows` to `except Exception`,
matching the already-broad catch `kb_query` uses around `hybrid_query`
one branch down. Added `test_kb_query_count_rows_non_permission_error_
returns_clean_error` pinning the fix. Committed alongside this doc.

**Re-confirmed after the fix — the KB bug is gone, but a second, deeper
issue surfaces**: a fresh 15-cell dispatch of `research_assistant` alone
now fails with a *different*, and this time exactly the pre-registered,
error on all 15 cells: `NotImplementedError: research_assistant._draft
is a Phase 1 skeleton; the LLM call lands in the follow-on commit gated
on EXP-053 pre-registration.` The KB fix was real and correct (retrieval
no longer crashes), but it only uncovered what was documented all along
in EXP-053 — `_draft` genuinely has no implementation yet. This is not a
bug to fix in a benchmark pass; it's an unshipped feature. Verdict:
`research_assistant`'s pass@1=0.00 stands, for the pre-registered reason,
not the KB-access reason originally observed — and the KB fix itself is
still valuable and kept, since it benefits every other direct (non-tool)
caller of `kb_query()`.

Status flip 2026-07-08: results recorded in F-043 (see findings index).
