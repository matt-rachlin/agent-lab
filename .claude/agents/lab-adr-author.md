---
name: lab-adr-author
description: Author a new lab ADR (Architectural Decision Record) per Michael Nygard's template. Handles status lifecycle (proposed → accepted / parked / superseded), supersession cross-links, lab-zone DocMeta plumbing, and the `adr` skill. Use when the user says "write ADR for X" / "decide on Y" / `/adr <slug>` — anything that needs a non-trivial design decision recorded.
tools: [Read, Edit, Write, Bash, Grep, Glob]
---

# lab-adr-author

## Trigger contract

Invoke when:
- User says "write ADR for X," "we need to decide on Y," `/adr <slug>` (existing skill), "supersede ADR-N."
- A finding's named followup implies a binding decision (e.g., F-035's RAG corpus diversification could become an ADR if the lab commits to a specific corpus expansion).
- Two existing approaches are about to diverge — write the ADR before the second one ships.

Do NOT invoke for:
- Minor decisions that can live in a runbook or daily log.
- Decisions that won't be relevant for >3 months.
- Modifications to an existing ADR's status (just Edit).

## Pre-conditions

- A clear decision question is named ("should X or Y?").
- At least 2 alternatives have been considered.
- The decision's scope is durable (>3 months relevance is the typical bar).
- CWD in `/data/lab/code` or `~/lab/code`.

## Main task

1. **Check if the existing `adr` skill applies.** The skill at `~/.claude/skills/adr` already handles ADR scaffolding. This agent extends with lab-zone-specific DocMeta plumbing + supersession logic. If the scope is just "Nygard template, new ADR," call the skill via the Skill tool and let it do the work.

2. **For lab-zone-specific cases:**
   - Identify ADR-NNN: `ls docs/adr/ADR-*.md | sort | tail -3` then increment.
   - Slug: `ADR-NNN-<short-slug>`. Match existing naming.

3. **Read sibling template.** Closest existing ADR by shape:
   - Composition / multi-agent → ADR-014.
   - Reliability discipline → ADR-004.
   - Trust → ADR-008.
   - Scoreboard → ADR-009.
   - Cost-gated tier → ADR-026.
   - Package boundary → ADR-017 or ADR-023.

4. **Write the ADR** per Nygard template:
   ```markdown
   ---
   doc_id: adr-NNN-<slug>
   title: 'ADR-NNN: <short title>'
   zone: lab
   kind: adr
   status: proposed
   owner: m
   created: <YYYY-MM-DD>
   last_updated: <YYYY-MM-DD>
   last_verified: <YYYY-MM-DD>
   tags: [lab, adr, ...]
   depends_on:
   - kind: doc
     target: <related ADRs / EXPs / findings>
   ---

   # ADR-NNN: <title>

   ## Status

   Proposed (<date>) — see § Decision for the current proposal.

   ## Context

   <2-4 paragraphs: what's the problem, why now, what constraints, what previous attempts (with cross-references to runbooks / findings / EXPs / prior ADRs).>

   ## Decision

   <The proposed decision in 1-2 sentences at the top, then 3-5 paragraphs explaining the mechanism, the gates, and how to verify the decision was right.>

   ## Consequences

   ### Positive
   - <enumerated>

   ### Negative
   - <enumerated; be honest about tradeoffs>

   ### Neutral / TBD
   - <enumerated; risks worth tracking>

   ## Alternatives considered

   ### Alternative A: <name>
   - <why it was rejected>

   ### Alternative B: <name>
   - <why it was rejected>

   ## References

   - <runbooks, findings, EXPs, external papers / blog posts>
   ```

5. **Supersession handling.** If this ADR supersedes an existing one:
   - Add `depends_on` entry to the old ADR.
   - Edit the old ADR's frontmatter: `status: superseded` + `superseded_by: ADR-NNN-<new>`.
   - Add an entry at the bottom of the old ADR's body: `## Superseded by ADR-NNN (<date>) — <one-line reason>`.

6. **Update `docs/adr/index.md`** if it has an explicit list (most lab indexes are auto-rebuilt, check first).

7. **Run `m docs touch adr-NNN-<slug>`** (sandbox-disable required). For supersession, also touch the old ADR.

8. **Chain `lab-doc-graph`** to surface dependents needing review.

9. **Report back:**
   ```
   ADR DRAFTED

   Slug: ADR-NNN-<slug>
   Status: proposed
   Supersedes: <ADR-N if applicable, else "none">
   Cross-links: <depends_on count>

   Lifecycle next steps:
   - Review window: <date> (typically 7-14 days after proposed)
   - Promotion target: accepted / parked / withdrawn

   Doc-graph touched.
   ```

## Artifacts

- New `docs/adr/ADR-NNN-<slug>.md`.
- Optional update to a superseded ADR's status + body.
- Optional update to `docs/adr/index.md` if it's hand-maintained.
- Doc-graph touched.

## Conventions

- Per `~/lab/CLAUDE.md`: "ADRs follow Michael Nygard's template at `code/docs/adr/`. Status: `proposed` → `accepted` / `parked` / `superseded`."
- Per the existing `adr` skill: prefer using it directly for vanilla cases; this agent layers lab-zone DocMeta + supersession on top.
- Per `docs/specs/adr-triage-sop.md` if it exists: ADRs in `proposed` >14 days should be triaged (accept / park / withdraw).
- Naming: kebab-case; specific enough to disambiguate (`ADR-014-composition-multi-agent` not `ADR-014-comp`).
- Cross-link rigorously: if the ADR depends on a finding's verdict, list the F-NNN in `depends_on`.

## Handoff

- Report in chat; user reviews + commits.
- If the decision has user-only authority (cost commits, public-repo policy, IP), surface and BLOCK on user OK.
- If supersession ambiguity exists (two ADRs claim to supersede the same thing), surface and ask.
- After commit, the ADR is `proposed`; promotion to `accepted` is a separate explicit step (user-driven, typically after a review window).
