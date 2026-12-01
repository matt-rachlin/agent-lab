---
doc_id: exp-066-weak-bodies-n8-verdict
title: 'EXP-066: full N=8 pass^k verdict for the 5 weak-signal bodies (research_pipeline, synthesizer, coder, agentless, browser)'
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
- reliability
- pass-caret-k
- portfolio-benchmark
- body-versioning
depends_on:
- kind: doc
  target: adr-004-reliability-discipline
- kind: doc
  target: adr-056-body-version-lifecycle
- kind: doc
  target: f-043-agent-portfolio-benchmark-no-further-archival
- kind: doc
  target: exp-065b-kb-grounded-bodies-benchmark
- kind: doc
  target: exp-065d-domain-specific-bodies-benchmark
- kind: doc
  target: exp-065g-action-emitting-bodies-benchmark
- kind: code
  target: scripts/exp066_weak_bodies_n8_verdict.py
---

> ⚠️ **DO-NOT-CITE (pre-0ff9790 retrieval path)** — retrieval numbers in this document predate the lancedb 10-row BM25 fix (commit `0ff9790`, 2026-07-14); the BM25/sparse half of `hybrid_query` scored against ≤10 rows. Only the research_pipeline + synthesizer cells (which route through kb_query) are tainted. Disposition ledger: [`analysis/retrieval-evidence-audit-2026-07-16.md`](../../analysis/retrieval-evidence-audit-2026-07-16.md).

# EXP-066: full N=8 pass^k verdict for the 5 weak-signal bodies

Date created: 2026-07-05
Status: results landed 2026-07-05 (see § Results)
Pre-registered: this commit (ADR-004 N≥8 + pass^k + bootstrap CI).

## Question

F-043's portfolio benchmark ran a light N=3 pass over all 40 kept bodies
and explicitly declined to make keep/archive calls off it, flagging five
bodies as genuinely weak (not infra-confounded, not a fixable bug) and
deferring their verdict to a full ADR-004 run: `research_pipeline`,
`synthesizer`, `coder`, `agentless`, `browser`. This EXP is that run — the
real reliability discipline (N≥8, pass^k with k∈{1,4,8}, bootstrap CI),
not a light pass — so the keep/archive decision for these five rests on a
statistically defensible number rather than a 3-seed triage signal.

It is also the first end-to-end use of the ADR-056 body-versioning
convention: every cell records `body_version` (`default@<sha>` for all
five today, since none is forked yet), so when a `v2` of any of these
lands (EXP-066 § follow-up / the Step-4 iteration), re-running this exact
driver against the `v2` produces a directly comparable
`v2@<sha>`-tagged result.

## Method

**Bodies + tasks** — reuse each body's *already-validated* EXP-065 suite,
adapter, and grader verbatim (imported from the sibling driver modules;
the only change is N and the stats), so this is a depth increase on the
same measurement, not a new eval:

| body | task source | tasks | grading |
|---|---|---|---|
| research_pipeline | EXP-065b SUITE | 5 lab-self KB questions | case-insensitive substring vs gold |
| synthesizer | EXP-065b SUITE | 5 lab-self KB questions | same |
| coder | EXP-065d `_run_coder` | 1 code-fix (apply patch, exec, assert behavior) | functional |
| agentless | EXP-065d `_run_agentless` | 1 code-fix (localize→repair→validate) | functional (in-process test runner) |
| browser | EXP-065g SUITE | 5 action-grounding items (stub backend + real default policy) | emitted op + target token match |

**As-shipped.** Each body runs on its shipped default model/config with no
modifications — this is a *measurement*, not an iteration. (Iterating on
whichever bodies this confirms weak is the separate Step-4 follow-up, and
lands as a `v2/` per ADR-056.) In particular `browser`'s 3 EXP-065g
timeout-prone items are run unmodified; if they time out again that is
part of the shipped body's honest current behavior at N=8, recorded as
failing cells.

**Stats** — `lab.analyze.stats` (shared module, not reimplemented):
`pass_at_1` and `bootstrap_ci` over all of a body's cells; `pass_caret_k`
computed per task then averaged over the body's tasks, for k∈{1,4,8}.

**Depth** — N=8 seeds. Cell counts: research_pipeline/synthesizer 5×8=40
each; coder/agentless 1×8=8 each; browser 5×8=40. Container spec
`text-only-litellm-with-lab.yaml` (KB mount + LAB_KB_ROOT for the KB
bodies, /workspace tmpfs for the code bodies' scratch repos, LiteLLM for
all). Dispatched as 3 concurrent containers (KB pair / code pair /
browser) — within the ≤2-3 concurrency the EXP-065 contention lesson
allows; if uniform ReadTimeouts appear, the affected group is re-run
alone, same protocol as EXP-065.

## Hypotheses (pre-registered decision rule)

The verdict per body, from the N=8 numbers:

- **H1 — ARCHIVE candidate:** `pass_at_1 ≤ 0.10` AND `pass_caret_1 ≤ 0.10`
  with the bootstrap CI upper bound `≤ 0.25`. At N=8 that is a body that
  essentially never succeeds on its own shipped task — a defensible
  archive signal, unlike the light-pass zeros F-043 correctly refused to
  act on.
