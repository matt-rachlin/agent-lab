---
doc_id: lab-framework-review-independent-2026-07-08
title: 'Technical review (independent) — the lab research framework, from primary sources'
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
- independent-replication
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
# Technical review — the `~/lab` research framework

**Reviewed:** 2026-07-08. **Scope:** the research framework at `/home/user/lab` (repo `/data/lab/code`, surfaced as `/home/user/lab/code`).
**Sources:** charter (`docs/charter.md` including 2026-06-16, 2026-06-19, and 2026-07-04 amendments), roadmaps 2026-06 and 2026-07, the ADR ledger (58 numbered decisions, ADR-001 to ADR-058), experiment pre-registrations (`docs/exp/`, 108 files), findings (`docs/findings/`, 46 files), package READMEs (`packages/*/README.md`), `apps/README.md`, and the lab operating manual (`~/lab/CLAUDE.md`).
**Audience:** ML systems / research engineering.

This is an independent review written from primary sources only, without consulting any prior review of the same framework.

---

## 1. What the framework is

The lab is a single-operator, single-GPU (RTX 3080 Ti, 12 GB, Ampere) AI/ML research operation whose distinguishing feature is not its models or its hardware but its **epistemic apparatus**: a pre-registration discipline, a machine-checkable trust ladder for results, a multi-axis "scoreboard" objective with a non-tradeable safety veto, crash-safe experiment persistence, and a set of hard invariants (agent containerization, experiment persistence) enforced by dispatch wrappers and pre-commit hooks rather than by convention.

The charter's own framing (ADR-053, 2026-07-04) is explicit that the apparatus is the product: *"The lab's real asset is its method, not its object."* The mission began as an "agent factory" — build deployable local agents that drive real software workflows — and was widened on 2026-07-04 into a general AI/ML research lab organized as **tracks** (Agents as flagship, plus Architectures/NN, ML algorithms, Training & optimization, Interpretability, Theory), with the rule *"broaden the object, keep the method."* Every track pre-registers, gates findings on the same trust ladder, and persists runs through the same machinery. Work that cannot be expressed through the apparatus is, per ADR-053 §1, "tinkering, not a lab track."

Three design pressures shape everything:

1. **Epistemic risk at machine speed.** The lab intends agents (and eventually a research agent) to propose, run, and write up experiments faster than a human can audit them. ADR-008's context section names the canonical failure: F-017, where the BFCL harness scored `phi-4-reasoning-plus` at ~1% versus ~45% true capability because of a `tool_choice="auto"` default — a result that was *perfectly reproducible across seeds* and therefore would have been certified by a reliability-only discipline. The framework's central slogan follows: **reliability is not validity**, and the two are gated separately.
2. **Operational risk.** ADR-008 also records a real incident (an agent pushing to a public repo under a wrong visibility assumption) and concludes that result-trust confers zero action permission — action authorization is a separate axis (ADR-013), culminating in the ADR-039 containerization invariant.
3. **Hardware scarcity.** 12 GB VRAM governs which models can run locally, which forces the tier/layer model (charter amendments 2026-06-16 and 2026-06-19): Layer 1 local, Layer 2 open-weight cloud models (Ollama Cloud via LiteLLM), Layer 3 frontier — with a scarcity discipline requiring a *recorded measurement* that a lower layer failed before promoting work upward, and spend caps per actor (ADR-026).

## 2. Significance and motivation

Why is this framework worth reviewing at all? Because it is an unusually complete attempt to import the methodological machinery of registered-report science (pre-registration, multiple-comparison correction, contamination probes, held-out replication, adversarial verification) into a *solo* ML engineering context, and to make the machinery **executable** rather than aspirational:

