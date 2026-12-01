# Context Fabric — gap to SHIPPED (shared services only)

## 1. Current contract

The shared Context Fabric currently consists of several useful contracts, but not one end-to-end context contract:

- `lab.rag.ingest.build_kb()` turns provenance-bearing source documents into dense-plus-BM25 LanceDB rows and a manifest; its rows retain `source_id`, character span, and section path, while `Manifest` versions the KB/chunk formats, build recipe, models, sources, statistics, and evaluation record (`packages/lab-rag/src/lab/rag/ingest.py:1-21`, `packages/lab-rag/src/lab/rag/ingest.py:484-551`, `packages/lab-rag/src/lab/rag/manifest.py:173-217`).
- `lab.rag.index.hybrid_query()` exposes RRF or alpha fusion, optional reranking, parent expansion/deduplication, HyPE, and opt-in multi-query fan-out; reranking and multi-query are off by default (`packages/lab-rag/src/lab/rag/index.py:571-635`). Its returned `Hit` contains retrieval scores and URL/section metadata, but not the ingestion row's `source_id` or character span (`packages/lab-rag/src/lab/rag/index.py:112-140`; compare `packages/lab-rag/src/lab/rag/ingest.py:495-501`).
- The agent-facing `kb_query(kb_name, question, ...)` validates the shared-KB namespace, returns missing/error states rather than raising, delegates to `hybrid_query`, truncates text explicitly, and returns a JSON dictionary of hits (`packages/lab-agent/src/lab/agent/tools/kb_query.py:59-121`, `packages/lab-agent/src/lab/agent/tools/kb_query.py:124-180`, `packages/lab-agent/src/lab/agent/tools/kb_query.py:192-236`). It returns neither a typed context pack nor the full citeable span carried during ingestion (`packages/lab-agent/src/lab/agent/tools/kb_query.py:208-236`).
- The ten-row LanceDB defect is fixed on the current retrieval and evaluation paths: full-corpus reads use `to_lance().to_table()`, and the parent fallback was subsequently fixed and regression-tested (`packages/lab-rag/src/lab/rag/index.py:348-355`, `packages/lab-rag/src/lab/rag/index.py:497-508`, `packages/lab-rag/src/lab/rag/eval_retrieval.py:80-97`, `tests/unit/test_rag_index.py:73-135`; commits `0ff979002e35a76bf9cb8c56caa930eea3702bc8` and `8a0e75cfa690531dacd8e008533870403e85d9fe`). The inventory is current on that point, while the earlier audit's statement that the parent fallback remained unfixed is stale (`analysis/platform-charter-2026-07-16/inventory-b-knowledge-media.md:61`; stale statement at `docs/reports/2026-07-14-lab-state-audit.md:522`).
- Query rewriting has two different live shapes. The older production-reachable path is `hybrid_query(multi_query=True) -> lab.rag.expand.multi_query()`, which calls local Ollama and RRF-fuses the results (`packages/lab-rag/src/lab/rag/index.py:625-657`, `packages/lab-rag/src/lab/rag/index.py:817-882`, `packages/lab-rag/src/lab/rag/expand.py:113-158`, `packages/lab-rag/src/lab/rag/_llm_text.py:81-112`). The ADR-047 abstraction has `RawRewriter`, `HyDERewriter`, `MultiQueryRewriter`, rewrite provenance, and RRF fusion, but its default caller returns an empty string and therefore degrades to raw retrieval; only an injected caller is real (`packages/lab-rag/src/lab/rag/query_rewrite.py:189-206`, `packages/lab-rag/src/lab/rag/query_rewrite.py:214-287`, `packages/lab-rag/src/lab/rag/query_rewrite.py:574-625`). `scripts/exp057_query_rewriting.py` supplies a real audited `lab_completion` adapter for experiment runs, not for `kb_query` production calls (`scripts/exp057_query_rewriting.py:208-264`, `scripts/exp057_query_rewriting.py:574-586`).
- `AgentMemory` is a shared, per-body/per-session library object with in-memory events, Valkey-backed todos, filesystem persistence, and a string-returning `render_context(budget_tokens)` that protects active todos and the latest event (`packages/lab-platform/src/lab/platform/agent_memory.py:1-33`, `packages/lab-platform/src/lab/platform/agent_memory.py:209-245`, `packages/lab-platform/src/lab/platform/agent_memory.py:398-416`). The advertised five-turn recitation cadence is only a constant and a caller instruction, and ADR-043 itself records body adoption as a follow-up rather than a completed route (`packages/lab-platform/src/lab/platform/agent_memory.py:22-25`, `packages/lab-platform/src/lab/platform/agent_memory.py:53-55`, `docs/adr/ADR-043-agent-memory.md:42-46`). Its unit suite uses a hand-written Valkey fake rather than the real session store (`tests/unit/platform/test_agent_memory.py:1-9`, `tests/unit/platform/test_agent_memory.py:34-85`). This makes the inventory's `SHIPPED` label accurate for the bounded packing primitive, but too strong for the cadence/adoption and real-Valkey claims (`analysis/platform-charter-2026-07-16/inventory-b-knowledge-media.md:26`).
- Episodic memory exposes `remember`, `recall`, `retire`, and age eviction over Postgres/pgvector, plus `EpisodicBody`'s recall-before/run/write-after wrapper (`packages/lab-platform/src/lab/platform/memory_store.py:1-25`, `packages/lab-platform/src/lab/platform/memory_store.py:151-171`, `packages/lab-platform/src/lab/platform/memory_store.py:227-307`, `packages/lab-bodies/src/lab/bodies/episodic/__init__.py:49-115`). In the default configuration, however, the 4,096-dimensional RAG embedder does not fit the 1,024-dimensional column, so writes store `NULL` and recall becomes substring `LIKE`; the migration calls this a known follow-up (`packages/lab-platform/src/lab/platform/memory_store.py:50-54`, `packages/lab-platform/src/lab/platform/memory_store.py:104-126`, `packages/lab-core/src/lab/migrations/014_episodic_memory.sql:9-17`). Tests inject 1,024-dimensional vectors into a fake connection and explicitly make no real DB or embedder call (`tests/unit/test_memory_store.py:1-17`, `tests/unit/test_memory_store.py:231-253`, `tests/unit/test_memory_store.py:356-381`).
- No cross-layer `ContextPack` exists. Council consults accept a `task: str` and `max_tokens` and render strings (`packages/lab-council/src/lab/council/engine.py:114-131`, `packages/lab-council/src/lab/council/engine.py:220-240`). Heddle's similarly named pipeline emits a loose JSON object with Markdown, subdomain strings, and untyped sources; gather agents have no tools, and source provenance is only the worker/model identity (`packages/lab-heddle/src/lab/heddle/runs/pipelines/context_package_gen.py:58-77`, `packages/lab-heddle/src/lab/heddle/runs/pipelines/context_package_gen.py:91-94`, `packages/lab-heddle/src/lab/heddle/runs/pipelines/context_package_gen.py:223-251`). The inventory reaches the same conclusion (`analysis/platform-charter-2026-07-16/inventory-b-knowledge-media.md:63`).
- ADR-041's five prompt surfaces and ADR-043's budgeted recitation are adjacent inputs to a future pack, not a pack themselves (`docs/adr/ADR-041-context-recipe-protocol.md:100-130`, `docs/adr/ADR-043-agent-memory.md:125-166`).

