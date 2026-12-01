# lab-bodies

Lab body agents (ADR-016 / ADR-022): scout, analyst, maintainer, comms, ops, synthesizer.

Each body is a thin Lab Agent Runtime (ADR-012) caller living under `lab.bodies.<name>`.

## Team-shape bodies — composition dispositions (COMP-12, ADR-014 Decision O)

The six multi-agent "team shape" bodies each carry a machine-readable
disposition in `lab.bodies._verification_registry.EXCLUSION_DISPOSITIONS`, plus a
matching `DISPOSITION=…` prefix in their `BODY_VERIFICATION` rationale (the two
cannot silently diverge — a test asserts they agree). Each body is either honestly
**verifier-wired/wireable** OR honestly **unverifiable-by-construction**; **no fake
leaf verifier** was added to any of them, and the three unverifiable bodies
fail-closed against any attempted promotion to `result_trust=verified`
(`assert_promotable_to_verified` → `NonPromotableBodyError`).

| body | disposition | what is (not) verifiable |
|---|---|---|
| `supervisor` | `verifier_wireable` | specialist evidence fans in per-actor (no cross-binding); a supplied `final_verifier` surfaces a grounded verdict, else the aggregate is UNAVAILABLE (never silently verified). |
| `chain_of_agents` | `verifier_wired` | exact source-span offsets round-trip through the chain; `verify_source_spans` refuses fabricated / out-of-range spans against the real source. Running-summary *faithfulness* stays unverifiable. |
| `plan_then_execute` | `verifier_wireable` | default stage-2 is `reasoning_only` (toolless → no execution receipt, cannot promote); an injected receipt-bearing executor seam preserves real tool receipts into synthesis. |
| `mixture_of_agents` | `unavailable_by_construction` | proposer agreement is not independent evidence — `consensus_is_not_verification`. Actor-bound fan-in preserved; verdict is UNAVAILABLE. |
| `blackboard_researcher` | `unavailable_by_construction` | the no-tool investigator posts questions, not sourced findings; the judge's prose "final" never promotes to verified. |
| `gui_act` | `unavailable_by_construction` | returns a *proposed* action; correctness needs the observed post-action state / gold trajectory, attached by an explicit outer adapter (`attach_observed_post_state`) — not at the proposal boundary. |

Every one of these bodies now emits a `lab.platform.composition_evidence.Envelope`
so the common evidence contract survives its edges. Contract-level details +
certification: see the lab-platform README "Compositions layer" section and
`analysis/layers-to-shipped-2026-07-16/certify-compositions.md`.
