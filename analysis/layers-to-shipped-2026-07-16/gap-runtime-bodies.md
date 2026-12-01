# Runtime Spine + Bodies — gap to SHIPPED

Explored against `main` at `504b6fbb` and pending branch `c3-batch-F` at
`05b80ddf` on 2026-07-16. This is a re-verification report, not a request to
rebuild either layer (`docs/plans/plan-layers-to-shipped-2026-07-16.md:326-333`).

## 1. Current contract

### Runtime Spine

`run_agent` is the common bounded agent loop. It checks the ADR-039 boundary at
entry, checks kill/budget control once per turn, resolves each tool call through
either the legacy side-effect allow-set or a supplied `Authorizer`, and records
allow/deny/dry-run actions through the audit chokepoint
(`packages/lab-platform/src/lab/platform/agent_runtime.py:367-420`,
`packages/lab-platform/src/lab/platform/agent_runtime.py:480-516`,
`packages/lab-platform/src/lab/platform/agent_runtime.py:530-555`). The
Postgres-backed control plane supplies the global kill flag, daily USD/token/GPU
caps, and the serialized hash-chained action log
(`packages/lab-platform/src/lab/platform/control.py:1-6`,
`packages/lab-platform/src/lab/platform/control.py:80-134`,
`packages/lab-platform/src/lab/platform/control.py:162-183`).

The current `main` authorization implementation is intentionally incomplete:
its own module contract says the ratchet is in-memory, persistence and signed
promotion are stubbed, and `default_authorizer()` installs no ratchet
(`packages/lab-platform/src/lab/platform/authz.py:25-44`,
`packages/lab-platform/src/lab/platform/authz.py:117-169`,
`packages/lab-platform/src/lab/platform/authz.py:233-235`). ADR-013's stronger
public contract is that clean approved actions plus signed promotion may earn
`write_local` auto authority, while any human override, kill, or safety veto
revokes it (`docs/adr/ADR-013-action-authorization.md:57-85`).

`c3-batch-F` adds the missing durable primitive: Postgres state refreshed on
authorization reads, row-locked transition validation, append-only transition
evidence, Broker evidence lookup, and Ed25519 promotion verification
(`c3-batch-F:packages/lab-platform/src/lab/platform/authz.py:167-330`;
`c3-batch-F:packages/lab-core/src/lab/migrations/027_authz_ratchet.sql:1-92`;
commit `05b80ddf`). Its integration test creates a fresh Postgres schema,
rejects an invalid signature, reconstructs the store to simulate restart,
proves the ratcheted policy allows `write_local`, then proves an explicit
incident survives another reconstruction as revoked
(`c3-batch-F:packages/lab-platform/tests/test_authz_persistence.py:37-70`,
`c3-batch-F:packages/lab-platform/tests/test_authz_persistence.py:107-155`).

ADR-039 remains a two-level containment contract: dispatch routes a declared
ContainerSpec through the container runner, while `run_agent` refuses every
non-empty tool surface unless the runner's marker is present or a trusted owner
uses the explicit audited opt-out (`docs/adr/ADR-039-agent-containerization-invariant.md:88-101`,
`docs/adr/ADR-039-agent-containerization-invariant.md:148-185`). The runtime
check executes before the model loop, and the container builder injects the
marker last so a spec cannot override it
(`packages/lab-platform/src/lab/platform/agent_runtime.py:64-100`,
`packages/lab-platform/src/lab/platform/agent_runtime.py:530-530`,
`packages/lab-platform/src/lab/platform/container_runner.py:246-258`). No
production call site sets `allow_uncontainerized=True`; the only such call is
the refusal/opt-out compliance test (`tests/unit/security/test_adr039_containerization.py:50-68`).

### Bodies

`BODY_VERIFICATION` is the authoritative registry for the 41 active bodies: 31
are `REQUIRED`, three are `OPTIONAL`, and seven are `NONE`
(`packages/lab-bodies/src/lab/bodies/_verification_registry.py:41-44`,
`packages/lab-bodies/src/lab/bodies/_verification_registry.py:45-240`). Registry
construction fails on missing, stale, or non-round-tripping declarations
(`packages/lab-bodies/src/lab/bodies/registry.py:145-212`).

