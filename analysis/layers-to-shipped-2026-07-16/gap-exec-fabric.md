# Execution Fabric (serve + route) — gap to SHIPPED

Audit basis: repository `main` at `504b6fbb` (commit `504b6fbb`), with the shared dirty tree treated as
read-only. The inventory is a head-start, not the verdict: it labels the four-engine
plane SHIPPED but the broader tier layer PARTIAL; the code audit below confirms the
plane exists while finding additional real-path, classification, and enforcement gaps
(`analysis/platform-charter-2026-07-16/inventory-c-certify-deploy-operate.md:23-27`).

## 1. Current contract

- The declared serving contract is a four-engine plane: every client calls the
  OpenAI-compatible LiteLLM front door, which routes to direct Ollama, VRAM-managed
  llama-swap/llama.cpp, llama-swap-managed SGLang, or Ollama Cloud. The two canonical
  routing artifacts are `conf/serving/litellm-config.yaml` and
  `conf/serving/llama-swap.yaml` (ADR-018:38-64). The active config contains direct
  local aliases, an active `qwen3-4b-awq` SGLang alias, and active Ollama Cloud aliases
  (`conf/serving/litellm-config.yaml:119-128`, `conf/serving/litellm-config.yaml:134-149`,
  `conf/serving/litellm-config.yaml:288-329`; `conf/serving/llama-swap.yaml:271-292`).
- The public Python completion interfaces are `lab_completion`, `call_via_harness`, and
  `lab_chat_completion`; all converge on `_post_chat`, which classifies layer and tier,
  checks spend before the HTTP request, records cost afterward, and emits frontier audit
  data for calls it recognizes as frontier
  (`packages/lab-platform/src/lab/platform/litellm_client.py:2-32`,
  `packages/lab-platform/src/lab/platform/litellm_client.py:216-307`). The legacy core
  client delegates to that audited chokepoint, and the agent runtime uses the harness
  path or the same audited fallback (`packages/lab-core/src/lab/core/llm.py:22-68`;
  `packages/lab-platform/src/lab/platform/agent_runtime.py:144-216`).
- Model tier is currently inferred from names: `-cloud` is tier 1, `-frontier` is tier
  2, an override table may intervene, and every other/unknown name becomes tier 0
  (`packages/lab-platform/src/lab/platform/model_tier.py:36-53`). Layer classification
  is a different hardcoded hint/regex path and defaults unknown names to cloud
  (`packages/lab-platform/src/lab/platform/litellm_client.py:61-91`;
  `packages/lab-platform/src/lab/platform/frontier_audit.py:48-60`). The supposedly
  canonical classification/weight data is also a static Python table whose own contract
  tells maintainers to cross-check it manually against serving YAML
  (`packages/lab-observability/src/lab/observability/model_catalog.py:1-26`,
  `packages/lab-observability/src/lab/observability/model_catalog.py:35-80`).
- Spend authority is a Postgres-backed per-actor/per-day check. Tier 0 short-circuits;
  tier 1/2 read actor-specific or `*` caps, refuse once recorded spend is already at the
  cap, and record positive response cost afterward
  (`packages/lab-platform/src/lab/platform/spend.py:82-140`,
  `packages/lab-platform/src/lab/platform/spend.py:143-194`). Migration 010 seeds
  unlimited tier 0, $2/day tier 1, and $5/day tier 2
  (`packages/lab-core/src/lab/migrations/010_actor_spend.sql:30-46`). Private routing is
  currently actor-name based: `steward` plus `personal-`, `finance-`, and `private-`
  prefixes are local-only (`packages/lab-platform/src/lab/platform/spend.py:27-41`,
  `packages/lab-platform/src/lab/platform/spend.py:71-75`).
- Frontier recognition and tier authority are not one contract. Frontier models are
  recognized by regex; `assert_frontier_allowed` only warns unless
  `LAB_FRONTIER_STRICT=1`, and there is no active frontier entry in the serving roster
  (`packages/lab-platform/src/lab/platform/frontier_audit.py:18-30`,
  `packages/lab-platform/src/lab/platform/frontier_audit.py:101-129`;
  `conf/serving/litellm-config.yaml:14-458`). This is staler than the inventory's
  “requires opt-in” phrasing: the default code path is a soft warning, not opt-in
  enforcement (`analysis/platform-charter-2026-07-16/inventory-c-certify-deploy-operate.md:24`;
  `packages/lab-platform/src/lab/platform/frontier_audit.py:107-129`).
- Real calls do exist in integration tests for selected local and tier-1 aliases, but
  they skip when the proxy/key is unavailable and are per-model harness tests rather
  than a required tier/engine certification matrix
  (`tests/integration/test_call_via_harness_e2e.py:1-33`,
  `tests/integration/test_call_via_harness_e2e.py:36-75`). The only llama-swap roster
  integration test checks `GET /v1/models`, skips when the service is absent, and reads
  the obsolete `conf/llama-swap.yaml` path rather than the canonical
  `conf/serving/llama-swap.yaml` (`tests/integration/test_llama_swap_health.py:1-11`,
  `tests/integration/test_llama_swap_health.py:39-57`; ADR-018:61-67).
