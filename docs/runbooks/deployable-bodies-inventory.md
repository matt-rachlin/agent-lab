---
doc_id: deployable-bodies-inventory
title: 'Deployable bodies inventory — eight multi-agent deployables and how they compose'
zone: lab
kind: guide
status: active
owner: m
created: '2026-06-16'
last_updated: '2026-06-16'
last_verified: '2026-06-16'
tags:
- lab
- guide
- deployable-agent
- multi-agent
- adr-014
- adr-026
depends_on:
- kind: doc
  target: adr-014-composition-multi-agent
- kind: doc
  target: adr-026-cost-gated-tier-authority-for-cloud-actors
- kind: doc
  target: lab-charter
- kind: doc
  target: body-tier-assignment
- kind: doc
  target: f-025-exp-018-pipeline-arm-completes-baseline-blocked
- kind: doc
  target: exp-018-comp-scout-synth-research
- kind: doc
  target: exp-026-research-orchestrator-composition
- kind: doc
  target: exp-029-cloud-model-bakeoff
- kind: doc
  target: exp-031-no-refine-control-arm
- kind: doc
  target: f-015-judge-calibration
- kind: doc
  target: exp-030-comp-composition-with-cloud-winners
---

# Deployable bodies inventory

Eight multi-agent deployables shipped 2026-06-16. Single-agent bodies
are documented in [`body-tier-assignment.md`](body-tier-assignment.md);
this doc covers the **compositional** bodies — those that wrap two or
more sub-bodies behind a single API.

## Shape grid

| body | shape | LLM stages | pure-logic | tier default |
|---|---|---:|---:|---|
| `lab.bodies.research_pipeline` | linear | 2 | 0 | 0 (per-stage tierable) |
| `lab.bodies.finding_pipeline` | linear + heterogeneous | 1 | 1 | drafter's tier |
| `lab.bodies.review_pipeline` | linear + watchdog | 1 | 1 | 0 (private) |
| `lab.bodies.research_fanout` | fan-out + reduce | N+1 | 1 | per-stage |
| `lab.bodies.judge_ensemble` | parallel-only | N | 1 | per-judge |
| `lab.bodies.debugger` | pure-logic | 0 | 1 | 0 |
| `lab.bodies.router` | meta-dispatcher | 0 | delegates | inherits |
| `lab.bodies.health_monitor` | body-chain | inherits | inherits | 0 |

Six distinct shapes; only cyclic / iterative compositions are absent
(deferred per ADR-014 §7).

## Per-body summaries

**`research_pipeline`** — wraps EXP-018's `synthesizer → verifier` as
`lab pipeline answer "<question>"`. Default tier-0; pass cloud `*_model`
flags to route either stage tier-1. Falls back to researcher's answer
with `verifier_stripped_all_citations` note when verifier strips
everything (F-025 finding).

