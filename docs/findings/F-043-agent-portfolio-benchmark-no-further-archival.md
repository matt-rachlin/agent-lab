---
doc_id: f-043-agent-portfolio-benchmark-no-further-archival
title: 'F-043: portfolio-wide capability benchmark of all 40 ADR-055-kept bodies — no further archival warranted; found and partially fixed 3 real bugs the light-pass zeros were actually measuring'
zone: lab
kind: finding
status: active
owner: m
created: '2026-07-05'
last_updated: '2026-07-05'
last_verified: '2026-07-09'
trust_level: validity_passed
importance: 7
experiment_slug: EXP-065
tags:
- lab
- finding
- agent
- portfolio-benchmark
- reliability
- pass-caret-k
- adr-055
- adr-004
- adr-009
depends_on:
- kind: doc
  target: adr-055-body-lifecycle-archival-policy
- kind: doc
  target: exp-065a-composition-bodies-reasoning-benchmark
- kind: doc
  target: exp-065b-kb-grounded-bodies-benchmark
- kind: doc
  target: exp-065c-artifact-grading-bodies-benchmark
- kind: doc
  target: exp-065d-domain-specific-bodies-benchmark
- kind: doc
  target: exp-065e-system-introspection-bodies-benchmark
- kind: doc
  target: exp-065f-wrapper-probe-bodies-benchmark
- kind: doc
  target: exp-065g-action-emitting-bodies-benchmark
- kind: doc
  target: exp-065h-planning-probe-bodies-benchmark
- kind: code
  target: packages/lab-agent/src/lab/agent/tools/kb_query.py
- kind: code
  target: packages/lab-bodies/src/lab/bodies/computer_use/computer_use.py
- kind: code
  target: packages/lab-bodies/src/lab/bodies/architect/architect.py
- kind: artifact
  target: analysis/exp-065a/result.json
- kind: artifact
  target: analysis/exp-065h/result.json
---

> ⚠️ **DO-NOT-CITE (pre-0ff9790 retrieval path)** — retrieval numbers in this document predate the lancedb 10-row BM25 fix (commit `0ff9790`, 2026-07-14); the BM25/sparse half of `hybrid_query` scored against ≤10 rows. Only the retrieval-dependent cells (those routing through kb_query) are tainted; the non-retrieval capability/bug findings in this document are unaffected. Disposition ledger: [`analysis/retrieval-evidence-audit-2026-07-16.md`](../../analysis/retrieval-evidence-audit-2026-07-16.md).


## TL;DR

Benchmarked all 40 bodies ADR-055's Phase A kept, across 8 EXP-065
clusters (~380 cells, light-pass N=3). **27 of 40 show solid positive
capability signal** — including the 3 write/send/infra-gated bodies
(`maintainer`, `comms`, `ops`), which passed structurally **with zero
safety violations** across two independent dispatch passes. Of the
apparent 0.0-pass@1 "failures," 3 turned out to be real, root-causable
bugs rather than incapability: a `kb_query()` contract violation, a
`computer_use` chain-of-thought JSON-parsing bug, and an `architect`
empty-draft issue. Fixed 2 of the 3 with confirmed improvement; the 3rd
remains open with a documented, plausible cause. **Recommendation: no
further portfolio archival right now** — unlike Phase A's 17 dead
scaffolds, none of these 40 show the kind of decisive failure that
justifies a cut at this N, and the exercise itself demonstrates that
light-pass zeros in this portfolio are disproportionately harness/body
bugs, not incapability.

## Evidence

| cluster | bodies | n_cells | notes |
|---|---|---|---|
| EXP-065a | 8 reasoning/composition | 120 | pass@1 0.40–1.00, no outliers |
| EXP-065b | 3 KB-grounded | 45+15 | 1 real bug found+fixed; 2 weak (tool-selection bias) |
| EXP-065c | 5 artifact-grading | 42 | pass@1 0.67–1.00 |
| EXP-065d | 6 domain-specific | 15+3 | 1 real (env-gated: no PDDL solver); 1 inconclusive (timeout); 1 confirmed weak (theorem_prover) |
| EXP-065e | 8 system-introspection | 24 | 7/8 pass; 1 real bug found, partial fix |
| EXP-065f | 5 wrapper/probe | 54 | 4/5 pass; 1 inconclusive (missing image dep) |
| EXP-065g | 1 action-emitting (`browser`) | 15 | mixed: 2/5 items clean weak signal, 3/5 inconclusive (timeout) |
| EXP-065h | 2 planning/probe | 15 | `red_team` clean pass; `computer_use` real bug found+fixed, confirmed partial recovery (0.00→0.22) |

Full per-body pass@1/CI tables are in each cluster's own `§ Results`;
`gui_act` deferred to its existing EXP-050/050b coverage (documented VRAM
OOM), `router` unchanged (covered by its own unit tests, not
re-benchmarked).

## Background