- The contract currently documents the plane itself as SHIPPED but the broader
  Execution Fabric as PARTIAL because frontier is inert, SGLang is unvalidated, and
  owned cloud serving is Phase N (`docs/charter.md:184-191`).

## 2. The SHIPPED bar for this layer

Execution Fabric is SHIPPED only when all five specialized criteria are met:

1. Every tier is actively serving or structurally ready, and a passing smoke proves a
   real call reaches it (`docs/plans/plan-layers-to-shipped-2026-07-16.md:247-250`).
2. SGLang has either a corrected-parser BFCL revalidation at N>=8 under ADR-015, or an
   enforced refusal of quality-sensitive certified traffic
   (`docs/plans/plan-layers-to-shipped-2026-07-16.md:249-251`; ADR-015:28-37).
3. A provider-neutral route policy and a reproducible cross-tier equivalence test exist
   (`docs/plans/plan-layers-to-shipped-2026-07-16.md:251-252`).
4. Model rosters are derived from live config, not hardcoded lists
   (`docs/plans/plan-layers-to-shipped-2026-07-16.md:251-253`).
5. Spend caps and the private-workload floor are enforced, with a real refusal test
   (`docs/plans/plan-layers-to-shipped-2026-07-16.md:252-253`).

The universal bar additionally requires a complete public contract, mechanical rather
than opt-in enforcement, real-path tests, no known correctness gap, adequate promised
coverage, relevant certification, and contract-level documentation
(`docs/plans/plan-layers-to-shipped-2026-07-16.md:53-77`).

## 3. Gap list

### `{id: EXEC-01, title: Replace name heuristics with one live serving catalog}`

- **class:** `correctness`
- **evidence:** ADR-026 requires per-route tier metadata in the LiteLLM config, but the
  active entries have no tier/provider/backend/certification labels; runtime instead
  uses suffixes, regexes, and static tables (ADR-026:103-110, ADR-026:174-184;
  `conf/serving/litellm-config.yaml:288-329`;
  `packages/lab-platform/src/lab/platform/model_tier.py:36-53`;
  `packages/lab-observability/src/lab/observability/model_catalog.py:25-26`). Those
  independent classifiers already disagree: `qwen3-coder-480b-cloud` is asserted to be
  frontier by layer tests but is tier 1 by the `-cloud` tier rule
  (`tests/unit/platform/test_litellm_client.py:80-93`;
  `tests/unit/test_model_tier.py:23-33`). Unknown models are even more dangerous: layer
  classification defaults them to cloud while spend tier defaults them to free/local
  (`packages/lab-platform/src/lab/platform/litellm_client.py:78-91`;
  `packages/lab-platform/src/lab/platform/model_tier.py:39-53`).
- **size:** `M` — 3 code-loop rounds (typed config loader + metadata migration; consumer
  cutover; drift/fail-closed tests).
- **risk:** A paid/frontier route can be assigned the wrong cap, privacy rule, audit
  posture, or scoreboard tier; a removed alias can remain advertised by a stale roster
  (`packages/lab-platform/src/lab/platform/litellm_client.py:249-264`;
  `packages/lab-observability/src/lab/observability/model_catalog.py:1-14`).
- **blocks:** `[EXEC-03, EXEC-04, EXEC-06, EXEC-07, EXEC-08, EXEC-09]`.
- **executor:** `codex`.

### `{id: EXEC-02, title: Make configured fallbacks preserve tier and size regime}`

- **class:** `correctness`
- **evidence:** ADR-018 says fallbacks never cross size regimes and are cloud-tier only,
  yet the active fallback for `gpt-oss-120b-cloud` ends at local
  `qwen3-14b-q4` (`ADR-018:73-78`; `conf/serving/litellm-config.yaml:499-507`).
- **size:** `S` — 1 code-loop round (config repair plus config-level invariant test).
- **risk:** A request can silently change tier, capability, privacy location, and the
  system under test, invalidating both policy and experimental comparability
  (`ADR-018:73-78`).
- **blocks:** `[EXEC-03, EXEC-08, EXEC-09]`.
- **executor:** `codex`.

### `{id: EXEC-03, title: Add a provider-neutral route-policy contract and route receipt}`