For a `REQUIRED` body, `assert_verifier_wired` sends the body's real posture and
ordered stages into the platform compose-time gate; the gate raises if no
verifier stage occurs downstream
(`packages/lab-bodies/src/lab/bodies/_verifier_wiring.py:58-88`,
`packages/lab-platform/src/lab/platform/composition.py:1035-1095`). Seventeen
body entrypoints currently call both `assert_verifier_wired` and
`verify_emission`: the five campaign-2b.2 bodies plus the ten C3-11 B/C bodies
and two C3-11 completion bodies
(`tests/unit/test_body_verifier_wiring.py:1-19`,
`tests/unit/test_body_verifier_wiring.py:79-131`,
`tests/unit/test_body_verifier_wiring.py:337-363`,
`tests/unit/test_body_verifier_wiring.py:446-463`; commits `e739fdf9`,
`a2b51993`, `f8fa0d6e`). Together with eight bodies that already verified
internally, this leaves exactly six of the 31 `REQUIRED` bodies deliberately
unwired (`analysis/platform-charter-2026-07-16/inventory-a-agents-orchestration.md:21`).

The six deliberate boundaries are `supervisor`, `mixture_of_agents`,
`chain_of_agents`, `plan_then_execute`, `blackboard_researcher`, and `gui_act`.
The registry comments record the missing evidence contract for each rather than
pretending a leaf-style verifier would be meaningful
(`packages/lab-bodies/src/lab/bodies/_verification_registry.py:150-170`). They
remain `REQUIRED`, so a composition cannot silently treat their output as
verified without a downstream verifier
(`packages/lab-platform/src/lab/platform/composition.py:1083-1095`).

## 2. The SHIPPED bar for this layer

The specialized exit criteria are fixed by plan §6.7:

1. The `c3-batch-F` authorization ratchet is not merely present: it is enforced
   on the production runtime path and survives a simulated restart
   (`docs/plans/plan-layers-to-shipped-2026-07-16.md:326-329`).
2. ADR-039 has no new silent route around container-default execution; bypass
   attempts are refused on the actual `run_agent` boundary
   (`docs/plans/plan-layers-to-shipped-2026-07-16.md:329-330`;
   `docs/plans/plan-layers-to-shipped-2026-07-16.md:177-182`).
3. The six Bodies exclusions are explicit, deliberate boundaries, and the
   bodies described by the plan as the 13 newly wired bodies really enforce a
   downstream verifier at compose time
   (`docs/plans/plan-layers-to-shipped-2026-07-16.md:329-333`).
4. The universal bar still applies: public contract complete, invariants
   mechanically enforced, actual-path regression tests, no known correctness
   gap, adequate promised coverage, and contract-level documentation
   (`docs/plans/plan-layers-to-shipped-2026-07-16.md:35-61`).

Decision O is fixed: closing the six evidence-shape boundaries must not rebuild
the killed general orchestrator; that work belongs to Compositions' primitives
and evidence envelope (`docs/plans/plan-layers-to-shipped-2026-07-16.md:118-126`).
Decisions H and K do not enlarge this layer (`docs/plans/plan-layers-to-shipped-2026-07-16.md:105-117`,
`docs/plans/plan-layers-to-shipped-2026-07-16.md:127-132`).

## 3. Gap list

### RTB-01 — Durable ratchet credit is not on `main`

- **status:** OPEN; pending credit exists.
- **class:** `contract-completion`
- **evidence:** `main` still documents and defaults to the in-memory stub
  (`packages/lab-platform/src/lab/platform/authz.py:25-44`,
  `packages/lab-platform/src/lab/platform/authz.py:117-142`). Branch
  `c3-batch-F` is one commit, `05b80ddf`, ahead of merge-base/main
  `504b6fbb`; its four-file implementation/test delta is not contained by
  `main` (commit `05b80ddf`).
- **size:** `S`, 1 code-loop round to review and land the already passing branch
  primitive; it must be folded into RTB-02 rather than blind-merged.
- **risk:** Restart discards earned-autonomy state on current `main`, while a
  blind merge could falsely advertise the primitive as production enforcement
  (`packages/lab-platform/src/lab/platform/authz.py:34-41`;
  `c3-batch-F:packages/lab-platform/src/lab/platform/authz.py:472-474`).