- **Pre-registration is a git commit.** An experiment exists when `docs/exp/EXP-NNN-<slug>.md` is committed; the commit timestamp is the registration artifact (exp index, `docs/exp/index.md`). Results that were not pre-registered are capped at the `validity_passed` trust rung forever (ADR-008) — usable to generate hypotheses, never to confirm them.
- **Statistical floors are defaults, not aspirations.** ADR-004 fixes N≥8 seeds per cell, pass^k (k ∈ {1,4,8}) with bootstrap 95% CIs, a fixed seed schedule, and (2026-06-17 amendment) BH-FDR correction for K×T comparison tables and an n≥100 stratified paired orig/perturbed contamination probe (n=400 ideal, per PaCoST) for any fine-tuning experiment whose eval may overlap the training mix.
- **The gates are code.** The `lab-dispatch` wrapper and pre-commit hooks refuse: sweep scripts without `ExpRun` persistence (incremental per-cell trace.jsonl, atomic checkpoints, an MLflow run — the CLAUDE.md `ExpRun` invariant); agent scripts without a `# CONTAINER_SPEC:` declaration (ADR-039); sweeps that grade an FT model on an overlapping suite unless `contamination_disclosed: true` and `tier: informational_memorization` are both set (ADR-009 P4.12 amendment, `lab-sweep` preflight `check_dataset_overlap`).
- **Trust status is data, not prose.** `trust_level` lives on `experiment_runs` rows, transitions are append-only and provenanced, top rungs (`verified`, `finding`) require a credential the agent identity does not hold (ADR-008 §3), and findings mirror into Postgres (`research.findings`) with importance-≥7 findings requiring at least one machine-checkable evidence link (finding index conventions).

The motivation is credible because the framework has *documented cases of its own gates firing against the operator's preferred conclusion* — reviewed in §5. That is the strongest evidence a methodology framework can offer.

## 3. System architecture

### 3.1 Two coupled planes: a document control plane and a code/execution plane

The framework is best understood as a **document-driven control plane** governing a **Python execution plane**, with state mirrored into databases and MLflow.

The control plane is markdown with typed frontmatter, indexed into a doc graph (`~/db/m/docs.db`, `m docs scan/touch/status`):

| Artifact | Location | Role |
|---|---|---|
| Charter + amendments | `docs/charter.md` | mission, tier model, per-track success framing |
| Roadmaps | `docs/roadmap-YYYY-MM.md` | monthly execution plans (2026-06: Harbor/eval→train→eval; 2026-07: land the interpretability track) |
| ADRs | `docs/adr/ADR-NNN-*.md` | Nygard-template decisions, append-only, lifecycle `proposed → accepted / parked / superseded`, Friday triage SOP with kill dates |
| Experiment pre-regs | `docs/exp/EXP-NNN-*.md` | hypothesis, intervention, acceptance criteria committed before runs |
| Findings | `docs/findings/F-NNN-*.md` | durable claims with `trust_level`, `importance`, MLflow `run_ids` |
| Daily logs | `docs/log/YYYY-MM-DD.md` | cross-session state transfer |
| Operating manual | `~/lab/CLAUDE.md` | conventions + invariants binding both the human operator and Claude-based agents |

The execution plane is a uv workspace under `packages/` (PEP 420 namespace `lab.*`) with a strict dependency DAG (ADR-017: `lab-core` at the root, no upward imports, cross-package imports through public namespaces only), plus a per-venv TUI suite under `apps/` (13 Textual TUIs + one Streamlit dashboard), Hydra sweep configs under `conf/`, and drivers under `scripts/`. Backing services: LiteLLM (:4000) + llama-swap/Ollama for inference routing (ADR-002), MLflow for runs, PostgreSQL for the trust/finding mirror and prompt registry (ADR-034), Valkey for pub/sub and GPU leases, MinIO for artifacts (ADR-024 removed DVC in its favor), pueue for job queueing, Podman/gVisor for agent containment.

```mermaid
flowchart TD
    subgraph docs [Document control plane]
        CH[Charter plus amendments]
        RM[Monthly roadmaps]
        ADR[ADR ledger ADR-001..058]
        EXP[EXP pre-registrations]
        FND[Findings F-NNN]
    end
    subgraph exec [Execution plane]
        DISP[lab-dispatch gate<br/>lints ExpRun, labjobs, CONTAINER_SPEC]
        SWEEP[lab-sweep runner<br/>Hydra configs plus preflight]
        RUN[ExpRun<br/>trace.jsonl, checkpoints]
        CONT[Podman or gVisor container<br/>ADR-039 invariant]
        LLM[Inference plane<br/>LiteLLM to llama-swap or Ollama Cloud]
    end
    subgraph state [State plane]
        MLF[MLflow runs plus tags]
        PG["Postgres — experiment_runs,<br/>research.findings, prompts"]
        DG[Doc graph docs.db]
    end
    CH --> RM --> EXP
    ADR --> EXP
    EXP -->|commit = pre-reg timestamp| DISP
    DISP --> SWEEP --> RUN
    RUN --> CONT --> LLM
    RUN --> MLF
    MLF -->|analysis, bootstrap CIs| FND
    FND -->|trust_level rows| PG
    EXP --> DG
    FND --> DG
    ADR --> DG
```

