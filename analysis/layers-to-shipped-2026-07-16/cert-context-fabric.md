# Context Fabric — layer certificate (2026-07-16)

**Verdict: PARTIAL (NOT SHIPPED).** The shared Context Fabric advanced
materially but cannot be certified SHIPPED: three of the four §2 specialized
criteria that require compute (retrieval certification, query-rewrite value
gate, one production rewrite route) are **blocked** — the box GPU driver was
down for the entire batch (`nvidia-smi` "couldn't communicate with the NVIDIA
driver"). This certificate records the honest disposition of every gap; it does
**not** flip the charter/maturity map.

Branch: `lts-context-fabric`. Worktree tests run with
`UV_NO_SYNC=1 UV_PROJECT_ENVIRONMENT=/data/lab/code/.venv` + worktree
`PYTHONPATH`.

## §2 specialized criteria

| # | Criterion | State | Evidence |
|---|---|---|---|
| (a) | Every pre-`0ff9790` hybrid finding + body run re-verified or `DO-NOT-CITE` | **MET** (via quarantine; re-verify pending on GPU) | CF-01 ledger + 18 markers |
| (b) | Query rewrite production-wired + value-certified, or off with a reason | **NOT MET — blocked** | CF-03/CF-04 need EXP-057 (GPU) |
| (c) | Typed context-pack schema across council + pipeline | **PARTIAL** — type + adapters done; council/Heddle carriers deferred | CF-05 (per COMP-01 coordination) |
| (d) | Episodic memory validated or honestly experimental | **MET** — experimental + fixture-validated; full run pending | CF-09 |

## Gap disposition

| Gap | Disposition | Commit | Proof |
|---|---|---|---|
| **CF-01** quarantine pre-fix retrieval | **DONE** | `08b9095c` | census 19 docs/18 tainted, `--verify` exit 0, ledger `analysis/retrieval-evidence-audit-2026-07-16.md` |
| **CF-02** mint one retrieval certification | **BLOCKED (GPU down)** | — | EXP-051 admission scaffolding present (c3-batch-D, `dispatch_allowed:false`); no runnable GPU |
| **CF-03** query-rewrite value gate | **BLOCKED (GPU down; after CF-02)** | — | EXP-057 needs the CF-02 KB + real compute |
| **CF-04** one production rewrite route | **BLOCKED (depends on CF-03)** | — | cannot pick a mode without CF-03's verdict; kill-vs-wire undetermined |
| **CF-05** canonical `ContextPack` | **DONE (type + tests only)** | `5f0ea067` | 18 tests incl. real `Hit` adapter; ruff/format/mypy clean |
| **CF-06** council carrier | **DEFERRED (by instruction)** | — | pending COMP-01 evidence-envelope coordination |
| **CF-07** Heddle carrier | **DEFERRED (by instruction)** | — | pending COMP-01 + Heddle owner |
| **CF-08** AgentMemory cadence + real store | **DONE** | `fa94b400` | enforced-cadence + pack unit tests; 4/4 real-Valkey live cert |
| **CF-09** episodic scoping + validation | **DONE (scoping + fixture); full run PENDING** | `5ff6168c` | EXPERIMENTAL markers, ADR-030 corrected, EXP/YAML reconciled, real-PG fixture driver PASS |
| **CF-10** contract docs + certificate | **PARTIAL** | this batch | README + `docs/runbooks/context-fabric.md` + this cert; **maturity NOT flipped** |

## Real test evidence (this batch)

- CF-01: `python analysis/retrieval_evidence_census.py --verify` → exit 0 (all
  18 tainted docs carry the marker).
- CF-05: `pytest tests/unit/platform/test_context_pack.py` → 18 passed;
  `ruff` + `ruff format --check` + `mypy` clean.
- CF-08: `pytest tests/unit/platform/test_agent_memory.py` → 20 passed;
  `pytest packages/lab-platform/tests/test_agent_memory_live.py` → 4 passed
  (real `valkey-server` on an ephemeral port).
- CF-09: `pytest tests/unit/test_memory_store.py` → 13 passed;
  `python scripts/exp042_episodic_validation.py` → exit 0, "ALL PLUMBING CHECKS
  PASSED" against the real Postgres `episodic` table (rows hard-deleted).

## Named pending items (blockers to full SHIPPED)

1. **GPU restore**, then **CF-02**: build the frozen contextual Mathlib KB, run
   the bounded smoke + n≥100 contamination gate, dispatch the admitted EXP-051
   matrix, record the verdict/digest. Re-verify the CF-01-quarantined findings
   on the fixed path.
2. **CF-03**: complete EXP-057 (stacked arms, `exp057_analyze.py`, contamination
   probe, split-head deviation resolved) and publish a pass/kill verdict.
3. **CF-04**: freeze one fan-out/fusion implementation and one `RewriterLLM`
   injection boundary; wire the CF-03 winner from an allowed higher layer (or
   hard-disable both rewrite paths with the recorded kill reason). Import-DAG
   lint must stay green.
4. **CF-06 / CF-07**: carry `ContextPack` through council + Heddle once COMP-01's
   evidence-envelope runtime change lands.
5. **CF-09 full run**: unpark EXP-042; run the model-backed 5-task integration
   validation on real bodies + the SWE-bench harness.
6. **CF-10 finalization**: record the ADR-047 pass/kill outcome, refresh
   `docs/runbooks/kb-lifecycle.md` stale tool args (`query`→`question`,
   `filter_authority`→`authority`), regenerate `docs/adr/index.md` +
   `docs/exp/index.md`, and only then flip the maturity map.

## Bottom line

The **truth + type + memory** spine of the layer is solid and real-path tested
(CF-01/05/08/09). The **retrieval-certification + query-rewrite** spine
(CF-02/03/04) is genuinely blocked on GPU and stays PARTIAL. Do not read this as
SHIPPED.
