---
doc_id: adr-079-agent-system-bundle
title: 'ADR-079: Agent-System Bundle — the canonical deployable manifest'
zone: lab
kind: adr
status: accepted
owner: m
created: '2026-07-21'
last_updated: '2026-07-23'
tags: [lab, adr, heddle, agent-system-bundle, manifest, content-address, deploy, certify, nygard]
depends_on:
- kind: doc
  target: lab-charter
- kind: doc
  target: adr-071-heddle-absorbs-loom
- kind: doc
  target: adr-039-agent-containerization-invariant
- kind: doc
  target: adr-009-scoreboard-objective
- kind: doc
  target: adr-077-labjobs-v2
---

# ADR-079: Agent-System Bundle — the canonical deployable manifest

Status: accepted (2026-07-23)

Accepted 2026-07-23: the ADR carries no readout gate — it defines the
`agent-system-bundle/1` contract. That contract is implemented, tested, and wired
into the serving path: `lab.heddle.bundle.{manifest,registry,_pg_store,certify,
capabilities,serve,report_card}` (content-addressed digest + digest-keyed lifecycle
registry), with `serve.py` threading `asb_digest` into `RunStarted` for a real coder
body (the R4 path). Acceptance records shipped reality.

## Context

The charter (§3, §6.1) names the **Agent-System Bundle (ASB)** as Heddle's canonical
lifecycle unit and "the highest-leverage gap" — PLANNED today. It is defined as a
versioned, content-addressed manifest binding one inspectable system identity to: the
executable body; its tools and grants; its model and route policy; an optional
body-scoped knowledge base; its evaluation certificate; its container digest; and its
rollback/expiry policy. A composed Bundle also identifies its constituent Bundles.

Three facts make specifying it now correct despite DEP-07's freeze on new
governance/ADR surface:

1. The charter explicitly elevates the ASB **above** the freeze as the one foundational
   contract worth opening.
2. The deployable-agent campaign's DEP-01 ("one serving endpoint") needs a thing to
   serve; the ASB is that thing's identity. Specifying it is on the campaign's critical
   path, not orthogonal breadth.
3. It is the attachment point for both directions of `roadmap-openclaw-parity-reach`:
   reach (channels, tools) and assurance (certificate, policy, steering) both reference a
   Bundle.

### What already exists, and what it is not

`packages/lab-heddle/src/lab/heddle/runs/bundle.py` defines **`heddle-bundle/1`** — a
*replay bundle*: a run's event log + artifact blobs + provenance manifest, exported for
audit/portability. This is **post-execution evidence of what a run did**. It is a
different object from the ASB, which is the **pre-execution identity of the deployable
system that produces runs**. Conflating them is the main naming hazard this ADR must
prevent. The two are linked by digest (see Decision §6).

ADR-071's `heddle-bundle/1` and ADR-065's versioned pipeline specifications are seeds of
the *evidence* and *composition* sides respectively; neither is the ASB manifest contract.

## Decision

Define **`agent-system-bundle/1`**: an immutable, content-addressed manifest, with a
separate mutable lifecycle-state registry keyed by the manifest digest.

### 1. The manifest is immutable and content-addressed

The ASB manifest is a frozen document. Its **identity is the sha256 of its canonical JSON**
(RFC-8785-style: sorted keys, no insignificant whitespace) computed over every field
*except* the `digest` field itself. Two byte-different manifests are two Bundles; the same
logical system re-declared identically is the same Bundle. This is the same
content-addressing discipline the replay bundle already applies to artifact blobs.

### 2. Lifecycle state lives OUTSIDE the manifest

A Bundle moves through the charter's stages (conceive → develop → compose → certify →
deploy → work-with). That state is **mutable** and therefore must not live in the
content-addressed manifest — otherwise certifying or deploying a Bundle would change its
digest and break the identity. Lifecycle state (certified? deployed? retired?) lives in a
**registry keyed by digest**. The manifest carries only the *inputs and bindings*; the
registry carries the *earned states*. (Implementation of the registry is follow-on work;
this ADR fixes the manifest contract and the digest rule.)

### 3. Manifest fields (`agent-system-bundle/1`)

Required:
- `schema`: `"agent-system-bundle/1"`.
- `name`, `version` (integer, monotonic per name), `created_at` (UTC).
- `body`: `{name, version|null}` — references a registered body (best-effort version
  resolution, exactly as the replay bundle resolves agent versions).
