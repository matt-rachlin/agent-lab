---
doc_id: adr-052-web-agent-egress-bridge-proxy
title: 'ADR-052: Web-agent egress via lab-side bridge proxy'
zone: lab
kind: adr
status: accepted
owner: m
created: '2026-07-04'
last_updated: '2026-07-04'
last_verified: '2026-07-04'
tags:
- lab
- adr
- security
- containerization
- agent-runtime
- network-egress
- web-automation
- nygard
depends_on:
- kind: doc
  target: adr-039-agent-containerization-invariant
- kind: doc
  target: adr-002-inference-routing
- kind: code
  target: packages/lab-platform/src/lab/platform/container_runner.py
- kind: code
  target: packages/lab-platform/src/lab/platform/container_spec.py
- kind: code
  target: conf/agents/research-assistant.yaml
---

# ADR-052: Web-agent egress via lab-side bridge proxy

Date: 2026-07-04
Status: accepted (2026-07-04) — see § Decision.

## Status

Accepted (2026-07-04). `lab-web-egress` is stood up on the bridge and
`conf/agents/web-operator.yaml` runs under runsc; the in-container P0
proof passes 5/5 — model reachable + tool-call via `lab-litellm`, direct
egress blocked, egress-via-proxy 200, unauthorized host 403. The egress
chokepoint is made binding by `lab-egress-internal` (see § Decision) —
verification showed `services_default` alone does NOT enforce egress-deny.

**Status-reality note (2026-07-14, doc-truth audit).** The implementation
the paragraph above describes is **unlanded on `main`**:
`conf/agents/web-operator.yaml` and the P0-proof work exist only on the
abandoned `feat/web-agent-stack` branch, which has diverged (370 behind /
14 ahead of `main` as measured 2026-07-14). The egress infrastructure on
`main` IS live (`lab-web-egress` + `lab-searxng` containers running,
`services/web-egress/`), but no agent spec on `main` consumes it. Status
is effectively **accepted-unlanded**. The historic decision record below
is unchanged.

## Context

We are building a Kimi-K2.6-driven **web-automation agent** — search,
scrape, browse, plus computer-use (Patchright/Chromium under control).
By construction this agent must reach the **open web** on **authorized**
targets: the whole point is open-ended browsing of sites the operator
has been authorized to automate, not a fixed closed set of hosts.

That requirement collides head-on with ADR-039, the containerization
invariant. Every lab agent container is **default-deny egress with a
hostname allowlist**: `container_runner.build_podman_cmd` puts a
default-deny container on the rootless bridge and only reaches
allowlisted names, either via podman-network DNS (`podman_network:
services_default`) or via `--add-host` of start-time-resolved IPs with
DNS pointed at a no-listener loopback (`--dns 127.0.0.1`). The runner's
own docstring is explicit that this is **"DNS-restricted, not
L3-firewalled"** — the container can only *name* what it was told about
at start time. That mechanism is exactly what makes open browsing
impossible from inside an ADR-039 container: you cannot pre-enumerate
the hosts an authorized browsing session will touch.

There are three ways out, and only one keeps the ADR-039 invariant
intact. We could enumerate every target host in the spec's
`allowed_hosts` (breaks on the first unlisted link), we could flip the
agent container to `network_default: allow` (hands the agent open L3
egress and deletes the chokepoint), or we could **route all of the
agent's web traffic through a lab-side proxy that lives on the bridge**
— the same shape ADR-002 already uses, where every model call is forced
through the LiteLLM/Ollama gateway rather than each client talking to
providers directly. The gateway there is the single place that knows
credentials, does spend tracking, and audits frontier calls. We want
that same "one lab-owned chokepoint on the bridge" property for web
egress.

Correction to an earlier recon claim: **SearXNG already runs** as
`lab-searxng` on the `services_default` bridge (container port 8080;
host-published on 127.0.0.1:8888). The web agent's search tool just
allowlists it. So the **only genuinely new bridge service is the egress
proxy** — search is already stood up.

## Decision

**Introduce a lab-side egress proxy service — proposed name
`lab-web-egress` — on the existing container bridge, and route ALL of
the web agent's outbound web traffic through it. The agent container
(`conf/agents/web-operator.yaml`) stays ADR-039 default-deny to the
internet and allowlists only bridge services; it gets no direct L3
route to the open web. The proxy is the single chokepoint that enforces
the authorized-domain allowlist, a global rate cap, and a per-host
audit log.**

