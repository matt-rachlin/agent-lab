---
name: brief
description: Run the lab-session-start agent. Reads charter / latest roadmap / today's daily log / CHANGELOG / crew / pueue / m doctor / EXP-030b drive status. Emits an 8-line "state now / what's blocked / what's queued" summary.
---

Invoke the `lab-session-start` agent (via the Agent tool with subagent_type=lab-session-start) to produce a session-start brief. Pass through whatever scope-narrowing context the user added after `/brief` (e.g. `/brief sweeps only`) as the agent's prompt; otherwise dispatch with the default brief.