- `model`: `{default, routes[], privacy_class}` — the route policy (ADR-018/ADR-026):
  which model answers by default, which sub-calls may run where, and the privacy class
  that may leave the box.
- `container`: `{spec, image_digest|null}` — the ADR-039 container spec path and, once
  built, the image digest. **Validation ties to ADR-039**: if the body exposes a tool
  surface, `container.spec` must be present and the file must exist.
- `rollback`: `{previous_digest|null}` — the Bundle this one supersedes.
- `expiry`: `{expires_at|null, recertify_after|null}`.
- `digest`: the content address (computed; validated on load).

Optional:
- `tools`: list of `{name, scopes[], reversibility, cost_class}` — references the **tool
  capability manifest** (a sibling deliverable). `reversibility ∈ {reversible,
  compensable, irreversible}` is load-bearing for the policy engine — OpenClaw has no such
  concept.
- `knowledge_base`: `{name, digest|null, build_recipe|null}` — the body-scoped KB
  (charter: PLANNED). Nullable now; the field exists so the contract is stable when KBs land.
- `certificate`: `{scoreboard_row, trust_level, eval_suite, mlflow_run|null, verdict}` —
  references ADR-009 scoreboard + ADR-008 trust. Absence ⇒ uncertified (allowed to
  declare/develop, **not** allowed to deploy).
- `composition`: `{members[]: bundle_digest, topology}` — for a composed Bundle.

### 4. Validation rules

- Digest recomputation must equal the stored `digest` (tamper-evidence, same gate class as
  the replay bundle's `events_sha256`).
- ADR-039 tie: tool surface ⇒ container spec present and existing on disk.
- `deployable` predicate (charter §5) is **not** grantable by the manifest alone: it
  additionally requires a verified `certificate` **and** the real-drive finding link. The
  manifest can *carry* the certificate reference; it cannot *assert* deployability. The
  registry (not the manifest) records the deploy authorization.
- A composed Bundle's `members` must be resolvable digests.

### 5. Naming discipline (prevent the conflation)

- `lab.heddle.bundle` (new) = the **Agent-System Bundle** — the deployable identity.
- `lab.heddle.runs.bundle` (existing) = the **replay bundle** — post-run evidence.
- Docstrings on both cross-reference each other and this ADR.

### 6. The digest link — closing charter deploy-gap #3

Charter §6.3: nothing yet proves the deployed digest equals the certified digest. This ADR
makes that checkable: a run records the **`asb_digest`** it executed under (added to run
provenance as follow-on work), and the replay bundle's manifest surfaces it. Certification
records a verdict against a digest; deployment authorizes a digest; a run reports its
digest. Equality across the three is then a query, not a hope.

## Options considered

- **A — Extend `heddle-bundle/1` to carry pre-run bindings.** Rejected: overloads an
  evidence object with identity concerns; a replay bundle is inherently post-run and
  per-run, while an ASB is pre-run and reused across many runs.
- **B — Put lifecycle state in the manifest.** Rejected: certifying/deploying would mutate
  the digest, destroying content-addressed identity (§2).
- **C — Manifest immutable + digest identity + external state registry.** **Chosen.**
- **D — Defer entirely until an agent is deployed (strict DEP-07).** Rejected: the charter
  elevates the ASB above the freeze, and DEP-01 needs an identity to serve.

## Consequences

**Positive**
- One stable identity survives conceive→develop→compose→certify→deploy→work-with.
- Both reach and assurance roadmaps get a concrete attachment point.
- Deploy-gap #3 becomes checkable via the digest link.
- Content-addressing reuses a discipline already proven in the replay bundle.

**Negative / costs**
- New surface during the DEP-07 freeze (accepted, charter-sanctioned, scoped to this one
  contract).
- Naming-collision risk with the replay bundle (mitigated by §5).
- The registry, the run-provenance `asb_digest`, the tool capability manifest, and the
  serving path are follow-on work; this ADR only fixes the manifest + digest contract.

**Follow-on (tracked in `roadmap-openclaw-parity-reach-2026-07-21.md`, batch 1)**
- ASB manifest + digest + validation module and tests (`lab.heddle.bundle`).
- `lab heddle bundle build|validate|show|digest` CLI.
- Tool capability manifest.
- Lifecycle-state registry keyed by digest.
- `asb_digest` in run provenance (the deploy-gap-#3 link).
