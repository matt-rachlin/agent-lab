---
doc_id: roadmap-openclaw-parity-reach
title: 'Roadmap — OpenClaw parity (reach) × Heddle assurance (edge)'
zone: lab
kind: guide
status: active
owner: m
created: '2026-07-21'
last_updated: '2026-07-21'
tags: [lab, roadmap, heddle, reach, channels, assurance, openclaw, agent-system-bundle]
---

# Roadmap — match OpenClaw on reach, differentiate on assurance

_Created 2026-07-21 from a capability-map comparison of **OpenClaw** (the 346k★ MIT
self-hosted personal-AI gateway) against the lab / Heddle platform. This roadmap names
the build surface that (a) closes the **reach** gap OpenClaw has and we don't, and (b)
compounds the **assurance** edge we have and OpenClaw structurally can't._

## 0. The strategic frame (read this before picking anything up)

OpenClaw wins on **reach**: it gets an agent into your life — every chat app, every
personal-life tool, always-on. It has **nothing** on **assurance**: no evaluation
certificate, no trust ladder, no live steering, no policy proof, no representation-level
introspection. The lab is the mirror image: a deep assurance spine (Trust Spine, control
plane, containerization invariant, interp) with **no reach** — today the only invocable
bodies are foreground CLIs.

So the play is **not** "clone OpenClaw." It is:

> Build the reach layer so our *certifiable* agents can be deployed into real life, then
> let assurance be the thing OpenClaw can never bolt on. The moat is the **fusion**: the
> only personal agent that reaches into your life **and proves it is safe to.**

### Honest sequencing — this roadmap is gated, not a build-everything list

Two constraints from our own record must govern the order, or this becomes exactly the
"apparatus as overhead" trap:

1. **We have zero deployed agents and 0/96 on SWE-bench-Verified**
   (`roadmap-deployable-agent-campaign.md`). Reach on top of an agent that can't do real
   work is a louder way to ship nothing.
2. **DEP-07 froze new governance/ADR surface until one agent is actually deployed.** The
   charter (2026-07-16) carves out exactly one exception above that freeze: the
   **Agent-System Bundle**, named "the highest-leverage gap" (§6.1). This roadmap honors
   both: the *only* new foundational contract we open now is the ASB, and it is chosen
   precisely because it also unblocks the deployable-agent campaign's serving milestone
   (DEP-01).

Therefore the reach track (§1) is **staged behind** a reachable, certified agent. Most of
it is deliberately marked `LATER`. The near-term build is the ASB (§3) plus the thinnest
reach slice that turns the deployable-agent endpoint into something you can actually talk
to (§1 items 1–3, `NOW`).

### Legend

- **[MATCH]** — parity with an OpenClaw capability we lack.
- **[EDGE]** — our differentiation; OpenClaw structurally can't match it.
- **[FUSION]** — reach × assurance; only we can build it.
- Maturity tags mirror the charter: **EXISTS** (shipped/partial today), **NEW** (greenfield).
- Stage: **NOW** (this batch / next few), **NEXT** (once one agent is deployed),
  **LATER** (breadth phase, post-wedge).

---

## 1. REACH track — the front door (mostly [MATCH], mostly NEW)

This is the dimension OpenClaw owns and we have almost nothing in. It is genuinely new
surface, so it is gated behind a deployable agent — but the first thin slice is `NOW`
because DEP-01 already calls for "one serving endpoint," and a channel is just that
endpoint with a chat transport.

### 1a. Channel & ingress
1. **Gateway core** — one `kind="service"` process brokering channel messages ↔ Bundle-backed agent runs. `NOW` · [MATCH] NEW · _this IS the DEP-01 endpoint, generalized._
2. **Channel SDK** — a one-file `Channel` adapter interface (ingress normalizer + outbound formatter + presence). `NOW` · [MATCH] NEW.
3. **First channel: Telegram** — cheapest transport, bot API, no infra. `NOW` · [MATCH] NEW.
4. Signal adapter (signal-cli). `LATER` · [MATCH] NEW.
5. Slack adapter (Socket Mode — crew already speaks this shape). `NEXT` · [MATCH] NEW.
6. Discord adapter (bot + slash commands). `LATER` · [MATCH] NEW.
7. WhatsApp adapter (whatsmeow / Business API). `LATER` · [MATCH] NEW.
8. iMessage adapter (BlueBubbles bridge on a Mac node). `LATER` · [MATCH] NEW.
9. Matrix adapter (federated, self-host-native). `LATER` · [MATCH] NEW.
10. Teams / Google Chat (the "work" surface). `LATER` · [MATCH] NEW.
11. Email-as-channel (IMAP/SMTP round-trip). `LATER` · [MATCH] NEW.
12. SMS/voice channel (Twilio; voice-out via `gpuw say`). `LATER` · [MATCH] EXISTS-adjacent.
13. Web chat widget (embeddable). `LATER` · [MATCH] NEW.
14. Rich-attachment ingestion → `lab-vision` OCR + STT. `NEXT` · [MATCH] EXISTS.

