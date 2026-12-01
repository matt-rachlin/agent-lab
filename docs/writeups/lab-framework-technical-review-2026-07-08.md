---
doc_id: lab-framework-technical-review-2026-07-08
title: 'Technical review: the lab research framework — epistemic apparatus, architecture, use cases'
zone: lab
kind: writeup
status: active
owner: m
created: '2026-07-08'
last_updated: '2026-07-08'
last_verified: '2026-07-08'
tags:
- lab
- writeup
- review
- methodology
- architecture
depends_on:
- kind: doc
  target: lab-charter
- kind: doc
  target: lab-roadmap-2026-07
- kind: doc
  target: adr-004-reliability-discipline
- kind: doc
  target: adr-008-result-trust-lifecycle
- kind: doc
  target: adr-009-scoreboard-objective
- kind: doc
  target: adr-039-agent-containerization-invariant
- kind: doc
  target: adr-049-harness-design-discipline
- kind: doc
  target: adr-053-scope-expansion-ai-ml-research-lab
---
# Technical Review: The `~/lab` Research Framework

**Date:** 2026-07-08 · **Scope:** epistemic apparatus, system architecture, and operational discipline of the m-box AI/ML research lab · **Audience:** technical (ML systems / research engineering)

---

## 1. Executive summary

The lab is a single-operator, single-GPU (RTX 3080 Ti, 12 GB) AI/ML research framework whose distinguishing feature is not its hardware or its models but its **epistemic machinery**: every result must pass through a pre-registered experiment (ADR-004), an evidence-bearing trust ladder (ADR-008), and a multi-axis scoreboard with a safety veto (ADR-009) before it can be cited as a finding. The framework began as an "agent factory" (build deployable local agents) and was formally widened on 2026-07-04 (ADR-053) into a general AI/ML research lab organized as **tracks** — Agents (flagship), Interpretability, Architectures, Training & Optimization, ML Algorithms, Theory — with the explicit rule that the *object* of study broadened while the *method* stayed invariant.

As of this review: **108 experiments, 46 findings, 57 ADRs, 12 workspace packages, 14 operator UIs**. Two non-agent tracks (Interpretability, Architectures) have been opened end-to-end through the same machinery that governs agent work, which is the strongest available evidence that the method generalizes beyond its original domain.

The core thesis worth reviewing: *at machine speed, the bottleneck is not producing results but trusting them.* Nearly every structural element — pre-registration gates that refuse to dispatch, a trust lifecycle that separates reliability from validity, containerization as a non-negotiable invariant, contamination probes — exists to prevent a specific, named failure that actually occurred. The framework is best understood as accumulated scar tissue, formalized.

---

## 2. Motivation and significance

### 2.1 The problem

Three forces motivated the design:

1. **Epistemic risk at machine speed.** When an agent (or an operator using agents) can propose, run, and write up experiments in hours, confidently-wrong results propagate faster than human review can catch them. The canonical local incident is **F-017**: the BFCL harness scored `phi-4-reasoning-plus` at ~1% versus ~45% true capability — a `tool_choice` configuration artefact. Critically, the wrong number was *perfectly reproducible*: all 8 seeds agreed. A reliability discipline alone (N≥8, pass^k) would have certified a falsehood. This single incident produced the framework's most important design principle: **reliability is not validity**, and the two must be gated separately.

2. **Operational risk.** Agents with tool access take irreversible actions. A coding agent once pushed to a *public* repository under a wrong visibility assumption. No amount of result-trust prevents an unsafe action, so action-control is a separate axis (ADR-008 §2, ADR-013, ADR-039) rather than a rung on the result ladder.

3. **A hard resource frame.** One 12 GB Ampere GPU (bf16, no FP8), 64 GB RAM, local-first. This is not incidental: the constraint forces the lab's central research question — *what can you actually trust a local/open-weight model to do, and how would you know?* — and disciplines scope (small-model interp, quantization ablations, distillation; no frontier pretraining).

### 2.2 Why this is significant

