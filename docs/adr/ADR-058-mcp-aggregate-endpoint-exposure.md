---
doc_id: adr-058-mcp-aggregate-endpoint-exposure
title: 'ADR-058: aggregate MCP HTTP endpoint — read-only + fail-closed exposure invariant'
zone: lab
kind: adr
status: accepted
owner: m
created: '2026-07-08'
last_updated: '2026-07-08'
last_verified: '2026-07-08'
tags:
- lab
- adr
- security
- mcp
- invariant
- agent-runtime
- nygard
depends_on:
- kind: doc
  target: adr-013-action-authorization
- kind: doc
  target: adr-039-agent-containerization-invariant
- kind: doc
  target: adr-027-guardrail-layer-llama-guard
- kind: doc
  target: nemo-agent-toolkit
- kind: code
  target: packages/lab-platform/src/lab/platform/mcp.py
- kind: code
  target: tests/unit/platform/test_mcp.py
---

# ADR-058: aggregate MCP HTTP endpoint — read-only + fail-closed exposure invariant

Date: 2026-07-08
Status: accepted (invariant for the read-only + fail-closed default; containment
and auth are conditions on any deployment beyond loopback — see § Status)

## Context

The build-vs-adopt scan of NVIDIA's NeMo Agent Toolkit
([`nemo-agent-toolkit`](../runbooks/nemo-agent-toolkit.md)) found the lab already
speaks MCP on both sides for its *own* tools: every module under
`lab.agent.tools.*` is a `FastMCP` **stdio** server (one subprocess per tool),
and `lab.agent.tool_pool` is a long-lived stdio client that drives those
subprocesses **inside the per-cell gVisor sandbox** (ADR-039). Two deltas were
worth building lab-native (rather than dragging in nvidia-nat's ~170-dep
LangChain/OTel/milvus tree): (a) one **aggregate HTTP endpoint** re-exporting the
whole `TOOL_SERVERS` registry over streamable-http, and (b) an **external MCP
client** so lab bodies can consume third-party MCP tools. Both landed in
`lab.platform.mcp` (commit `3e848d9`).

The scan explicitly flagged the exposure risk (§4a "Risk"): the existing tools
run inside the per-cell sandbox over stdio under gVisor, so a `shell_exec` /
`fs_write` / `python_eval` call cannot reach the real host. **The aggregate HTTP
server does not have that property.** A tool re-registered on the aggregate
`FastMCP` server executes **in the server process itself** — there is no
per-cell container between the caller and the tool body. This is a genuinely new
exposure surface, distinct from every prior MCP path in the lab. An always-on
HTTP endpoint publishing the registry must never become an *un*-sandboxed path to
the mutating tools.

ADR-013 already gives the vocabulary to reason about this: each tool carries a
`side_effect` class (`read` / `external_read` / `write_local` / `irreversible`).
ADR-039 gives the containment model — agents are untrusted; trust starts at the
container boundary — and the template for phrasing a hard, forward-looking
invariant ("applies when you deploy"). This ADR pins the exposure rules for the
aggregate endpoint and the external client on top of both.

## Decision

**The aggregate MCP HTTP endpoint is read-only and fail-closed by default; any
exposure of a mutating tool, or any binding beyond loopback, is gated on
containment and auth.** Three invariants:

**1. Read-only + fail-closed by default (enforced today).** `build_aggregate_server`
exposes **only** tools whose ADR-013 `side_effect` is `read` or `external_read`.
The mutating tools — `fs_write` (`write_local`), `shell_exec` / `python_eval`
(`irreversible`) — are excluded unless the caller names them explicitly in
`allowlist=`. The classification is **fail-closed**: a tool absent from
`mcp.py`'s `TOOL_SIDE_EFFECTS` map is treated as mutating and never exposed
(`is_readonly_tool` returns `False`). A newly-added tool is therefore invisible to
the endpoint until it is deliberately classified. This mirrors ADR-013's
deny-by-default capability model at the endpoint boundary and is the property the
committed code + `tests/unit/platform/test_mcp.py` already guarantee — hence this
ADR is `accepted`, not `proposed`, for invariant #1.

**2. Mutating-tool exposure requires containment (condition on deployment).** Any
deployment that passes a non-empty `allowlist=` (i.e. serves a `write_local` /
`irreversible` tool) MUST run the server **inside the container network with the
web-operator egress fence** (the `--internal` network + `podman network connect`
pattern; ADR-052 / `feedback_services_default_egress_not_enforced`) — never on
the host directly. The honest caveat that makes containment matter even for the
default read-only set: `fs_read` / `fs_grep` / `kb_query` are classified `read`,
but run **in-process** they read the **server host's** filesystem, not a sandboxed
`/workspace`. Host-side serving of even the "read-only" set is therefore itself a
disclosure surface (the server host's files become listable/greppable to any
client that can reach the port). The rule: **do not run the aggregate server on
the host.** Serve it inside a container whose filesystem view is the intended,
minimal one, exactly as ADR-039 requires for any tool-exposed process.

**3. Auth before exposure beyond loopback (condition on deployment).** Today
`serve()` binds `127.0.0.1:9931` with no authentication — acceptable **only**
because it is loopback-scoped and there is no deployed service (the module is a
library callable + a `python -m` shim, not a running daemon). Before the endpoint
is bound to any non-loopback interface it MUST require a bearer token (checked at
the streamable-http transport, rejecting unauthenticated requests) and the bind
scope MUST be the container-internal network, not `0.0.0.0`. An unauthenticated
non-loopback bind is prohibited.

