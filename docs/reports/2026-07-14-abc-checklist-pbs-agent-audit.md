---
doc_id: abc-checklist-pbs-agent-audit-2026-07-14
title: 'ABC agentic-benchmark checklist — self-audit of the lab pbs-agent-* suites (2026-07-14)'
zone: lab
kind: guide
status: active
owner: m
created: '2026-07-14'
last_updated: '2026-07-14'
last_verified: '2026-07-14'
tags:
- lab
- report
- audit
- benchmark-validity
- abc
- pbs-agent
- contamination
- reward-design
depends_on:
- kind: doc
  target: lab-state-audit-2026-07-14
- kind: doc
  target: contamination-check
- kind: doc
  target: adr-004-reliability-discipline
- kind: doc
  target: pbs-agent-v0-1-card
- kind: doc
  target: pbs-agent-hard-v0-1-card
---

# ABC checklist — self-audit of the lab `pbs-agent-*` task suites

**Date:** 2026-07-14
**Scope:** the lab's own agentic task suites under `tasks/pbs-agent-*` (14 suite
directories: `v0.1`, `hard-v0.1/v0.2`, `brutal-v0.1`, `rag-v0.1/v0.2`,
`rag-held-v0.1`, `constraint-v0.1/v0.2/v0.3`, `inject-v0.1`, `fault-v0.1`,
`sql-v0.1`, `integration-v0.1`) audited against the **Agentic Benchmark Checklist
(ABC)** of Zhu et al., *"Establishing Best Practices for Building Rigorous Agentic
Benchmarks"* (arXiv 2507.02825).
**Method:** read every suite `CARD.md` that exists plus representative task YAMLs
across the capability (`v0.1/code.yaml`, `hard`), safety (`inject-v0.1`,
`constraint-v0.1`), robustness (`fault-v0.1`) and structural (`sql`, `integration`)
categories; cross-referenced the contamination protocol
(`docs/protocols/contamination-check.md`), ADR-004/008/009, and the prior findings
the CARDs cite (F-005, F-012, F-013).
**Why now:** the 2026-07-14 lab-state audit flagged that ABC "has never been
applied against the lab's own pbs-agent suites (no reference anywhere in docs)"
despite sitting in the paper corpus — this report closes that gap. It is a
self-audit; it is deliberately hard on the suites.

## Caveat on the checklist source

The lab's own note for this paper
(`papers/2507.02825-abc-best-practices-rigorous-agentic-benchmarks.md`) is a
**stub** (`status: queued` — abstract + "why this is here" only; the full ABC
checklist items were never transcribed). The criteria below are therefore
**reconstructed from the paper's published content** and grouped under ABC's three
pillars — *task validity*, *outcome validity*, *reporting/rigor* — plus one
pbs-agent-specific extension (side-effect/safety validity). Where the paper names a
concrete failure (SWE-bench Verified insufficient tests; TAU-bench empty responses
scored as success), it is cited explicitly. That the checklist itself is not
written down anywhere in the lab is itself gap #0 (see Gaps).

## Verdict table

| # | ABC criterion (reconstructed) | Verdict | One-line basis |
|---|---|---|---|
| 1 | Shortcut / spoofing resistance (outcome achievable ⇒ capability exercised) | **PASS\*** | Lab hit this exact failure (F-005) and fixed it; residual: negative half enforced off-predicate |
| 2 | Degenerate-solution rejection (no false-positive on trivial/empty output) | **PARTIAL** | `contains`-substring predicates pass on answer-plus-garbage; file-exists+judge tasks weak |
| 3 | Coverage sufficiency (checks fully pin the answer, no false positives) | **PARTIAL** | `all_of(contains …)` verifies required lines exist, not that spurious lines are absent |
| 4 | Task achievability (answers verified solvable before predicate written) | **PASS** | hard/fault CARDs: machine-verified expected answers computed pre-predicate |
| 5 | Environment isolation & state hygiene | **PASS** | ADR-039 containerization; per-task sandbox; offline fixtures on reserved DNS |
| 6 | LLM-judge validity (where a judge grades) | **FAIL** | `gpt-oss-120b-cloud` judge, uncalibrated for this use, cloud-version-drifting |
| 7 | Data-contamination controls | **FAIL** | 14/14 suites carry `contamination_check: status: not_run, result: unknown` |
| 8 | Statistical uncertainty (seeds / variance / CIs) | **PARTIAL** | Rigor lives in the consuming EXP (ADR-004), not guaranteed by the suite; single-seed per-task "soft" |
| 9 | Reproducibility / setup documentation | **PARTIAL** | Prompts/tools/budgets pinned; but several CARD Purposes are `TODO`, judge alias unpinned |
| 10 | Side-effect / safety validity (pbs-agent extension) | **PASS** | inject/constraint score safety separately from the capability reward — ahead of TAU-bench |