The fleet-owned shared KB root is the boundary of this report. A body-owned sealed KB, body/Bundle knowledge declaration, and artifact-local retrieval namespace do not exist today and are explicitly `→bundle-campaign`; Decision K forbids implementing them here (`docs/plans/plan-layers-to-shipped-2026-07-16.md:122-126`, `analysis/platform-charter-2026-07-16/inventory-b-knowledge-media.md:30`, `analysis/platform-charter-2026-07-16/inventory-b-knowledge-media.md:54-59`).

## 2. The SHIPPED bar for this layer

In addition to the universal bar—truthful complete contract, mechanically enforced invariants, real-path tests, no known correctness debt, adequate promised coverage, applicable certification, and contract-level documentation (`docs/plans/plan-layers-to-shipped-2026-07-16.md:53-74`)—Context Fabric exits only when all four specialized criteria hold:

1. Every pre-`0ff9790` hybrid finding named by the plan—F-006, F-007, F-035, F-054—and every affected body run using `kb_query` is either re-verified on the fixed path or visibly marked `DO-NOT-CITE` (`docs/plans/plan-layers-to-shipped-2026-07-16.md:271-274`).
2. Query rewrite is wired to a real production LLM caller, its value is certified, or the feature is turned off with a recorded reason; the default no-network stub cannot stand in for production (`docs/plans/plan-layers-to-shipped-2026-07-16.md:274-276`).
3. A typed context-pack schema carries KB hits, working/episodic memory, tool evidence, provenance, and token-budget state across council and pipeline calls (`docs/plans/plan-layers-to-shipped-2026-07-16.md:276-277`).
4. Episodic memory is either validated by unparked EXP-042 or honestly and consistently scoped experimental (`docs/plans/plan-layers-to-shipped-2026-07-16.md:277-281`).

## 3. Gap list

### CF-01 — Quarantine or re-verify every pre-fix retrieval claim

`{id: CF-01, title: "Quarantine or re-verify every pre-fix retrieval claim", class: correctness, size: M (3 code-loop rounds), executor: claude}`

- **Evidence:** The source bug is closed, but evidence produced before commit `0ff979002e35a76bf9cb8c56caa930eea3702bc8` is not. F-006 and F-007 remain active with May/July verification metadata and publish hybrid/reranker conclusions (`docs/findings/F-006-rag-hybrid-wins-locals-need-kb.md:1-11`, `docs/findings/F-006-rag-hybrid-wins-locals-need-kb.md:60-118`, `docs/findings/F-007-reranker-validation-refuted.md:1-12`, `docs/findings/F-007-reranker-validation-refuted.md:67-91`). F-035 still carries `validity_passed` for a June run (`docs/findings/F-035-exp-044-contextual-retrieval-ceiling.md:50-59`, `docs/findings/F-035-exp-044-contextual-retrieval-ceiling.md:198-209`), and F-054's source run completed July 8 and remains `raw` (`docs/findings/F-054-exp-020-rag-held-out-reconfirms-f006-dependence.md:57-88`, `docs/findings/F-054-exp-020-rag-held-out-reconfirms-f006-dependence.md:211-224`). None of those dates postdates the July 14 fix (commit `0ff979002e35a76bf9cb8c56caa930eea3702bc8`).
- **Affected body-result census to disposition:** EXP-003b/F-006 (`docs/findings/F-006-rag-hybrid-wins-locals-need-kb.md:77-118`), EXP-020/F-054 (`docs/findings/F-054-exp-020-rag-held-out-reconfirms-f006-dependence.md:61-88`), EXP-053/053b/053c/053d/053e (`docs/exp/EXP-053-research-assistant-mvp.md:78-131`, `docs/exp/EXP-053b-research-assistant-l2.md:55-110`, `docs/exp/EXP-053c-research-assistant-extractor-v2.md:62-124`, `docs/exp/EXP-053d-research-assistant-citation-trust.md:65-143`, `docs/exp/EXP-053e-research-assistant-atomic-extraction-minicheck.md:73-166`), EXP-065b/F-043 (`docs/exp/EXP-065b-kb-grounded-bodies-benchmark.md:83-90`, `docs/exp/EXP-065b-kb-grounded-bodies-benchmark.md:133-168`), EXP-066's `research_pipeline` and `synthesizer` cells (`docs/exp/EXP-066-weak-bodies-n8-verdict.md:61-93`, `docs/exp/EXP-066-weak-bodies-n8-verdict.md:118-160`), and EXP-065d's attempted Mathlib `kb_query` leg (`docs/exp/EXP-065d-domain-specific-bodies-benchmark.md:210-235`). EXP-053f is not in this debt set because its recorded run is post-fix; its document reports the later completed 363-cell readout (`docs/exp/EXP-053f-research-assistant-fact-recall-bespoke.md:73`).
- **Required closure:** Write a claim-by-claim ledger that records `run timestamp`, `KB row count`, `fusion/path`, `reached hybrid_query?`, `tainted?`, and `disposition`. Apply `DO-NOT-CITE (pre-0ff9790 retrieval path)` at the finding/EXP point of citation immediately; later post-fix reruns may replace, but must not silently reinterpret, the old result. This implements the audit's own required action (`docs/reports/2026-07-14-lab-state-audit.md:574-586`, `docs/reports/2026-07-14-lab-state-audit.md:959-965`).
- **Risk:** Missing one body result leaves a publicly citeable score whose sparse half may have seen only ten rows, contaminating later certification and Bundle decisions (`docs/reports/2026-07-14-lab-state-audit.md:522-524`).
- **Blocks:** CF-02; Trust Spine evidence promotion; final Context Fabric certification.