### 1b. Real-world tool & action integrations
15. Calendar tool (Google/CalDAV). `NEXT` · [MATCH] NEW.
16. Email actions tool (draft/send/triage, approval-gated). `NEXT` · [MATCH] NEW.
17. Browser-use tool (Playwright, containerized per ADR-039). `NEXT` · [MATCH] NEW.
18. Personal-files tool (scoped, not just repo code). `NEXT` · [MATCH] EXISTS-adjacent.
19. GitHub/GitLab tool (issues, PRs, CI). `NEXT` · [MATCH] EXISTS-adjacent.
20. Smart-home tool (Home Assistant API). `LATER` · [MATCH] NEW.
21. Task/notes tool (Obsidian — we are already a vault). `LATER` · [MATCH] NEW.
22. Shopping/finance tools (read-first, hard spend caps + approval). `LATER` · [MATCH] NEW.
23. **Tool capability manifest** — every tool declares scopes, side-effects, **reversibility**, cost. `NOW` · [EDGE] NEW · _feeds the policy engine; OpenClaw has no reversibility concept._

### 1c. Always-on autonomy & triggers
24. Scheduled-agent runner (productize `ScheduleWakeup`/routines for deployed Bundles). `NEXT` · [MATCH] EXISTS.
25. Webhook ingress (GitHub events, Stripe, IFTTT-style). `NEXT` · [MATCH] NEW.
26. Event/watcher triggers (file changed, mail arrived, price dropped). `LATER` · [MATCH] NEW.
27. Proactive/initiative engine (agent decides *when* to reach out). `LATER` · [MATCH] NEW.
28. Escalation ladder (agent → human on low confidence / irreversible action). `NEXT` · [FUSION] EXISTS (approval broker).

### 1d. Onboarding, packaging, ecosystem
29. One-command installer + guided setup wizard. `LATER` · [MATCH] NEW.
30. Declarative agent+channel+tool bundle config (this is the ASB, §3). `NOW` · [FUSION] NEW.
31. **Skill/plugin marketplace** — installable capability packs (we have skills; make them shareable + eval-gated). `LATER` · [FUSION] EXISTS-adjacent.
32. Template gallery ("personal assistant", "research agent", "on-call bot"). `LATER` · [MATCH] NEW.
33. Secrets onboarding UX (friendly wrapper over `cs`). `LATER` · [MATCH] EXISTS.

---

## 2. ASSURANCE track — the moat (mostly [EDGE], mostly EXISTS)

Honest note: **most of our differentiation already exists** as SHIPPED/PARTIAL. The work
here is less "build" and more "point the existing spine at deployed agents instead of only
at experiments," plus finishing the soft/stub edges the charter flags.

### 2a. Trust, evaluation & assurance
34. **Pre-deployment report card** — run any Bundle through `lab-eval` suites before it may touch real actions. `NOW-ish` · [EDGE] EXISTS (Trust Spine) · _the ASB certificate field is the hook._
35. Wire a verifier stage for a software body (DEP-06 — test-execution grading). `NOW` · [EDGE] EXISTS-adjacent · _shared with the deployable campaign._
36. Continuous online eval (shadow-grade a % of live actions). `NEXT` · [EDGE] EXISTS (canary/shadow).
37. Per-tool competence scores (trusted for calendar, not for email-send). `NEXT` · [EDGE] NEW.
38. Trust ladder for **deployed** Bundles (ADR-008 applied to prod, not just findings). `NEXT` · [EDGE] EXISTS.
39. Regression + canary rollout for prompt/model changes. `NEXT` · [EDGE] EXISTS (`canary/`).
40. Confidence calibration (stated vs measured accuracy). `LATER` · [EDGE] NEW.
41. Contamination/overfit checks on task suites (2026-06-17 probe). `NEXT` · [EDGE] EXISTS.
42. **"Deployable" gate per agent** (ADR-009 scoreboard → literal ship/no-ship). `NEXT` · [EDGE] EXISTS.

### 2b. Observability, tracing & control plane
43. **Live steering for deployed agents** — Heddle pause/inject/set-model/kill-subtree on *personal* agents, not just EXPs (ADR-064; `heddle-control` MCP already exists). `NEXT` · [EDGE] EXISTS.
44. Full-fidelity trace per interaction (ExpRun-style trace for real life). `NEXT` · [EDGE] EXISTS.
45. **Human-in-the-loop approval broker for real-world actions** — wire the existing broker to "send this email? spend this money?" `NEXT` · [FUSION] EXISTS.
46. "What did my agent do while I slept" audit feed — inspectable timeline. `NEXT` · [FUSION] EXISTS-adjacent.
47. Cost/token/latency dashboards per agent/channel/user. `NEXT` · [EDGE] EXISTS (labjobs/MLflow).
48. Anomaly alerting (loop, cost spike, unusual tool use). `LATER` · [EDGE] NEW.
49. Replay + time-travel debugging of any live session. `NEXT` · [EDGE] EXISTS (event store + replay bundle).