`lab-web-egress` is a **forward HTTP `CONNECT` proxy**. For HTTPS it
*tunnels* — it does **not** MITM. This is load-bearing: the browser
keeps control of its own TLS handshake, so its JA4/TLS fingerprint
reaches the origin unmodified. The anti-bot layer the web agent has to
survive keys on that fingerprint; a TLS-terminating proxy would rewrite
it and burn the session. So the proxy sees the `CONNECT host:443` line
(enough to allowlist + audit the *host*) and then blindly relays
ciphertext. Plain HTTP is proxied normally. It shares the bridge with the existing
**`lab-searxng`** service, so search and egress sit in one bridge-side
web zone.

The agent's container spec joins **`lab-egress-internal`** — a podman
`internal: true` network with **no external route** — with
`network.default: deny`. It reaches only the lab services dual-homed
onto that network (`lab-web-egress`, `lab-litellm`, `lab-searxng`,
`lab-valkey`); it has no L3 path to the open web at all. The
Chromium/Patchright process is launched with
`--proxy-server=http://lab-web-egress:3128`, so every navigation, fetch,
and subresource leaves through the chokepoint. There is no code path by
which the agent process reaches an origin except through
`lab-web-egress`. That preserves ADR-039's core invariant — **the agent
process has no open L3 egress** — while still allowing open-ended
browsing, because the *proxy* (a lab-owned, non-agent process,
dual-homed onto `services_default`) is what holds the open route.

**Why an internal network and not `services_default` (verified
2026-07-04):** the lab's default `services_default` bridge is
`internal: False`. The ContainerSpec `network.default: deny` field is
**not** translated into any egress firewall on it — an agent joined to
`services_default` reached the open internet directly, bypassing the
proxy (this is what the P0 proof caught, and it applies to every
existing agent spec that makes the "no general internet egress" claim).
`lab-egress-internal` (created + populated by
`services/web-egress/egress-internal.sh`, which dual-homes the four lab
services onto it via non-disruptive `podman network connect`) is what
actually makes the chokepoint binding. A lab-wide fix to the ADR-039
egress model for all agent specs is a recommended follow-up, out of
scope here.

The proxy is where three policies live, in code, not in the model's
judgment:

1. **Authorized-domain allowlist.** The proxy rejects `CONNECT` /
   requests to any host not on the operator's authorization list. "Is
   this target authorized?" is answered at the proxy, so a
   prompt-injected or hallucinating model cannot reach an unauthorized
   site regardless of what it decides to do.
2. **Global rate cap.** One place to enforce total request/bandwidth
   limits across the whole session, independent of the agent's own
   pacing.
3. **Per-host audit log.** Every host the agent touched is logged at the
   chokepoint — the ground-truth record of where the agent went, for
   after-the-fact review.

This is also the natural **chaining point** for later stealth work:
`agent → lab-web-egress → residential/mobile upstream proxy → site`
plugs the residential/mobile provider into `lab-web-egress`'s upstream
without touching the agent container or its spec at all.

**How we verify the decision was right:** (a) the web agent completes an
authorized open-browse task end-to-end while its container spec still
shows `network.default: deny` with no origin hosts in `allowed_hosts`;
(b) a request to an *un*authorized host is refused at the proxy and
shows up as a deny in the audit log; (c) a TLS-fingerprinting probe site
reached *through* the tunnel reports the browser's own JA4, not a
proxy-rewritten one (confirming no MITM); (d) the rate cap trips under a
synthetic burst.

## Consequences

### Positive

- **ADR-039 invariant preserved.** The agent process keeps zero open L3
  egress; the only route to the web is held by a separate lab-owned
  process. No relaxation of the containerization invariant is needed, so
  this ADR extends ADR-039 rather than superseding it.
- **Single chokepoint for allowlist + rate + audit.** Authorization is
  enforced in code at one lab-owned point, not delegated to the model.
- **Clean residential-proxy chaining point.** Stealth upstreams plug
  into `lab-web-egress` later with no change to the agent container.
- **Search + egress co-located.** `lab-web-egress` joins the existing
  `lab-searxng` on the bridge as one bridge-side web zone.
- **Mirrors an established lab pattern.** Same "force all traffic through
  a lab-owned bridge gateway" shape as ADR-002's LiteLLM/Ollama gateway,
  so ops intuition transfers.

### Negative