- **H2 — KEEP, reliability-limited:** `pass_at_1 ≥ 0.30` but
  `pass_caret_8 ≤ 0.10` — the body *can* do the task but not reliably
  across 8 seeds. Keep, tag as needing reliability work (a Step-4
  iteration candidate), do not archive.
- **H3 — KEEP, solid:** `pass_caret_4 ≥ 0.50` — reliable enough that the
  body is a clear keep with no immediate action.
- **H4 — versioning smoke:** every cell's `body_version` is
  `default@<sha>` with a real (non-`unknown`) sha, and the driver's
  `params.body_versions` matches — confirming the ADR-056 recording path
  works end-to-end before any `v2` exists to compare against.

Bodies landing between the H1/H2/H3 bands get a written judgement in §
Results rather than a mechanical label.

## Results

Dispatched 2026-07-05, N=8, all 5 bodies at `default@55307ee`, as 3
concurrent containers (kb / code / browser). **errors = 0 across all three
groups** — the per-task cell guarding held; no cell was lost to a timeout,
and (unlike EXP-065g) browser completed all 40 cells without a single
ReadTimeout this run, so its number is a clean wrong-action signal, not a
timeout confound.

| body | version | pass@1 | 95% CI | p^1 | p^4 | p^8 | verdict |
|---|---|---|---|---|---|---|---|
| research_pipeline | default@55307ee | 0.150 | [0.05, 0.25] | 0.15 | 0.04 | 0.00 | weak — 1/5 tasks only |
| synthesizer | default@55307ee | 0.125 | [0.03, 0.23] | 0.12 | 0.01 | 0.00 | weak — 1/5 tasks only |
| coder | default@55307ee | 0.000 | [0.00, 0.00] | 0.00 | 0.00 | 0.00 | **H1 archive-candidate** |
| agentless | default@55307ee | 0.000 | [0.00, 0.00] | 0.00 | 0.00 | 0.00 | **H1 archive-candidate** |
| browser | default@55307ee | 0.000 | [0.00, 0.00] | 0.00 | 0.00 | 0.00 | **H1 archive-candidate** |

Per-task detail (passes / 8):
- **research_pipeline**: `adr055` 6/8; `adr004` `adr039` `adr042` `exp053`
  all 0/8.
- **synthesizer**: `adr055` 5/8; the other four 0/8.
- **coder**: `coder_fix` 0/8. **agentless**: `agentless_fix` 0/8.
- **browser**: every one of `click_submit` / `click_login` / `type_search`
  / `click_cart` / `click_agree` 0/8.

**Verdict against the pre-registered rule:**