- **class:** `contract-completion`
- **evidence:** The public call requires a concrete model alias and writes that alias
  directly into the request; it has no capability/privacy/cost/certification policy
  object and returns only the backend response (`packages/lab-platform/src/lab/platform/litellm_client.py:310-352`).
  LiteLLM has alias-specific fallbacks, but no lab-level resolver that chooses among
  equivalent providers/tiers under declared constraints
  (`conf/serving/litellm-config.yaml:499-515`). The inventory independently identifies
  provider-neutral policy and reproducible equivalence as missing
  (`analysis/platform-charter-2026-07-16/inventory-c-certify-deploy-operate.md:53`).
- **size:** `L` — 4 code-loop rounds (typed policy/decision/receipt; deterministic
  resolver; chokepoint integration; compatibility and policy-property tests).
- **risk:** Provider migration remains an alias-edit convention; callers cannot ask for
  “local-only,” “tier <= 1,” “certified only,” or “cost <= X” in one enforceable form,
  and evidence cannot prove which route/fallback actually served a claim
  (ADR-035:193-195; `packages/lab-platform/src/lab/platform/litellm_client.py:332-352`).
- **blocks:** `[EXEC-04, EXEC-05, EXEC-06, EXEC-07, EXEC-08, EXEC-09, Bundle campaign route-policy serialization]`.
- **executor:** `claude`.

### `{id: EXEC-04, title: Enforce the SGLang quality-sensitive traffic guard}`

- **class:** `enforcement`
- **evidence:** The corrected `--tool-call-parser qwen` lane is active and callable
  (`conf/serving/llama-swap.yaml:271-292`;
  `conf/serving/litellm-config.yaml:119-128`), but ADR-015 withdrew its headline and
  says not to route quality-sensitive sweeps until a corrected-parser N>=8 rerun lands
  (ADR-015:28-37). The candidate N=16 BFCL config exists and even comments that the arm
  is kept off the agent path, but no runtime policy enforces that prose
  (`conf/sweep/cand-cap-qwen3-4b-awq.yaml:1-15`,
  `conf/sweep/cand-cap-qwen3-4b-awq.yaml:17-31`); any caller can pass the alias to
  `lab_completion` (`packages/lab-platform/src/lab/platform/litellm_client.py:310-352`).
- **size:** `M` — 2 code-loop rounds (catalog certification state + policy refusal;
  bypass/regression tests).
- **risk:** Unvalidated, previously zero-pass/truncated output can enter a certified
  measurement and contaminate a deployable claim (ADR-015:28-37).
- **blocks:** `[EXEC-08, EXEC-09]`.
- **executor:** `claude`.

Decision: close this campaign gap with the enforced guard. A later corrected-parser
N>=8 BFCL run may promote the route and remove the guard; the existing N=16 config is
the appropriate starting point, but revalidation is not required to call this layer
SHIPPED because the governing specialized bar explicitly permits the enforced-guard
branch (`docs/plans/plan-layers-to-shipped-2026-07-16.md:249-251`;
`conf/sweep/cand-cap-qwen3-4b-awq.yaml:12-31`).

### `{id: EXEC-05, title: Resolve Tier-2 readiness and make frontier admission hard}`

- **class:** `contract-completion`
- **evidence:** Tier 2 is provider-TBD under ADR-026 and has capability/cost/stability/
  audit criteria, while the active serving config has no frontier route
  (ADR-026:137-153; `conf/serving/litellm-config.yaml:14-458`). The current audit guard
  warns by default and hard-fails only under an environment opt-in
  (`packages/lab-platform/src/lab/platform/frontier_audit.py:107-129`), contradicting
  ADR-035's later text claiming an enabled+actor-allowlist hard guard
  (ADR-035:270-288).
- **size:** `L` — 2 code-loop rounds after the owner decision (route metadata, hard
  admission, and a paid real-call smoke); the decision itself is 0 code-loop rounds.
- **risk:** Without a provider choice/credential authorization no real-call proof can
  make tier 2 structurally ready; if a route is added under today's code, frontier and
  spend classifiers can disagree and the supposed scarcity gate defaults open
  (`packages/lab-platform/src/lab/platform/model_tier.py:36-53`;
  `packages/lab-platform/src/lab/platform/frontier_audit.py:107-129`).
- **blocks:** `[EXEC-08, EXEC-09, final Execution Fabric certification]`.
- **executor:** `human` (choose the provider that satisfies ADR-026 and authorize the
  paid smoke; Claude implements only after that decision).

Owner decision required: either (A) select one Tier-2 route satisfying ADR-026 and
authorize a bounded smoke, or (B) explicitly amend the specialized bar to exclude an
unfilled tier. Under the governing bar as written, silently leaving Tier 2 inert is not
SHIPPED (`docs/plans/plan-layers-to-shipped-2026-07-16.md:247-250`).

### `{id: EXEC-06, title: Carry authenticated workload privacy and tier ceilings to every call}`