- **blocks:** RTB-02, RTB-03, Runtime Spine certification, then Trust Spine and
  every action-capable deployed layer
  (`docs/plans/plan-layers-to-shipped-2026-07-16.md:342-350`).
- **executor:** `claude` — security-sensitive authz changes require semantic
  review at merge (`docs/plans/plan-layers-to-shipped-2026-07-16.md:165-175`).

### RTB-02 — The durable ratchet is not wired into the production action lifecycle

- **status:** OPEN; this is the decisive SHIPPED blocker.
- **class:** `enforcement`
- **evidence:** Even on `c3-batch-F`, `default_authorizer()` returns
  `AuthzPolicy()` with `ratchet=None`
  (`c3-batch-F:packages/lab-platform/src/lab/platform/authz.py:423-474`). The
  runtime only calls `authorizer.decide`; after approval or execution it never
  calls `record_clean`, and its kill/budget stop path has no authorizer/ratchet
  reset hook (`packages/lab-platform/src/lab/platform/agent_runtime.py:367-420`,
  `packages/lab-platform/src/lab/platform/agent_runtime.py:441-477`). The control
  functions set/clear the global kill row but do not revoke ratchets
  (`packages/lab-platform/src/lab/platform/control.py:80-103`). Repository-wide
  branch search finds production `record_clean`/`record_incident` definitions
  only in `authz.py`; all calls are tests (commit `05b80ddf`). This does not meet
  ADR-013's requirement that clean approved actions earn and every override,
  kill, or safety veto reset (`docs/adr/ADR-013-action-authorization.md:72-85`).
- **size:** `M`, 3-5 code-loop rounds: freeze workflow identity and incident
  semantics; add narrow lifecycle hooks; wire approved-success and incident
  paths; test concurrency/restart/fail-closed behavior; security review.
- **risk:** In the safe direction, legitimate actions never earn autonomy; in
  the dangerous direction, a manually constructed persisted grant is not
  mechanically revoked by the incidents ADR-013 promises will revoke it
  (`docs/adr/ADR-013-action-authorization.md:72-78`). Incorrect wiring could
  count failed/denied actions as clean or let a DB failure widen authority.
- **blocks:** RTB-03, Runtime Spine certification, Trust Spine, deployable
  action-capable bodies.
- **executor:** `claude` — policy/security semantics span authorization,
  runtime, and control.

### RTB-03 — No real `run_agent` restart/incident certification for the ratchet

- **status:** OPEN; branch-level store test passes, real route remains unproved.
- **class:** `certification`
- **evidence:** The branch integration test exercises `Ratchet`,
  `PostgresRatchetStore`, and a manually constructed `AuthzPolicy`, but never
  invokes `run_agent` or its tool-execution/kill path
  (`c3-batch-F:packages/lab-platform/tests/test_authz_persistence.py:107-155`).
  The existing runtime authz tests exercise an in-memory ratchet and mocked
  tool calls (`c3-batch-F:tests/unit/test_authz.py:71-125`). On 2026-07-16 the
  branch's real-Postgres test passed (`1 passed`), proving durability of the
  primitive only; the plan requires production enforcement plus restart
  survival (`docs/plans/plan-layers-to-shipped-2026-07-16.md:326-329`).
- **size:** `M`, 2 code-loop rounds after RTB-02: one Postgres-backed runtime
  lifecycle test, then an independent bypass/restart review.
- **risk:** A passing store test can coexist with a dead production route, the
  exact caveat prohibited by the universal contract-completeness and real-path
  bars (`docs/plans/plan-layers-to-shipped-2026-07-16.md:38-49`).
- **blocks:** final Runtime Spine certification.
- **executor:** `claude` — certification must review both the security semantics
  and the actual runtime path.

### RTB-04 — ADR-039 container-default enforcement