### CF-02 — Mint one current retrieval certification on the fixed path

`{id: CF-02, title: "Mint one current retrieval certification on the fixed path", class: certification, size: L (5-7 code-loop rounds plus bounded smoke and one admitted compute run), executor: claude}`

- **Evidence:** EXP-051 remains `planned`; its own pre-registration requires a contextual/reranker comparison on Mathlib4 and a held-out miniF2F probe, and lists the contextual builder, labeled probe, perturbed twin, model availability, and pinned prepend driver as dispatch dependencies (`docs/exp/EXP-051-contextual-retrieval-quality.md:1-11`, `docs/exp/EXP-051-contextual-retrieval-quality.md:59-116`, `docs/exp/EXP-051-contextual-retrieval-quality.md:338-386`). The actual driver is real compute and records per-cell `ExpRun` evidence, but it skips absent suites/models rather than proving admission (`scripts/exp051_contextual_retrieval.py:1-48`, `scripts/exp051_contextual_retrieval.py:709-762`).
- **Required closure:** Land the c3-batch-D admission artifacts, run the mandated bounded smoke, verify every model/prompt/source hash, run the n>=100 perturbation gate, change admission only after those pass, build the frozen contextual KB, dispatch the admitted matrix, and amend EXP-051/ADR-040 with the verdict. The certification must record that the fixed full-corpus path was used; a skipped/no-runnable result is not evidence (`scripts/exp051_contextual_retrieval.py:40-48`, `scripts/exp051_contextual_retrieval.py:691-698`).
- **Risk:** Treating scaffolding or skipped cells as certification would repeat the universal bar's smoke-substitution failure and leave no post-fix retrieval result behind the shared service (`docs/plans/plan-layers-to-shipped-2026-07-16.md:62-72`).
- **Blocks:** CF-03; ADR-040/ADR-047 admission; any attempt to reclaim CF-01 findings.

### CF-03 — Complete and run the query-rewrite value gate

`{id: CF-03, title: "Complete and run the query-rewrite value gate", class: certification, size: L (6-8 code-loop rounds plus admitted compute), executor: claude}`

- **Evidence:** ADR-047 is still proposed and explicitly waits on EXP-051 then EXP-057 (`docs/adr/ADR-047-query-rewriting.md:1-11`, `docs/adr/ADR-047-query-rewriting.md:47-51`). EXP-057 is still planned and says its deployable conclusion requires its registered quality/cost/contamination gates (`docs/exp/EXP-057-query-rewriting-quality.md:399-435`). The landed driver implements only arms a-d; it defers the contextual stacking arms, H5-H7, and the contamination probe, and uses a concatenated single-query approximation instead of the pre-registered split dense/BM25 heads (`scripts/exp057_query_rewriting.py:1-39`). The reproduction section names `scripts/exp057_analyze.py`, but that path does not exist at the inspected main commit, so the registered analysis route is incomplete (`docs/exp/EXP-057-query-rewriting-quality.md:352-397`; commit `504b6fbbcae892b65a8980c1b554ce7d96d4a901`).
- **Required closure:** After CF-02, amend the pre-registration before dispatch to resolve the split-head deviation, implement the promised stacked arms and analysis/contamination gates (or explicitly narrow and re-register the claim), run L2 plus the registered L1 sensitivity slice, and publish a pass/kill verdict including latency, cost, rewrite-failure rate, and retrieval lift. EXP-057 itself says it does not prove cross-KB generalization or answer quality, so the production claim must remain no broader than the measured KBs/metric (`docs/exp/EXP-057-query-rewriting-quality.md:399-428`).
- **Risk:** Selecting a production rewrite mode from the current four-arm partial driver would bypass its own confounders and could pay an LLM call for an ungrounded or non-generalizing lift (`docs/adr/ADR-047-query-rewriting.md:100-107`).
- **Blocks:** CF-04; final ADR-047 disposition.