- **class:** `enforcement`
- **evidence:** ADR-026's local-only floor includes constraint-suite work, operator-private
  data, and any safety-category cell, and every body is supposed to declare a maximum
  tier (ADR-026:112-135, ADR-026:155-172). The implementation checks only actor names
  (`packages/lab-platform/src/lab/platform/spend.py:27-41`,
  `packages/lab-platform/src/lab/platform/spend.py:120-140`). Sweep preflight derives an
  actor from the experiment slug, but the actual sweep transport omits actor and falls
  through to the core client's shared `core-llm` default
  (`packages/lab-sweep/src/lab/sweep/preflight.py:377-423`;
  `packages/lab-sweep/src/lab/sweep/runner/transport.py:232-259`;
  `packages/lab-core/src/lab/core/llm.py:29-44`). Thus preflight identity and per-call
  spend identity are not the same contract; this is an inference directly from those
  call signatures.
- **size:** `L` — 3 code-loop rounds (typed workload context; runtime/sweep propagation;
  fail-closed and spoof-resistance tests).
- **risk:** Renaming an actor or using a safety/constraint workload whose slug lacks a
  private prefix can send protected data off-box; body max-tier declarations are not
  mechanically binding (ADR-026:112-172).
- **blocks:** `[EXEC-07, EXEC-08, EXEC-09, Runtime Spine re-verification]`.
- **executor:** `claude`.

### `{id: EXEC-07, title: Enforce daily spend at the authoritative boundary}`

- **class:** `enforcement`
- **evidence:** The pre-call check refuses only when already-recorded spend is `>= cap`;
  it does not reserve or include the next call's maximum cost
  (`packages/lab-platform/src/lab/platform/spend.py:120-140`), although ADR-026 requires
  a call that *would exceed* the cap to be refused before HTTP (ADR-026:82-101).
  Post-call recording is exception-suppressed
  (`packages/lab-platform/src/lab/platform/litellm_client.py:300-305`), and an unknown
  price resolves to zero at the chokepoint
  (`packages/lab-platform/src/lab/platform/litellm_client.py:194-213`;
  `packages/lab-observability/src/lab/observability/cost.py:116-153`). Concurrent calls
  therefore race on a read-then-call-then-write sequence; that race is an inference from
  the separated check and record operations
  (`packages/lab-platform/src/lab/platform/spend.py:120-194`). Finally, the repo's own
  invariant registry classifies mandatory use of the audited client as SOFT and records
  raw-call bypasses (`docs/registries/invariants.md:20-31`); LiteLLM itself is exposed on
  loopback with the master-key surface and no platform admission callback
  (`services/compose.yml:119-143`).
- **size:** `L` — 5 code-loop rounds (atomic reservation/finalization; complete paid-route
  price metadata; scoped-key or gateway boundary; concurrency/retry/bypass real tests;
  operational migration).
- **risk:** A single large call or concurrent burst can overshoot a cap, a missing rate
  can make paid calls free in the ledger, and direct proxy use can bypass both cap and
  privacy policy while still spending money (ADR-026:65-80,
  ADR-026:192-204).
- **blocks:** `[EXEC-08, EXEC-09, Runtime Spine re-verification]`.
- **executor:** `claude`.

### `{id: EXEC-08, title: Add a reproducible cross-tier equivalence certificate}`

- **class:** `certification`
- **evidence:** Existing real-call tests exercise a cloud “PONG” and local arithmetic as
  separate cases, not the same frozen request, policy, semantic oracle, and route receipt
  across tiers (`tests/integration/test_call_via_harness_e2e.py:36-75`). No
  provider-neutral resolver or route receipt currently exists (EXEC-03 evidence;
  `packages/lab-platform/src/lab/platform/litellm_client.py:310-352`). The governing bar
  specifically requires reproducible cross-tier equivalence
  (`docs/plans/plan-layers-to-shipped-2026-07-16.md:251-252`).
- **size:** `M` — 2 code-loop rounds (frozen deterministic fixtures/oracle; real T0/T1
  run plus T2 when filled, persisted receipt, repeatability check).
- **risk:** A provider/tier change may alter request semantics, tool-call shape, fallback,
  or result while the platform reports it as a routing-only substitution
  (ADR-035:193-195).
- **blocks:** `[EXEC-09, final Execution Fabric certification]`.
- **executor:** `codex`.

### `{id: EXEC-09, title: Certify every engine/tier with mandatory real-call smokes}`

- **class:** `coverage`
- **evidence:** The llama-swap test is roster-only, skip-capable, and points at the old
  config path (`tests/integration/test_llama_swap_health.py:1-11`,
  `tests/integration/test_llama_swap_health.py:39-57`). Selected local/cloud E2Es are
  also skip-capable (`tests/integration/test_call_via_harness_e2e.py:22-33`). An active
  E2E still targets `llama-3.3-70b-q4-local`, although the active serving config says
  that route was removed (`tests/integration/test_model_harness_llama_3_3_70b_e2e.py:1-36`;
  `conf/serving/litellm-config.yaml:130-132`). There is no one non-skipping certification
  driver proving representative real completions through direct Ollama, llama-swap,
  SGLang, tier-1 cloud, and the structurally-ready tier-2 route; the universal bar rejects
  mock/structural smoke substitution (`docs/plans/plan-layers-to-shipped-2026-07-16.md:62-64`).