- **status:** **VERIFIED SHIPPED**; no build gap found.
- **class:** `enforcement`
- **evidence:** A non-empty tool surface is refused before any model call when
  the marker and explicit trusted opt-out are absent
  (`packages/lab-platform/src/lab/platform/agent_runtime.py:64-100`,
  `packages/lab-platform/src/lab/platform/agent_runtime.py:530-530`). The only
  production marker injector is the container command builder
  (`packages/lab-platform/src/lab/platform/container_runner.py:246-258`), and
  Heddle's deployed-body bridge does not pass the opt-out
  (`packages/lab-heddle/src/lab/heddle/runs/lab_bridge.py:354-358`). The focused
  compliance test attempts the missing-marker bypass, checks the explicit
  opt-out boundary, checks empty-tool scope, verifies marker injection, and
  rejects a spec-less dispatch
  (`tests/unit/security/test_adr039_containerization.py:50-90`). On 2026-07-16
  that suite and the Bodies gate suites passed together (`217 passed`).
- **size:** `S`, 0 code-loop rounds now; retain the regression suite.
- **risk:** A regression would expose model-invoked tools to the host, the exact
  threat ADR-039 forbids (`docs/adr/ADR-039-agent-containerization-invariant.md:88-117`).
- **blocks:** none; this criterion is green.
- **executor:** `codex` for future bounded regression repairs; `claude` review if
  the trust boundary itself changes.

### RTB-05 — Compose-time verifier enforcement for wired Bodies

- **status:** **VERIFIED SHIPPED**; the plan/inventory count is stale, but the
  enforcement set is larger than stated.
- **class:** `enforcement`
- **evidence:** The production helper invokes the platform gate with live body
  posture (`packages/lab-bodies/src/lab/bodies/_verifier_wiring.py:58-88`), and
  the platform gate refuses every `REQUIRED` stage lacking a downstream
  verifier (`packages/lab-platform/src/lab/platform/composition.py:1035-1095`).
  The tests import each body's actual `_PIPELINE_STAGES`, pass the real list,
  strip the verifier, and assert refusal for five earlier-wired bodies, ten B/C
  bodies, and two completion bodies
  (`tests/unit/test_body_verifier_wiring.py:79-131`,
  `tests/unit/test_body_verifier_wiring.py:337-363`,
  `tests/unit/test_body_verifier_wiring.py:446-463`). On 2026-07-16 the focused
  ADR-039/registry/compose/body suites passed (`217 passed`).
- **size:** `S`, 0 code-loop rounds now.
- **risk:** If stripped, claim-emitting bodies could present unverified output
  as eligible for verified trust (`packages/lab-bodies/src/lab/bodies/_verifier_wiring.py:1-25`).
- **blocks:** none inside this layer; Compositions consumes this green base.
- **executor:** `codex` for future body-local regressions.

### RTB-06 — Six deliberate exclusions are source-commented but absent from public metadata

- **status:** OPEN documentation/contract cleanup; the boundaries are honest in
  source, but not inherited through the registry interface.
- **class:** `contract-completion`
- **evidence:** All six reasons are explicit adjacent comments, so they are not
  discovery omissions (`packages/lab-bodies/src/lab/bodies/_verification_registry.py:150-170`).
  However each entry is `_m(<name>)`, leaving `verification_rationale=None`
  (`packages/lab-bodies/src/lab/bodies/_verification_registry.py:29-38`,
  `packages/lab-bodies/src/lab/bodies/_verification_registry.py:150-170`). The
  public execution policy carries that rationale and Heddle Agent Studio exposes
  it verbatim, so consumers see `null` rather than the deliberate boundary
  (`packages/lab-bodies/src/lab/bodies/execution_policy.py:62-72`,
  `packages/lab-heddle/src/lab/heddle/server/labstudio.py:24-54`). The Heddle test
  currently checks posture but not rationale
  (`packages/lab-heddle/tests/test_server.py:618-625`).
- **size:** `S`, 1 code-loop round: move the six existing reasons into metadata
  and pin the exact boundary set in a test; do not add fake leaf verifiers.
- **risk:** Studio, generated envelopes, and the next reviewer cannot distinguish
  a deliberate evidence-contract boundary from an abandoned TODO, violating the
  universal contract-documentation bar
  (`docs/plans/plan-layers-to-shipped-2026-07-16.md:57-61`).
- **blocks:** Bodies documentation criterion; then the Compositions evidence
  envelope work. The evidence-envelope implementation itself is
  **→Compositions**, not this gap
  (`analysis/platform-charter-2026-07-16/inventory-a-agents-orchestration.md:62`,
  `analysis/platform-charter-2026-07-16/inventory-a-agents-orchestration.md:82`).