### 2c. Safety, policy & governance
50. **Declarative policy engine for real-world actions** — extend `check_policy` from steer-commands to spend/domain/time-window rules. `NEXT` · [EDGE] EXISTS-adjacent (ADR-064 policy gate, ADR-068 governance).
51. Per-tool auth scopes + capability tokens. `NEXT` · [EDGE] NEW.
52. Spend/rate/blast-radius caps at the tool layer (ADR-026 authority). `NEXT` · [EDGE] EXISTS.
53. **Mandatory containerization for real-world agents** (ADR-039 — the security story OpenClaw's "give the AI your files" lacks). `EXISTS` · [EDGE] INVARIANT.
54. Egress allowlist per agent (services_default does NOT enforce this by default — known gap). `NEXT` · [EDGE] PARTIAL.
55. Prompt-injection defense on untrusted channel input (test with garak). `NEXT` · [EDGE] NEW · _#1 risk once channels are live._
56. PII detection + redaction on ingress/egress. `LATER` · [EDGE] NEW.
57. Fleet kill switch / dead-man's-switch. `NEXT` · [EDGE] EXISTS-adjacent.

### 2d. Interpretability & introspection — nobody else has this
58. "Why did my agent do that?" via activation-level interp (`lab-interp`). `LATER` · [EDGE] EXISTS · _literally impossible for OpenClaw._
59. Deception/sandbagging probes on deployed agents. `LATER` · [EDGE] EXISTS.
60. Representation-level behavioral-drift detection. `LATER` · [EDGE] NEW.
61. Steering-vector controls ("be more cautious with money"). `LATER` · [EDGE] EXISTS-adjacent.

### 2e. Model & serving stack
62. Model-agnostic router with local-first + cloud fallback (ADR-018 four-engine plane — productize). `EXISTS` · [EDGE] SHIPPED.
63. Cost/latency/quality-aware model selection per task. `NEXT` · [EDGE] PARTIAL.
64. Fine-tune-your-own-assistant pipeline (LoRA on the user's own data). `LATER` · [EDGE] EXISTS-adjacent · _OpenClaw can't._
65. GPU coordination + thermal guard for always-on local serving. `EXISTS` · [EDGE] SHIPPED.

---

## 3. FOUNDATION — the Agent-System Bundle (the one new contract we open now)

Everything above hangs off one object: a versioned, content-addressed manifest that binds
**body + tools/grants + model/route policy + optional KB + evaluation certificate +
container digest + rollback/expiry** into a single identity that survives every lifecycle
stage. The charter names it the **#1 highest-leverage gap** (§6.1, PLANNED). Design in
**ADR-079**.

Why it is the right first build (and the DEP-07 freeze exception):
- It is a **contract**, not premature breadth — it makes both reach and assurance
  addressable, and it is what a serving endpoint should serve (DEP-01).
- It closes the charter's deploy gap #3: a run records the **ASB digest** it executed, so
  "deployed digest == certified digest" becomes checkable (the replay bundle `heddle-bundle/1`
  is the post-run evidence; the ASB is the pre-run identity — distinct objects, linked by digest).

**FUSION products this unlocks (the actual wedge):**
- **"Trustworthy personal agent"** — OpenClaw reach + report card + audit feed + approval broker.
- **Assured autonomy tiers** — a Bundle earns more autonomy as it accumulates verified-good actions.
- **Deploy-from-experiment** — an agent validated in an EXP graduates straight to a channel bundle, trace and all.
- **Agent-System Bundle as the shipped unit** — OpenClaw ships a gateway; we ship a *governed* agent.

---

## 4. The first batch (NOW)

Chosen for maximum leverage × lowest regret × reuse of what exists, and for lying on the
honest critical path (not premature breadth):

1. **ADR-079 — Agent-System Bundle** — specify the `agent-system-bundle/1` manifest contract.
2. **ASB core** — the pydantic manifest + content-addressed digest + validation + tests in `lab-heddle` (distinct from `heddle.runs.bundle`, the replay bundle).
3. **`lab heddle bundle` CLI** — build/validate/show/digest a Bundle from a declarative file.
4. **Tool capability manifest** (item 23) — the reversibility/scope/cost metadata the policy engine will need, defined now because the ASB references it.
5. Then the thinnest reach slice — **gateway core + Channel SDK + Telegram** (items 1–3) — turning DEP-01's "one endpoint" into "one agent you can talk to," backed by an ASB.

Batch 1 gives a **declarable, content-addressed, validatable Agent-System Bundle** — the
identity every later reach and assurance item attaches to. Reach breadth (more channels,
personal-life tools) stays `LATER`, behind a deployed agent that does real work.

## 5. Cross-references
- Charter (`docs/charter.md`) — Agent-System Bundle §3/§6.1; lifecycle stages; deployable bar §5.
- `docs/roadmap-deployable-agent-campaign.md` — DEP-01..07; this roadmap's §1 is gated behind it.
- ADR-071 (Heddle), ADR-064 (control-plane protocol), ADR-068 (governance), ADR-039
  (containerization), ADR-009 (scoreboard), ADR-008 (trust), ADR-018 (inference plane),
  ADR-026 (tier/spend authority), ADR-077 (labjobs).
- `heddle-bundle/1` replay bundle: `packages/lab-heddle/src/lab/heddle/runs/bundle.py` (the
  post-run evidence object the ASB links to by digest — **not** the ASB itself).