**External MCP client — tool results are untrusted input.** `ExternalMCPClient`
consumes tools from *third-party* MCP servers. The mirror risk of the server half:
a remote tool's **result** is attacker-influenced content that flows back into a
body's context — the prompt-injection-via-tool-result threat ADR-027's Context
names for the `ops` body. External-MCP tool results are therefore **untrusted
input**, subject to the same treatment as any tool result (guardrail
input/output classification when a write-side-effect body is in the loop per
ADR-027; never auto-trusted as instructions). The client already defaults every
adapted tool's `side_effect` to `external_read`, so consuming a third-party tool
inherits the network-egress posture, not a mutation grant.

**Verifying the decision was right:** invariant #1 holds iff (a) adding an
unclassified tool to `TOOL_SERVERS` does not expose it (the fail-closed test),
and (b) the mutating trio is absent from the default `select_exposed_tools()`
result. Invariants #2/#3 are checked at the point a deployment is authored — the
container spec (ADR-039) for a mutating-allowlist deployment must exist, and the
bind config must not be non-loopback without a token.

## Consequences

### Positive

- The new HTTP surface cannot silently become an un-sandboxed path to
  `shell_exec` / `fs_write` / `python_eval`: exclusion is the default and opt-in
  is by-name.
- Fail-closed classification means the safe failure mode is "tool not exposed,"
  not "tool exposed with unknown side effects" — a new tool never leaks in.
- Reuses ADR-013's side-effect ladder verbatim, so there is one authorization
  vocabulary across the runtime gate and the HTTP endpoint.
- The external client's `external_read` default keeps third-party tools inside
  the egress-bounded posture rather than granting them mutation implicitly.

### Negative

- `TOOL_SIDE_EFFECTS` in `mcp.py` is a second copy of the side-effect
  classification (the tool modules declare it only in prose). It must be kept in
  sync with ADR-013 and with `agent_runtime`'s `DEFAULT_ALLOWED`; drift would
  either over-expose or over-exclude. (Fail-closed makes the safe direction of
  drift "over-exclude.")
- Serving even the read-only set usefully requires containment work (invariant
  #2) that is not yet built — so the endpoint is not deployable beyond loopback
  today without that follow-up.

### Neutral / TBD

- The token mechanism (invariant #3) is unspecified beyond "bearer token at the
  transport"; the exact scheme is decided when the first non-loopback deployment
  is authored.
- Whether a mutating-allowlist deployment additionally routes through the ADR-013
  runtime gate (human-approve for `irreversible`) or relies solely on the
  container boundary is left to that deployment's spec; ADR-039's boundary is the
  floor, ADR-013's gate is the semantic layer on top.
- No aggregate server is deployed as a service yet; this is a forward-looking
  gate on the library that shipped in `3e848d9`.

## Alternatives considered

### Alternative A: expose the full registry, rely on the ADR-013 runtime gate

Rejected, for the same reason ADR-039 §C rejected "per-tool side_effect gates as
the only line of defense." The aggregate server re-registers each tool's bare
callable on a `FastMCP` app; it does **not** route through `run_agent`'s
authorization resolution. A `shell_exec` reachable over HTTP with no container is
arbitrary host code execution regardless of its declared class. Exclusion at the
endpoint (not a gate inside the exposed tool) is the correct boundary.

### Alternative B: allowlist-based path filtering inside the exposed tools

Rejected, mirroring ADR-039 §B. Lexical path checks inside `fs_write` /
`fs_read` are bypassable via symlinks and TOCTOU races, and an in-process
`python_eval` can patch its own enforcement. The answer is to not expose the tool
(fail-closed) and to contain the server (ADR-039), not to ask each tool to police
itself.

### Alternative C: adopt nvidia-nat's MCP server instead of building

Rejected in the build-vs-adopt scan (`nemo-agent-toolkit` §5): nvidia-nat's MCP
front end can't publish the lab's stdio tools without re-registering each as a
NAT function inside a LangChain-flavored workflow, and it drags ~170 transitive
deps for two features. It also would not give the lab control over the exposure
policy this ADR pins.

## References

- Implementation: `packages/lab-platform/src/lab/platform/mcp.py`
  (`TOOL_SIDE_EFFECTS`, `is_readonly_tool`, `select_exposed_tools`,
  `build_aggregate_server`, `serve`, `ExternalMCPClient`); commit `3e848d9`.
- Tests: `tests/unit/platform/test_mcp.py`.
- Runbook that flagged the risk: [`nemo-agent-toolkit`](../runbooks/nemo-agent-toolkit.md) §4a.
- [`ADR-013`](ADR-013-action-authorization.md) — side_effect classes + deny-by-default.
- [`ADR-039`](ADR-039-agent-containerization-invariant.md) — agents must be
  containerized; the "trust starts at the container boundary" model and the
  "applies when you deploy" framing this ADR follows.
- [`ADR-027`](ADR-027-guardrail-layer-llama-guard.md) — prompt-injection via tool
  results; the treatment external-MCP tool results inherit.
- Web-operator egress fence (ADR-052 slot; `feedback_services_default_egress_not_enforced`,
  `lab-web-egress` container) — the `--internal` network + `podman network connect`
  containment invariant #2 requires. Referenced by topic; the ADR-052 slot is not
  yet authored as a file.
- Package boundary rationale for `mcp.py` living in `lab-platform` (not
  `lab-agent`): ADR-017 / ADR-022.

## Status

`accepted` for **invariant #1** (read-only + fail-closed by default) — this is
enforced in the committed code and covered by tests, and is intentionally
non-negotiable: a future change that would expose an unclassified or mutating tool
by default MUST amend or supersede this ADR. **Invariants #2 (containment) and #3
(auth)** are accepted as **conditions on any deployment** beyond the current
loopback library callable — they gate work not yet built (containment wiring, the
token scheme), exactly as ADR-039 gates a tool-exposed process on a container spec
that must exist before dispatch. Until a deployment is authored, the endpoint
stays a loopback-only, read-only library entry point.