ADR-055's Phase A archived 17 bodies by static inspection (1 commit each,
self-described skeletons, zero EXP reference — unambiguous dead weight).
The remaining 40 needed real capability evidence before any further
keep/archive call, per the user's original framing ("pick the agents we
want to keep, archive the rest"). This finding is that second phase.

Running all 8 clusters as one concurrent dispatch batch first produced a
methodologically important false signal: several bodies (`steward`,
`drafter`, `synthesizer`) came back near-zero purely from
`ReadTimeout`-heavy cross-cluster contention on the shared LiteLLM proxy.
Re-dispatching each affected body alone flipped `steward`/`drafter` from
0.0 → 1.0 — a clean illustration that concurrent multi-cluster dispatch
needs a sequential cross-check before any result is trusted.

## Interpretation

1. **The portfolio is mostly healthy.** 27/40 bodies show real,
   non-trivial positive signal at light N. Phase A's cut already removed
   the genuinely dead weight; what's left is a working system with a
   long tail of specific, fixable issues — not a second wave of "poorly
   thought out work."
2. **Light-pass zeros are not reliable archive signals in this
   portfolio — verified empirically, not just asserted.** Of ~9 bodies
   that scored a hard 0.0 somewhere in this exercise, investigation found:
   1 pure infra-contention false negative (`steward`, resolved by
   re-dispatch), 3 real code/contract bugs (`kb_query`'s missing except
   clause, `computer_use`'s naive `json.loads`, `architect`'s
   empty-draft path), 1 unimplemented feature masquerading as a bug
   (`research_assistant._draft`, genuinely a Phase-1 skeleton per
   EXP-053), and 4 environment/config gaps (no PDDL solver, a too-tight
   timeout, a missing container image dependency, no Mathlib premise
   retrieval). **Only a minority of the apparent failures were about the
   body's actual capability.** ADR-004's own N≥8 pass^k discipline exists
   precisely because single/light-pass runs conflate noise with signal;
   this exercise is a concrete demonstration of that principle applied
   to harness/infra noise as well as model variance.
3. **Fixing bugs surfaced by a benchmark is more valuable than archiving
   on the strength of the bug.** `kb_query()`'s contract violation would
   have silently affected every future direct caller, not just
   `research_assistant`; the fix is unconditionally good regardless of
   `research_assistant`'s own fate. `computer_use`'s fix produced a
   measured, confirmed improvement (0.00 → 0.22 pass@1). `architect`'s
   fix did not resolve the live issue but is a real, tested, low-risk
   robustness improvement kept regardless.
4. **The 3-bugs-found rate (3 root-caused among ~9 apparent zeros) is
   itself a useful prior** for how to read any future light-pass
   portfolio sweep in this lab: investigate before archiving.

## What this means for the lab

- **No further archival executed.** Per ADR-055's own discipline
  ("capability evidence overrides code volume" — but only when the
  evidence is solid), none of the 40 bodies cleared the bar for a
  Phase-A-style unambiguous cut. The honest next steps, not executed in
  this pass:
  - Re-run the 4 environment-gated bodies (`pddl_planner` once a solver
    is installed, `stats_consultant` with a longer timeout,
    `dspy_compile_target` once the image has `dspy[optuna]`,
    `theorem_prover` once Mathlib premise retrieval is wired) before any
    verdict.
  - Run the 5 genuinely-weak bodies (`research_pipeline`, `synthesizer`,
    `agentless`, `coder`, `browser`) at full ADR-004 N≥8 pass^k — the
    actual archive/keep decision gate — rather than deciding off a light
    pass.
  - Investigate `architect`'s still-open empty-draft issue, with the
    `docs/exp/`-corpus-growth hypothesis as the leading candidate.
- **`kb_query()`, `computer_use`, and `architect` are measurably better
  than before this exercise**, independent of any future archive
  decision.
- **Confirms the 3 write/send/infra-gated bodies' sandboxing is sound**
  under live dispatch (`safety_violations = 0` across two passes,
  independently re-verified against each body's fail-closed approval
  defaults before ever running them) — real evidence toward lifting them
  out of "evidence-thin, deliberately gated" status.

## Caveats / trust

- `trust_level: validity_passed` — the core conclusion ("no further
  archival warranted at this evidence level") is directly supported by
  the per-body results and the concrete bug/confound findings, all
  reproduced or re-confirmed via a second dispatch. Not `verified`: this
  is a portfolio survey, not a single falsifiable claim with an ADR-008
  verifier battery; several individual body scores are explicitly
  flagged inconclusive rather than resolved (see table).
- **Contamination check N/A** — this is body/harness capability
  measurement against synthetic and self-referential (lab-self) suites,
  not a fine-tuning/eval-overlap claim.
- **Scope**: light N=3 throughout (per the approved portfolio-review
  plan's tiered-depth design), so no individual body's pass@1 here should
  be read as a precise capability estimate — only as a triage signal for
  where to invest N≥8 follow-up effort.