- **size:** `L` — 3 code-loop rounds (config-driven matrix; engine/route receipts and
  no-skip certify mode; one full paid/GPU certification run and artifact).
- **risk:** A healthy `/v1/models` endpoint or mocked request can pass while an engine,
  alias, parser, credential, or cloud upstream is unable to produce a real response
  (`tests/integration/test_llama_swap_health.py:30-73`).
- **blocks:** `[EXEC-10, final Execution Fabric certification]`.
- **executor:** `claude`.

### `{id: EXEC-10, title: Reconcile the Execution Fabric contract and explicit deferrals}`

- **class:** `cleanup`
- **evidence:** ADR-018 still says the move to `conf/serving/` is future work even though
  the canonical paths are already there, and its route list still includes a removed
  70B lane (ADR-018:50-71; `conf/serving/litellm-config.yaml:130-132`). ADR-035 claims a
  hard two-variable frontier guard that the current module no longer implements
  (ADR-035:270-288; `packages/lab-platform/src/lab/platform/frontier_audit.py:107-129`).
  The universal bar requires the contract and deliberate exclusions to be documented
  (`docs/plans/plan-layers-to-shipped-2026-07-16.md:73-74`).
- **size:** `S` — 1 code-loop round after certification.
- **risk:** Operators and future agents will implement against obsolete paths, routes,
  and guard semantics, or misread a Phase-N absence as an accidental omission
  (ADR-018:61-71; ADR-035:138-154).
- **blocks:** `[final campaign disposition/maturity-map update]`.
- **executor:** `claude`.

Self-host disposition: **explicitly defer to the named “Execution Fabric Phase-N
Self-host Infrastructure” successor campaign.** It does not gate this SHIPPED campaign:
ADR-035 makes it an eventual owned-hardware/upstream swap and explicitly says it is not
on the current critical path; immediate self-hosting was rejected for sequencing and
missing hardware (ADR-035:138-154, ADR-035:244-248). EXEC-10 must record this disposition
at the contract level; a silent omission would violate the campaign completeness gate
(`docs/plans/plan-layers-to-shipped-2026-07-16.md:48-51`).

## 4. Pending-credit reconciliation

No unmerged campaign branch closes an Execution Fabric gap:

- `c3-batch-F` is authz-ratchet persistence (`05b80ddf`): its diff is migration 027,
  `authz.py`, and authz tests. It closes Runtime Spine credit, not serving/routing
  (commit `05b80ddf`; `docs/plans/plan-layers-to-shipped-2026-07-16.md:95-98`). It does
  create a migration-number sequencing constraint for EXEC-07.
- `c3-batch-D` is EXP-051 contextual-retrieval admission scaffolding (`a2ac2678`), with
  retrieval config/data/builder/tests only; it closes no gap here (commit `a2ac2678`;
  `docs/plans/plan-layers-to-shipped-2026-07-16.md:214-218`).
- `c3-batch-G` is tau2/MemoryBench external-loader scaffolding (`4efa27a8`), confined to
  `lab-eval` loaders/tests; it closes no gap here (commit `4efa27a8`;
  `docs/plans/plan-layers-to-shipped-2026-07-16.md:210-213`).
- `c3-batch-B` consolidates the GPU lease onto `lab.core` (`68d52ef6`); it is adjacent
  serving substrate but does not supply live tier smokes, routing policy, roster,
  SGLang quality admission, or spend/privacy enforcement (commit `68d52ef6`;
  `docs/plans/plan-layers-to-shipped-2026-07-16.md:341-343`). Merge it in Wave 0 before
  the real engine matrix so certification runs on the canonical lease implementation
  (`docs/plans/plan-layers-to-shipped-2026-07-16.md:341-346`).

## 5. Is it secretly bigger?