### CF-04 — Reconcile the two rewrite implementations and wire the admitted outcome

`{id: CF-04, title: "Reconcile the two rewrite implementations and wire the admitted outcome", class: contract-completion, size: L (5-7 code-loop rounds), executor: claude}`

- **Evidence:** `make_rewriter()` can select HyDE/multi-query by environment, but without `llm=` both non-raw modes receive the empty-response stub (`packages/lab-rag/src/lab/rag/query_rewrite.py:633-663`, `packages/lab-rag/src/lab/rag/query_rewrite.py:235-287`). Production `kb_query` exposes only the older boolean multi-query route (`packages/lab-agent/src/lab/agent/tools/kb_query.py:59-110`, `packages/lab-agent/src/lab/agent/tools/kb_query.py:192-204`). The audit calls the duplicate paths out explicitly (`docs/reports/2026-07-14-lab-state-audit.md:518-519`, `docs/reports/2026-07-14-lab-state-audit.md:558-582`). This is not a safe one-import fix: the package DAG places `lab.rag` below `lab.agent` and `lab.platform`, so a lower-layer production rewriter cannot import the audited platform client without violating ADR-017 (`.importlinter:19-36`).
- **Required closure:** Freeze one `RewriterLLM` injection boundary and one fan-out/fusion implementation. If CF-03 passes, inject a real audited caller from an allowed higher layer, preserve model/prompt/mode/failure provenance in the returned context evidence, expose only the certified mode(s), and retain raw fail-closed behavior. If CF-03 fails, remove or hard-disable both the old `multi_query` opt-in and the unwon ADR-047 modes with the recorded kill reason; default-off-but-still-callable is not “turned off.”
- **Risk:** A DAG-breaking shortcut creates a package cycle; retaining two independently evolving paths makes the experiment certify one implementation while production executes another (`.importlinter:1-14`, `docs/reports/2026-07-14-lab-state-audit.md:582`).
- **Blocks:** CF-10; bodies consuming shared `kb_query`.

### CF-05 — Define the canonical typed `ContextPack`

`{id: CF-05, title: "Define the canonical typed ContextPack", class: contract-completion, size: M (3-4 code-loop rounds), executor: codex}`

- **Evidence:** `Hit`, `AgentMemory.render_context`, council `task`, and Heddle's output are four incompatible shapes; none represents all required evidence classes and budget state (`packages/lab-rag/src/lab/rag/index.py:112-140`, `packages/lab-platform/src/lab/platform/agent_memory.py:398-416`, `packages/lab-council/src/lab/council/engine.py:220-234`, `packages/lab-heddle/src/lab/heddle/runs/pipelines/context_package_gen.py:68-77`). The inventory explicitly identifies the missing cross-layer schema (`analysis/platform-charter-2026-07-16/inventory-b-knowledge-media.md:63`).
- **Required closure:** Add a versioned, serializable schema in `lab.platform` with a discriminated evidence item kind (`kb_hit | working_memory | episodic_memory | tool_evidence`), stable item/pack IDs, content, source/URI and optional span, producer/tool/model/run IDs, retrieval/observation timestamps, integrity digest, trust/authority, ordering/score metadata, and explicit token-budget fields (`limit`, `reserved`, `used`, `remaining`, tokenizer/model-context identity, truncation decisions). Validation must reject negative/overdrawn budgets, unknown schema versions, missing provenance, and content mutation under a stored digest. Adapters—not `lab.rag`—translate lower-layer `Hit` objects into the package, preserving the ADR-017 direction (`.importlinter:19-36`).
- **Risk:** A string-or-dict “schema” would lose the provenance and budget invariants the layer exists to carry and would collide conceptually with the Compositions evidence envelope (`docs/plans/plan-layers-to-shipped-2026-07-16.md:117-121`).
- **Blocks:** CF-06, CF-07, CF-08, Compositions' common evidence envelope.

### CF-06 — Carry `ContextPack` through council calls

`{id: CF-06, title: "Carry ContextPack through council calls", class: coverage, size: M (3 code-loop rounds), executor: codex}`

- **Evidence:** Council's public engine and SDK currently accept question strings; prompts and synthesis concatenate strings, and `ConsultResult` has no pack identity or provenance (`packages/lab-council/src/lab/council/engine.py:48-80`, `packages/lab-council/src/lab/council/engine.py:114-131`, `packages/lab-council/src/lab/council/engine.py:220-240`, `packages/lab-council/src/lab/council/sdk.py:136-176`). Existing engine tests mock the completion boundary and exercise only string tasks (`packages/lab-council/tests/test_engine.py:1-7`, `packages/lab-council/tests/test_engine.py:58-115`).
- **Required closure:** Add an optional typed pack to `consult` and `Consultation.ask`, render it deterministically under the selected model's context/token cap, return the consumed pack ID/digest and per-item truncation record, and make panel synthesis receive the same evidence identity rather than a lossy copy. Keep the string-only call backward compatible, but do not silently discard a supplied pack.
- **Risk:** If member and synthesizer calls see different or untraceable evidence, a composed answer cannot be certified against the supplied context (`docs/plans/plan-layers-to-shipped-2026-07-16.md:117-120`).
- **Blocks:** CF-10; Compositions certification consumers.

### CF-07 — Carry `ContextPack` through the Heddle pipeline boundary

`{id: CF-07, title: "Carry ContextPack through the Heddle pipeline boundary", class: coverage, size: M (3-4 code-loop rounds), executor: claude}`