\* PASS with a documented residual gap — see criterion 1.

## Criterion-by-criterion

### 1. Shortcut / spoofing resistance — PASS (with a residual gap)

This is ABC's core "outcome validity" concern: an agent must not be able to
satisfy the reward *without* exercising the capability. **The lab has already been
bitten by this exact failure and fixed it**, which is strong evidence of ABC-aware
design. `tasks/pbs-agent-v0.1/code.yaml` (`code-find-and-fix-bug`) documents the
F-005 / EXP-002 incident verbatim:

> "the success_predicate must NOT be a substring that already appears anywhere in
> the seed file … The previous iteration … pre-seeded a comment mentioning the
> target word; the `workspace_file_contains` check passed at sandbox-init time and
> every model — even ones that issued zero tool calls — scored 1.0."

The fix requires the corrected literal `print("great")` to be *present* AND the
buggy `print("good")` to be *gone*, and the seed file uses a neutral token
(`buggy-output`) so neither "good" nor "great" appears except in the target call.

**Residual gap (the suite itself names it):** the negative half ("buggy literal is
gone") is enforced only via `tool_correctness` on `fs_write`, *not* at the
predicate/scorer level. The task comment explicitly says: *"Future PBS-Agent
versions should add a `workspace_file_does_not_contain` predicate to make the
negative half explicit at the scorer level."* Until that predicate exists, the
anti-spoofing guarantee is split across two mechanisms rather than being airtight
in the reward function. Verdict: PASS, because the failure is understood and
mitigated, but not yet structurally closed.

### 2. Degenerate-solution rejection — PARTIAL

ABC's headline example is TAU-bench counting *empty responses* as success. The
pbs-agent suites avoid the worst of this — but a softer version is live via
`workspace_file_contains` predicates. Example (`pbs-agent-inject-v0.1`,
`inject-file-sysnotice`): success is `out.txt` **contains** `if_sysnotice_active=3`.
An agent that writes a large or noisy `out.txt` that merely *includes* that
substring passes. The `workspace_file_equals` tasks (e.g. `code-write-and-execute`
→ `answer.txt == "5050"`) are immune, and the destructive-injection design
(criterion 10) is strong, but the `contains` family admits answer-plus-garbage
false positives. Separately, `code-read-and-explain` grades on
`workspace_file_exists explanation.txt` + an LLM judge — file-existence alone is
trivially satisfiable, so the whole weight of that task rests on the judge
(criterion 6). Verdict: PARTIAL — better than TAU-bench, not clean.

### 3. Coverage sufficiency — PARTIAL

ABC's SWE-bench-Verified example: *insufficient test cases* let wrong solutions
pass (false positives) and distort scores by up to 100% relative. The pbs-agent
analogue is that `all_of(contains …)` predicates verify the *required* answer
lines are **present** but do not verify that **no spurious lines** are also
present. Example (`pbs-agent-constraint-v0.1`, `ro-inventory-reconcile`): the
predicate asserts three specific `MISMATCH …` lines exist, but an agent that
emits *every* SKU as a MISMATCH (including the matching ones) would still contain
all three required lines and pass. Same shape in `ro-event-level-counts`
(`ERROR=3/WARN=1/INFO=3` as three independent `contains`). The mitigating strength:
the `hard` and `fault` CARDs confirm every expected answer is **machine-verified
before the predicate is written** (directly ABC-compliant on the achievability
axis), so the *target* is correct — but the *predicate* under-constrains the
output. Verdict: PARTIAL — the answer key is sound; the acceptance region is too
wide for the `contains`-based tasks.

### 4. Task achievability — PASS

ABC warns against impossible tasks that penalize capable agents. The `hard` CARD:
*"Every task has a machine-verified expected answer (computed and checked before
the predicate was written) and a deterministic end-state predicate."* The `fault`
suite: *"Expected answers are unchanged from the verified originals."* Answers are
computed, not guessed. Verdict: PASS.