Yes. EXEC-07 looks like “add one refusal test,” but it is L: the current design checks an
incomplete ledger before the call, suppresses the write after the call, and relies on a
soft source linter while the proxy remains directly reachable; making the cap impossible
to bypass requires an atomic reservation/finalization protocol plus a scoped-key or
gateway boundary (`packages/lab-platform/src/lab/platform/spend.py:120-194`;
`packages/lab-platform/src/lab/platform/litellm_client.py:300-305`;
`docs/registries/invariants.md:25-31`; `services/compose.yml:119-143`). EXEC-06 is also
larger than its actor-prefix surface suggests because the promised floor depends on
suite/evaluator/body context that is not present at the current call boundary
(ADR-026:112-172; `packages/lab-core/src/lab/core/llm.py:29-44`). Together EXEC-03,
EXEC-06, and EXEC-07 make this layer a small sub-campaign (roughly four dependent build
batches plus live certification), not config cleanup. The certificate-to-deployed-digest
controller belongs to Trust Spine/Bundle promotion, not this layer
(`analysis/platform-charter-2026-07-16/inventory-c-certify-deploy-operate.md:49-50`).
Persisting this route policy inside the immutable Agent-System Bundle is
**`→bundle-campaign`**; Execution Fabric owns the standalone policy/resolver/receipt now,
while the Bundle campaign owns binding it into the versioned deployable artifact
(`docs/plans/plan-layers-to-shipped-2026-07-16.md:100-105`;
`analysis/platform-charter-2026-07-16/inventory-c-certify-deploy-operate.md:79`). Heddle's
operator projection of the live roster belongs to Heddle/operate; this layer owns the
authoritative catalog API it should consume (`packages/lab-heddle/src/lab/heddle/server/labops.py:84-106`).
Nothing in this plan designs the final Heddle UI, rebuilds the killed general
orchestrator, or adds the per-agent KB: Decisions H/O/K leave those respectively on a
separate design track, killed pending a new pre-registered experiment, and deferred to
the Bundle campaign (`docs/plans/plan-layers-to-shipped-2026-07-16.md:107-126`).

## 6. The build plan

The order below follows the `blocks` edges. File sets are disjoint between batches; a
later batch consumes earlier public interfaces without reopening their files. The
campaign requires Wave-0 reconciliation before builds and permits Execution Fabric to
run alongside Runtime/Trust only where files do not collide
(`docs/plans/plan-layers-to-shipped-2026-07-16.md:341-357`).

### Gate H0 — Tier-2 owner decision (no files)

- **Frozen scope:** no repository files.
- **Executor:** `human`.
- **Decision/proof:** choose a Tier-2 provider satisfying ADR-026's four criteria and
  authorize one bounded real smoke, or amend the specialized bar to exclude an unfilled
  tier (ADR-026:137-153; `docs/plans/plan-layers-to-shipped-2026-07-16.md:247-250`).
- **Advances:** EXEC-05; SHIPPED criterion (a).

### Batch EX-A — live catalog + safe routing config

- **Gaps:** EXEC-01, EXEC-02, code half of EXEC-05.
- **Frozen file scope:**
  - `conf/serving/litellm-config.yaml`
  - `packages/lab-platform/src/lab/platform/serving_catalog.py` (new)
  - `packages/lab-platform/src/lab/platform/model_tier.py`
  - `packages/lab-observability/src/lab/observability/model_catalog.py`
  - `tests/unit/platform/test_serving_catalog.py` (new)
  - `tests/unit/test_model_tier.py`
  - `tests/unit/test_model_catalog.py`
- **Executor:** `codex`.
- **Build:** put typed tier/layer/provider/backend/size/certification/cost metadata on
  every active alias; make the loader reject missing/duplicate/unknown metadata; derive
  public rosters and `classify_tier` from it; remove the cross-tier fallback. If H0 picks
  Tier 2, add its structurally-ready alias disabled by hard policy until its smoke.
- **Proof:** unit tests parse the real config and assert every active alias has one tier,
  one engine/provider, and paid-route cost metadata; unknown aliases fail closed; all
  fallback edges preserve tier and size regime. This directly tests the config contract
  ADR-018 assigns to the two serving files (ADR-018:61-78).
- **Advances:** SHIPPED criteria (a), (c), and (d).
- **Collisions:** `model_tier.py` is consumed by Trust Spine (`trust.py` imports it), so
  Trust tests must run after this batch even though Trust should not edit the file
  (`packages/lab-platform/src/lab/platform/trust.py:275-303`). Do not absorb the untracked
  media `model_registry.py`; that is a different license/weight registry and is owned by
  the Media campaign (`analysis/platform-charter-2026-07-16/inventory-b-knowledge-media.md:34`).

### Batch EX-B — policy, frontier guard, and atomic ledger primitives

- **Gaps:** EXEC-03 primitives, EXEC-04, EXEC-06 primitives, EXEC-07 ledger half.
- **Frozen file scope:**
  - `packages/lab-platform/src/lab/platform/route_policy.py` (new)
  - `packages/lab-platform/src/lab/platform/spend.py`
  - `packages/lab-platform/src/lab/platform/frontier_audit.py`
  - `packages/lab-core/src/lab/migrations/028_execution_spend_reservation.sql` (new)
  - `tests/unit/platform/test_route_policy.py` (new)
  - `tests/unit/test_spend.py`
  - `tests/unit/platform/test_spend_idempotency.py`
  - `tests/unit/platform/test_frontier_audit.py`
