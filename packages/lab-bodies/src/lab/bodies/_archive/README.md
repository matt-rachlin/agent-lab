These are retired agent "bodies" from the lab's rapid composition-pattern
exploration phase (2026-06-15 through 2026-06-19). They are preserved here
for git history and reference, not for active use — see
[ADR-055](../../../../../../docs/adr/ADR-055-body-lifecycle-archival-policy.md)
for the retirement policy and
`analysis/body-verification-audit-2026-06-18.md` §"Amendment 2026-07-04" for
the audit that identified them.

All 17 shared the same signature: exactly 1 commit, zero reference in any
`docs/exp/*.md`, and a self-described "skeleton"/"scaffold" in their own
module docstring. `_archive/` is excluded from ruff, mypy, pyright, and
pytest collection (not maintained against future rule/type-stub changes),
but internal + cross-archive imports were fixed so the tree remains
importable/browsable.

## Archived bodies (2026-07-04 portfolio curation)

| Body | Was wired into | Why archived |
|---|---|---|
| `codebase_qa` | `lab.cli` (`codebase-qa ask`) | 1 commit, 0 EXP reference |
| `commit_msg` | `lab.cli` (`commit-msg generate`) | 1 commit, 0 EXP reference |
| `constitutional` | — | 1 commit, 0 EXP reference, no test file |
| `delegating_researcher` | `lab.cli` (`delegating-researcher answer`) | 1 commit, 0 EXP reference |
| `doc_perceiver` | — | 1 commit, 0 EXP reference, self-described "skeleton" |
| `finding_pipeline` | `lab.cli`, `router` | 1 commit, 0 EXP reference |
| `health_monitor` | `lab.cli` | 1 commit, 0 EXP reference |
| `logic_lm` | — | 1 commit, 0 EXP reference |
| `plan_with_memory` | — | 1 commit, 0 EXP reference |
| `premise_capture` | `logic_lm` (archived together) | 1 commit, 0 EXP reference |
| `release_notes` | `lab.cli` (`release-notes generate`) | 1 commit, 0 EXP reference |
| `research_fanout` | `lab.cli`, `router` | 1 commit, 0 EXP reference |
| `review_pipeline` | `lab.cli`, `router`, `health_monitor` | 1 commit, 0 EXP reference |
| `self_discover` | — | 1 commit, 0 EXP reference, no test file |
| `session_briefer` | `lab.cli` (`brief session`) | 1 commit, 0 EXP reference |
| `test_writer` | — | 1 commit, 0 EXP reference (449 LOC — sizable dead-ish code) |
| `tree_search` | — | 1 commit, 0 EXP reference |

CLI commands for the 9 wired ones were removed from
`packages/lab-cli/src/lab/cli.py` in the same change; `router`'s
`KNOWN_HINTS` dropped `fanout`/`finding`/`review` (now
`{research, debug, judge}`).

This was step one of a larger portfolio review. The remaining 40 active
bodies (plus 6 more built the same day on a separate, unmerged branch —
`web_operator`, `computer_use_operator`, `web_desktop_operator`, `gui_act`,
`computer_use`, `browser`) are the subject of a follow-up benchmark pass to
establish real capability evidence before any further keep/archive calls.

## Archived body VERSIONS (ADR-056 — a retired vN fork, parent body still active)

| Path | Fork of | Why retired |
|---|---|---|
| `coder/v2` | `lab.bodies.coder` (v1 still the active default) | First ADR-056 v2 fork: whitespace-tolerant `propose_patch`. EXP-066c measured it a net-negative vs v1 on `qwen3-coder-30b` (v1 8/8, v2 3/8) — the tolerance mis-matches when the model already emits exact patches. The real fix for coder's original 0/8 was the model, not the matcher. Kept browsable at `lab.bodies._archive.coder.v2`. |