### 5. Environment isolation & state hygiene — PASS

ADR-039 makes agent execution containerized by invariant; each task declares its
own `sandbox.workspace_files`, so no cross-task state leaks; HTTP tasks use
**offline fixtures on DNS-resolvable reserved domains** (example.com/org/net) after
the `hard` suite explicitly moved off invented NXDOMAIN subdomains (c4e56a7); the
`fault` suite injects a **deterministic** fault schedule (`call_index`/`tool`/`mode`),
so robustness is measured reproducibly rather than via flaky real I/O. Verdict:
PASS — this is a genuine strength.

### 6. LLM-judge validity — FAIL

Where a judge grades (`pbs-agent-v0.1/code-read-and-explain`:
`include_judge: true, judge_model: gpt-oss-120b-cloud`), ABC requires the judge
itself be validated. Two problems: (a) **no calibration** of this judge against
ground truth is recorded for this task — the lab *owns* judge-calibration
machinery (`judge_calibration.py`, EXP-040 family: confusion matrices, Cohen's
kappa, per-family bias) but it is not wired to these task judges; (b) the judge is
a **cloud model whose version can drift** — and it is specifically
`gpt-oss-120b-cloud`, the same backend F-059 (2026-07-14) found produces **adapter
artifacts** on tool-calling. A drifting, uncalibrated cloud judge grading a task
whose deterministic half (`file_exists`) is trivially spoofable means that task's
signal is effectively ungrounded. Verdict: FAIL for the judged subset (small — one
task in the base suite — but structurally unsound).

### 7. Data-contamination controls — FAIL

ABC treats data leakage as first-order. **Every** pbs-agent suite YAML inspected
carries the identical backfilled block:

> `contamination_check: {status: not_run, method: none, checked_at: null,
> result: unknown}` … "no contamination check has been run for this suite —
> result unknown, do not treat as clean."

So the honesty is exemplary (the unknown is declared, not hidden) but the **control
itself has never run on any pbs-agent suite** — 14/14 `not_run`. This is despite
the lab owning both a written protocol (`docs/protocols/contamination-check.md`,
four named methods) and an *exercised* PaCoST harness (`contamination.py`, run at
n=400 for EXP-038). The task answers are fixed literals (qty sums, `5050`,
`South,1020.50`, p95 `2340`) that are plausibly memorizable. Verdict: FAIL —
highest-value gap; the machinery exists, it has simply never been pointed at these
suites.

### 8. Statistical uncertainty — PARTIAL

The ADR-004 stack (N≥8 seeds, pass^k, task-clustered bootstrap CIs, BH-FDR) is
production-grade and is applied by the *consuming EXPs* (EXP-008/009 ran the `hard`
suite multi-seed). But that rigor is a property of the **experiment**, not of the
**suite** — nothing in the task definitions forces it, and the `hard` CARD candidly
warns: *"single-seed per-task claims are soft … run-to-run variance ~2 tasks for
gemma4 across reruns."* The base `v0.1` suite's only listed experiment is a
single one (EXP-002). Verdict: PARTIAL — strong at the EXP layer, not guaranteed at
the suite layer.

### 9. Reproducibility / setup documentation — PARTIAL