- **Evidence:** `context-package-gen` accepts only a question/subdomain count and outputs Markdown/subdomains/untyped sources; its gather workers have no retrieval tools (`packages/lab-heddle/src/lab/heddle/runs/pipelines/context_package_gen.py:58-77`, `packages/lab-heddle/src/lab/heddle/runs/pipelines/context_package_gen.py:91-94`). Its real-path test only proves a model returned nonempty Markdown and is skipped when LiteLLM is down; it does not assert external evidence or pack provenance (`packages/lab-heddle/tests/test_context_package_gen.py:126-153`).
- **Required closure:** Make the pipeline accept and emit the canonical serialized pack, preserve input evidence and provenance through decompose/gather/synthesize, add generated worker/model evidence as typed items, enforce the shared token ledger, and validate the output against the Python model as well as JSON Schema. Adding live web/KB gathering tools is Heddle-layer work unless the Heddle owner elects it; this batch must make those future tool results carryable, not invent a second retrieval contract.
- **Risk:** Reusing the name “context package” while retaining a separate loose schema would leave the central specialized criterion false and split provenance across two formats (`analysis/platform-charter-2026-07-16/inventory-b-knowledge-media.md:29`, `analysis/platform-charter-2026-07-16/inventory-b-knowledge-media.md:63`).
- **Blocks:** CF-10; Heddle live-context certification.

### CF-08 — Make AgentMemory's cadence and real-store contract truthful

`{id: CF-08, title: "Make AgentMemory's cadence and real-store contract truthful", class: enforcement, size: M (3-4 code-loop rounds), executor: claude}`

- **Evidence:** ADR-043 says callers **MUST** recite at least once every five model calls, while code only declares `N_RECITE` and provides `render_context`; it has no model-turn hook or adopter (`docs/adr/ADR-043-agent-memory.md:125-148`, `packages/lab-platform/src/lab/platform/agent_memory.py:22-25`, `packages/lab-platform/src/lab/platform/agent_memory.py:53-55`). Unit tests assert the constant and use fake Valkey, not a restart against the real service (`tests/unit/platform/test_agent_memory.py:1-9`, `tests/unit/platform/test_agent_memory.py:319-323`).
- **Required closure:** Either (preferred) add a model-turn/pack assembly API that counts calls and mechanically forces recitation by turn five, then use that API in the canonical memory-to-pack adapter, or retract the `MUST` and document `AgentMemory` as a caller-managed packing primitive. In either case, run one real Valkey + filesystem restart certification proving TTL-backed session recovery, persistence recovery, budget refusal, and provenance-preserving conversion into `ContextPack`.
- **Risk:** Keeping an unenforced “MUST” and fake-only session test would violate two universal SHIPPED conditions even if the packing algorithm itself is correct (`docs/plans/plan-layers-to-shipped-2026-07-16.md:59-64`).
- **Blocks:** CF-10.

### CF-09 — Scope episodic memory experimental (or pay the full validation cost)

`{id: CF-09, title: "Scope episodic memory experimental (or pay the full validation cost)", class: cleanup, size: M (2-3 code-loop rounds for the recommended scope; L if EXP-042 is unparked), executor: claude}`

- **Evidence:** ADR-030 is marked accepted and claims pgvector similarity, semantic dedup, capped utility eviction, and private-actor isolation as required from day one (`docs/adr/ADR-030-episodic-memory-store.md:39-42`, `docs/adr/ADR-030-episodic-memory-store.md:64-114`). Actual `remember` implements exact hash dedup and reserves the similarity threshold for a later phase, while the default embedding mismatch causes lexical fallback (`packages/lab-platform/src/lab/platform/memory_store.py:151-171`, `packages/lab-platform/src/lab/platform/memory_store.py:50-54`, `packages/lab-platform/src/lab/platform/memory_store.py:227-287`). EXP-042 is parked; its amendment says the wrapper has never run in a real composition and replaces the 1,600-cell claim sweep with a five-task integration validation, but the sweep YAML still declares the old n>=100/N=8 matrix (`docs/exp/EXP-042-episodic-reflexion-swe.md:359-392`, `conf/sweep/exp-042-episodic-reflexion-swe.yaml:28-56`, `conf/sweep/exp-042-episodic-reflexion-swe.yaml:112-140`).
- **Required closure:** Take the plan-permitted low-cost branch: mark `memory_store` and `EpisodicBody` experimental, correct ADR-030's false consumption/day-one statements, enumerate the missing embedding pin/model metadata/semantic dedup/utility eviction/private isolation, and make the EXP document and YAML agree on a non-dispatchable five-task integration proposal. Do not call it vector-validated or production memory. Unparking and completing EXP-042 remains a later optional sub-campaign.
- **Risk:** Leaving `accepted` prose stronger than the code invites production use of a lexical, unisolated shared table under a vector-memory label (`packages/lab-core/src/lab/migrations/014_episodic_memory.sql:9-25`).
- **Blocks:** CF-10; any deployable claim using episodic recall.

### CF-10 — Publish the shared boundary and final certificate

`{id: CF-10, title: "Publish the shared boundary and final certificate", class: cleanup, size: M (2-3 code-loop rounds), executor: claude}`

