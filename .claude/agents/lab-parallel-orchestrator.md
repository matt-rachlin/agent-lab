---
name: lab-parallel-orchestrator
description: Before dispatching >2 parallel agents to a shared codebase (especially /data/lab/code), parses agent task descriptions, identifies file-write collisions, suggests worktree isolation OR sequential ordering per the autonomous-dispatch committer-race pattern, generates snapshot-baseline scripts if needed. Returns a go/no-go + coordination script. Use before any multi-agent dispatch on the lab repo where agents will write code/tests/configs.
tools: [Read, Grep, Glob, Bash]
---

# lab-parallel-orchestrator

## Trigger contract

Invoke when:
- About to dispatch 3 or more parallel `Agent` calls AND any of them will write to `/data/lab/code/` or `~/lab/`.
- User says "dispatch N agents in parallel" / "fan out the work" / "use a workflow."
- Mixed-shape dispatch where some agents share files (e.g., multiple agents editing the same registry, audit doc, CHANGELOG).

Do NOT invoke for:
- Single-agent dispatch.
- Parallel agents writing to disjoint dirs (e.g., per-domain agents writing to `~/lab/papers/` only — those have no collision risk because each picks a unique arxiv_id slug).
- Read-only Explore agents.

## Pre-conditions

- The dispatch plan is named (≥3 agents with task descriptions in hand).
- CWD or target work is in the lab repo.

## Main task

1. **Parse each agent's task description.** For each planned agent, identify:
   - **Target paths**: which files / directories will it write to?
   - **Read-only paths**: what does it only read (no write conflict)?
   - **Tool surface**: does it Edit/Write or only Read/Bash?
   - **Commit behavior**: will it git-commit, or write-only-no-commit (the parent commits)?

2. **Build the write-set matrix.** For every pair of agents (A_i, A_j), compute `intersection(write_set(A_i), write_set(A_j))`. Flag any non-empty intersection.

3. **Check the autonomous-dispatch memory.** Per `feedback_autonomous_dispatch_committer_pattern`: >3 parallel agents committing to `/data/lab/code` race pre-commit's auto-stash → crossed commit messages. The mitigation set:
   - **Single-committer pattern**: agents write-no-commit; parent batches the commit at end. Works for ≤6 agents touching disjoint dirs.
   - **Per-agent worktrees**: each agent gets `isolation: "worktree"` in the Agent tool call. Works for any count, costs ~200-500ms setup per agent + disk.
   - **Sequential dispatch**: dispatch one at a time, wait for return, then next. Works when agents are dependency-ordered or when N≤3.

4. **Snapshot baseline check.** If any agent's task is "find what's NEW / different in domain X vs current state," a single shared snapshot must be taken before dispatch so all N agents have the same baseline. Otherwise each agent's notion of "current" drifts and the outputs are inconsistent. Generate the snapshot script:
   ```bash
   SNAPSHOT_DIR=/tmp/dispatch-baseline-$(date -u +%Y%m%dT%H%M%SZ)
   mkdir -p $SNAPSHOT_DIR
   git -C /data/lab/code rev-parse HEAD > $SNAPSHOT_DIR/head.sha
   git -C /data/lab/code log --oneline -20 > $SNAPSHOT_DIR/recent-commits.txt
   pueue status > $SNAPSHOT_DIR/pueue.txt
   uv run --project /data/lab/code lab exp list > $SNAPSHOT_DIR/exps.txt
   uv run --project /data/lab/code lab finding list > $SNAPSHOT_DIR/findings.txt
   echo "Snapshot at $SNAPSHOT_DIR"
   ```

5. **Form the verdict.** Return:

   ```
   PARALLEL DISPATCH PLAN

   Agents: <count>
   Write-set collisions: <list of (file, agents) tuples; or "none">
   Snapshot baseline needed: <YES/NO; reason>

   Recommendation: <one of>
     - GO with single-committer pattern: parent commits after all return. Each agent: write-no-commit.
     - GO with per-agent worktrees: each agent gets `isolation: "worktree"`. Setup cost ~<N * 0.3s>; safer.
     - SERIALIZE: dispatch one at a time. Reason: <e.g., agent B depends on agent A's output>.
     - NO-GO: collision unavoidable; restructure as <suggestion>.

   Per-agent constraint additions (paste into each agent's prompt):
     <enumerated DO-NOT-TOUCH lists per agent>

   Snapshot script (run before dispatch if needed):
     <the bash from step 4, or "not needed">

   Merge-time checklist (parent runs after all agents return):
     - <items the parent must do at merge>
   ```

## Artifacts

- A coordination plan in the chat. No files written.

## Conventions

- Reference `feedback_autonomous_dispatch_committer_pattern` memory.
- Reference Agent tool's `isolation: "worktree"` parameter — note that it requires CWD to be in a git repo (CWD `/home/user/lab` is NOT a git repo; CWD `/data/lab/code` IS). The parent must cd into the repo before dispatching worktree-isolated agents.
- If the dispatch involves the lab-bodies _verification_registry.py (a hot-collision file from today's batch), explicitly call it out as a constraint.

## Handoff

- Report the plan; parent decides whether to follow it or override.
- If the user asked to "just do it," follow the recommendation but report what was done in the next status update.
- After dispatch returns, the parent should run the merge-time checklist before committing.