- **executor:** `codex` — bounded registry/test change behind a frozen semantic
  boundary.

### RTB-07 — The C3-11 wiring count says 13 but enumerates 12

- **status:** OPEN cleanup; no missing body implementation was found.
- **class:** `cleanup`
- **evidence:** The append-only campaign entry says "13" but its own E/J lists
  contain ten plus two bodies
  (`analysis/campaign-2026-07-14/campaign.jsonl:105`). The code test contains
  the same ten B/C bodies and two completion bodies
  (`tests/unit/test_body_verifier_wiring.py:340-363`,
  `tests/unit/test_body_verifier_wiring.py:451-463`). Five additional bodies
  were wired in campaign 2b.2, making 17 direct body-side harnesses in the live
  tree, while the layer-level total remains 25/31 `REQUIRED` after counting
  eight pre-existing internal verifiers
  (`tests/unit/test_body_verifier_wiring.py:1-19`,
  `packages/lab-bodies/src/lab/bodies/_verification_registry.py:45-149`,
  `packages/lab-bodies/src/lab/bodies/_verification_registry.py:150-170`). The
  brief and inventory inherited the arithmetic error
  (`docs/plans/plan-layers-to-shipped-2026-07-16.md:329-333`,
  `analysis/platform-charter-2026-07-16/inventory-a-agents-orchestration.md:21`).
- **size:** `S`, 1 code-loop round to append a correction and update derivative
  prose; no body code.
- **risk:** A build executor may search for or invent a phantom thirteenth C3-11
  body, or report the wrong certified denominator.
- **blocks:** none technically; must be corrected before the final maturity-map
  claim.
- **executor:** `codex` — bounded evidence bookkeeping, preserving the campaign
  ledger's append-only rule
  (`docs/plans/plan-audit-remediation-campaign-2026-07-14.md:237-242`).

## 4. Pending-credit reconciliation

`git log c3-batch-F` shows exactly one branch-only commit:
`05b80ddf feat(authz): persist the earned-autonomy ratchet to Postgres`, based on
`504b6fbb` (commit `05b80ddf`). Its delta owns
`packages/lab-core/src/lab/migrations/027_authz_ratchet.sql`,
`packages/lab-platform/src/lab/platform/authz.py`,
`packages/lab-platform/tests/test_authz_persistence.py`, and
`tests/unit/test_authz.py` (commit `05b80ddf`). `git branch --contains
05b80ddf` lists `c3-batch-F` but not `main`, so it is pending credit, not shipped
credit (commit `05b80ddf`; `main` `504b6fbb`).

Credit assignment:

- **RTB-01:** substantially closed on the branch, pending security review and
  merge. The migration/store/signature implementation is real
  (`c3-batch-F:packages/lab-core/src/lab/migrations/027_authz_ratchet.sql:1-92`;
  `c3-batch-F:packages/lab-platform/src/lab/platform/authz.py:167-330`).
- **RTB-03:** partially closed. The real-Postgres simulated-restart test passed
  locally on 2026-07-16 (`1 passed`), and it checks invalid-signature refusal,
  restart persistence, policy effect, incident reset, and append-only evidence
  (`c3-batch-F:packages/lab-platform/tests/test_authz_persistence.py:107-155`).
  It is not a `run_agent` test.
- **RTB-02:** not closed. The branch changes no runtime/control call site and
  leaves `default_authorizer()` unracheted
  (`c3-batch-F:packages/lab-platform/src/lab/platform/authz.py:472-474`; commit
  `05b80ddf`).
- **RTB-04/05/06/07:** branch F has no relevant files; no credit.

No credit from `c3-batch-D`, `c3-batch-G`, or `c3-batch-B` belongs to this
layer; the governing plan assigns those branches to Context, Trust, and GPU
lease respectively (`docs/plans/plan-layers-to-shipped-2026-07-16.md:339-345`).

## 5. Is it secretly bigger?