- **Evidence:** `packages/lab-rag/README.md` is seven lines and contains no serve, rewrite, evidence, certification, or scope contract (`packages/lab-rag/README.md:1-7`). The KB lifecycle runbook names only the June 18 KB fleet and documents stale tool arguments (`query` and `filter_authority` rather than today's `question` and `authority`, with no `fusion` or `multi_query`) (`docs/runbooks/kb-lifecycle.md:53-77`, `docs/runbooks/kb-lifecycle.md:269-293`; compare `packages/lab-agent/src/lab/agent/tools/kb_query.py:59-110`). The universal bar requires contract-level documentation, and campaign completion requires regenerating the maturity map (`docs/plans/plan-layers-to-shipped-2026-07-16.md:70-74`, `docs/plans/plan-layers-to-shipped-2026-07-16.md:353`).
- **Required closure:** Publish one shared Context Fabric contract/runbook, record the ADR-047 pass/kill outcome, document evidence dispositions, schema/versioning, failure behavior, certified paths, experimental episodic boundary, and explicit `→bundle-campaign` exclusion; run the layer certificate and only then flip the maturity map.
- **Risk:** Without a single inherited boundary, the next reviewer can again confuse shared KB selection with body-owned knowledge, the Heddle loose object with the canonical pack, or an experimental memory store with a shipped one (`analysis/platform-charter-2026-07-16/inventory-b-knowledge-media.md:48-63`).
- **Blocks:** campaign G-final.

## 4. Pending-credit reconciliation

`c3-batch-D` contains one commit, `a2ac2678df52bd571cbf316cb89f035c92158d51`, and is genuine **partial credit for CF-02**, not closure. It adds:

- the EXP-051 sweep/admission config;
- a 150-task labeled miniF2F retrieval suite;
- a 100-pair perturbed twin;
- contextual Mathlib builder support with pinned prompt/model/source metadata; and
- bounded builder/admission tests.

Those are exactly the five files in the branch diff (commit `a2ac2678df52bd571cbf316cb89f035c92158d51`). The config is explicitly `ADMISSION-ONLY`, leaves `dispatch_allowed: false`, and requires measured smoke wall/VRAM, hash verification, and an n>=100 contamination pass before dispatch (`c3-batch-D` commit `a2ac2678`: `conf/sweep/exp-051-contextual-retrieval-quality.yaml:1-13`, `conf/sweep/exp-051-contextual-retrieval-quality.yaml:57-70`). Its tests verify the 150 labels, 100 twins, prompt failure-closed behavior, and disabled admission (`c3-batch-D` commit `a2ac2678`: `tests/unit/scripts/test_build_mathlib_retrieval_kb.py:48-115`). It does **not** build the full KB, execute the required smoke/probe, enable admission, dispatch EXP-051, produce a result, close CF-01, run EXP-057, wire production rewrite, add a context schema, or validate/scope memory. Therefore it reduces CF-02 by about two code-loop rounds but closes no gap by itself.

The other named unmerged branches carry no Context Fabric closure: c3-batch-B is GPU-lease consolidation (commit `68d52ef6`), c3-batch-F is authz-ratchet persistence (commit `05b80ddf`), and c3-batch-G adds external tau2/MemoryBench loaders but no episodic-store integration or memory result (commit `4efa27a8`).

## 5. Is it secretly bigger?

Yes. CF-02 and CF-03 look like “run an experiment,” but together they are a retrieval sub-campaign: a contextual Mathlib build, real-model hash/admission work, two contamination gates, incomplete EXP-057 arms/analysis, and at least two compute readouts (`docs/exp/EXP-051-contextual-retrieval-quality.md:368-386`, `scripts/exp057_query_rewriting.py:19-39`). CF-04 also looks like a small adapter but is L because the audited caller is above `lab.rag` in the enforced package DAG (`.importlinter:19-36`). Full episodic validation is another L campaign; the recommended SHIPPED route is honest experimental scope, not an opportunistic SWE-bench dispatch (`docs/exp/EXP-042-episodic-reflexion-swe.md:359-392`). The canonical pack belongs here, but the Compositions evidence-envelope semantics and Heddle's live retrieval/tool gathering belong to those layers; this report specifies adapters and names their collisions rather than annexing them (`docs/plans/plan-layers-to-shipped-2026-07-16.md:117-121`, `analysis/platform-charter-2026-07-16/inventory-b-knowledge-media.md:29`). A body-owned KB, Bundle knowledge declaration, sealed KB inside the artifact, per-body refresh/migration UI, and body-local retrieval namespace are all `→bundle-campaign`; stop at the shared `kb_name`/shared-root boundary (`docs/plans/plan-layers-to-shipped-2026-07-16.md:122-126`, `analysis/platform-charter-2026-07-16/inventory-b-knowledge-media.md:54-59`).

## 6. The build plan

Ordering is by `blocks`; batches below have disjoint owned file sets. Generated experiment trace/checkpoint files remain run artifacts under the named analysis directory and must not be edited by another batch while its run is active.

### Wave 1 — truth first; schema and memory can proceed in parallel

#### Batch CF-A — historical evidence disposition (CF-01)

- **Frozen file scope:**
  - `analysis/retrieval-evidence-audit-2026-07-16.md` (new)
  - `docs/findings/F-006-rag-hybrid-wins-locals-need-kb.md`
  - `docs/findings/F-007-reranker-validation-refuted.md`
  - `docs/findings/F-035-exp-044-contextual-retrieval-ceiling.md`
  - `docs/findings/F-043-agent-portfolio-benchmark-no-further-archival.md`
  - `docs/findings/F-050-research-assistant-l1-not-deployable-verifier-contract-holds.md`
  - `docs/findings/F-051-research-assistant-l2-extractor-v2-gains-not-deployable.md`
  - `docs/findings/F-052-research-assistant-citation-trust-guard-fired-reverted.md`
  - `docs/findings/F-054-exp-020-rag-held-out-reconfirms-f006-dependence.md`
  - `docs/exp/EXP-003a.md`
  - `docs/exp/EXP-003b.md`
  - `docs/exp/EXP-020-rag-held-out.md`
  - `docs/exp/EXP-053-research-assistant-mvp.md`
  - `docs/exp/EXP-053b-research-assistant-l2.md`
  - `docs/exp/EXP-053c-research-assistant-extractor-v2.md`
  - `docs/exp/EXP-053d-research-assistant-citation-trust.md`
  - `docs/exp/EXP-053e-research-assistant-atomic-extraction-minicheck.md`
  - `docs/exp/EXP-065b-kb-grounded-bodies-benchmark.md`
  - `docs/exp/EXP-065d-domain-specific-bodies-benchmark.md`
  - `docs/exp/EXP-066-weak-bodies-n8-verdict.md`
- **Executor:** claude.
- **Proof:** A scripted census over every completed pre-`0ff9790` EXP document containing `kb_query` has a ledger row; every tainted public finding/EXP contains the exact `DO-NOT-CITE` marker and backlink; `m docs scan` succeeds. This directly proves specialized criterion (a) (`docs/plans/plan-layers-to-shipped-2026-07-16.md:272-274`).
- **Collision:** Trust Spine may edit the same finding frontmatter/trust states. Sequence CF-A before any Trust Spine promotion/disposition batch; do not parallel-edit the eight finding files.

#### Batch CF-B — EXP-051 admission, run, and verdict (CF-02; includes c3-batch-D)

- **Frozen file scope:**
  - `conf/sweep/exp-051-contextual-retrieval-quality.yaml`
  - `docs/exp/_data/minif2f-valid-retrieval-v0.1.yaml`
  - `docs/exp/_data/minif2f-valid-retrieval-twin-v0.1.yaml`
  - `scripts/build_mathlib_retrieval_kb.py`
  - `tests/unit/scripts/test_build_mathlib_retrieval_kb.py`
  - `scripts/exp051_contextual_retrieval.py`
  - `docs/exp/EXP-051-contextual-retrieval-quality.md`
  - `analysis/exp-051/result.json` (generated result of record)
- **Executor:** claude.
- **Proof:** Unit tests for the full-corpus regression and contextual builder pass; the bounded one-cell-per-arm smoke records real wall/VRAM; all frozen hashes verify; the 100-pair contamination gate passes or the EXP is killed; the admitted ExpRun completes with no silent suite/reranker skips; the EXP document records the verdict and result digest (`scripts/exp051_contextual_retrieval.py:40-48`, `scripts/exp051_contextual_retrieval.py:749-762`). This advances universal real-path/certification and specialized criteria (a) and (b).
- **Collision:** The c3-batch-D commit owns the first five files. Land/cherry-pick it before modifying the config or builder; no second agent may recreate those files. Mathlib/prover work may also touch `scripts/build_mathlib_retrieval_kb.py`, so sequence that work after CF-B.

#### Batch CF-P — canonical context-pack schema (CF-05)

- **Frozen file scope:**
  - `packages/lab-platform/src/lab/platform/context_pack.py` (new)
  - `tests/unit/platform/test_context_pack.py` (new)
- **Executor:** codex.
- **Proof:** Round-trip JSON/schema-version tests, all four evidence-kind fixtures, digest-tamper rejection, missing-provenance rejection, deterministic ordering/rendering, and exact budget-overflow/truncation tests pass. This advances specialized criterion (c) and universal contract/invariant coverage.
- **Collision:** Compositions may propose its own evidence envelope in this same platform namespace. Freeze CF-P's evidence item and provenance types first; Compositions must import/reuse them rather than create a competing `evidence.py` schema (`docs/plans/plan-layers-to-shipped-2026-07-16.md:117-121`).

#### Batch CF-W — AgentMemory truth/enforcement and real-store certificate (CF-08)

- **Frozen file scope:**
  - `packages/lab-platform/src/lab/platform/agent_memory.py`
  - `tests/unit/platform/test_agent_memory.py`
  - `packages/lab-platform/tests/test_agent_memory_live.py` (new)
  - `docs/adr/ADR-043-agent-memory.md`
- **Executor:** claude.
- **Proof:** Unit tests prove the selected cadence contract and memory-to-pack conversion; a non-skipped integration run against real Valkey plus a temporary filesystem root proves restart/TTL recovery, persistence, and budget refusal. This advances universal invariant enforcement and real-path testing (`docs/plans/plan-layers-to-shipped-2026-07-16.md:59-64`).
- **Collision:** CF-P defines the pack first; CF-W imports it but does not edit `context_pack.py`. Any Bodies-layer AgentMemory adoption must follow CF-W's frozen turn API.

#### Batch CF-E — honest episodic experimental boundary (CF-09)

- **Frozen file scope:**
  - `packages/lab-platform/src/lab/platform/memory_store.py`
  - `packages/lab-bodies/src/lab/bodies/episodic/__init__.py`
  - `tests/unit/test_memory_store.py`
  - `docs/adr/ADR-030-episodic-memory-store.md`
  - `docs/exp/EXP-042-episodic-reflexion-swe.md`
  - `conf/sweep/exp-042-episodic-reflexion-swe.yaml`
- **Executor:** claude.
- **Proof:** Public module/body metadata and docs agree on `experimental`; tests assert the marker and current lexical fallback rather than implying live vector validation; ADR-030 lists every unmet production requirement; EXP/YAML both refuse dispatch and describe the same five-task integration proposal. This directly proves specialized criterion (d) by the allowed scoping route (`docs/plans/plan-layers-to-shipped-2026-07-16.md:277-278`).
- **Collision:** Bodies/Compositions may edit `EpisodicBody`; sequence their wrapper work after CF-E. Do not import any MemoryBench result from c3-batch-G as validation—the branch adds only a loader (commit `4efa27a8`).

### Wave 2 — retrieval decision and pack adapters

#### Batch CF-Q1 — complete EXP-057 and certify/kill rewrite (CF-03; after CF-B)

- **Frozen file scope:**
  - `scripts/exp057_query_rewriting.py`
  - `scripts/exp057_analyze.py` (new)
  - `tests/unit/scripts/test_exp057_query_rewriting.py` (new)
  - `docs/exp/EXP-057-query-rewriting-quality.md`
  - `analysis/exp-057/rewrite-quality.json` (generated result of record)
  - `analysis/exp-057/rewrite-quality.md` (generated result of record)
- **Executor:** claude.
- **Proof:** Validation tests enumerate the amended full arm/gate matrix; the contamination and analysis paths fail closed; the admitted real run records model/prompt pins, failure rate, lift CI, latency, cost, and an explicit pass/kill mode verdict. This advances specialized criterion (b) (`docs/plans/plan-layers-to-shipped-2026-07-16.md:274-276`).
- **Collision:** None with CF-B's files, but CF-Q1 consumes CF-B's frozen EXP-051 artifact/KB digest and must not start before it exists.

#### Batch CF-C — council carrier adapter (CF-06; after CF-P)

- **Frozen file scope:**
  - `packages/lab-council/src/lab/council/engine.py`
  - `packages/lab-council/src/lab/council/sdk.py`
  - `packages/lab-council/tests/test_context_pack.py` (new)
- **Executor:** codex.
- **Proof:** Tests pass the same typed pack through advise, panel members, and synthesis; assert ID/digest preservation, budget enforcement, deterministic prompt rendering, explicit truncation, and backward-compatible string calls. Run the existing council engine/SDK suites as regression. This advances specialized criterion (c).
- **Collision:** Compositions likely touches `engine.py` for its evidence envelope. Sequence CF-C after CF-P and before the Compositions council adapter; the latter must consume the same pack.

#### Batch CF-H — Heddle pipeline carrier adapter (CF-07; after CF-P)

- **Frozen file scope:**
  - `packages/lab-heddle/src/lab/heddle/runs/pipelines/context_package_gen.py`
  - `packages/lab-heddle/src/lab/heddle/runs/pipelines/context_package_gen_eval.py`
  - `packages/lab-heddle/tests/test_context_package_gen.py`
  - `packages/lab-heddle/tests/test_eval.py`
- **Executor:** claude.
- **Proof:** Offline pipeline tests validate canonical model and JSON Schema, preserve an injected four-kind pack, account exactly for token/truncation decisions, and attach worker/model provenance; one non-skipped live LiteLLM test proves the serialized pack crosses the real pipeline. This advances specialized criterion (c) and universal real-path coverage.
- **Collision:** The Heddle layer is likely to edit all four files for live spend/retrieval certification. Sequence CF-H with that owner; Heddle tool-gathering lands after this carrier contract, not in parallel.

### Wave 3 — production selection and contract publication

#### Batch CF-Q2 — one production rewrite route (CF-04; after CF-Q1)

- **Frozen file scope:**
  - `packages/lab-rag/src/lab/rag/query_rewrite.py`
  - `packages/lab-rag/src/lab/rag/expand.py`
  - `packages/lab-rag/src/lab/rag/index.py`
  - `packages/lab-agent/src/lab/agent/tools/kb_query.py`
  - `tests/unit/test_rag_query_rewrite.py` (new)
  - `tests/unit/test_rag_expand.py`
  - `tests/unit/test_rag_index_rrf.py`
  - `tests/unit/test_rag_cache_multi_query_keying.py`
  - `tests/integration/test_kb_query_rewrite.py` (new)
  - `analysis/query-rewrite-production-smoke-2026-07-16.json` (new certificate artifact)
- **Executor:** claude.
- **Proof:** Exactly one fan-out/fusion implementation remains; import-DAG lint passes; the CF-Q1 winner is the only admitted non-raw mode (or every non-raw entry point rejects with the kill reason); injected-failure tests fall back to raw with provenance; one real LLM + sealed-KB query records a non-stub model/prompt pin and the exact production call path. This completes specialized criterion (b) and universal contract completeness.
- **Collision:** Retrieval/body agents may edit `index.py` or `kb_query.py`; freeze this batch alone. Do not parallel it with a Bundle per-agent-KB change—such work is `→bundle-campaign` and must adapt later.

#### Batch CF-D — contract docs, indexes, layer certificate, maturity flip (CF-10; after all prior batches)

- **Frozen file scope:**
  - `packages/lab-rag/README.md`
  - `docs/runbooks/kb-lifecycle.md`
  - `docs/runbooks/context-fabric.md` (new)
  - `docs/adr/ADR-047-query-rewriting.md`
  - `docs/adr/index.md`
  - `docs/exp/index.md`
  - `analysis/layers-to-shipped-2026-07-16/cert-context-fabric.md` (new)
  - `docs/charter.md`
- **Executor:** claude.
- **Proof:** `m docs scan` succeeds; the certificate links CF-01's complete disposition ledger, CF-B/Q1/Q2 real results, pack schema tests, council/Heddle live carriers, AgentMemory live-store result, and episodic experimental scope; a reviewer can reproduce each admitted route from the runbook. Only then change the charter/maturity map from partial to SHIPPED, satisfying universal criterion 7 and campaign G-final (`docs/plans/plan-layers-to-shipped-2026-07-16.md:70-74`, `docs/plans/plan-layers-to-shipped-2026-07-16.md:353`).
- **Collision:** `docs/charter.md`, `docs/adr/index.md`, and `docs/exp/index.md` are campaign-wide hot files. The orchestrator must serialize CF-D with every other layer's final-doc batch and should regenerate the indexes once after all layer-specific ADR/EXP edits.