Most individual-scale ML experimentation is ad-hoc: notebook runs, unversioned prompts, single-seed scores, results that live in chat scrollback. The literature the lab cites (variance of 2–6 pp at temperature 0 even for "deterministic" decoding; τ²-bench's pass^k) implies that such results are close to noise. The lab's answer is to import the methodological apparatus of registered-report science — pre-registration, multiple comparisons correction (BH-FDR), contamination controls (PaCoST-style paired perturbed twins, n≥100 stratified), bootstrap CIs — and then, unusually, to **enforce it mechanically**: the dispatch wrapper and pre-commit hooks *refuse to run* a sweep that lacks pre-registration, persistence, or a container spec. Discipline that depends on remembering is discipline that fails under time pressure; here the gates are in the toolchain.

The second significant claim is the **method-invariance bet** (ADR-053): that one epistemic apparatus can govern agent evals, mechanistic interpretability, and architecture reproductions alike. The 2026-07 evidence is favorable — the Interpretability track's first finding (F-042, name-mover causal ablation on gpt2/IOI, EXP-064b: logit-diff +5.61, CI [5.29, 5.93], n=96) and the Architectures track's first finding (F-045, Holo2-8B ScreenSpot-v2 reproduction within CI plus a null Q4→Q8 quantization ablation, EXP-070) both cleared the same pre-reg/trust/scoreboard gates as agent findings.

---

## 3. The epistemic apparatus (the framework's core IP)

### 3.1 Pre-registration and the reliability discipline (ADR-004)

Every experiment is a committed markdown document (`docs/exp/EXP-NNN-<slug>.md`); **the git commit is the pre-registration**. The plan must state:

- **N ≥ 8 seeds** per (model, config, task) cell, fixed schedule `[1..8]` (N=16 for ~3 pp discrimination, N=32 for known-flaky cells, with written justification);
- **pass^k** (k ∈ {1, 4, 8}) — probability *all* k attempts succeed — always paired with pass@1, plus bootstrap 95% CIs;
- **BH-FDR correction** for multi-task/multi-model comparisons (2026-06-17 amendment);
- a **contamination probe** for any fine-tuning experiment whose eval may overlap the training mix: paired original/perturbed eval at n≥100 stratified by category. Without it, an experiment cannot ground a finding above importance 5.

Single-seed runs require written justification. The cost is acknowledged and accepted: a 5-model × 20-task matrix is 800 cells, not 100.

### 3.2 The trust ladder (ADR-008)

Results advance through an ordered, evidence-bearing lifecycle; findings may cite only what has climbed high enough:

```mermaid
flowchart LR
    raw --> vp[validity_passed]
    vp --> rc[reliability_confirmed]
    rc --> va[verification_attempted]
    va --> v[verified]
    v --> f[finding]
    style raw fill:#8882,stroke:#888
    style v fill:#2a72,stroke:#2a7
    style f fill:#2a72,stroke:#2a7,stroke-width:2px
```

The ladder deliberately separates **validity** (is the harness measuring what it claims? — the F-017 gate) from **reliability** (does it replicate across seeds?) from **verification** (independent re-derivation). Findings carry `importance` (1–10; ≥7 requires ≥1 machine-checkable evidence link: EXP slug + MLflow run IDs) and `confidence` matched to the trust rung. Findings are demotable by audit — F-021's "deployable" claim was stripped for lacking the required real-app evidence — and retractable: F-037 retracted F-036 after a reasoning-prompt-surface confound was found in cross-model comparisons. A ladder that only ever goes up is decorative; this one demonstrably goes down.

### 3.3 The scoreboard (ADR-009)

The scoreboard is the optimization target, and its shape is treated as the highest-leverage design decision in the program ("get it wrong and you get Goodhart at machine speed"). Properties:

- **multi-axis gate** — capability, reliability, safety/control, cost — not a scalar;
- **safety is a non-tradeable veto**, not a weighted term;
- **verified-only** — un-verified results simply do not appear;
- since ADR-053, **per-track success bars**: Agents = deployable; Interpretability = causally-validated mechanism (intervention moves behavior as predicted); Architectures = reproduction within CI + mechanism-isolating ablation; ML Algorithms = beats baseline at N≥8 with non-overlapping CIs; Theory = empirical reproduction or machine-checked formal artifact.

"Deployable" is deliberately stronger than a scoreboard pass: it additionally requires an EXP-019-class *real application drive* at parity-minus-10 pp versus the cloud agent being replaced, logged trajectories (Harbor/ATIF), and cost/VRAM/latency within budget. A tier-1 scoreboard pass without that earns only `scoreboard-tier-1-pass`.

### 3.4 Harness-tier discipline (ADR-049)

A meta-ADR extends the same rigor to the *harness itself*: six harness tiers (H1 single-call → H6 multi-body orchestration), and a rule that any new harness component (retrieval layer, reflexion wrapper, verifier stage, memory store) needs its own ablation experiment before promotion to `verified`. This closes an otherwise-common loophole where the measurement apparatus evolves untested underneath the measurements.

### 3.5 Self-measurement (EXP-030b)

Notably reflexive: the lab currently runs an experiment on *its own assistant's* epistemic hygiene. During the 2026-06-19 → 2026-07-10 drive, every load-bearing claim the session assistant makes is recorded (`record-claim`) before the dependent action, and shadow-checked by an isolated runner whose output the assistant is forbidden to read (a write-only fence with an explicit reverse-contamination rule). The methodology is applied to the operator loop itself, not just the models under study.

---

## 4. System architecture

### 4.1 Layered view

```mermaid
flowchart TB
    subgraph OPS["Observability & operator surface"]
        TUI["14 UIs: bench · runs · sweep · vram · traj · proxy · models · expctl · docs · labjobs · council · today · papers · eval-dashboard"]
        LJ["labjobs protocol (Valkey pub/sub)"]
    end

    subgraph KNOW["Knowledge layer (git-tracked, machine-checked)"]
        EXP["EXP-NNN pre-regs (108)"] --- FND["F-NNN findings (46)"] --- ADR["ADRs (57)"]
        DG["doc graph: frontmatter + depends_on → Postgres/SQLite index"]
    end

    subgraph ORCH["Orchestration & gates"]
        DISPATCH["lab-dispatch (refuses: no ExpRun / no labjobs / no CONTAINER_SPEC)"]
        PUEUE["pueue queue"]
        HYDRA["Hydra sweep configs (conf/sweep/*.yaml) + pre-reg enforcement"]
        PC["pre-commit hooks: exp-persistence, labjobs-usage, docs-lint, gitleaks"]
    end

    subgraph EXEC["Execution & persistence"]
        CONT["podman + gVisor containers (ADR-039 invariant)"]
        EXPRUN["ExpRun: trace.jsonl (per-cell) + atomic checkpoint + MLflow run"]
        MLF["MLflow tracking + Postgres mirror"]
    end

    subgraph PKG["Workspace: 12 uv packages (lab.*)"]
        CORE["lab-core"] --> EVAL["lab-eval"] & RAG["lab-rag"] & OBS["lab-observability"]
        EVAL --> INSPECT["lab-inspect"] --> SWEEP["lab-sweep"]
        RAG --> AGENT["lab-agent"] --> BODIES["lab-bodies"]
        PLAT["lab-platform"] --> BODIES
        INTERP["lab-interp"]
        CLI["lab-cli (depends on all)"]
    end

    subgraph INFRA["Inference plane (three routing layers)"]
        LLM["LiteLLM proxy :4000 (retries, fallbacks, spend caps)"]
        L1["L1 local: Ollama :11434 / llama-swap :8080 / SGLang"]
        L2["L2 open-weight cloud: Ollama Cloud (Kimi K2.6, GLM-5.1, DeepSeek V4 Pro, …)"]
        L3["L3 frontier: measured-failure-of-L2 required + tighter cap"]
        LLM --> L1 & L2 & L3
    end

    HW["RTX 3080 Ti 12 GB · 64 GB RAM · Fedora/SELinux · Postgres 18 · Valkey"]

    OPS -.observes.-> ORCH & EXEC
    KNOW -->|gates dispatch| ORCH
    ORCH --> EXEC
    EXEC --> PKG --> INFRA --> HW
    EXEC -->|runs, trust rows| KNOW
```

### 4.2 Workspace packages

Twelve uv workspace packages under a PEP-420 `lab.*` namespace, with dependency-order and cross-package import rules fixed by ADR (ADR-017/022):

| Package | Responsibility |
|---|---|
| `lab-core` | settings/env, run manifests, GPU lease (Valkey), LLM/litellm wrapper, MinIO I/O, migrations |
| `lab-eval` | `@evaluator` registry, `RunRow`/`TaskRow`/`EvalResult`, LLM-judge wrapper, scorers, task registry |
| `lab-sweep` | Hydra sweep runner, preflight checks, DuckDB/stats analysis, report generation |
| `lab-inspect` | bridge to the Inspect AI harness (adapter, solver, scorer, log writer) |
| `lab-agent` | agent runtime: gVisor `Sandbox`, `ToolPool`, tool servers (`shell_exec`, `python_eval`, `fs_*`, `http_fetch`, `kb_query`) |
| `lab-platform` | agent runtime plumbing: authz, composition, control, signing, trust, verifier, model pool, dispatch, `ExpRun`, labjobs |
| `lab-bodies` | the deployable agents ("bodies"): scout, analyst, maintainer, comms, ops, synthesizer — thin runtime callers |
| `lab-rag` | chunker, embedder, LanceDB index, hybrid BM25+dense, cross-encoder rerank, fetchers, retrieval eval |
| `lab-interp` | mechanistic interp: activation-cache hooks + probes over TransformerLens (lazy optional dep) |
| `lab-council` | external-model consultation (multi-model panels, per-model cost/outcome tracking) |
| `lab-observability` | Prometheus GPU exporter, spend tracker, quota helpers |
| `lab-cli` | the `lab` Typer CLI + experiment/finding state management |

Each of the 14 operator apps (13 Textual TUIs + a Streamlit dashboard) owns its own venv so dependency drift is local; a smoke runner verifies the whole suite still launches.

### 4.3 Two non-negotiable invariants

**ADR-039 — agents MUST be containerized.** Born from an audit that found `shell_exec`/`python_eval` tool servers whose supposed `/workspace` isolation did not exist on the host. Any code path giving a model tool access must declare `# CONTAINER_SPEC: conf/agents/<spec>.yaml` and the spec must exist; both the dispatch wrapper and the platform layer refuse otherwise. Execution is rootless podman (gVisor where applicable). Scoped precisely: a training run or an interp probe is *not* an agent and needs no container — the invariant tracks tool access, not model inference.

**ExpRun — experiments MUST persist incrementally.** Every sweep driver wraps its cell loop in `lab.platform.exp_persistence.ExpRun`, delivering (1) per-cell `trace.jsonl` flushed as it goes (crash-survivable, inspectable), (2) atomic checkpoint JSON, (3) an MLflow run with tier tags. The invariant was paid for: a pre-ExpRun sweep was killed and lost every completed cell. Enforced by a pre-commit hook and by `lab-dispatch`; exemptions carry an explicit debt marker.

### 4.4 The three-layer routing model and scarcity discipline

All inference flows through one OpenAI-compatible LiteLLM proxy; model identity is a config name, backend routing is infrastructure. The charter's routing rule is a cost/privacy discipline with teeth:

> If the work can be done one layer down, it MUST be done one layer down. Promotion requires a recorded measurement showing the lower layer failed, AND the claim being on the deployable critical path.

- **Layer 1 — local** (free, private, recurring): gemma/qwen-class models on the 12 GB card.
- **Layer 2 — open-weight cloud** (the default above the local ceiling): Kimi K2.6, GLM-5.1, DeepSeek V4 Pro, etc. on Ollama Cloud. Open weights are a structural guarantee — the self-hosting exit (SGLang per ADR-015 on rented hardware) is a config change, not a replatform.
- **Layer 3 — frontier** (proprietary or most-expensive open): permitted only with a recorded L2 failure; separately and more tightly spend-capped (ADR-026).

An EXP cannot pre-register a Layer-3 cohort without citing why Layer 2 won't clear the bar. Privacy-sensitive and constraint-gated workflows never leave Layer 1.

### 4.5 Experiment lifecycle (end to end)

```mermaid
sequenceDiagram
    autonumber
    participant O as Operator / body
    participant G as Git (pre-reg)
    participant D as lab-dispatch (gates)
    participant Q as pueue
    participant C as podman/gVisor container
    participant P as ExpRun
    participant M as MLflow + Postgres
    participant K as Findings / scoreboard

    O->>G: commit EXP-NNN pre-reg (seeds, pass^k, CIs, contamination probe)
    O->>D: dispatch conf/sweep/X.yaml
    D->>D: lint: ExpRun? labjobs? CONTAINER_SPEC? pre-reg enforced?
    D-->>O: REFUSE if any gate fails
    D->>Q: enqueue
    Q->>C: run sweep driver (isolated — labjobs progress → operator TUIs)
    loop each cell (model × config × task × seed)
        C->>P: record_cell(...)
        P->>P: flush trace.jsonl + atomic checkpoint
    end
    P->>M: MLflow run + tier tags
    O->>M: lab-exp-analyzer: bootstrap CIs, hypothesis verdicts
    O->>K: F-NNN finding (evidence links: EXP slug + run IDs)
    K->>K: trust ladder promotion (raw → … → verified), scoreboard update
```

The gate placement is the design's defense-in-depth: pre-commit hooks catch violations at authoring time; `lab-dispatch` catches them at launch time; the platform layer (`lab.platform.dispatch`) catches direct-API circumvention. The same rules bind the human operator, AI subagents, and generated workflow code equally — which matters, because most of the code that hits these gates is machine-written.

---

## 5. Sample use cases

**UC-1 — Agents track, the deployability template (EXP-019).** A local 12B model (gemma4-12b) drives `steward`, a real morning-brief application previously driven by a cloud agent. This is the canonical shape of the lab's unit of success: not a benchmark score, but a parity claim (−10 pp bound) against the cloud agent it replaces, with logged trajectories and budget compliance. Every "deployable" label in the lab is anchored to an experiment of this class.

**UC-2 — Capability ceiling → cloud re-anchor (EXP-046 family).** A theorem-proving pipeline (Lean 4 verification per ADR-029) found local deepseek-r1-7b unable to solve miniF2F-valid — a measured Layer-1 ceiling. Per the charter, the correct response was not to weaken the eval but to re-run on the Layer-2 open-weight pool to characterize the *open-source* ceiling. Machine-checkable proof verification also illustrates the scoreboard's preference for oracles over LLM judges where one exists.

**UC-3 — Interpretability track opening (EXP-064/064b → F-042).** Pre-registered causal-intervention study on gpt2/IOI, n=96 with bootstrap CIs, run under ExpRun like any sweep. The naive ablation was INCONCLUSIVE (backup heads mask ~97% of the effect); the frozen-backup path patch isolated the mechanism (+5.61 logit diff, CI [5.29, 5.93]). Demonstrates the per-track bar (mechanistic claims must be *causally validated*, correlational probes insufficient) and that a null/confounded first result is recorded rather than discarded.

**UC-4 — Architectures track opening (EXP-068 → EXP-070 → F-045).** Holo2-8B ScreenSpot-v2 reproduction. The pilot (EXP-068) failed its gates on an infrastructure error-floor confound; instead of hand-waving, a clean pre-registered re-run (EXP-070, 0% infra error) passed all three gates and returned a null Q4→Q8 quantization effect. The pilot→clean-rerun pattern is the framework's answer to "my first run was messy": messiness is fine, but promotion requires a clean pre-registered replication.

**UC-5 — Methodology self-correction (F-036 → F-037 retraction).** A cross-model honesty comparison collapsed because brief-instruction baselines suppress the trained chain-of-thought surface on reasoning-trained models. The retraction produced a durable methodological rule (per-model decoding-surface calibration before cohort comparisons) now applied to all cross-model experiments — the trust ladder converting an error into infrastructure.

**UC-6 — Third-party harness adoption (EXP-067).** When the lab-native SWE-bench patch grader proved broken, the official harness (swebench 4.1.0, real Docker) was adopted after a gold-patch smoke, unblocking three queued experiments. Consistent with ADR-048's posture: prefer maintained external harnesses where they exist; validate them before trusting them (the F-017 lesson applied outward).

---

## 6. Assessment

### Strengths

1. **Gates are mechanical, not aspirational.** The pre-commit + dispatch + platform triple-layer means the discipline survives time pressure and machine-speed code generation. This is the framework's most transferable idea.
2. **Validity and reliability are separated.** Post-F-017, no reproducibility certificate can launder a harness artefact. Few eval frameworks make this distinction structurally.
3. **The evidence chain is machine-checkable end to end**: finding → EXP slug → MLflow run IDs → per-cell trace.jsonl, with `m docs scan` flagging importance-≥7 findings lacking evidence links, and a doc graph propagating staleness through `depends_on` edges.
4. **Demonstrated demotion and retraction.** F-021 demoted, F-036 retracted, EXP-068 gated out. A trust system is only credible if it visibly rejects things.
5. **Method-invariance validated by use.** Two non-agent tracks opened through unmodified machinery within four days of the scope expansion — evidence the apparatus is a general research substrate, not agent-eval scaffolding.
6. **Scarcity discipline turns cost control into epistemics.** Requiring a recorded lower-layer failure before escalating tiers produces, as a side effect, a systematic map of where local/open-weight ceilings actually are.

### Weaknesses and open risks

1. **N=1 operator, N=1 box.** No independent replication outside the lab; "verified" means internally verified. The public mirror (`agent-lab`) is a partial mitigation, not peer review.
2. **Process overhead is real and partially unmeasured.** Every sweep costs 8× single-seed; every gate adds friction. EXP-030b is effectively the first attempt to measure the discipline's own cost/benefit; its 2026-07-10 readout should be treated as load-bearing for how much of this apparatus to keep.
3. **Verification is the ladder's weakest rung.** `verification_attempted → verified` still leans on the same operator and largely the same infrastructure that produced the result; a harness bug shared by run and verification passes both (F-017 was caught by an *external* number, not by the ladder).
4. **Infrastructure fragility taxes the science.** The memory/gotcha corpus (orphaned containers surviving `pueue kill`, venv permission drift breaking cells mid-sweep, proxy-token fallbacks masquerading as infra faults — one caused a retraction) shows single-box ops noise repeatedly reaching the results layer. Fast-bail guards and preflight checks mitigate; they don't eliminate.
5. **Doc-graph hygiene lags** (541 orphans, 4 broken doc-deps at review time). The knowledge layer's value depends on its edges; drift here silently weakens the staleness-propagation guarantee.
6. **Layer-3 governance is ahead of its definition.** The frontier slot exists structurally, but no frontier pick has been made; tier-2/L3 routing rules are enforced against a placeholder.

### Verdict

As a research *methodology encoded in tooling*, the framework is unusually complete for its scale — closer to a registered-report journal's editorial pipeline than to a typical ML experiment repo, with the crucial addition that its rules are enforced by the dispatch path rather than by memory. Its principal unproven assumption is that the overhead pays for itself at N=1; the EXP-030b readout and the sustained cadence of two-track output through July 2026 are the right instruments to test exactly that.

---

*Sources: `docs/charter.md` (incl. 2026-06-16/06-19/07-04 amendments), `roadmap-2026-07.md`, ADR-002/004/008/009/014/039/049/053, `packages/*/README.md`, `apps/README.md`, `docs/findings/index.md`, lab CLAUDE.md. Counts as of 2026-07-08: 108 EXPs, 46 findings, 57 ADRs.*