- **Executor:** `claude` (policy/security/transaction semantics).
- **Build:** define frozen `RoutePolicy`, `WorkloadContext`, `RouteDecision`, and
  `RouteReceipt` contracts; make certified traffic reject unvalidated SGLang; make
  frontier default-deny with explicit scoped authorization; add transactional spend
  reservation/finalization so concurrent calls cannot cross the daily ceiling.
- **Proof:** property tests cover deterministic selection and no policy relaxation;
  tests refuse certified->SGLang, private/safety/constraint->cloud, body-max-tier
  violations, frontier without authorization, a next call whose reservation would cross
  the cap, and concurrent reservations at the boundary. ADR-026 requires refusal before
  HTTP (`ADR-026:79-101`, `ADR-026:155-172`).
- **Advances:** SHIPPED criteria (b), (c), and (e).
- **Collisions:** merge `c3-batch-F` first because it takes migration 027; this batch
  deliberately reserves 028 (commit `05b80ddf`; campaign plan lines 341-343). Security
  semantics require Claude review at merge
  (`docs/plans/plan-layers-to-shipped-2026-07-16.md:165-175`).

### Batch EX-C — authoritative scoped-key/gateway boundary

- **Gaps:** EXEC-07 boundary half; EXEC-05 hard frontier admission.
- **Frozen file scope:**
  - `packages/lab-platform/src/lab/platform/execution_gateway.py` (new)
  - `packages/lab-platform/src/lab/platform/execution_gateway_main.py` (new)
  - `packages/lab-platform/pyproject.toml`
  - `services/compose.yml`
  - `conf/agents/text-only.yaml`
  - `conf/agents/text-only-litellm.yaml`
  - `conf/agents/text-only-litellm-with-lab.yaml`
  - `conf/agents/research-assistant.yaml`
  - `conf/agents/with-pddl-solver.yaml`
  - `conf/agents/with-lean.yaml`
  - `conf/agents/diffusion-tools.yaml`
  - `tests/integration/test_execution_gateway_refusal.py` (new)
- **Executor:** `claude`.
- **Build:** make the gateway/scoped-key surface the only LiteLLM credential available
  to agent containers; keep the master-key path operator-only as an explicit break-glass
  path; enforce EX-B policy and reservations before forwarding to the existing
  digest-pinned LiteLLM service. The need for this batch follows from the current soft
  chokepoint invariant and direct proxy surface (`docs/registries/invariants.md:25-31`;
  `services/compose.yml:119-143`).
- **Proof:** a real direct cloud request through the gateway at exhausted cap is refused
  before upstream usage changes; a private/safety context is refused; a container has no
  credential/network route that can call LiteLLM directly; an authorized local request
  succeeds. No mocks for proxy/DB/network.
- **Advances:** SHIPPED criteria (a) and (e).
- **Collisions:** `packages/lab-platform/pyproject.toml` is a likely collision with the
  active Media cross-package registry extraction, and `conf/agents/diffusion-tools.yaml`
  is Media-owned; sequence EX-C after that session lands or split those two files into a
  serial merge handoff
  (`analysis/platform-charter-2026-07-16/inventory-b-knowledge-media.md:34`;
  `docs/plans/plan-layers-to-shipped-2026-07-16.md:350-352`). `services/compose.yml` is a
  global operational collision point; no other layer batch may edit it concurrently.

### Batch EX-D — wire policy through every runtime/sweep call

- **Gaps:** EXEC-03 integration, EXEC-04, EXEC-06, EXEC-07 client half.
- **Frozen file scope:**
  - `packages/lab-platform/src/lab/platform/litellm_client.py`
  - `packages/lab-core/src/lab/core/llm.py`
  - `packages/lab-platform/src/lab/platform/agent_runtime.py`
  - `packages/lab-sweep/src/lab/sweep/config.py`
  - `packages/lab-sweep/src/lab/sweep/preflight.py`
  - `packages/lab-sweep/src/lab/sweep/runner/transport.py`
  - `packages/lab-sweep/src/lab/sweep/runner/cells.py`
  - `packages/lab-sweep/src/lab/sweep/runner/bfcl_cell.py`
  - `packages/lab-sweep/src/lab/sweep/runner/persistence.py`
  - `scripts/lint_lab_gates.py`
  - `tests/unit/platform/test_litellm_chokepoint.py`
  - `tests/unit/platform/test_call_via_harness.py`
  - `tests/unit/platform/test_agent_runtime_harness_routing.py`
  - `tests/unit/test_sweep_preflight.py`
  - `tests/unit/test_runner_critical_paths.py`
  - `tests/unit/scripts/test_lint_lab_gates_completion.py`
- **Executor:** `claude`.
- **Build:** require policy + authenticated workload context at the public chokepoint;
  preserve a narrow explicit research/break-glass API; return/persist route receipts;
  propagate the same experiment actor, suite/category privacy, body max tier, and
  certification intent from preflight through every cell/call; eliminate `core-llm`
  identity fallback for sweep traffic. This directly closes the identity split visible
  today (`packages/lab-sweep/src/lab/sweep/preflight.py:377-423`;
  `packages/lab-sweep/src/lab/sweep/runner/transport.py:232-259`).