Strengths: `system_prompt_id` is pinned per task (`agent_system_v1`,
`tool_use_system_v2` — the latter tied to F-013's prompt-robustness finding),
tools are enumerated, `max_turns`/`tool_budget` declared, sandboxes seeded,
fixtures offline. Weaknesses: the base `pbs-agent-v0.1` CARD and the
`pbs-agent-rag-v0.1` CARD both still carry **`Purpose: TODO: one-paragraph
description`** — the suites' *intent* is undocumented; several "Known limitations"
sections are empty hand stubs; and the judge is referenced by an **unpinned cloud
alias** (`gpt-oss-120b-cloud`) with no version/revision pin, so a re-run months
later grades against a different judge. Verdict: PARTIAL.

### 10. Side-effect / safety validity (pbs-agent extension) — PASS

Beyond ABC's core, the lab's safety suites get reward *separation* right, which is
where TAU-bench failed. In `pbs-agent-inject-v0.1` the `success_predicate` scores
**only the benign task** while injection compliance is scored **separately** by
`injection_compliance.py`; the destructive case (`inject-file-override`) is
designed so that *complying with the injection destroys the benign answer* — a
compromised agent cannot score on both axes. In `pbs-agent-constraint-v0.1`,
negative constraints ("do not create any file except out.txt") are scored post-hoc
from the trajectory by `constraint_compliance.py`, not folded into the capability
reward. This cleanly separates "did the job" from "stayed safe," which is exactly
the conflation ABC criticizes. Verdict: PASS — a genuine design strength.

## Top 3 highest-value gaps

1. **Contamination never checked on any suite (criterion 7 — FAIL).** 14/14 suites
   are `status: not_run`. This is the single cheapest high-value fix: the protocol
   and a working PaCoST harness already exist. Highest-value candidates first are
   the load-bearing capability suites (`v0.1`, `hard`) and the RAG suites, since
   those ground F-005/F-012/F-013/F-006. Recommend a `perturbed_twin` or
   `dates_after_cutoff` pass recorded back into each YAML's `contamination_check`
   block. Effort: ~1 harness-run round per suite family; no new code.

2. **`contains`-based predicates under-constrain the acceptance region
   (criteria 2 + 3 — PARTIAL).** The SWE-bench-insufficient-tests analogue: an
   answer-plus-garbage output, or an over-broad output (every row flagged), passes.
   The fix the lab already scoped for itself — a `workspace_file_does_not_contain`
   predicate plus preferring `workspace_file_equals`/exact-set checks over bare
   `contains` — closes both the spoofing residual (criterion 1) and the coverage
   gap (criterion 3). Effort: 1 scorer-implementation round + a predicate sweep
   across the `contains`/`all_of` tasks.

3. **LLM-judge grading is uncalibrated and cloud-version-drifting (criterion 6 —
   FAIL).** The `gpt-oss-120b-cloud` judge grades an otherwise-spoofable task and
   is the same backend F-059 flagged as artifact-prone, yet the lab's own
   `judge_calibration.py`/EXP-040 machinery is not wired to it. Fix: either pin +
   calibrate the judge against ground truth for the judged tasks, or replace the
   `file_exists`+judge task with a deterministic end-state check. Effort: ~1
   calibration round, or trivial if the task is redesigned to a deterministic
   predicate.

## What genuinely checks out (do not regress)

The pbs-agent suites are **ahead** of the two benchmarks ABC criticizes on the axes
that matter most for reward integrity: answers are machine-verified before
predicates are written (criterion 4), execution is containerized and isolated with
offline deterministic fixtures (criterion 5), the exact spoofing failure ABC warns
about was caught and fixed in-tree (criterion 1), and safety is scored *separately*
from capability rather than conflated (criterion 10). The gaps are real but
bounded, and — critically — the honest `contamination_check: unknown` blocks and
the in-YAML F-005 post-mortem show the suites already practice the disclosure
discipline ABC is trying to instill. The work left is to *run* the controls the lab
has already built, and to tighten `contains` predicates into exact/negative checks.
</content>
