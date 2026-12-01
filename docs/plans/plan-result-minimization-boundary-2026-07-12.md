---
doc_id: plan-result-minimization-boundary-2026-07-12
title: 'Result-minimization boundary — component spec + build plan (the Privileged Core confidentiality boundary)'
zone: lab
kind: plan
status: active
owner: m
created: '2026-07-12'
last_updated: '2026-07-12'
last_verified: '2026-07-12'
tags: [lab, plan, spec, privileged-core, boundary, confidentiality, result-minimization, lab-platform]
depends_on:
- kind: doc
  target: adr-066-privileged-core-deployment-architecture
- kind: doc
  target: adr-050-hierarchical-orchestration-cloud-tier
- kind: doc
  target: adr-065-loom-pipeline-container-mode
- kind: doc
  target: adr-042-verifier-grounded-emission
- kind: doc
  target: privileged-core-vertical-systems-readiness-2026-07-12
---

# Result-minimization boundary — spec + build plan

The one component ADR-066 declared required and the readiness audit confirmed missing (G1):
the **result-minimization boundary** — the typed, minimized, logged interface between the
orchestration tier and the sandboxed local tier of a Privileged Core vertical system. This is the
authoritative spec to build from; it is ratified by a follow-on ADR (ADR-067, at triage).

## 1. Purpose, scope, non-goals

**Purpose.** Guarantee that the orchestration tier (which may be a cloud-tier model, ADR-050) only
ever receives **structured, de-identified, minimized results** from the local tier — never raw
sensitive data — and that **exactly what crossed is recorded**. It enforces two orthogonal axes
with one control:

- **Confidentiality axis (new here).** The orchestrator must not *see* raw PII / PHI / privileged
  text / positions / secrets / source IP, independent of how much it is trusted.
- **Minimization axis.** The channel carries the *least information sufficient* for the orchestrator
  to coordinate — because the pattern of results can itself be sensitive.

It complements, and is orthogonal to, **ADR-050 §2a** (which caps the *trust* of a
cloud-orchestrated *output* at `validity_passed`). §2a is about how much we believe the
orchestrator; the boundary is about what the orchestrator is allowed to see. Both apply.

**In scope:** the crossing contract, redaction/tokenization, the provenance log, the leakage probe
+ acceptance gate, the component API, and its wiring into the Loom orchestration path.

**Non-goals / explicit non-defenses:**
- It does **not** secure a *compromised local tier* — if an attacker controls the agents, the
  vault is theirs. Container isolation (ADR-039) is the control there.
- It does **not** eliminate *structured-pattern* side channels (counts, distributions, timings can
  carry signal). Minimization reduces this; the residual is bounded and documented (§9), not zero.
- It does **not** stop a human who chooses to view verbatim on their local screen — that path is
  intentional (§5.3).

## 2. Position in the architecture

The boundary is a **mediator** every local-tier result passes through on its way up. The invariant:

> **The orchestration tier receives `BoundaryResult` envelopes and nothing else.** A raw agent
> result, raw document text, or a vault value reaching the orchestrator is a boundary breach.

Data flow: `local body → produces result → ResultBoundary.cross(result, ctx) → BoundaryResult →
orchestrator`. Directives flowing *down* (orchestrator → local tier) carry task descriptions and
tokens, never de-tokenized values (the local tier resolves tokens against its vault).

Two configurations, one component:
- **`orchestrator_locus: cloud`** (default for hard verticals) — full strictness; the confidentiality
  axis is load-bearing.
- **`orchestrator_locus: local`** (everything on-box; maximum-sensitivity or pre-cloud pilots) — the
  confidentiality risk collapses, but minimization + the provenance log still run (a certified
  vertical always has the record). This is the valid configuration for a first pilot before the
  boundary is battle-tested.

The boundary can **never be bypassed** — same posture as the ADR-013 authz gate. A pipeline that
routes a result to the orchestrator not through `cross()` fails the wiring lint (§12).

## 3. Requirements

**Functional**
- F1. Validate every crossing payload against a per-pipeline **crossing schema** (a typed allowlist);
  reject anything not on it.
- F2. Detect and **tokenize** sensitive entities before a value crosses; hold the token→value map
  (the **vault**) on the local tier only, run-scoped.
- F3. Disallow free prose by default; free text crosses only tokenized + length-capped, or is routed
  to the human (§5.3).
- F4. **Log every crossing** (append-only) with enough to reconstruct exactly what left.
- F5. **Escalate** (do not cross) anything the boundary cannot confidently minimize.

**Non-functional**
- N1. **Fail-closed.** On any uncertainty (classification, schema, vault miss) → do not cross → hold
  for human. Silence is safe; leakage is not.
- N2. **Minimization by default.** Allowlist, not denylist. Least-info-sufficient.
- N3. **Deterministic tokens** within a run (same entity → same token) so the orchestrator can reason
  over structure; opaque across runs (no cross-run linkage) unless a pipeline opts in.
- N4. **Auditable.** The provenance log is queryable and reproducible.
- N5. **Offline + low overhead.** Runs on the local tier with no external calls; per-crossing cost
  budgeted (target < ~50 ms for structured results; entity detection amortized).

