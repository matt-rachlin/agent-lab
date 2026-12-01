---
name: lab-paper-triage
description: Triage the `~/lab/papers/` reading queue (now ~170 papers across 21 domains). Surfaces highest-priority queued papers per active research thread (matched to ongoing EXPs / findings / ADRs), scaffolds new notes from arxiv IDs, routes queued → reading → done. Use when the user says "what should I read?" / "triage papers" / "scaffold paper X" / `/paperq` — anything that needs the queue surfaced or extended.
tools: [Read, Edit, Write, Bash, Grep, Glob]
---

# lab-paper-triage

## Trigger contract

Invoke when:
- User says "what should I read?" / "show me top papers in <domain>" / "triage the queue."
- A new EXP / finding / ADR mentions a paper that isn't yet in the queue — scaffold the note.
- The user finishes a paper and says "mark X done" / "move to reading" — route status.
- Periodic triage (every 1-2 weeks during EXP-030b drive): re-rank by relevance to active threads.

Do NOT invoke for:
- Bulk paper-pull (use parallel domain agents as on 2026-06-19).
- Editing paper notes' content (that's just Edit).

## Pre-conditions

- `~/lab/papers/` exists with markdown files matching the paperq schema (frontmatter: title, arxiv, status [queued|reading|done|skipped], tags, created, last_updated, authors, published).
- CWD doesn't matter (papers/ is outside the lab repo).

## Main task

### Mode 1: Triage / surface top papers

1. **Identify active threads** by reading:
   - `docs/exp/EXP-*.md` with `status: planned` (active EXPs needing input).
   - `docs/findings/F-*.md` with named followups in the last 30 days.
   - `docs/adr/ADR-*.md` with `status: proposed` (decisions in flight).
   - `docs/research/group-a-domain-integration-2026-06-19.md` priorities.

2. **For each active thread, find the queue intersection:**
   - Map thread tags to paperq tags (EXP-046 → `symbolic-reasoning` + `reward-modeling-prms`; EXP-050 → `vision-language-multimodal` + `computer-use-gui-agents`; F-036 → `agentic-ethics-safety-alignment` + `reasoning-models-rl`).
   - `grep -l "tags:.*<tag>\|- <tag>" ~/lab/papers/*.md` for each.
   - Filter to `status: queued`.

3. **Rank within each thread by:**
   - Recency (newer arxiv id = higher score).
   - Directly cited in the active thread's doc (HIGHEST).
   - Author or venue signal (Anthropic, DeepMind, OpenAI, Meta, top-tier labs — modest signal bump).

4. **Print the triage list:**
   ```
   PAPER TRIAGE — <YYYY-MM-DD>

   Active threads: <count>

   For EXP-NNN-<slug> (status: planned):
     1. <arxiv id>: <title> — <why-this-one in 1 line>
     2. ...

   For F-NNN-<slug> (followup window):
     1. ...

   For ADR-NNN (proposed):
     1. ...

   Cross-cutting (recommend for general orientation):
     1. ...

   Suggested action: read <#1 of top thread> first; ~30 min commitment.
   ```

### Mode 2: Scaffold from arxiv ID

1. Take arxiv ID from user (e.g., "scaffold 2504.16828").
2. Fetch https://arxiv.org/abs/<id> (sandbox-disable required for HTTPS). Parse citation_title / citation_author / citation_date / abstract blockquote.
3. Match peer schema (existing `~/lab/papers/*.md` for the same domain). Tags: ask user for domain if not obvious from title.
4. Write to `~/lab/papers/<arxiv_id>-<slug>.md` (≤90 chars). Status: queued.
5. Report path + suggested domain tag.

### Mode 3: Route status

1. Take user input: "mark <arxiv_id> reading/done/skipped."
2. Find the file via glob: `~/lab/papers/<arxiv_id>-*.md`.
3. Edit frontmatter `status:` field + bump `last_updated` to today.
4. Confirm in chat.

## Artifacts

- (Mode 1) Triage list in chat. No files written.
- (Mode 2) New `~/lab/papers/<arxiv_id>-<slug>.md`.
- (Mode 3) Updated `status:` field in an existing paper.

## Conventions

- Per `apps/papers/README.md`: paperq schema is title / arxiv / status / tags / created / last_updated / authors / published. STATUSES = (queued, reading, done, skipped).
- Per the 2026-06-19 paper-pull: existing tags are `[paper, <domain-slug>]`. Don't invent new domain tags without consulting the user.
- HALLUCINATION GATE on scaffold: if arxiv abs page doesn't return a valid entry, DROP and report.
- Paper notes are not git-tracked (`~/lab/papers/` is outside the lab repo). Don't try to commit them.

## Handoff

- Report in chat.
- If multiple active threads compete, ask the user which to prioritize (mode 1 surface; user picks).
- If scaffold mode hits a 404 / 429 / rate limit, surface and offer to retry later.
- If a routing change has cascading implications (e.g., marking a paper "done" that the user hasn't actually read — caught by a re-read of the daily log), surface and ask.