- **Proof:** unit/contract tests show every public entry point reaches policy exactly
  once, refused requests never reach HTTP, actual sweep actor equals ledger actor, route
  receipts survive persistence, SGLang/frontier/private/max-tier bypasses fail, and no
  unscoped legacy default silently proceeds.
- **Advances:** SHIPPED criteria (b), (c), and (e).
- **Collisions:** `agent_runtime.py` is Runtime Spine/Heddle-sensitive; merge only after
  Runtime re-verification and `c3-batch-F`. `preflight.py` is likely Trust Spine's numeric
  enforcement file; sequence after the Trust batch instead of parallel editing. The
  campaign already warns that composition/runtime seams must serialize
  (`docs/plans/plan-layers-to-shipped-2026-07-16.md:344-349`).

### Batch EX-E — real-path equivalence and engine/tier certification

- **Gaps:** EXEC-05 smoke, EXEC-08, EXEC-09.
- **Frozen file scope:**
  - `tests/integration/test_llama_swap_health.py`
  - `tests/integration/test_model_harness_llama_3_3_70b_e2e.py`
  - `tests/integration/test_execution_fabric_real_paths.py` (new)
  - `tests/integration/test_execution_fabric_equivalence.py` (new)
  - `scripts/certify_execution_fabric.py` (new)
  - `analysis/layers-to-shipped-2026-07-16/cert-exec-fabric.md` (generated evidence)
- **Executor:** `claude`.
- **Build:** fix config-path and dead-route staleness; derive representatives from the
  EX-A catalog; in certify mode forbid skips and make real calls through direct Ollama,
  llama-swap/llama.cpp, SGLang (non-certified traffic), tier-1 cloud, and H0's tier-2
  structurally-ready route; run the same deterministic semantic/tool fixture through
  each permitted tier and persist policy + selected-route receipts.
- **Proof:** `certify_execution_fabric.py` exits nonzero on any skip/missing tier/engine,
  any route-receipt mismatch, or failed equivalence oracle; the generated artifact pastes
  command output and sanitized receipts. This is the real-path standard required by the
  universal and specialized bars (`docs/plans/plan-layers-to-shipped-2026-07-16.md:62-64`,
  `docs/plans/plan-layers-to-shipped-2026-07-16.md:247-253`).
- **Advances:** SHIPPED criteria (a), (c), and certification.
- **Collisions:** this batch needs exclusive GPU/serving ownership while it runs, but its
  files are disjoint from other layer builds. Run after `c3-batch-B` so the GPU lease
  implementation is canonical (commit `68d52ef6`).

### Batch EX-F — contract reconciliation and deferral record

- **Gaps:** EXEC-10.
- **Frozen file scope:**
  - `docs/adr/ADR-015-sglang-serving.md`
  - `docs/adr/ADR-018-inference-plane.md`
  - `docs/adr/ADR-026-cost-gated-tier-authority-for-cloud-actors.md`
  - `docs/adr/ADR-035-open-source-cloud-driven-agents.md`
  - `docs/runbooks/cost-gated-tier-authority-runbook.md`
  - `docs/runbooks/frontier-tier-audit-2026-06-19.md`
- **Executor:** `claude`.
- **Build:** document the provider-neutral policy/receipt, authoritative enforcement
  boundary, live catalog, SGLang guarded state, actual frontier posture, certification
  command, and explicit Phase-N self-host successor; remove obsolete config/route/guard
  statements (ADR-018:50-71; ADR-035:270-288).
- **Proof:** docs lint plus a citation audit against the EX-E certificate; every gap has
  one terminal disposition and self-host is named deferred, satisfying the completeness
  gate (`docs/plans/plan-layers-to-shipped-2026-07-16.md:48-51`).
- **Advances:** contract documentation and all five criteria's inherited boundary.
- **Collisions:** do not edit `docs/charter.md`, the governing campaign plan, its JSONL
  ledger, or the final maturity/disposition table in this batch. Those are central
  orchestrator files and must be updated serially after all seven layer certifications
  (`docs/plans/plan-layers-to-shipped-2026-07-16.md:353-367`).

Final handoff: after EX-F, the orchestrator—not this layer batch—updates the central
disposition/maturity map from PARTIAL to SHIPPED using the EX-E evidence link. If H0 is
unresolved or any mandatory real smoke cannot run, retain PARTIAL with EXEC-05/EXEC-09 as
the named blocker; the campaign explicitly prefers an honest blocker to an unsupported
SHIPPED assertion (`docs/plans/plan-layers-to-shipped-2026-07-16.md:177-182`).