- **New SPOF.** `lab-web-egress` on the critical path of every web
  action; if it's down the agent is fully blind. Needs health checks and
  a restart policy.
- **Must correctly handle `CONNECT` for HTTPS and DNS.** The proxy has
  to tunnel HTTPS via `CONNECT` and resolve/relay DNS for the agent
  (which itself has no resolver for internet names). Getting the DNS
  path wrong silently breaks browsing.
- **Browser must be configured to use the proxy.** Chromium/Patchright
  needs `--proxy-server` wired correctly, and care taken that no traffic
  (WebRTC, captive-portal probes, OS-level fetches) leaks around it.
- **Must NOT MITM TLS.** A terminating proxy would rewrite the JA4/TLS
  fingerprint and defeat the stealth posture the web agent depends on.
  The tunnel-only constraint is a hard requirement, not a preference.

### Neutral / TBD

- **Agent↔proxy auth on the bridge.** Do we require the agent to
  authenticate to `lab-web-egress` (proxy credential, mTLS on the
  bridge), or is bridge-membership + the allowlist sufficient? Decide
  before `accepted`.
- **Proxy software choice.** `tinyproxy` / `squid` (allowlist-capable
  forward proxies) vs. a small custom Python `CONNECT` proxy that emits
  labjobs/audit events natively. Custom buys tighter audit integration;
  off-the-shelf buys maturity.
- **Where the audit log lands.** Postgres (queryable, joins the
  frontier-audit pattern) vs. append-only JSONL. Track alongside the
  ADR-002 frontier-audit precedent.
- **Interaction with the future "Full" anti-bot tier** — residential
  proxies + CAPTCHA solving — gets its own ADR/amendment when wired.

## Alternatives considered

### Alternative A: Enumerated host allowlist in the agent spec

Put every target host in `web-operator.yaml`'s `network.allowed_hosts`
and stay on the ADR-039 default-deny path (`--add-host` of resolved IPs,
`--dns 127.0.0.1`).

- Rejected. This only works for a **known closed set** of target hosts.
  Open-ended authorized browsing follows links to hosts not known at
  dispatch time; each new target would need a spec edit + redispatch,
  and start-time IP resolution breaks on CDN/round-robin hosts anyway.
  It also puts the authorization decision in a static file per run
  rather than in one live-editable chokepoint, and provides no rate cap
  or per-host audit.

### Alternative B: `network.default: allow` on the agent container

Flip the web-operator spec to `network.default: allow` so the container
has a general egress route.

- Rejected. ADR-039's egress control is **DNS-restricted, not
  L3-firewalled** — so `allow` gives the agent process genuinely open L3
  egress to the whole internet. That directly weakens the ADR-039
  invariant (the agent process is supposed to hold no open route), and
  it deletes the single point where the allowlist, rate cap, and audit
  can be enforced. There would be nothing between a prompt-injected model
  and any host it decides to reach.

## References

- ADR-039 — [`ADR-039-agent-containerization-invariant.md`](ADR-039-agent-containerization-invariant.md)
  (the invariant this ADR extends; the "DNS-restricted, not L3-firewalled" egress model).
- ADR-002 — [`ADR-002-inference-routing.md`](ADR-002-inference-routing.md)
  (local-daemon-as-gateway precedent: all traffic forced through one lab-owned bridge gateway).
- `packages/lab-platform/src/lab/platform/container_runner.py` —
  `build_podman_cmd` / `_resolve_hosts`: the `network_default`
  `deny`/`allow`, `allowed_hosts`, and `podman_network:
  services_default` bridge mechanism.
- `packages/lab-platform/src/lab/platform/container_spec.py` —
  `ContainerSpec` fields (`network_default`, `allowed_hosts`,
  `podman_network`).
- `conf/agents/research-assistant.yaml` — the sibling spec to clone for
  `conf/agents/web-operator.yaml` (bridge join + service-name
  allowlist).

## Follow-ups

- Stand up `lab-web-egress` (forward `CONNECT` proxy) on
  `services_default`. (`lab-searxng` already runs there.)
- Write `conf/agents/web-operator.yaml` (default-deny; allowlist
  `lab-web-egress`, `lab-litellm`, `lab-valkey`, `lab-searxng`).
- Decide agent↔proxy auth, proxy software, and audit-log sink before
  promotion to `accepted`.
- Later ADR/amendment when residential/mobile proxies + CAPTCHA solving
  (the "Full" anti-bot tier) are wired through `lab-web-egress`'s
  upstream.
