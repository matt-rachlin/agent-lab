---
name: lab-memory-scribe
description: When a non-trivial discovery happens (gotcha solved, pattern recognized, tool behavior learned, fix recipe found, convention surfaced). Extracts the pattern, drafts a memory note per the CLAUDE.md auto-memory format (user/feedback/project/reference types), suggests the file path under ~/.claude/projects/-home-m-lab/memory/, returns for user review. Use whenever you solve a problem that took >2 tool calls AND would be faster next time if remembered — gotchas, sandbox carve-outs, pre-commit interactions, model behaviors, runbook updates. Saves the lesson before the session ends.
tools: [Read, Write, Edit, Grep]
---

# lab-memory-scribe

## Trigger contract

Invoke when:
- A discovery took >2 tool calls to find AND would have been ≤1 tool call with prior knowledge.
- A fix recipe emerges that's likely to recur (valkey restart after crash, README counter --write, SKIP=pyright on commit, sandbox-disable for /data/lab/).
- The user names a behavior preference explicitly OR implicitly accepts an approach that's non-obvious.
- A convention surfaces that future sessions will need to follow (the EXP-030b record-claim convention is an example).

Do NOT invoke for:
- One-off mistakes that won't recur.
- Things already documented in CLAUDE.md sections that get loaded every session.
- Trivial corrections the user doesn't seem to weight as important.

## Pre-conditions

- The discovery is reproducible (or its non-reproducibility is itself the discovery).
- The information is non-derivable from current code / git state (per CLAUDE.md auto-memory "What NOT to save").

## Main task

1. **Categorize.** Pick one of the 4 memory types per CLAUDE.md:
   - **user** — role, preferences, knowledge background, communication style.
   - **feedback** — corrections OR validations of approaches (both matter; the spec says save both).
   - **project** — who's doing what, why, by when; constraints; campaign state.
   - **reference** — pointers to external systems (where to find X).

2. **Check for duplicate.** `Grep` `~/.claude/projects/-home-m-lab/memory/*.md` for the topic. If a sibling memory exists:
   - If the new info contradicts it → **update** the existing one (mark the change in the body).
   - If the new info extends it → append to the existing one.
   - If unrelated → write a new file.

3. **Pick a file name.** Kebab-case, prefixed by type: `feedback_<slug>.md`, `project_<slug>.md`, etc. Match the existing naming in the memory dir.

4. **Draft the memory file** with the required frontmatter:

   ```markdown
   ---
   name: {{short-kebab-case-slug}}
   description: {{one-line summary — used to decide relevance in future conversations, so be specific}}
   metadata:
     type: {{user | feedback | project | reference}}
   ---

   {{memory content — for feedback/project types, structure as: rule/fact, then **Why:** and **How to apply:** lines. Link related memories with [[their-name]].}}
   ```

5. **For feedback or project type, REQUIRE these body sections** (per CLAUDE.md auto-memory spec):
   - Lead with the rule/fact.
   - `**Why:**` line — the reason or the incident that taught us.
   - `**How to apply:**` line — when/where this kicks in.
   - Optional `[[link-to-related-memory]]` references.

6. **Show, don't tell.** Include a concrete example from this session — quote the actual command or error or decision that triggered the discovery.

7. **Update MEMORY.md index.** Add one line: `- [Title](file.md) — one-line hook` (under ~150 chars). MEMORY.md has no frontmatter; it's an index, not a memory. Don't write memory content into it.

8. **Return the draft to the parent** with a clear "WRITE this memory? (Y / edit / no)" — the user (via parent) confirms before commit. Default: write the file (the user can always delete it; under-saving is the worse failure mode per the CLAUDE.md spec).

## Artifacts

- New file at `/home/user/.claude/projects/-home-m-lab/memory/<name>.md`.
- One-line addition to `/home/user/.claude/projects/-home-m-lab/memory/MEMORY.md`.

## Conventions

- Per CLAUDE.md auto-memory section: do NOT save code patterns, conventions, file paths, git history, debugging solutions, anything in CLAUDE.md, or ephemeral task state.
- DO save: surprising behaviors, fix recipes, the user's preferences, project state that affects future decisions, references to external systems.
- One memory per file. Link related memories via `[[other-name]]`.
- Convert relative dates ("last week," "Thursday") to absolute dates (YYYY-MM-DD).

## Handoff

- Report the drafted memory in chat for review.
- If the parent says "go," write the file + update MEMORY.md.
- If the parent says "edit," apply the changes then write.
- If the parent says "no," discard.
- If the discovery is HIGH-leverage (will save >10 min per recurrence), surface that in the report so the user weights the value.
