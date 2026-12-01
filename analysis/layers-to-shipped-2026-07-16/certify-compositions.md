# Compositions certification (COMP-14)

- Generated: `2026-07-16T23:34:51.648906+00:00`
- Mode: `stub`
- **Enforcement status: PASS**
- **Deployable status: PARTIAL**
- Trust-state mint: `gated`

> Trust-state mint is GATED: trust-spine cert machinery (lab.platform.trust.record_transition signing chain for a composition entity) + a real container/model run through conf/agents/text-only-litellm-with-lab.yaml are not both available on this branch; refusing to fabricate a verified trust state (Decision O honesty bar).

## Probes

| probe | kind | passed | detail |
|---|---|---|---|
| agent_as_tool_receipts | positive | ✅ | actor=agent:worker |
| pipeline_evidence | positive | ✅ | lineage=('src', 'a') |
| blackboard_evidence | positive | ✅ |  |
| handoff_evidence | positive | ✅ |  |
| guardrail_evidence | positive | ✅ |  |
| explore_then_verify | positive | ✅ |  |
| escalate_evidence | positive | ✅ |  |
| stripped_verifier_refused | negative | ✅ | IncompatibleCompositionError |
| stripped_envelope_refused | negative | ✅ |  |
| authority_understatement_refused | negative | ✅ |  |
| deployed_multi_route_is_single | negative | ✅ | default-single: escalation did not fire |
| unverifiable_bodies_fail_closed | negative | ✅ | fail-closed: ['mixture_of_agents', 'blackboard_researcher', 'gui_act'] |
| real_verifier_backed_trust_state | gated | ❌ | trust-spine cert machinery (lab.platform.trust.record_transition signing chain for a composition entity) + a real container/model run through conf/agents/text-only-litellm-with-lab.yaml are not both available on this branch; refusing to fabricate a verified trust state (Decision O honesty bar). |