- **coder, agentless, browser** cleanly meet **H1** (pass@1 ≤ 0.10, p^1 ≤
  0.10, CI upper ≤ 0.25) — at N=8 they essentially never succeed on their
  own shipped task. Statistically defensible archive candidates, unlike
  the light-pass zeros F-043 correctly declined to act on. All three
  reproduce their EXP-065 light-pass result with a tight zero CI, and none
  is infra-confounded (0 errors, browser's timeouts gone).
- **research_pipeline, synthesizer** land just *above* the H1 pass@1 floor
  (0.15 / 0.125) and below H2's keep floor (0.30) — the between-bands zone
  the rule sends to written judgement. Both can retrieve+answer exactly
  one of five lab-self questions (`adr055_archive_vs_delete`, ~5-6/8) and
  fail the other four outright, with p^8 = 0 (never reliable even on the
  one they sometimes get). The single passing task is the one whose
  answer ("archive, don't delete") is short, lexically distinctive, and
  from a doc created earlier this same session — i.e. the easiest possible
  retrieval, and still not reliable. These are weak, single-task-capable
  bodies, not clean archive candidates but not keepers as-shipped either.
- **H4 (versioning smoke): PASS.** Every cell recorded
  `body_version = default@55307ee` (the real HEAD sha, injected via
  `LAB_REPO_HEAD_SHA` since the sandbox uid can't read `.git`), and the
  summary's `body_versions` matches. The ADR-056 recording path works
  end-to-end in-container — the prerequisite for a meaningful `v2`
  comparison in Step 4.

**What this establishes.** All five are now confirmed genuinely weak
as-shipped at full ADR-004 depth — this is the honest baseline. Per the
portfolio-review intent (improve before archiving), these numbers are the
*control arm* for the Step-4 iteration: fork whichever are worth
improving into a `v2/`, re-run this exact driver (it will record
`v2@<sha>`), and compare. Observable failure modes to target, from the
traces:
- research_pipeline / synthesizer — reach for web-search over their own
  `kb_query` tool (EXP-065b finding), so the container's default-deny
  egress starves them; a KB-first prompt/tool-order change is the obvious
  v2 lever.
- coder / agentless — produce a patch that doesn't fix the seeded bug;
  larger tool budget or a verify-then-retry loop is the lever.
- browser — emits the wrong typed action against the stub backend; the
  default policy's action-selection/parse is the lever.

The keep-vs-archive call on coder/agentless/browser is deferred to
whether a v2 moves the needle — not made here.

## Results — EXP-066c: infra fixes + task-appropriate models (2026-07-05)

The Step-4 iteration surfaced that the N=8 verdict above was **heavily
confounded**, in two layers, and both are now corrected:

**Layer 1 — container infra** (committed `677deb3`): the KB bodies' KB was
unreadable to the sandbox uid (`chunks.lance` mode 750) with no
`OLLAMA_HOST`; coder/agentless's `git apply` had no `git` in the 0.4 image.
Fixed: all KBs made world-readable, `OLLAMA_HOST` added, container rebuilt
0.4→0.5 with git.

**Layer 2 — wrong model** (committed `9dcb830`): all five bodies shipped
defaulting to `qwen3-4b-ft-toolcall-q4` — a 4B model that cannot code or
reliably emit structured actions. Corrected each default to what the agent
does: coder→`qwen3-coder-30b`, agentless→`devstral-24b`, research_pipeline
+synthesizer→`kimi-k2.6-cloud`, browser→`qwen3.6-35b-a3b`.

Re-run at N=8 with both layers fixed (errors were `ReadTimeout`-only):

| body | model | 4B baseline | **appropriate model** | p^8 |
|---|---|---|---|---|
| coder | qwen3-coder-30b | 0.00 | **1.00** (8/8) | 1.00 |
| browser | qwen3.6-35b-a3b | 0.00 | **0.75** (30/40) | 0.60 |
| research_pipeline | kimi-k2.6-cloud | 0.15→0.275 | **0.475** | 0.40 |
| synthesizer | kimi-k2.6-cloud | 0.125→0.30 | **0.45** | 0.40 |
| agentless | devstral-24b | 0.00 | **1.00** (8/8, after fix) | 1.00 |

**The wrong model was the dominant confound, exactly as suspected.**
- **coder 0→1.00, perfect pass^8** — it was never incapable; a 4B non-coder
  simply couldn't produce a matchable patch. On a coding model it fixes the
  seeded bug every single seed.
- **browser 0→0.75** — 4 of 5 action types now 8/8 (`click_agree/cart/
  submit` perfect, `click_login` 6/8). Only `type_search` stays 0/8 — a
  specific remaining action-type issue worth a targeted look, not a
  whole-body defect.
- **research_pipeline / synthesizer ≈0.46** — kimi lifts them further
  (adr039 + adr042 now 8/8). The residual misses are largely
  **grader strictness**, not capability: `adr004_metric`'s gold is the
  literal token `pass^k`, and the model correctly answers "the probability
  that all k attempts succeed" without writing that exact string — a
  substring grader scores it 0. Their true grounded-QA capability with kimi
  is higher than 0.46; the number is a floor set by the grader.
- **agentless 0→1.00 (after a targeted fix)** — the one body a strong model
  alone did NOT fix, and the diagnosis was illuminating: devstral produced
  the *correct* `is_even` fix every attempt, but as a **malformed unified
  diff** (wrong `@@` hunk line counts + a dropped context line — the classic
  "LLMs can't count diff lines" problem), which strict `git apply --check`
  rejected as "corrupt patch". Fix: a strict→lenient apply chain — fall back
  to `git apply --recount -C1` (recompute hunk counts, drop required context
  to one anchor line) only when strict fails. This is why coder never hit it
  (coder builds its diff via `difflib`, agentless has the model emit raw diff
  text). Re-run: **0/8 → 8/8, p^8=1.0.** Real, isolated body defect in the
  patch-application layer, now fixed in v1 (not a model issue).

### coder v2 (ADR-056 fork) — measured, LOST, retired

The v1-vs-v2 comparison this session's versioning system was built for
produced its first real verdict, and it's a negative:

| coder | pass@1 | p^8 |
|---|---|---|
| v1 (`default@9dcb830`, exact-match) | **1.00** | 1.00 |
| v2 (`v2@9dcb830`, whitespace-tolerant) | 0.375 | 0.00 |

v2's tolerant matcher was designed to rescue the 4B model's inability to
reproduce exact whitespace. With a real coding model that produces exact
matches, the tolerance is not just unnecessary — it's **actively harmful**:
it sometimes matches the wrong line-block and corrupts the patch (v2 also
threw errors on 5/8 cells). The honest conclusion: **the model was the fix;
the code-level v2 is a net-negative and is retired** (archived per ADR-056,
`_archive/coder/v2/`). This is exactly the failure the v1-vs-v2 measurement
exists to catch — a "fix" that only looked good against a broken baseline.

### Net verdict (superseding the pre-fix table)

None of the five is an archive candidate. coder and browser are strong on
appropriate models; the KB bodies are solid (grader-floored); agentless has
a real, isolated body-level bug in its validation loop (not model, not
infra) that is the one genuine follow-up. The original 0.00s were an
artifact of a 4B model on a read-only-blocked KB in a git-less container —
three stacked infrastructure/config faults, not weak agents.
