Lab Agent Platform — agent runtime, authz, composition, control, signing, trust, verifier, model_pool. See ADR-016 and ADR-017.

## Compositions layer — public contract (ADR-014, Decision O)

The composition surface is **code-native primitives + a common evidence
envelope**, not a manifest-driven graph runtime. Maturity: **enforcement SHIPPED;
the deployable trust-mint is PARTIAL, gated on the Trust Spine** (see the
certificate below). This section is the contract a reviewer inherits.

### Shipped primitives — `lab.platform.composition`

`agent_as_tool`, `pipeline`, `blackboard`, `handoff_chain`, `guardrail`,
`explore_then_verify`, `escalate_on_uncertainty`, the four generic stage
factories (`make_retriever` / `make_verifier_stage` / `make_critic` /
`make_planner` + `STAGE_REGISTRY`), and the compose-time gate
`check_pipeline_verification`. No Composition-Spec / manifest loader is exported.

### The common evidence envelope — `lab.platform.composition_evidence`

`Envelope` is preserved across every composition edge and carries the five
ADR-014 §5 evidence families — **source spans, tool receipts, actor identity,
verdicts, post-action state**. Every family, and the envelope as a whole,
distinguishes exactly three honest states:

| state | meaning |
|---|---|
| `present` | the evidence exists and is attached |
| `not_applicable` | the edge legitimately has no evidence of that family (a pure transform has no source span) |
| `unavailable(reason=…)` | the evidence *should* exist but the current instrumentation cannot supply it — a named blocker, never silence |

**Honesty invariant (Decision O):** an empty evidence list is never `verified`.
`Envelope.verified` is `True` only for a `PRESENT` + `valid` `VERDICT` item —
absence, `not_applicable`, and `unavailable` all read as not-verified, so absent
evidence cannot launder into a verified-looking final payload.

### Mechanically-enforced edge invariants

- **Evidence preservation** — `preserve_edge` threads upstream evidence + lineage
  across a heterogeneous edge; `validate_edge` refuses a non-`Envelope` or a
  claim-silent edge (`EdgeValidationError`).
- **Authority = union of nodes** — `composition_authority` /
  `assert_within_declared_authority` refuse a write child hiding inside a declared
  read-only composition (`AuthorityViolationError`); the research escape is
  **explicit and WARN-logged**, never silent.
- **Critic distinct from proposer** — `assert_distinct_actors` rejects a
  same-actor proposer/verifier for cyclical shapes.
- **Intrinsic verifier gate** — `pipeline(..., body_postures=…)` refuses a claim
  route whose downstream verifier was stripped; `allow_unverified_research` is the
  explicit, audited escape.

### The six team-shape body dispositions

Reconciled in `lab.bodies._verification_registry.EXCLUSION_DISPOSITIONS`
(machine-readable; see the lab-bodies README). Each is either honestly
verifier-wired/wireable OR honestly unverifiable-by-construction — **no fake leaf
verifier** was added to any of them.

### Deferred / killed (Decision O — binding)

- **Signed Composition-Spec / deployable manifest** — DEFERRED to the next
  campaign (`→bundle-campaign`). Not delivered here; not killed.
- **General hierarchical orchestrator / arbitrary-topology graph runtime** —
  KILLED (EXP-072: multi 0.083 vs single 0.417; F-064). Re-opening it requires a
  new pre-registered earned-complexity EXP.
- **Deployed router posture** — UNCHANGED default-single (ADR-070); the multi
  branch stays behind an explicitly-supplied experimental config.

### Certification

`scripts/certify_compositions.py` runs the real-path enforcement probes (evidence
preservation across all seven primitives + negative probes for stripped verifier /
stripped envelope / authority understatement / deployed-multi-route + fail-closed
dispositions). Certificate:
[`analysis/layers-to-shipped-2026-07-16/certify-compositions.md`](../../analysis/layers-to-shipped-2026-07-16/certify-compositions.md).
Current status: **enforcement PASS, deployable PARTIAL** — the single real
verifier-backed trust-state mint is gated on the Trust Spine cert machinery plus a
real container/model run. The layer is not called fully SHIPPED until that gate
clears and the certificate mints the trust state.
