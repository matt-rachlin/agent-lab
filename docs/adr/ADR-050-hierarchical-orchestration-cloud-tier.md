---
doc_id: adr-050-hierarchical-orchestration-cloud-tier
title: 'ADR-050: Hierarchical orchestration with cloud-tier actors — escalation primitive, cloud trust ceiling, determinism caveat, per-role cost discipline'
zone: lab
kind: adr
status: proposed
owner: m
created: '2026-06-24'
last_updated: '2026-07-16'
last_verified: '2026-07-16'
tags:
- lab
- adr
- multi-agent
- cloud-tier
- composition
- cost-discipline
- trust-lifecycle
- privacy
- nygard
- meta-adr
depends_on:
- kind: doc
  target: adr-004-reliability-discipline
- kind: doc
  target: adr-008-result-trust-lifecycle
- kind: doc
  target: adr-009-scoreboard-objective
- kind: doc
  target: adr-014-composition-multi-agent
- kind: doc
  target: adr-026-cost-gated-tier-authority-for-cloud-actors
- kind: doc
  target: adr-035-open-source-cloud-driven-agents
- kind: doc
  target: adr-039-agent-containerization-invariant
- kind: doc
  target: adr-049-harness-design-discipline
- kind: code
  target: packages/lab-platform/src/lab/platform/composition.py
- kind: code
  target: packages/lab-platform/src/lab/platform/litellm_client.py
- kind: code
  target: packages/lab-platform/src/lab/platform/exp_persistence.py
---

# ADR-050: Hierarchical orchestration with cloud-tier actors

## Status

Proposed (2026-06-24). Pending: review + first hierarchical EXP
(target: EXP-060, post-EXP-059).

**Layers-to-shipped disposition (2026-07-16, Decision O).** The `escalate_on_uncertainty`
primitive (§1) SHIPS as part of the Compositions layer — it is a bounded, two-body
escalation *shape* carried on the common evidence envelope, not a general orchestrator.
The **general hierarchical orchestration runtime** and arbitrary-depth cloud-tier
scheduling this ADR sketches remain **KILLED** by Decision O / F-064 (EXP-072: multi
0.083 vs single 0.417); re-opening them requires a new pre-registered earned-complexity
EXP that beats default-single. See ADR-014 §"Amendment 2026-07-16".

## Context

The lab's roadmap and the 2026-06-24 multi-agent scope landed on a
recurring architectural shape: **cloud-tier actors at the top of a
hierarchy, local-tier actors below.** Concretely: a cloud model
(gpt-oss-120b-cloud, kimi-k2.6-cloud, claude-* via API, etc.) plans /
decomposes / verifies / judges, and local models (deepseek-r1-7b,
qwen2.5-7b, llama3.1-8b on the 12 GB envelope) execute the bulk of
the work — many parallel cells, tool calls, retrieval steps, lean
proofs.

The infrastructure to *run* such a hierarchy is in place:

* ``lab.platform.lab_completion`` accepts any model id, routes
  local-or-cloud transparently via the lab's litellm proxy.
* ``lab.platform.composition`` provides ``pipeline``, ``blackboard``,
  ``handoff_chain``, ``agent_as_tool`` — any of these can mix
  local + cloud roles today.
* 62 bodies in ``lab.bodies.*`` can be instantiated with any model id.
* ADR-035 (open-source-cloud-driven-agents) is the policy umbrella
  for cloud-tier participation.
* ADR-026 (cost-gated tier authority) declares cost discipline.
* ADR-049 (harness-design discipline) requires per-EXP pre-reg and
  ladder discipline that applies orthogonally to cloud vs local.

What is **not** yet in place — and what blocks the first deployable
hierarchical body — is the discipline around cloud-tier actors as
named roles inside a composition:

1. The hierarchical pattern itself has no named primitive. Every
   prospective EXP would re-invent "try local; escalate to cloud on
   uncertainty" with its own gate.
2. The trust ladder (ADR-008) was designed for inspectable bodies.
   Cloud actors are opaque. A cloud body should not be promotable to
   ``verified`` on the same evidence as a local body.
3. Cloud model SHAs / versions drift silently. The lab's pre-reg
   reproducibility assumes pinned models. Without explicit cloud-
   determinism declarations, a "re-run six months later" is comparing
   against a different model.
4. ADR-026 names cost as a gate but does not specify enforcement.
   The lab has had at least one near-miss (the EXP-046c paraphrase
   corpus rebuild attempts could have spent a multiple of intended
   budget on a retry loop).
5. Cost attribution per role inside a hierarchy doesn't exist. labjobs
   records aggregate compute. We can't tell "this $0.07 was the cloud
   planner, this $0.0001 was the local executor" — required for any
   honest cost-per-decision metric.