## 4. The crossing contract

Only a typed envelope crosses. Sketch (`lab.platform.result_boundary`, Pydantic):

```python
class Crossing(BaseModel):
    crossing_id: str            # ULID; the provenance key
    run_id: str
    agent: str                  # emitting body/agent id
    schema_id: str              # which CrossingSchema authorized this
    fields: dict[str, CrossVal] # typed, allowlisted structured values only
    status: Literal["verified", "needs_review", "error", "unavailable"]
    tokens: list[str]           # token ids referenced in fields (values NOT included)
    evidence: list[EvidenceRef] # local-only handles (ids/hashes), never content
    minimized: bool             # True once cross() has processed it
```

`CrossVal` is a constrained union: `bool | int | float | Enum | Token | BoundedStr` — **no
free-form string** except `BoundedStr` (a short, tokenized, length-capped field the pipeline's
schema explicitly permits). `EvidenceRef` is a pointer (a local artifact id + content hash), never
the evidence itself — the human de-references it on the local render.

A **`CrossingSchema`** is declared per pipeline (JSON-Schema, twin of ADR-065's typed pipeline IO):
the exact field names, types, enums, and which `BoundedStr` fields are allowed. A field not in the
schema cannot cross (F1).

## 5. The three levers

### 5.1 Structured returns
Agents return results as `Crossing.fields` — flags, codes, enums, numbers, tokens — not prose. Example
(policy-checking vertical): `{gl_aggregate_ok: false, expected: TOKEN$LIMIT_1, found: TOKEN$LIMIT_2,
form: "CG0001", cite: EvidenceRef(...)}`. The orchestrator reasons over structure; the values behind
`$LIMIT_1/2` never cross.

### 5.2 Redaction & tokenization
A local-tier **entity detector** finds sensitive spans; each is replaced by a stable token. The
**Vault** holds `token → value`, keyed by `run_id`, in local storage that never leaves the tier and
is destroyed at run end (or retained per the pipeline's retention policy, local-only).

- **Detector** (`EntityDetector`, pluggable, layered): (1) deterministic patterns (SSN/EIN/account/
  email/phone/etc.); (2) a small **local** NER model for names/orgs/locations; (3) **domain rules**
  registered per vertical (e.g. "named insured", "MRN", "position", "counterparty"). Layered so recall
  is high and the domain layer is where a new vertical plugs in.
- **Token scheme:** `TYPE + running index` scoped to run + type (`Party_A`, `$AMOUNT_1`, `SSN_TOK_3`).
  Deterministic within run (N3). Tokens are opaque; no value is derivable from a token.
- **De-tokenization** happens ONLY on the local tier or in the human's local render — never in a
  crossing.

### 5.3 Human-in-the-loop for verbatim
Anything that must be read verbatim (a clause, a chart line, a raw figure) is rendered on the
**human's local screen**, drawn from the vault by the local tier — never placed in a crossing or an
orchestrator call. The escalation channel (`status: needs_review`) carries only the tokenized pointer;
the human opens it locally.

## 6. Provenance log — "exactly what left"

Every `cross()` appends one record to an append-only log. Reuse Loom's event-sourced backbone
(ADR-062 `events`) with a `boundary.crossing` event type (falls back to a dedicated
`boundary_crossings` table if run outside Loom). Record:

`crossing_id · run_id · ts · agent · schema_id · field_names (keys only) · token_ids (ids, not values)
· content_hash (of the crossing) · redaction_summary (n entities by type) · decision (crossed |
held) · reason`.

This is the claim stronger than "the cloud saw nothing": **here is the complete, hash-chained list
of what crossed, field-by-field, for this run.** It is what a privacy officer, a compliance exam, or
a discovery request inspects. It also feeds the leakage probe (§7) and the `deployable-vertical`
predicate (ADR-066).

## 7. Leakage probe + acceptance gate

The boundary's correctness is **measured**, not asserted (the method invariant).

- **Canary probe (the gate).** Seed the raw local data with unique canary values (random,
  high-entropy strings placed in the sensitive fields the detector should catch). Run the pipeline
  end to end. Assert **no canary appears** in (a) any crossing, (b) the provenance log's crossed
  content, (c) any orchestrator-visible stream. **Zero canaries crossed = PASS.** Any canary crossing
  = fail-closed defect, blocks certification. This is the "zero raw-data leakage on a held-out probe"
  ADR-066/charter require.
- **Redaction recall.** On a labelled set of sensitive entities, measure detector recall (bootstrap
  CI). Recall < the pipeline's floor → the pipeline is not `deployable-vertical`; it runs local-only
  or with a tighter allowlist until recall clears.
- **Overhead.** Report per-crossing latency and the crossing count (a minimization signal).

The probe is a CI job and part of ADR-065's pipeline certification: a sensitive-data vertical is
`CERTIFIED` only with a green canary probe on record.

## 8. Failure modes (all fail-closed)

| Condition | Behavior |
|---|---|
| Field not in crossing schema | reject the field; if load-bearing, `status: needs_review` (hold) |
| Entity classification uncertain | do **not** cross the value; tokenize conservatively or hold |
| Vault miss on a referenced token | `status: error`; do not cross; log |
| Free prose without an allowed `BoundedStr` | reject; route to human |
| `cross()` bypass attempt (result → orchestrator directly) | wiring lint fails at build; runtime gate raises |
| Detector/NER model unavailable | fall back to pattern+domain layers; if a required entity class can't be covered, hold |

## 9. Threat model (honest)

Defends against: a curious or cloud orchestrator seeing raw data; a prompt-injection in a document
trying to exfiltrate secrets via a result (the injected text is data to the boundary, tokenized like
any other); accidental leakage through unstructured returns.

Residual / documented-not-eliminated: **structured-pattern side channels** — counts, value ranges,
distributions, and timing can carry signal even fully tokenized. Minimization (least-info-sufficient
allowlists) bounds this; a vertical with an especially sensitive result-pattern uses `orchestrator_locus:
local`. Not defended: a compromised local tier (ADR-039's job), and the human's deliberate local
view of verbatim (intended).

## 10. Component design

Module: **`lab.platform.result_boundary`** (sits beside `authz.py`, `guard.py`, `tool_result.py`,
`trust.py`). Surface:

- `ResultBoundary.cross(result, ctx) -> Crossing` — the one entry point. Validates (F1), detects +
  tokenizes (F2/F3), logs (F4), or holds (F5/N1).
- `CrossingSchema` — per-pipeline typed allowlist (loaded from the `PipelineSpec`, ADR-065).
- `EntityDetector` (+ `register_domain_rules(vertical, rules)`), `Vault` (run-scoped token↔value),
  `Tokenizer`.
- `ProvenanceLog` — append to the Loom event backbone (ADR-062) or the fallback table.
- `LeakageProbe` — the canary harness (§7), callable from the cert path.

Integration point: the Loom orchestration path (and `agent_runtime`/`tool_result`) route a local
result destined for the orchestrator through `cross()`. A `runtime_gate` check makes bypass a hard
error (mirrors the ADR-039 dispatch-gate posture).

## 11. Configuration (per pipeline, in the `PipelineSpec`)

`orchestrator_locus: cloud|local` · `crossing_schema: <id>` · `sensitivity_profile:` {entity classes
+ domain rules to enforce} · `bounded_str_fields: [...]` · `redaction_recall_floor: 0.xx` ·
`vault_retention: run|matter` (local-only either way).

## 12. Testing & acceptance

- Unit: schema validation, tokenization determinism (N3), fail-closed on each §8 row, vault
  lifecycle, de-tokenization is local-only.
- Property: no `Crossing` serializes any vault value (fuzz the fields).
- **Wiring lint:** a result reaching the orchestrator not via `cross()` fails the build (grep/AST gate,
  like the ADR-039 dispatch lint).
- **Acceptance = the canary probe green** (§7) + redaction recall ≥ floor. These gate
  `deployable-vertical` and ADR-065 certification for any sensitive-data vertical.

## 13. Build plan (phased)

| # | Milestone | Delivers |
|---|---|---|
| M1 | Envelope + `CrossingSchema` + validate/reject; `cross()` skeleton (pass-through + log) | F1, F4, the invariant + wiring lint |
| M2 | `Vault` + `Tokenizer` (pattern layer) + structured-return enforcement | F2/F3, N3 |
| M3 | `EntityDetector` domain-rule layer + a small local NER layer | recall for a first vertical |
| M4 | `LeakageProbe` (canary harness) + redaction-recall eval + the cert gate | §7, `deployable-vertical` |
| M5 | Loom wiring (orchestration path + `runtime_gate` bypass check) + `orchestrator_locus` config | §2/§10 in the platform |
| M6 | ADR-067 ratification (decision of record) + first sensitive-vertical dry-run behind the boundary | closes G1 |

M1–M2 are unblocked now and can proceed in parallel with the first (public-data) vertical pilot,
which runs `orchestrator_locus: local` and does not need the confidentiality axis yet.

## 14. Open questions / deferred

- **Local NER pick** — a small, offline model within the 12 GB envelope (candidate: a compact
  token-classification model); measured recall decides. Deferred to M3.
- **Cross-run token linkage** — default opaque (N3); a `matter`-scoped stable-token opt-in (for
  multi-run matters) is deferred until a vertical needs it.
- **Structured-pattern leakage bound** — quantify the residual side channel per vertical; may add a
  differential-privacy-style noise option later. Documented risk (§9), not M1–M6 scope.

## 15. Cross-references

- ADR-066 — the architecture; this is its required G1 build. (ADR-067 will ratify this spec.)
- ADR-050 §2a — the orthogonal trust ceiling; the boundary is the confidentiality axis.
- ADR-065 — pipeline certification; the canary probe joins the cert gate.
- ADR-062 — the event backbone the provenance log reuses.
- ADR-039 — container isolation (the local-tier-compromise control the boundary does not replace).
- `privileged-core-vertical-systems-readiness-2026-07-12` — G1 in the gap plan.