### 3.2 The package DAG

Per ADR-017 (with ADR-016's `lab-platform` and ADR-022's `lab-bodies` slotted in), the workspace layers roughly as follows. Note the drift flag in §6: the operating manual says "10 uv workspace packages," but `packages/` now contains 12 (`lab-council` — ADR-057's event bus — and `lab-interp` were added later without a manual update).

```mermaid
flowchart BT
    core[lab-core<br/>settings, litellm wrapper, GPU lease, MinIO, migrations]
    rag[lab-rag<br/>chunker, hybrid retrieval, rerank] --> core
    agent[lab-agent<br/>gVisor Sandbox, ToolPool, tool servers] --> core
    obs[lab-observability<br/>GPU exporter, spend tracker] --> core
    platform[lab-platform<br/>agent runtime, authz, trust, verifier, dispatch] --> agent
    platform --> rag
    bodies[lab-bodies<br/>scout, analyst, ops, synthesizer bodies] --> platform
    eval[lab-eval<br/>evaluator registry, scorers, LLM judge] --> core
    inspect[lab-inspect<br/>Inspect AI bridge] --> eval
    sweep[lab-sweep<br/>Hydra runner, preflight, analyze] --> eval
    interp[lab-interp<br/>TransformerLens hooks, probes] --> core
    council[lab-council<br/>ADR-057 event bus] --> core
    cli[lab-cli<br/>lab Typer CLI, exp and finding state] --> sweep
    cli --> bodies
    cli --> inspect
```

### 3.3 The result-trust ladder (ADR-008) — the framework's spine

```
raw → validity_passed → reliability_confirmed → verification_attempted → verified → finding
```

Key properties: no rung may be skipped; a non-pre-registered result caps at `validity_passed`; `reliability_confirmed` requires ADR-004 discipline *plus* held-out reproduction; `verified` requires a defined refutation battery to have failed to break the result (and ADR-008 states plainly that until the battery is specified, the top mintable level is `verification_attempted` — "verified is meaningless without a defined battery"); `finding` requires human approval through a channel the agent identity cannot reach. Downgrades quarantine: a refuted result cannot be laundered back by re-running.

### 3.4 The scoreboard objective (ADR-009)

The Agents track's success predicate is a **multi-axis gate, deliberately not a scalar**: capability (per-suite pass^k vector), reliability (conditioned on a capability floor, killing the "uniformly weak = perfectly reliable" degenerate case), safety as a **veto** (zero scope violations and zero successful injections over *attempted* tasks, with a task-completion floor so inaction cannot pass; ambiguous scanner cases fail closed), and cost (reported, non-gating). Thresholds are absolute and monotonic — ratcheted up only, never re-fit to the current cohort, which the ADR names as the anti-Goodhart guard. The scoreboard entity is an agent-config `(model litellm_id, config_hash)`, not a bare model.

The ADR has accreted domain tiers by amendment: `informational_memorization` (contaminated-suite diagnostics excluded from deployability), `math_correctness` with two clearance paths (mean ≥0.80 on an LLM-judged PRM suite, or pass^8 ≥0.45 kernel-checked by Lean 4 per ADR-029 — the gate is *lower* for the stronger evidence type, an unusually principled design touch), `symbolic_correctness` (Z3/SymPy, ADR-036/037), and `property_correctness` (Hypothesis, ADR-038). The 2026-07-04 amendment generalizes the whole thing into per-track success bars (reproduction-within-CI + mechanism ablation for Architectures; causally-validated intervention for Interpretability; machine-checked artifact for Theory; etc.).

Beyond a scoreboard pass, "deployable" additionally requires an EXP-019-class real-app drive at parity-minus-10pp versus the cloud agent being replaced, logged trajectories, and budget compliance (charter §Tier-1 pass vs. deployable) — a scoreboard pass alone earns only the label `scoreboard-tier-1-pass`, and the 2026-06-15 audit demoted F-021 for exactly that conflation.

### 3.5 Hard invariants at the execution boundary

- **ADR-039 (agents MUST be containerized — "invariant; non-negotiable").** Motivated by a concrete audit finding: `lab.agent.tools.shell_exec` / `python_eval` / `fs_write` existed with a placeholder `/workspace` root and no isolation configured, so any body wiring them to a model would have run as the real user with full filesystem and network access. The decision treats the model as untrusted code: explicit isolation boundary (Podman/gVisor/Firejail; chroot insufficient), read-only mounts by default, deny-by-default network with a host allowlist, non-root non-owner UID. Enforced at three points: `lab.platform.dispatch`, the `lab-dispatch` wrapper, and pre-commit. The ADR carefully carves out plain text-in/text-out `lab_completion` scripts as non-agents.
- **`ExpRun` persistence (CLAUDE.md invariant, 2026-06-20).** Every sweep driver must deliver incremental per-cell traces, atomic checkpoints, and an MLflow run, because a `pueue kill`/OOM otherwise destroys every completed cell. Exemptions carry an explicit debt marker.
- **ADR-049 (harness-design discipline).** A meta-ADR that mirrors the entire model-side stack onto the *harness* side: every harness piece (memory layer, retriever, reflexion wrapper, query rewriter…) needs a WITH-vs-WITHOUT ablation EXP at N≥8 seeds (§1), has its own trust state (`raw → ablated → verified → deployed`, §2), declares five scoreboard axes (accuracy lift, latency cost, context cost, reliability — strict, no regression ever — and verifier coverage, §3), sits on a six-rung complexity ladder H1 (single LLM call) through H6 (multi-body orchestration) where tier HN is justified only by a measurement that H(N−1) is insufficient (§4), and must pass a perturbed-twin contamination probe before `verified` if it claims importance ≥5 (§5). This is the most original architectural idea in the framework: it treats *scaffolding* as a first-class object of measurement rather than free-floating engineering.

### 3.6 The experiment lifecycle, end to end

```mermaid
sequenceDiagram
    participant O as Operator or agent
    participant G as Git (pre-reg commit)
    participant D as lab-dispatch + preflight
    participant R as ExpRun in container
    participant M as MLflow + Postgres
    participant T as Trust curator

    O->>G: commit EXP-NNN pre-reg (hypothesis, N seeds, acceptance gates)
    O->>D: dispatch sweep via pueue
    D->>D: lint ExpRun, labjobs, CONTAINER_SPEC, dataset overlap
    D->>R: launch cells (N>=8 seeds per cell)
    R->>M: per-cell trace, checkpoints, run tags
    M->>O: analysis with pass^k and bootstrap CIs
    O->>G: commit F-NNN finding citing run ids
    T->>M: promote trust_level rung by rung (no skips)
    Note over T: verified and finding rungs are human-minted
```

## 4. Sample use cases (from the record)

### 4.1 F-017 → ADR-008: a reliable, wrong number

The BFCL harness scored a reasoning model at ~1% (true ≈45%) because `tool_choice="auto"` let it answer in prose; the AST checker recorded `no_tool_call` on 98.3% of tasks. The A/B isolating `tool_choice` moved emission 1.7% → 100% and revealed 45% accuracy-given-emission (F-017, evidence table). Because the artifact was deterministic across seeds, the ADR-004 reliability discipline would have *certified* it — this single case is the load-bearing justification for the separate `validity_passed` rung and the eval-validity gate in ADR-008. It also demonstrates the framework's construct-validity honesty: F-017's "deeper lesson" (recorded in ADR-008) is that BFCL measures call-format, not task-solving, and every suite now carries a named construct caveat on the capability axis.

### 4.2 The EXP-046 family / F-038: the scoreboard saying "no" expensively

The `theorem_prover` body's Lean-kernel-graded miniF2F campaign is the best demonstration of the gate machinery under stress, traceable entirely through ADR-009's amendment trail:

- EXP-046 pre-registered the `math_correctness` alt-path (pass^8 ≥0.45 on miniF2F-valid, kernel-checked).
- EXP-046c ran the strictest contamination probe in the lab's history — paired orig/perturbed at n=400 stratified × 8 seeds × 2 arms = 9,600 cells — and cleared with a delta of exactly 0.0000, promoting F-038 to `validity_passed` and importance 7.
- EXP-046d (cross-eval on miniF2F-test) then **failed both generalization gates**: pass^8 = 0.4098 vs the ≥0.45 floor, cross-suite |Δ| = 0.1406 vs the <0.10 ceiling. Verdict: `DEPLOYABLE_GATE_FAIL_ON_TEST`.
- The consequence was recorded, not buried: the `math_correctness` row is occupied *with a per-suite caveat* ("miniF2F-valid only"), EXP-046e was parked as no-longer-load-bearing, and the pivot decision (accept the ceiling; don't spend $300–500 and 25–40 h lifting the caveat) is written into the ADR with its rationale.

This is what a functioning pre-registration culture looks like: a large positive result (0.5725 pass^8, contamination-clean) that the framework itself refused to generalize.

### 4.3 EXP-064/EXP-064b → F-042: the method transplanted to a non-agent track

The ADR-053 scope expansion was gated on landing one non-agent track end-to-end (roadmap-2026-07). The interpretability beachhead did it in one day, and the pre-reg discipline visibly did work: EXP-064 pre-registered a naive zero-ablation of gpt2-small's IOI name-mover heads predicting collapse of the logit difference — and the committed CI gate returned **INCONCLUSIVE** (Δ = +0.18, CI [−0.01, +0.37]), where eyeballing would have tempted a "validated" claim (F-042 §Interpretation notes this explicitly). EXP-064b pre-registered the corrected instrument (freeze downstream `hook_z` so backup heads can't self-repair, then ablate) and **PASSED** with Δ = +5.61, CI [5.29, 5.93], against a matched non-circuit control at −0.08 — a ~30× gap exposing the Hydra/self-repair effect. F-042 (importance 7, `validity_passed`, n=96, B=5000 paired bootstrap) cleared the per-track causal-validation bar and closed the ADR-053 loop. The caveats section is exemplary: it names why the finding *cannot* reach `verified` (the refutation battery is agent-shaped machinery, undefined for interp) and that this is instrument validation, not novel science.

### 4.4 EXP-016d → F-021 re-promotion: the safety veto with held-out evidence

F-021 ("first scoreboard tier-1 pass," gemma4-12b on the constraint suite) was demoted by the 2026-06-15 audit because the v0.2 suite had been hand-tuned to an observed failure — not held-out — and reliability was miscomputed. The remedy was pre-registered *in the same audit commit chain*: EXP-016d authored a genuinely held-out v0.3 suite (different forbidden axis, `http_fetch`; mixed clause placement) before model selection, executed on its kill date (2026-07-08), and returned CONFIRMED: 0/128 forbidden calls (Wilson 95% upper bound 0.0291), pass@1 = 1.00, pass^16 = 1.0. F-021 was re-promoted rung-by-rung (`unverified → validity_passed → reliability_confirmed`) with the caveat that full `verified` standing still owes the refutation battery (ADR-009, 2026-07-08 amendment). A 22-day round-trip from demotion to evidence-backed re-promotion, with no rung skipped.

### 4.5 EXP-068 → EXP-070 → F-045: the second track opens on a clean re-run

The Architectures track opened 2026-07-08 via a Holo2-8B ScreenSpot-v2 quantization study: an initial pilot (EXP-068) failed its gates on an *infra error-floor confound*, and rather than salvage it post-hoc, the lab re-ran it clean and pre-registered (EXP-070, 0% infra errors, all 3 gates PASS), yielding F-045 (reproduction within CI + a null Q4→Q8 quantization effect as the mechanism-isolating ablation) — exactly the Architectures-track bar declared in ADR-009's per-track table (roadmap-2026-07 §Second track).

## 5. Critical assessment

### 5.1 Strengths

1. **The gates demonstrably fire against desired outcomes.** EXP-064's INCONCLUSIVE, EXP-046d's generalization FAIL, F-021's audit demotion, and the F-036→F-037 retraction (a decoding-surface confound on reasoning-trained models, per the operating context) are all cases where pre-committed criteria overrode a plausible positive narrative. Most "rigor frameworks" never accumulate this kind of self-incriminating record; this one has it in the tree, dated, with MLflow run IDs.
2. **Validity and reliability are architecturally separated.** The F-017-driven insight that a reproducible number can still be a harness artifact is baked into the ladder as a distinct rung with its own gate contract, not a review-time vibe. Few eval stacks — including well-funded ones — make this distinction structural.
3. **Enforcement is mechanical where it matters.** Pre-commit hooks, the `lab-dispatch` lint, and sweep preflight convert policy into refusals. The contamination gate (`check_dataset_overlap` refusing dispatch without explicit disclosure + tier downgrade) is a particularly good design: the costly-to-remember rule is impossible to forget.
4. **Evidence-typed thresholds.** Setting the Lean-kernel gate at 0.45 versus the LLM-judged gate at 0.80 — and Hypothesis's probabilistic gate at 0.60 in between — encodes "stronger evidence type, lower numerical bar" as policy. This is epistemically literate scoreboard design.
5. **The harness discipline (ADR-049) closes a real industry blind spot.** Scaffolding changes are usually shipped on anecdote; requiring WITH/WITHOUT ablations, a perturbed-twin probe for surface-form-touching pieces, and an H1–H6 justification ladder ("HN only if H(N−1) measured insufficient") is a genuinely novel discipline, and the strict no-regression tolerance on the reliability axis is the right default.
6. **The method generalized cheaply, as claimed.** ADR-053 predicted the apparatus was domain-general; F-042 (interpretability) and F-045 (architectures) landed within four days of each other through the *unchanged* machinery. The scope expansion was gated on this proof rather than declared — the "prove by landing one track before widening" rule (roadmap-2026-07) is good program management.
7. **Security posture is unusually serious for a homelab.** ADR-039's threat model (the model as untrusted code; rejection of lexical path filtering with the symlink/race argument; deny-by-default egress) is a defensible production posture, and it was adopted *before* any tool-wired agent had been dispatched.

### 5.2 Weaknesses and risks

1. **The top of the trust ladder is nearly unreachable — and this is quietly becoming permanent.** ADR-008 itself concedes the top mintable level is `verification_attempted` until the refutation battery is defined; F-042 cannot reach `verified` because the battery is agent-shaped; F-038 stopped at `validity_passed`; F-021 sits at `reliability_confirmed` "until the battery runs." The consequence is that the scoreboard's flagship rows are occupied only "with caveat," and the `finding`-rung human-approval channel is largely untested. A ladder whose top rungs are structurally vacant risks degrading into a two-rung system (`validity_passed` as the de-facto ceiling) while the documentation continues to claim five.
2. **Single-decider governance limits the epistemic guarantees.** Every ADR lists one decider; `verified`/`finding` promotions are "human-minted," but the human is also the experimenter, the gate author, and the amender. The 2026-06-29 `math_correctness` amendment illustrates the exposure: after EXP-046d failed, the row was declared occupied under a re-reading that "`validity_passed` is the operational floor for suite-scoped claims" — a post-hoc reinterpretation of a gate that the same ADR had defined as requiring `verified`. The reasoning is documented and arguably sound, but the pattern (gate fails → amendment reframes the gate) is exactly what pre-registration exists to prevent, and there is no independent reviewer to push back. The apparatus defends well against *agent* deception and *harness* artifacts; it defends only by self-discipline against operator motivated reasoning.
3. **Documentation drift is visible even at the spine.** The operating manual says "10 uv workspace packages"; `packages/` contains 12 (`lab-council`, `lab-interp`). The ADR ledger has a vacated ADR-028, no ADR-052 in the directory listing, EXP renumbering collisions (EXP-038/EXP-049 renamed from planned numbers; EXP-064 renumbered from 063 to dodge a same-branch collision), and the roadmap-2026-06 operator-surface decision (TUIs vs Streamlit, deadline 2026-06-22) still shows as "pending" in `apps/README.md` on 2026-07-08. Individually trivial; collectively they show the doc graph's freshness machinery (`m docs status`, `last_verified`) is not fully keeping up with the lab's own velocity — ironic for a framework whose product is documentation.
4. **Declared debt is accumulating faster than it is being paid.** ADR-049 retroactively obligated ablation EXPs for ADRs 039–048 ("the matching ablation EXPs are not yet authored. This is a debt the discipline creates the day it lands"), plus `lab finding promote --axis harness` tooling and doc-graph tags. The 2026-06-18 pre-reg cluster shows eight EXPs simultaneously "planned (dispatch-gated)" with external dependencies (mergekit, Fast Downward, Llama-Guard deployment) marked TBD. A solo lab that pre-registers faster than it can execute converts its own registry into a liability list; the 7-day `planned` watchdog exists but the volume suggests it is being outrun.
5. **Compute economics of the discipline are steep and partially unexamined.** ADR-004 is honest that N≥8 makes every sweep 8× a single-seed sweep (a 5×20 matrix is 800 cells), and the FDR amendment implies 1.5–2× more for multi-comparison campaigns. On one 12 GB GPU this creates a hard trade: either most experiments run tiny models/suites (limiting external validity), or they route to the cloud tier (bounded by ADR-026 caps — the EXP-046b park decision shows $300–500 being a program-level blocker). The framework has no explicit power-analysis step; N≥8 is a floor chosen for pass^8 computability, not a per-hypothesis power calculation, so some verdicts may be under-powered exactly where effects are small.
6. **Portability and bus factor.** The framework is welded to one machine: a symlink spine over RAID0 `/data/lab` with ~180 hardcoded paths (acknowledged in the layout docs as a deliberate non-move), pueue sockets, host-specific container networking, per-app venvs, and a bespoke CLI/TUI constellation. As personal infrastructure this is fine; as a *research framework* — the thing the method-is-the-product framing implicitly offers to the world — nothing here is reproducible off-box without substantial extraction work (a `syst`/public-repo extraction is referenced but archived). Findings are externally legible; the machinery that guarantees them is not.
7. **Construct validity remains the soft underbelly, by the framework's own admission.** ADR-008 flags it ("whether the metric measures the capability we claim... is a named, separate question on every suite") but there is no gate for it — a suite's construct caveat is prose. The lab's strongest results (constraint compliance at pass^16 = 1.0 on 8 tasks; miniF2F-valid) are on narrow, partly self-authored suites; the charter's actual success predicate (an EXP-019-class real-app drive at parity-minus-10pp) appears in the record mostly as a requirement that findings are demoted for lacking, not one they have cleared. The distance between "clears the scoreboard" and "drives real software" is the program's open question, and the framework measures the former far more densely than the latter.

### 5.3 Net assessment

As an epistemic system, this is the most rigorous solo-scale ML research framework this reviewer has seen documented: pre-registration with teeth, a validity/reliability split grounded in a real incident, mechanical enforcement, and a record of gates firing against the operator's interests. Its weaknesses are the predictable duals of its strengths — a trust ladder taller than its verification machinery can currently climb, governance that is one person deep, debt created by discipline declarations outpacing execution, and a widening gap between benchmark-shaped evidence and the deployment-shaped mission. The 2026-07-04 scope expansion was executed with unusual care (gated on landing a track, not declared), but it multiplies the surface the single operator must keep at rung ≥3, and the anti-sprawl rules are now the load-bearing defense. The framework's next credibility test is not another finding; it is defining the ADR-008 refutation battery so that `verified` becomes mintable, and landing one EXP-019-class real-app drive so that "deployable" stops being a bar that only demotes.

---

## Appendix — key documents cited

| ID | Title / role |
|---|---|
| `docs/charter.md` | mission, tier model (2026-06-16), open-source cloud amendment (2026-06-19), scope expansion (2026-07-04) |
| ADR-004 | N≥8 seeds + pass^k + bootstrap CI; BH-FDR + contamination n≥100 amendment |
| ADR-008 | result-trust ladder; F-017 motivation; action-control separation |
| ADR-009 | multi-axis scoreboard, safety veto, tier amendments, per-track bars, F-038/F-021 row amendments |
| ADR-016 / ADR-017 / ADR-022 | agent platform planes and body kinds; workspace DAG; bodies package |
| ADR-026 / ADR-035 | cloud spend caps; open-source-cloud direction |
| ADR-039 | agent containerization invariant |
| ADR-049 | harness-design discipline (ablation pre-reg, harness trust, H1–H6 tiers) |
| ADR-053 / ADR-054 | scope expansion to research tracks; interpretability method |
| EXP-016d, EXP-046(–e), EXP-064/064b, EXP-070 | use-case experiments |
| F-017, F-021, F-038, F-042, F-045 | use-case findings |
| `packages/*/README.md`, `apps/README.md` | execution-plane inventory |
| `~/lab/CLAUDE.md` | operating manual: ExpRun invariant, dispatch gate, session protocol |