**`finding_pipeline`** — `lab.bodies.drafter` then a deterministic
critic that checks numeric grounding (every draft-number must appear in
drafter's `tool_results`; years skipped), `trust_level:` present,
`## Source artifacts` section present, no `<placeholder>` survivors.
CLI: `lab finding-pipeline draft-and-review SLUG --fail-on warn`,
exit 2 above severity threshold.

**`review_pipeline`** — steward brief + watchdog: queue failures
(1-3 warn / 4+ error), GPU temp (warn / error+10°C), broken doc-deps,
unauthored experiments >7 days old, missing brief sections. CLI:
`lab review-pipeline audit`. Tier-0 only (steward in PRIVATE_ACTORS).

**`research_fanout`** — EXP-026 realized. Three logical stages:
ThreadPoolExecutor-parallel researchers, then pure-logic merge (union
citations, provenance-tag tool_results, flag inter-researcher
disagreement), then verifier. CLI:
`lab research-fanout answer 'Q' --n 3` or
`--researcher-models glm-5.1-cloud,kimi-k2.6-cloud,deepseek-v4-pro-cloud`.
≥1 successful researcher required for merge to proceed.

**`judge_ensemble`** — F-015 mitigation. N judges concurrent; aggregator
computes mean score, majority pass/fail, unanimity, same-family
dissent. Verdict binding when n_judges≥3 + errored≤1 + ≥1 cross-family
judge.

**`debugger`** — pure-logic classify + propose-fix. Nine known
signatures (preflight overlap, tier authority, tasks-not-found, unknown
stage, researcher/verifier stage errors, litellm 400/auth/timeout)
plus unknown fallback. Each carries runbook-style fix steps and
`related_paths`. Synthetic mode (pass `error=`) or live mode
(pass `run_id=`).

**`router`** — meta-dispatcher for six hint values (research / fanout /
finding / review / debug / judge). Unknown hints fall to research with
audit note; body crashes propagate as pipeline_ok=False.

**`health_monitor`** — `monitor()` calls review_pipeline; for each
alert referencing a run-id, calls debugger; synthesizes ranked,
deduped action list. Output `HealthReport` carries brief / alerts /
diagnoses / action_list / severity. Tier-0 only.

## Composition matrix

```
research_pipeline   →  synthesizer, verifier
finding_pipeline    →  drafter, (pure critic)
review_pipeline     →  steward, (pure watchdog)
research_fanout     →  synthesizer × N, verifier
judge_ensemble      →  judge functions × N
debugger            →  (none — pure logic)
router              →  any of the six task-handling bodies
health_monitor      →  review_pipeline, debugger
```

No cyclic dependencies (ADR-014 §7 floor).

## CLI surface

```
lab pipeline answer "<question>"             # research_pipeline
lab research-fanout answer "<question>"      # research_fanout
lab finding-pipeline draft-and-review SLUG   # finding_pipeline
lab review-pipeline audit                    # review_pipeline
# debugger / judge_ensemble / router / health_monitor — Python API only
# CLI wrappers welcome as a small follow-up
```

## Test coverage

~120 unit tests across the eight bodies. All ruff + mypy --strict
clean. Each test file exercises shape/contract assertions, happy path
with monkeypatched sub-bodies, partial-failure tolerance, per-stage
routing assertions, and body-specific edge cases.

## Acknowledged gaps

- **Iterative / cyclic compositions** — deferred per ADR-014 §7.
- **Disagreement-aware verifier** — research_fanout flags disagreement
  but verifier doesn't yet use it as input signal.
- **EXP-018b proper baseline** — needs `quote` / `link_check` as global
  agent tools (F-025 followup); blocks composition-vs-single-agent
  comparison at tier-1.
- **Spend ledger pricing** — LiteLLM reports `cost_usd=$0` for the
  Ollama Cloud tags. ADR-026 caps act as token-volume walls, not dollar
  walls, until pricing data lands in litellm-config.
- **Tier promotion** — the four LLM-driven bodies (research, finding,
  fanout, judge) can route cloud per ADR-026, but each pre-reg still
  says "tier-0 today; tier-1 candidate." EXP-029 (running) +
  EXP-031–33 (TBA) name the winners.

## Addendum — 2026-06-16 autonomous overnight: bodies 9-16

Seven more deployables landed between the morning's eight-body baseline
and the user's return. Each covers a composition shape or task surface
not already in the inventory.

| body | shape | LLM stages | tier default | CLI |
|---|---|---:|---|---|
| `lab.bodies.delegating_researcher` | **agent-as-tool** (ADR-014 §1) | 1 (with sub-LAR) | 0 | `lab delegating-researcher answer "<Q>"` |
| `lab.bodies.reflective_writer` | **cyclical / quality-gated** (ADR-014 §4) | 2 × iterations | 0 | `lab reflective-writer write "<task>"` |
| `lab.bodies.supervisor` | **hierarchical** (ADR-014 §3) | 2 | per-stage | `lab supervisor run "<task>" --show-plan` |
| `lab.bodies.codebase_qa` | LAR + filesystem closures | 1 | 0 | `lab codebase-qa ask "<Q>" --root PATH` |
| `lab.bodies.diff_reviewer` | parallel critics (per-lens) | 3 | per-lens | `git diff \| lab diff-reviewer review` |
| `lab.bodies.session_briefer` | summarization | 1 | 0 | `lab brief session --since "8 hours ago"` |
| `lab.bodies.commit_msg` | summarization | 1 | 0 | `lab commit-msg generate` |
| `lab.bodies.release_notes` | summarization | 1 | 0 | `lab release-notes generate` |

All four ADR-014 patterns are now covered in production (linear in
bodies 1-3, fan-out in 4-5, agent-as-tool in 9, cyclical in 10,
hierarchical in 11). The remaining bodies (12-16) are task-specific
deployables built on top of the composition primitives.

### Per-body summaries — autonomous additions

**`delegating_researcher`** — researcher LAR's tool list is the NS-3
search tools PLUS `check_citations` whose impl is the verifier sub-agent
wrapped via `agent_as_tool()`. The model decides WHEN to invoke
verification mid-loop (vs static pipeline). Returns `DelegationResult`
with the per-call verifier prompt+summary list (attribution-style
analysis on dynamic compositions). First production use of
ADR-014 §1.

**`reflective_writer`** — two toolless LARs in a cycle: writer drafts;
critic returns JSON `{satisfied, feedback}`; loop until satisfied or
max_revisions. JSON parsing tolerant; parse failure is fail-closed.
Per-call cheap-writer + strong-cloud-critic is the natural deployment
pattern.

**`supervisor`** — decomposer LAR emits typed sub-tasks; pure-Python
dispatcher routes each to a callable specialist (closures over the
other multi-agent bodies); aggregator LAR composes the final answer.
Failed specialists captured per-sub-task (one failure doesn't take
down the hierarchy).

**`codebase_qa`** — thin LAR with three read-only filesystem closures
(fs_grep / fs_read / fs_list) scoped to a path-traversal-guarded root.
ripgrep when available, plain grep fallback. Returns `files_read` +
`grep_queries` for audit. Useful for "what file defines X" without
spinning up an Explore subagent.

**`diff_reviewer`** — three lens-focused critic LARs (correctness /
security / style) on the same diff; findings with matching (file, title)
across lenses merged with `consensus_count`. Per-lens model override
lets `security` route tier-1 while the others stay tier-0. Parse
failures captured per-lens.

**`session_briefer`** — three deterministic signals (git log since
window / today's daily log tail / CHANGELOG [Unreleased]) → 4-6 sentence
brief + "look at next" list. Useful when reopening a session.

**`commit_msg`** — staged diff → conventional-commits message. Empty
staged diff short-circuits. Output stripped of fences, stdout-vs-stderr
split so `lab commit-msg generate | git commit -F -` works directly.

**`release_notes`** — CHANGELOG [Unreleased] + commits since last tag →
categorised Markdown release-notes block. Cross-references commits
against CHANGELOG entries.

### End-to-end verifications (live cloud model)

Per the CLAUDE.md "production-grade, not prototype" standard, two of
the new bodies were smoke-tested against the live LiteLLM proxy +
Ollama Cloud:

- `lab brief session --since "8 hours ago" --model glm-5.1-cloud` →
  coherent brief from 30 real commits + today's log + CHANGELOG ✓
- `lab diff-reviewer review --model glm-5.1-cloud` → 2 findings
  (1 style nit + 1 security false-positive that correctly flagged a
  surface) ✓

The other six (delegating_researcher, reflective_writer, supervisor,
codebase_qa, commit_msg, release_notes) have passing unit tests but
were NOT exercised against live cloud models in this autonomous run.
Per the no-silent-skips policy these are explicitly listed here rather
than buried.

### Acknowledged gaps (new)

- **F-025 followup unresolved.** Per the morning's diagnosis, the
  EXP-018 baseline arm fails because `quote` / `link_check` /
  `web_search` / `arxiv_search` / `github_search` / `fetch_url` are
  not in `TOOL_SERVERS` (FastMCP registry). The fix is bigger than
  the morning estimate suggested — six FastMCP server modules, not
  two. Deferred; this is now the largest open item on the EXP-030
  unblock path.