RTB-01 looks like an S-sized merge, but treating merge as completion would hide
the M-to-L semantic tail in RTB-02: the owner must freeze what constitutes a
clean approved success, how deployed workflow identity is supplied, which
human overrides/safety vetoes revoke, and how Postgres failure remains
fail-closed before runtime hooks are safe (`docs/adr/ADR-013-action-authorization.md:72-91`).
That is a bounded security mini-campaign, not a general Runtime rewrite, if its
interface is frozen before coding. The six bodies' missing cross-agent evidence
envelope is **→Compositions** and must honor Decision O; wiring six dishonest
leaf verifiers here would be scope and trust regressions
(`analysis/platform-charter-2026-07-16/inventory-a-agents-orchestration.md:62`,
`docs/plans/plan-layers-to-shipped-2026-07-16.md:118-126`). Packaging ratchet,
container, body, tools, route, and KB identity into one deployable agent-system
artifact is **→bundle-campaign**, not a Runtime/Bodies exit criterion
(`analysis/platform-charter-2026-07-16/inventory-a-agents-orchestration.md:50-54`,
`docs/plans/plan-layers-to-shipped-2026-07-16.md:129-132`). Runtime Spine +
Bodies therefore does not need a separate broad sub-campaign, but its authz
batch must be treated as security-sensitive rather than as cleanup.

## 6. The build plan

The batches below have disjoint owned file sets. RTB-04 and RTB-05 require no
build batch because their focused suites are green; retain those tests as the
certification floor (`tests/unit/security/test_adr039_containerization.py:50-90`;
`tests/unit/test_body_verifier_wiring.py:79-131`,
`tests/unit/test_body_verifier_wiring.py:337-463`).

### Batch RB-AUTHZ — land and enforce the complete ratchet lifecycle

- **gaps/order:** RTB-01 → RTB-02 → RTB-03.
- **frozen file scope:**
  - `packages/lab-core/src/lab/migrations/027_authz_ratchet.sql`
  - `packages/lab-platform/src/lab/platform/authz.py`
  - `packages/lab-platform/src/lab/platform/agent_runtime.py`
  - `packages/lab-platform/src/lab/platform/control.py`
  - `packages/lab-platform/tests/test_authz_persistence.py`
  - `tests/unit/test_authz.py`
  - `tests/unit/platform/test_agent_runtime_control.py`
- **executor:** `claude`; start from commit `05b80ddf`, review rather than
  reimplement, and do not widen the existing Broker approval interface without
  replanning (commit `05b80ddf`;
  `docs/plans/plan-layers-to-shipped-2026-07-16.md:174-175`).
- **implementation contract:** construct the durable ratchet on the production
  authorizer path with explicit workflow identity; record only approved,
  successfully executed earnable actions as clean; reset on the frozen
  override/kill/safety-veto set; never auto-ratchet `irreversible`; fail closed
  if state/signature evidence cannot be proven
  (`docs/adr/ADR-013-action-authorization.md:57-85`).
- **proof test:** retain the branch's Postgres restart/signature/append-only
  test, then add one test that drives an actual `run_agent` tool call through
  human approval to promotion, reconstructs the authorizer/store, proves the
  next `write_local` call is auto-allowed, fires a real control incident, and
  proves another reconstruction requires approval again. Also prove a failed or
  denied tool call does not advance the streak
  (`c3-batch-F:packages/lab-platform/tests/test_authz_persistence.py:107-155`;
  `packages/lab-platform/src/lab/platform/agent_runtime.py:367-420`).
- **SHIPPED criterion advanced:** specialized criterion (a); universal
  contract-complete, invariant-enforced, real-path-tested, no-known-correctness-gap.
- **collision:** owns `agent_runtime.py` and `control.py`, which Heddle control
  protocol and Compositions may also need. Sequence RB-AUTHZ before those layers,
  as Wave 1 already requires
  (`docs/plans/plan-layers-to-shipped-2026-07-16.md:344-352`).

### Batch RB-BOUNDARIES — publish the six deliberate verifier boundaries

- **gaps/order:** RTB-06, after no authz dependency; may run parallel with
  RB-AUTHZ because file sets are disjoint.
- **frozen file scope:**
  - `packages/lab-bodies/src/lab/bodies/_verification_registry.py`
  - `tests/unit/test_body_verifier_wiring.py`
