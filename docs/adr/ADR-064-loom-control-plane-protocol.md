---
doc_id: adr-064-loom-control-plane-protocol
title: 'ADR-064: Loom control-plane & steering protocol — observe stream + command channel, gate-not-bypass'
zone: lab
kind: adr
status: accepted
owner: m
created: '2026-07-10'
last_updated: '2026-07-14'
tags: [lab, adr, loom, platform, control-plane, steering, claude-code, security, nygard]
depends_on:
- kind: doc
  target: loom-platform-design
- kind: doc
  target: adr-062-loom-event-sourced-backbone
- kind: doc
  target: adr-013-action-authorization
- kind: doc
  target: adr-058-mcp-aggregate-endpoint-exposure
---

# ADR-064: Loom control-plane & steering protocol

Status: accepted. Ratified 2026-07-14 — Slices 2-3 built 2026-07-10.

## Context

Two steering surfaces — the human TUI and a parallel Claude Code instance — must
observe and control-prompt a running orchestrator, alongside each other, without
either being able to bypass the lab's tool-permission gate. Research (2026-07-10)
found no 2026 standard does "external agent steers a running orchestrator alongside
a human"; the pieces (AG-UI observe vocabulary, MCP as a socket-in transport,
Redis/Valkey Streams, the labjobs control-channel precedent) must be composed.

## Decision

**Observe via a fan-out event stream; control via a single-consumer command channel
through a CQRS handler; both the TUI and Claude Code are indistinguishable clients
of the same protocol, privileged only in policy; and injected steering is untrusted
input to the authz gate, never a bypass of it.**

1. **Observe** — subscribers `XREAD BLOCK` the ADR-062 event fan-out
   (`loom:events:<run_id>`), replayable/backfillable. AG-UI-shaped event vocabulary.
2. **Control** — a single-consumer Valkey Stream `loom:commands` (the orchestrator
   is the sole reader → total ordering). Command envelope `{id, source
   (human|controller), kind (steer|interrupt|approve|query), priority, payload,
   ts}`. The command handler validates, applies policy, and appends the resulting
   ADR-062 fact event(s). Commands never write the log directly.
3. **Claude Code sockets in as an MCP client** — the control surface is exposed as
   an MCP server (Claude Code attaches via a transport it speaks natively; ADR-058
   read-only/fail-closed posture governs the observe side). mTLS-over-Tailscale
   (certs already on the box) is the fallback transport. Settled in Slice 3.
4. **Injection at tool-call boundaries.** Soft steer is delivered at the next
   tool-call boundary (the PreToolUse window) as tagged, attributed context; hard
   interrupt is a separate immediate path (`Worker.cancel()` / `JobTerminated`-style
   main-thread raise). Loom owns the drain-and-inject loop (the stock harness does
   not inject mid-step).
5. **Multi-controller arbitration.** Single-writer command log = total ordering;
   human `interrupt` outranks agent `steer`; concurrent steers are injected both,
   attributed, for the orchestrator to reconcile; an advisory TTL'd lock grants a
   controller exclusive multi-command sequences without wedging on crash.
6. **Auth — the load-bearing rule.** Observe-token and control-token are split.
   **Injected steering is untrusted input to the existing ADR-013 authz gate,
   which stays downstream of injection** — a steering message cannot auto-approve
   spend or a destructive tool. Whoever can inject prompts does NOT thereby inherit
   tool/spend authority. Command envelopes may be signed (EdDSA) so `loom:commands`
   doubles as a tamper-evident steering audit.

## Consequences

- The TUI and Claude Code share one protocol; adding a third controller later costs
  nothing (the two-channel design, not N point-to-point links).
- The orchestrator is decoupled from its controllers — it can't tell the human from
  Claude Code at the transport, which is the intended isolation.
- The authz-gate-not-bypass rule preserves every safety guarantee the lab hardened
  in 2026-07: a compromised or misaligned controller with injection power still
  faces the same per-action admission control for high-stakes actions.
- The command handler is a new trusted component; it is the only writer of
  command-derived fact events and must itself be audited (it inherits the ADR-062
  append path + the ADR-013 gate).

## Amendment 2026-07-14 — home + name (ADR-071)

Loom was absorbed into the lab repo: the substrate now lives at `lab.heddle.runs.*`
(`packages/lab-heddle`), the codename is retired (DB/channels/env/config renamed
`loom→heddle`), and the operator surfaces are Heddle's (spec-unified-lab-gui-2026-07-14).
This ADR's architecture is unchanged and remains accepted; see ADR-071 for the absorption
decision and rename map.