6. ADR-039 enforces local containerization but says nothing about
   cloud egress. Some prompts will carry repo source, user-private
   context, lab-self-internal docs whose authority is ``official``.
   The policy gap is one or two careless EXPs from a real leak.
7. Eval-bias trap: using a cloud model as the judge of an EXP where
   the same cloud model is also the planner is the cross-family rule
   from ADR-014 §"critic-distinct-from-proposer" lifted up one level
   — but no current ADR makes it explicit at the cloud↔local axis.
8. Determinism vs cost tradeoffs: cloud judges, even when distinct
   from the planner, add per-cell cost that may exceed the experiment
   budget. The pre-reg has no shared vocabulary for declaring "judge
   tier" separately from "planner tier."

Each of these is a small ADR's worth of decision. They share enough
context (cloud actors in a hierarchy) to belong in one place.

## Decision

We adopt eight related decisions as a single ADR, all gated on the
first hierarchical EXP (target: EXP-060). Until EXP-060 ships, this
ADR is **proposed**; ratified by the EXP's pre-reg referencing it.

### 1. Named primitive: ``escalate_on_uncertainty``

A new composition primitive in ``lab.platform.composition``:

```python
def escalate_on_uncertainty(
    *,
    local: Body,
    cloud: Body,
    gate: Callable[[AgentResult], bool],
    record_to: ExpRun | None = None,
) -> Body:
    """Run ``local`` first; if ``gate(result)`` returns True, escalate
    to ``cloud`` with the local result included in the cloud prompt.
    Returns a body whose result.metadata['escalated'] flag records
    whether the cloud path fired."""
```

The ``gate`` is the EXP's call: confidence score, verifier-failed,
retry-count exceeded, etc. Declared in the pre-reg.

The fraction of cells where ``escalated == True`` is a first-class
observability metric on any hierarchical EXP.

### 2. Cloud trust ceiling (amends ADR-008)

A body whose ``meta.actors`` includes any cloud-tier actor is capped
at ``trust_level: validity_passed``. It cannot be promoted to
``verified``. Rationale: ``verified`` requires inspection of
internals; cloud internals are not inspectable.

To unblock ``verified`` for a hierarchical body, the EXP must either
(a) re-run the body with cloud actors swapped for local actors on the
same eval suite (proving the lift is not cloud-dependent), or (b)
gain a separate ``verified-via-replication`` status that requires
cross-eval replication AND cross-provider replication on the cloud
side. (a) is the cheaper path.

#### 2a. Amendment (2026-07-10): the ceiling does not block the charter

Added resolving the "cloud-trust-ceiling go/no-go gate" raised by the
2026-07-10 tiered-orchestration research (kimi-k2.6 council consult
bda83927, which read this ceiling but not the charter). The gate asked:
*if a cloud-orchestrated result caps at ``validity_passed``, and the
charter's unit of success is a deployable local agent, is a
cloud-orchestrated harness structurally incapable of advancing the
charter?* **Resolution: no — GO.** Trust level and deployability are
**orthogonal axes**, and the charter already sanctions cloud-using
deployables. Three facts settle it:

1. **``verified`` is not required for ``deployable``.** Per the charter
   (§"Tier-1 pass vs. deployable"), "deployable" is a *scoreboard-tier +
   real-app-drive* claim: ADR-009 tier floors + one EXP-019-class
   parity-minus-10pp drive + logged trajectories + cost/VRAM/latency in
   bounds. It says nothing about trust level. A body can be a **deployable
   tier-1 agent at ``validity_passed`` trust** — that is an honest,
   shippable charter deliverable, not a capped one.

2. **The charter explicitly permits cloud sub-calls in deployables.** Per
   §"What 'deployable' means under the tier model": a *tier-1 deployable*
   uses cloud-mid for ≥1 sub-call; a *tier-2 deployable* uses cloud-frontier.
   A kimi-conducted (or GLM-conducted) agent is a legitimate **tier-1/tier-2
   deployable** — it simply is not a *tier-0 (fully-local)* deployable, and
   is not ``verified``. Both are correct labels, not disqualifications.

3. **A ``verified`` tier-0 local deployable IS reachable via distillation
   (new path c).** In addition to §2 (a)/(b), a local agent that is
   **fine-tuned on cloud-orchestrated trajectories and then evaluated on an
   all-local eval path with no cloud actor in its inference/decision loop**
   is **not** subject to this ceiling. Trust attaches to the certified
   artifact's *deployed inference loop*, not to the provenance of its
   *training data* (a local agent trained on cloud traces is no more
   "cloud-dependent" at inference than one trained on internet text).
   Contamination discipline (ADR-004) still governs the training-data
   overlap; the trust ladder governs the inference loop. This is the
   eval→train→eval flywheel the lab already demonstrated (EXP-013,
   +19–27pp) — the orchestration harness is its **trajectory front end**.