- **executor:** `codex`.
- **implementation contract:** copy the six existing source reasons into each
  entry's `verification_rationale`, preserve posture=`REQUIRED`, and add no
  verifier backend or evidence-envelope fields
  (`packages/lab-bodies/src/lab/bodies/_verification_registry.py:150-170`).
- **proof test:** parameterize the exact six-name set; assert each public
  rationale is nonblank and boundary-specific, each posture remains `REQUIRED`,
  and `assert_verifier_wired(body_name=name, stages=[name])` still refuses
  (`packages/lab-bodies/src/lab/bodies/_verifier_wiring.py:58-73`). Re-run
  `tests/unit/test_body_verifier_wiring.py`,
  `tests/unit/test_body_verification_declarations.py`, and
  `tests/unit/test_verification_runtime_gate.py`.
- **SHIPPED criterion advanced:** specialized criterion (c); universal
  contract-level documentation.
- **collision:** **Compositions likely owns the same registry and verifier test
  while building the evidence envelope.** Land RB-BOUNDARIES first or reserve
  these two files for the Compositions integrator; do not parallel-write them
  (`analysis/platform-charter-2026-07-16/inventory-a-agents-orchestration.md:62`).

### Batch RB-COUNT — correct the 13/12 evidence bookkeeping

- **gaps/order:** RTB-07; after RB-BOUNDARIES so final prose can state the exact
  boundary set once.
- **frozen file scope:**
  - `analysis/campaign-2026-07-14/campaign.jsonl` (append a correction; never
    rewrite line 105)
  - `analysis/platform-charter-2026-07-16/inventory-a-agents-orchestration.md`
  - `docs/plans/plan-layers-to-shipped-2026-07-16.md`
- **executor:** `codex` for the mechanical count, with orchestrator review because
  the governing plan is authoritative.
- **proof test:** derive and print the C3-11 sets from the test constants: B/C=10,
  completion=2, campaign-2b.2=5, direct body-side harnesses=17; derive registry
  totals 31 `REQUIRED`, six deliberate boundaries, and 25 internally
  verified/wired. Run docs lint after updating prose
  (`tests/unit/test_body_verifier_wiring.py:79-87`,
  `tests/unit/test_body_verifier_wiring.py:340-363`,
  `tests/unit/test_body_verifier_wiring.py:451-463`).
- **SHIPPED criterion advanced:** specialized criterion (c) evidence accuracy;
  universal documented-contract criterion.
- **collision:** all three files are campaign/orchestrator surfaces, and
  `campaign.jsonl` is already a shared append-only ledger. The orchestrator must
  serialize this batch after other layer reports/ledger appends
  (`docs/plans/plan-audit-remediation-campaign-2026-07-14.md:237-248`).

### Batch RB-CERTIFY — re-bless Runtime Spine + Bodies

- **gaps/order:** after RB-AUTHZ, RB-BOUNDARIES, and RB-COUNT; closes RTB-03 and
  records RTB-04/05 as retained green controls.
- **frozen file scope:**
  - `analysis/layers-to-shipped-2026-07-16/certify-runtime-bodies.md`
- **executor:** `claude`.
- **proof test:** paste output from the real-Postgres `run_agent` restart/incident
  test; the ADR-039 bypass suite; body declaration, stripped-verifier, and
  backend suites; and a source audit showing no production
  `allow_uncontainerized=True`. The current baseline is `1 passed` for branch F's
  Postgres primitive and `217 passed` for the focused main ADR-039/Bodies suites
  (`c3-batch-F:packages/lab-platform/tests/test_authz_persistence.py:107-155`;
  `tests/unit/security/test_adr039_containerization.py:50-90`;
  `tests/unit/test_body_verifier_wiring.py:79-131`,
  `tests/unit/test_body_verifier_wiring.py:337-463`).
- **SHIPPED criterion advanced:** all specialized criteria (a)-(c) and the
  G-certify evidence requirement
  (`docs/plans/plan-layers-to-shipped-2026-07-16.md:177-189`).
- **collision:** no source collision; the final campaign disposition/maturity
  map remains orchestrator-owned and must consume this certification artifact
  rather than be edited by this batch
  (`docs/plans/plan-layers-to-shipped-2026-07-16.md:190-191`).