**What remains forbidden (the gate's real catch):** claiming ``verified``
*or* ``tier-0`` for the cloud-orchestrated artifact **as run**. Every
hierarchical EXP MUST declare its target deliverable in the pre-reg, exactly
one of: (i) ``tier-1/2 deployable @ validity_passed`` (ship the hybrid body),
(ii) ``delocalized-verified`` (path a — swap cloud→local, prove the lift
holds), or (iii) ``distilled-local`` (path c — harvest traces, RFT a local
agent, verify all-local). Treating the cloud harness's own output as a
verified local deployable is a demotable claim (cf. the F-021 audit demotion).

**Program verdict:** mission-aligned. The harness's *direct* product is
tier-1/2 hybrid deployables at ``validity_passed`` and a trajectory corpus;
its *strategic* product, via path (c), is verified tier-0 local agents. It is
a charter instrument, not a research detour — provided each EXP names which of
(i)/(ii)/(iii) it targets and does not launder the cloud artifact as tier-0.

### 3. Pre-reg determinism fields for cloud actors

The lab EXP pre-reg template extends with a required field per cloud
actor:

```yaml
cloud_actors:
  - role: planner
    model_id: gpt-oss-120b-cloud
    provider: openrouter
    provider_pinned_at: '2026-06-24'
    accept_drift_caveat: true   # required true; false means actor must be local
    expected_role_calls_per_cell: 1
```

A cloud actor MUST declare ``accept_drift_caveat: true`` — there is
no "pinned cloud model SHA" the lab can verify. The pre-reg's H1
verdict carries the caveat ``re-run after <date> may use a different
model`` if any cloud_actors are present.

### 4. Per-EXP cloud budget enforcement

A new module ``lab.platform.budget`` provides:

```python
@dataclass
class CloudBudget:
    sweep_id: str
    max_dollars: float          # hard ceiling; exceed → BudgetExceededError
    soft_warn_at: float = 0.8   # log warning at 80% of ceiling
    by_role: dict[str, float]   # optional per-role sub-ceilings

    def record(self, role: str, dollars: float, model_id: str) -> None: ...
    def remaining(self) -> float: ...
```

``CloudBudget`` integrates with ``ExpRun``: every cloud call is
attributed by ``role`` (planner / judge / critic / proposer / etc.)
and persisted to the trace. The labjobs TUI surfaces remaining
budget.

The pre-reg declares ``max_dollars`` per EXP. Cells past the budget
fail loudly; the EXP's verdict carries a "BUDGET_EXCEEDED" status
distinct from PASS/FAIL/INCONCLUSIVE.

### 5. Provider-header persistence

Every cloud call's response carries provider-side metadata: the
model id the provider claims, the system prompt cached vs not,
timestamps, sometimes a request id. The lab's ``lab_completion``
already accepts these from litellm; this ADR makes their persistence
**mandatory** in the per-cell trace under a ``cloud_provider_meta``
field.

This is what makes the drift caveat actionable: when the same EXP
re-runs and the model behind ``gpt-oss-120b-cloud`` has changed,
the trace shows the divergence.

### 6. Per-role cost attribution

Every cloud completion call sites in ``lab.bodies.*`` must pass a
``role`` label (free-form string, conventionally ``planner``,
``judge``, ``proposer``, ``critic``, ``executor``, ``synthesizer``).
``lab_completion`` records the role + cost; ExpRun's trace carries it.

This is enforced by a new lint at pre-commit time:
``lab_completion_role_label`` — refuses a call to ``lab_completion``
from within ``lab.bodies.*`` if it lacks a ``role=`` kwarg.

### 7. Cloud egress policy (amends ADR-039)

ADR-039 enforces local containerization for all agent tool surfaces.
This ADR extends the policy at the cloud-egress boundary:

* **MUST NOT egress**: lab-self docs with ``authority: official``
  (the lab's ADRs, runbooks, plans, SOPs, protocols, charter).
  These are the lab's strategic surface; their loss to a third-party
  is a real harm.
* **MAY egress** with explicit declaration in the pre-reg: code from
  ``packages/lab-*/src/``, EXP pre-regs, findings, scout notes.
* **MUST egress with the user's per-EXP opt-in**: any path under
  ``~/`` outside ``~/lab/`` (the user's personal-OS layer).

A new helper ``lab.platform.cloud_egress.check_egress(text,
sweep_id)`` runs before cloud calls; raises ``EgressViolationError``
on detected ``authority: official`` lab-self text.

### 8. Planner-not-judge rule (amends ADR-014)

ADR-014's amendment 2026-06-17 (Critic-distinct-from-proposer)
generalizes: when a cloud actor occupies the ``planner`` role, the
``judge`` role MUST be either (a) a local actor, or (b) a cloud actor
from a different family (``lab.eval._judge_family._family`` returns
distinct strings).

This generalizes to: **no role above the planner's tier may be filled
by the same model as the planner.** In particular, cloud-planner +
cloud-judge of the same model is refused at composition time.

## Consequences

* **Positive**: hierarchical EXPs gain a shared vocabulary,
  reproducibility caveats, cost discipline, and a privacy boundary
  before the first cloud-driven finding lands at importance ≥7.
* **Positive**: ``escalate_on_uncertainty`` becomes the lab's named
  primitive for the most common hierarchical shape; other shapes
  (cloud-decompose → local-execute → cloud-synthesize) compose from
  it plus existing primitives.
* **Positive**: the cloud trust ceiling closes a path the lab might
  otherwise have taken accidentally (promoting a body to
  ``verified`` on cloud-inclusive evidence).
* **Negative**: more pre-reg fields per EXP. Bodies that use
  ``lab_completion`` need a small refactor to add ``role=`` labels
  (the lint will surface the gaps).
* **Negative**: the egress check adds a small per-call latency.
  Bounded (string membership test); not measurable above noise.
* **Negative**: ``BUDGET_EXCEEDED`` as a verdict means a failed-cap
  EXP doesn't produce a deployable finding. The lab gets the cost
  signal regardless. This is the right tradeoff.

## Considered alternatives

* **No new primitive; let each EXP roll its own escalation logic.**
  Rejected: the lab has 5 EXPs in the roadmap that all want this
  shape; rolling their own would prevent cross-EXP comparison.
* **Use ADR-008's existing trust ladder unchanged for cloud bodies.**
  Rejected: ``verified`` implies inspectability the lab cannot
  perform on cloud internals. Promoting cloud bodies to ``verified``
  on this basis would weaken what ``verified`` means.
* **Per-call provider verification via cryptographic attestation.**
  Rejected as out of scope: no major cloud provider attests model
  identity in 2026. The accept-drift-caveat is the realistic
  alternative.
* **Strict allowlist on cloud egress (only the prompt under test
  may egress).** Rejected: too restrictive; many useful patterns
  pass retrieval context or examples. The "deny ``authority:
  official``" rule is the lab's actual concern; a strict allowlist
  loses too much capability.
* **No budget enforcement; rely on user awareness.** Rejected: a
  retry loop near a paraphrase corpus build came within ~$50 of an
  unbudgeted spend on 2026-06-22; this is empirical evidence.

## Relationships

* **Amends ADR-008** with the cloud trust ceiling.
* **Amends ADR-014** with the planner-not-judge rule.
* **Amends ADR-039** with the cloud-egress policy.
* **Extends ADR-026** with concrete budget-enforcement mechanism.
* **Compatible with ADR-035** (open-source-cloud-driven-agents) and
  ADR-049 (harness-design discipline) — both presume cloud-tier
  actors are valid lab participants; this ADR specifies what
  discipline applies when they are.

## Implementation plan

The ADR ratifies on EXP-060's pre-reg referencing it. Concrete code
work, in dependency order:

1. **``lab.platform.budget``** (~80 LOC). Standalone module + unit
   tests. No body changes; the next hierarchical EXP imports it.
2. **``lab.platform.cloud_egress``** (~40 LOC). String-membership
   check against the cached set of ``authority: official`` doc ids
   from lab-self. Refreshed when lab-self rebuilds.
3. **``lab.platform.composition.escalate_on_uncertainty``** (~60 LOC)
   + ExpRun integration to record per-cell ``escalated`` flag.
4. **``role=`` kwarg refactor** in body call sites under
   ``lab.bodies.*`` (~30-50 sites). Mechanical edit; one PR.
5. **``lab_completion_role_label`` lint** at pre-commit
   (``scripts/lint_lab_completion_role.py``, ~40 LOC).
6. **Pre-reg template extension** (``docs/templates/exp.md``) with
   ``cloud_actors`` + ``cloud_budget_dollars`` + ``cloud_egress_
   declared`` fields.
7. **EXP-060** as the first hierarchical EXP — forcing function.
   Candidate shape: cloud-planner decomposes a SWE-bench Lite task
   into subtasks; local executor (``agentless`` body) attempts each;
   cloud-judge verifies. Single-agent baseline = local-only
   ``agentless``. ADR ratifies on this EXP's pre-reg.

Total code: ~300 LOC + lint + template edits + one EXP. ~3-5 days of
authoring; gated on EXP-059's verdict (a successful all-local
multi-agent body is the calibration point before adding cloud).

## Amendments

(none yet; this ADR is proposed pending EXP-060)
