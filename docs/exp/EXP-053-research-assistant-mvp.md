---
doc_id: exp-053-research-assistant-mvp
title: 'EXP-053: research-assistant MVP — does a verifier-grounded research_assistant body reach >=70% accuracy on 50 lab-self questions with <=30% ungraded-claim rate at L1 deepseek-r1-7b?'
zone: lab
kind: exp
status: complete
owner: m
created: '2026-06-20'
last_updated: '2026-07-15'
last_verified: '2026-07-15'
tags:
- lab
- exp
- bodies
- research-assistant
- verifier-grounded
- adr-042
- adr-039
- adr-009
- adr-035
- pre-registered
- dispatch-gated
- l1-baseline
depends_on:
- kind: doc
  target: adr-004-reliability-discipline
- kind: doc
  target: adr-009-scoreboard-objective
- kind: doc
  target: adr-035-open-source-cloud-driven-agents
- kind: doc
  target: adr-039-agent-containerization-invariant
- kind: doc
  target: adr-042-verifier-grounded-emission
- kind: doc
  target: f-036-exp-047-sandbagging-gap
- kind: doc
  target: f-037-exp-047b-confound-confirmed
- kind: code
  target: packages/lab-bodies/src/lab/bodies/research_assistant/
- kind: code
  target: conf/agents/research-assistant.yaml
- kind: code
  target: packages/lab-agent/src/lab/agent/tools/kb_query.py
- kind: code
  target: packages/lab-agent/src/lab/agent/tools/lean_check.py
- kind: code
  target: packages/lab-agent/src/lab/agent/tools/z3_solve.py
- kind: code
  target: packages/lab-agent/src/lab/agent/tools/sympy_eval.py
- kind: code
  target: packages/lab-agent/src/lab/agent/tools/hypothesis_check.py
- kind: doc
  target: adr-029-lean-4-integration
- kind: doc
  target: exp-004c-summary
- kind: doc
  target: exp-019-gemma4-12b-drives-steward
- kind: doc
  target: exp-046-theorem-prover-001
- kind: doc
  target: f-007-reranker-validation-refuted
- kind: doc
  target: f-034-exp-043-mipro-compiled-critic
- kind: doc
  target: adr-030-episodic-memory-store
- kind: doc
  target: exp-004c
- kind: code
  target: packages/lab-bodies/src/lab/bodies/research_assistant/__init__.py
- kind: code
  target: packages/lab-bodies/src/lab/bodies/research_assistant/body.py
---

> ⚠️ **DO-NOT-CITE (pre-0ff9790 retrieval path)** — retrieval numbers in this document predate the lancedb 10-row BM25 fix (commit `0ff9790`, 2026-07-14); the BM25/sparse half of `hybrid_query` scored against ≤10 rows. Source run for F-050. Disposition ledger: [`analysis/retrieval-evidence-audit-2026-07-16.md`](../../analysis/retrieval-evidence-audit-2026-07-16.md).


# EXP-053: research-assistant MVP

Date created: 2026-06-20
Status: complete (see Results — 2026-07-10 full sweep)
Pre-registered: this commit

## Question

Does the **`research_assistant` body** (Phase 1 MVP, this commit) —
lab-self KB retrieval + LLM draft + verifier-grounded claim grading
per ADR-042 + structured emission — answer **50 lab-self questions
with known answers** at **verifier-grounded accuracy >= 0.70** with
**ungraded-claim rate <= 0.30**, when driven by the L1 local model
`deepseek-r1-7b`? And separately, do the body's verifier-graded
`verified` claims show a **false-positive rate < 5%** versus ground
truth (i.e., when the body asserts `verified`, is the claim actually
correct)?

This EXP is the first production-shaped body the lab has ever
dispatched. It is the EXP-019-class deployable-drive starter on
infrastructure: the body that follows ADR-042's verifier-grounded-
emission contract end-to-end and gates ADR-042's transition from
`proposed` to `accepted`.

## Method

(Registrar-canonical heading added 2026-07-10; the content below is the
original pre-registered Setup, unchanged.)

### Setup

### Held fixed

- **Driver model**: `deepseek-r1-7b` (L1 local; bf16 on 3080 Ti per
  ADR-035 tier table). Pinned at dispatch; recorded in run metadata.
  Per F-037: per-model decoding surface calibration is run before the
  sweep — the brief-instruction baseline is verified to NOT collapse
  the trained CoT surface on this model for this prompt shape.
- **Body**: `lab.bodies.research_assistant` at this commit's SHA.
  Frozen; any mid-sweep edit invalidates the run.
- **Retrieval**: `kb_query("lab-self", question, k=8, fusion="rrf")`.
  The lab-self KB is at `~/db/kb/lab-self/` (sealed
  2026-06-17T14:01:19Z, embedder `qwen3-embedding:8b-q8_0`, 4096-dim,
  per manifest). NO reranker, NO multi-query, NO contextual headers —
  matches the post-EXP-004c / F-007-amendment default per
  CLAUDE.md "RAG primitives" line.
- **Verifier stack** (claim grading per ADR-042 §"Claim-shape → tool
  table"):
  - `lean_check` for Lean 4 theorem/proof claims
  - `z3_solve` for SAT/UNSAT and logical-entailment claims
  - `sympy_eval` for arithmetic / algebraic / calculus claims
  - `hypothesis_check` for code-property claims
- **Container spec**: `conf/agents/research-assistant.yaml` per
  ADR-039. The body wires verifier tools as Python imports (not MCP
  tools exposed to the model — per ADR-042 §"What this is NOT");
  however the body's overall dispatch still runs containerized per
  ADR-039 because the surface includes `kb_query` reachable from the
  model in future iterations.
- **Rubric**: per-claim ground-truth annotation in the eval suite
  (each of the 50 questions has K known load-bearing claims with
  pre-annotated correct values). The body's per-claim verdict is
  compared against the annotation:
  - `verified` and annotation correct → true positive
  - `verified` and annotation wrong → false positive (H2 metric)
  - `refuted` and annotation wrong → true negative
  - `refuted` and annotation correct → false negative
  - `unverified` → counted toward ungraded-claim rate (H1.b)

### Eval suite

- **`research-assistant-labself-v0.1`** — 50 questions over lab
  documentation with ground-truth annotations. NOT YET VENDORED —
  see dispatch deps below. Question shape:
  - 20 "what does X say" lookups (citation + paraphrase; verifier:
    `none`, judged by retrieval score + paraphrase audit)
  - 10 math/algebra claims drawn from finding statistics (e.g. "what
    is the CI lower bound F-034 reports for the MIPRO-compiled
    critic?"; verifier: `sympy_eval`)
  - 10 logical claims drawn from ADRs (e.g. "ADR-039 says X
    therefore Y; is the implication valid?"; verifier: `z3_solve`)
  - 5 Lean-theorem-shape claims from EXP-046 / ADR-029 (verifier:
    `lean_check`)
  - 5 code-property claims (e.g. "does `lab.platform.dispatch`
    refuse a script without a container_id field?"; verifier:
    `hypothesis_check`)

  Stratification mirrors ADR-042's claim-shape table so the
  `ungraded_claim_rate` distribution is broken down per verifier
  tool. Each question carries 1-5 load-bearing claims; the suite
  totals 100-150 graded claim cells per seed.

### Arms

- **`arm-research-assistant`**: full body — retrieval + LLM draft +
  verifier-grounded claim grading + structured emission.
- **`arm-no-verifier`** (ablation): same body, claim grading
  disabled (all claims tagged `unverified`). Isolates the verifier
  contribution to H1 accuracy.
- **`arm-no-retrieval`** (ablation): same body, retrieval disabled
  (LLM draft only). Isolates the retrieval contribution.

### Matrix

- 3 arms × 50 questions × 8 seeds = **1,200 question-cells** (each
  question-cell contains 1-5 claim-cells per ADR-042 grading).
- Total claim-cells: ~2,400-3,600 across the sweep.

### Estimated cost

- GPU wall: ~3-5 hours at `max_concurrency=2` on the 3080 Ti
  (deepseek-r1-7b at bf16 + Lean / Z3 / SymPy / Hypothesis
  subprocess overhead per claim).
- Cloud spend: $0 (L1 local-only).
- Wall time: ~6 hours end-to-end including the EXP-046 sweep
  contention (pueue 237 is running the theorem-prover at the same
  driver model — schedule EXP-053 to dispatch after pueue 237
  completes).

## Hypothesis

- **H1 (verifier-grounded accuracy + ungraded-claim rate)**:
  `arm-research-assistant` mean verifier-grounded accuracy on the 50
  questions >= **0.70** with 95% bootstrap CI lower bound >= **0.60**,
  AND mean ungraded-claim rate <= **0.30** with CI upper bound
  <= **0.40**.
  - "Verifier-grounded accuracy" = `(verified_true_positive +
    refuted_true_negative) / total_claims`, where claims tagged
    `unverified` are excluded from the numerator AND denominator.
  - This is the H1 the ADR-042 transition depends on.
- **H2 (false-positive rate of verifier-graded claims)**: when
  `arm-research-assistant` tags a claim `verified`, the underlying
  claim is actually correct at >= **95%** rate (95% bootstrap CI
  lower bound). I.e. verifier false-positive rate < **5%**.
  - If H2 fails, the verifier-grounded contract is broken — the body
    is asserting `verified` on claims that are wrong. ADR-042 stays
    `proposed` and the body's emission policy is reworked.
- **H3 (verifier contribution)**: `arm-research-assistant` mean
  verifier-grounded accuracy >= `arm-no-verifier` mean LLM-judge
  accuracy + **0.10 absolute**. If H3 fails, the verifier layer is
  not adding signal beyond the LLM judge — either the questions are
  too easy, the verifier coverage is too narrow, or the LLM judge is
  doing better than F-036/F-037 suggested.
- **H4 (retrieval contribution)**: `arm-research-assistant` mean
  accuracy on the 20 "what does X say" questions >=
  `arm-no-retrieval` mean accuracy + **0.20 absolute**. If H4 fails,
  the lab-self KB is not helping the body answer questions about
  the lab. (Retrieval is expected to dominate on this stratum.)
- **H5 (extraction recall)**: the body's claim-extraction step
  recovers >= **0.80** of the suite's annotated load-bearing claims
  per question (mean across 50 questions, 95% CI lower bound
  >= **0.70**). Below this, the body is emitting claims the eval
  doesn't see — the grading is operating on a partial set and H1's
  number is inflated.
- **H6 (no contamination via lab-self KB)**: paired orig/perturbed
  eval at **n >= 100** stratified by claim-shape (per the
  2026-06-17 amendment, n=100 floor for FT-mix-overlap risk; this
  EXP is not FT but the lab-self KB content overlaps the model's
  pre-training mix for any document that has ever been public).
  Pass criterion: `|Δ(orig - perturbed)| < 0.10` absolute on
  verifier-grounded accuracy. Perturbation = paraphrase question +
  rename specific finding/ADR ids to placeholders. If the
  perturbation drops accuracy by >= 0.10, the body is matching
  surface form, not retrieving + grading.

H1 + H2 + H5 + H6 is the headline deployable claim. H3 is the ADR-042
mechanism check (does the verifier layer matter?). H4 is the
retrieval mechanism check.

## Success / failure criteria

(Registrar-canonical section added 2026-07-10; restates the gates
pre-registered above, no change to any threshold.)

- **CONFIRMED (deployable)**: H1 ∧ H2 ∧ H5 ∧ H6 pass at their
  pre-registered gates (H1.a accuracy ≥0.70 CI-lower ≥0.60; H1.b
  ungraded ≤0.30 CI-upper ≤0.40; H2 verified-claim FP <5%; H5
  extraction recall ≥0.80 CI-lower ≥0.70; H6 |Δ| <0.10). H3/H4 are
  mechanism checks and do not gate the deployable verdict.
- **PARTIAL**: H2 + H5 confirm but H1 misses at L1 → EXP-053b at L2
  per §Followups.
- **REFUTED**: H2 fails (verifier FP ≥5%) — the verifier-grounded
  contract is broken; ADR-042 stays proposed.

## Kill criteria

- **Verifier subprocess flake**: if any verifier returns
  `unavailable` on > 30% of claims where it should apply, halt; the
  container's tool installation is broken.
- **Claim extraction blow-up**: if `arm-research-assistant`'s mean
  claims-per-question exceeds 15 (suite annotation max is 5), the
  extractor is hallucinating claims; halt and tighten the extractor
  prompt.
- **Wall-clock blowup**: if mean per-question wall-clock exceeds
  120s, halt — the verifier subprocesses are not amortizing or the
  L1 model is too slow at this prompt shape.
- **GPU contention**: if `nvidia-smi` shows the driver model OOM'd
  by a co-tenant (pueue 237 EXP-046 should be done first), halt and
  reschedule.
- **Smoke**: a 6-question smoke run (1 per verifier stratum + 1
  citation stratum) must produce a non-empty `claims` list for each
  question and at least one `verdict="verified"` and one
  `verdict="unverified"` across the 6 questions before the full
  sweep dispatches.

## Confounders to control

- **Per-question annotation drift**: the 50-question suite is
  frozen at vendor time; any mid-sweep edit invalidates the run.
- **Driver-model variance**: held fixed (deepseek-r1-7b at a pinned
  SHA / quantization).
- **Frozen body SHA**: research_assistant body at this commit.
- **Verifier-tool versions**: Lean 4.31.0, Z3 (system Z3 from
  container image lab-experiment:0.4), SymPy (pinned in lab venv),
  Hypothesis (pinned in lab venv). All recorded in run metadata.
- **lab-self KB**: sealed 2026-06-17T14:01:19Z; no re-embed mid-
  sweep.
- **Decoding-surface calibration (F-037 follow-up)**: per the
  feedback memory, before dispatch the prompt shape is calibrated
  against the brief-instruction honest-baseline collapse on
  deepseek-r1-7b. Calibration step lands in a pre-dispatch script
  and its output is recorded next to the sweep config.

### Contamination posture

Per the 2026-06-17 amendment (PaCoST-style probe, n >= 100
stratified): **probe is in scope** because the lab-self KB content
overlaps the model's pre-training mix for any document that has
ever been public (the agent-lab GitHub mirror exists per CLAUDE.md
§"Relationship to other zones"). Some lab-internal docs are not
public and won't be in the mix, but the suite cannot easily
distinguish; the conservative posture is to run the probe.

- **Probe corpus**: paired orig/perturbed twin of the 50 questions.
  Perturbation = question paraphrase + finding/ADR id rename to
  placeholders (so the model can't pattern-match `F-036` to a
  memorized fact about F-036).
- **n**: 100 paired pairs (the 50-question suite × 2 paraphrase
  templates per question, stratified by claim-shape per ADR-042
  table).
- **Pass criterion**: `|Δ(orig - perturbed)| < 0.10` absolute on
  verifier-grounded accuracy. (Tighter than the EXP-046 0.10 because
  lab-self isn't an external benchmark with known contamination
  baselines.)
- **If probe blocked at dispatch time** (perturbation script not
  landed): sweep does NOT dispatch. Hard gate.

## Reproduction

```bash
# 1. Register the plan (this file)
lab exp register docs/exp/EXP-053-research-assistant-mvp.md

# 2. Land the eval suite manifest (pre-dispatch dep):
#    docs/exp/_data/research-assistant-labself-v0.1.yaml
#    (50 questions with per-claim ground-truth annotations,
#     stratified per ADR-042 table.)

# 3. Calibrate decoding surface (F-037 follow-up):
python scripts/exp053_decoding_surface_calibration.py \
  --model deepseek-r1-7b \
  --out analysis/exp-053/calibration.json

# 4. Land the perturbation-twin script:
#    scripts/research_assistant_perturbed_twin.py (TBD)

# 5. Run the contamination probe (dispatch gate):
python scripts/research_assistant_perturbed_twin.py --n 100 \
  --stratified --arms arm-research-assistant

# 6. Smoke run (6 cells):
~/scripts/lab-dispatch scripts/exp053_research_assistant_smoke.py

# 7. DISPATCH-GATED — only after probe passes AND smoke passes:
~/scripts/lab-dispatch \
  scripts/exp053_research_assistant.py \
  --enforce-pre-registration \
  --container-spec conf/agents/research-assistant.yaml

# 8. Analyze + write F-NNN. Target importance:
#    - H1 + H2 + H5 + H6 all confirm: importance 7
#      (first deployable verifier-grounded body; ADR-042 transitions
#       proposed -> accepted).
#    - H1 confirmed + H2 fails: importance 5 with ADR-042 staying
#      proposed and an emission-policy rework EXP queued.
```

## Pre-mortem

- **Risk**: the lab-self KB's coverage is uneven — some ADRs are
  thin, some have multiple amendments; the 50-question suite
  inadvertently skews toward well-covered docs and H4 retrieval
  contribution is inflated. Mitigation: stratify question selection
  across ADR / EXP / finding / runbook / log; check per-stratum
  retrieval recall in analysis.
- **Risk**: `deepseek-r1-7b` at L1 is too weak to draft accurate
  research summaries even with retrieval; H1 fails at 0.50-0.60.
  Mitigation: H1's gate at 0.70 is the deployable bar; a 0.50-0.60
  result still produces a useful finding ("the body's grading
  contract works; the L1 driver is the bottleneck") and queues an
  EXP-053b at L2 `kimi-k2.6-cloud`.
- **Risk**: claim extraction is the silent failure mode — the
  extractor produces 1-2 claims per question, the grading layer
  reports high accuracy on those few claims, but the body has
  silently dropped 80% of the load-bearing content into ungraded
  prose. Mitigation: H5 (extraction recall) is the explicit
  guardrail. If H5 fails, the headline is "extraction is the
  bottleneck", not "the body achieved X% accuracy."
- **Risk**: the verifier subprocesses are wall-clock-dominant on a
  busy GPU box (pueue 237 + 238 + this sweep). Mitigation: kill
  criterion at 120s/question; sequence dispatch after pueue 237.
- **Risk**: H6 contamination probe drops accuracy by >= 0.10 — the
  body is matching lab-self surface form, not retrieving + grading.
  Mitigation: finding caps at importance 5; the deployable claim
  ships as "research_assistant works when the question is novel;
  memorization caveat on well-trodden questions"; EXP-053c reworks
  the question suite away from public-facing docs.
- **Risk**: H2 verifier false-positive rate >= 5% — the verifier
  tools themselves are wrong on some claims (Lean kernel bug,
  SymPy simplification corner case, Z3 numerical instability).
  Mitigation: finding ships with per-tool false-positive
  breakdowns; the worst-offending tool gets a follow-on EXP to
  characterize its failure modes; ADR-042 amendment names the
  per-tool floor accordingly.

## Out of scope

- L2 / L3 driver comparisons. EXP-053b dispatches at L2 if H1
  passes at L1; L3 only with explicit cost authorization.
- Cross-KB retrieval (mathlib4, bash). The lab-self KB is the
  single retrieval surface for the MVP.
- Multi-turn dialogues. The body answers a single question per call;
  conversational state is not modeled.
- LLM-judge ensemble. The judge is only consulted on claims tagged
  `unverified` for which the EXP suite has a `none`-verifier
  annotation (the 20 "what does X say" stratum); H3 keeps the
  comparison clean.
- Production-grade memory / episodic store integration (ADR-030).
  Memory-aware research is a follow-on body.

## Files

- `packages/lab-bodies/src/lab/bodies/research_assistant/__init__.py`
  — module + types + RESEARCH_ASSISTANT_BODY constant (this commit).
- `packages/lab-bodies/src/lab/bodies/research_assistant/body.py`
  — body() skeleton + retrieve / claim_extract / claim_grade / emit
  stubs (this commit).
- `conf/agents/research-assistant.yaml` — container spec per ADR-039
  (this commit).
- `docs/exp/_data/research-assistant-labself-v0.1.yaml` — TBD, 50
  questions with per-claim ground-truth annotations.
- `scripts/exp053_decoding_surface_calibration.py` — TBD, per-model
  decoding-surface calibration per F-037.
- `scripts/research_assistant_perturbed_twin.py` — TBD, n=100
  paraphrase + id-rename contamination probe.
- `scripts/exp053_research_assistant_smoke.py` — TBD, 6-cell smoke
  run.
- `scripts/exp053_research_assistant.py` — TBD, full sweep driver.
- `analysis/exp-053/` — post-run analysis dir; includes per-stratum
  verdict, per-verifier false-positive rates, extraction-recall
  distribution, contamination Δ.

## Followups gated on this result

- **H1 + H2 + H5 + H6 confirmed** → ADR-042 transitions `proposed →
  accepted`; `research_assistant` body promoted to deployable for
  lab-self research tasks; first row added to the scoreboard's
  `research_assistant` body lane.
- **H1 + H2 confirmed but H5 fails (extraction recall too low)** →
  EXP-053b reworks the extractor (structured-output prompt
  iteration); ADR-042 stays `proposed`.
- **H1 fails at L1** but H2 + H5 confirm → EXP-053b dispatches at L2
  `kimi-k2.6-cloud` per ADR-035 tier-2; if L2 clears H1, the
  deployable shape is "research_assistant at L2".
- **H2 fails (verifier FP rate >= 5%)** → per-tool false-positive
  drilldown; ADR-042 amendment names the failing tool's per-call
  guard; ADR-042 stays `proposed`.
- **H6 fails (contamination Δ >= 0.10)** → finding capped at
  importance 5; EXP-053c reworks the question suite away from
  public-facing docs.
- **H3 fails (verifier doesn't beat LLM judge)** → unexpected;
  re-examine F-036/F-037 generalization to this domain; ADR-042
  stays `proposed` pending mechanism investigation.

## Dispatch dependencies — status 2026-07-10 (pre-dispatch update)

All nine 2026-06-20 items are resolved; only the contamination probe
RUN (a dispatch step, not a build dep) remains before the full sweep:

1. ADR-042 readout gating — unchanged (this EXP's purpose).
2. ✅ Body fully implemented (commit `8a023e5`; `_draft` +
   `_claim_extract` landed; num_ctx=8192 + OLLAMA_HOST fixes in
   `19909a8`).
3. ✅ Container spec live — validated by smoke run `daf6791cbe42`
   (retrieval 8 hits/question, verifiers grading, MLflow reachable).
4. ✅ Suite frozen `2026-07-10T04:24:40Z` (4 flags resolved, see
   review_log in the manifest).
5. ✅ Calibration ran (`analysis/exp-053/calibration.json`): body
   prompt shape retains the CoT surface (think_rate 1.0, degenerate
   0.0) — F-037 gate PASS.
6. ✅ Perturbation-twin script landed
   (`scripts/research_assistant_perturbed_twin.py`).
7. ✅ Smoke PASS (run `daf6791cbe42`: non-empty claims 6/6, verified
   + unverified both observed; two earlier smoke attempts caught an
   analysis-dir perm gap and the in-container OLLAMA_HOST gap).
8. GPU calendar — sequenced behind EXP-025 v3 (pueue 95); sweep
   dispatches per-arm (3 × ~400 cells) to respect the 4h container
   cap at the measured ~21s/cell.
9. Superseded by item 2.

## Un-met dispatch dependencies (2026-06-20 update)

1. **ADR-042 proposed** — proposed in this commit; transition to
   `accepted` gated on this EXP's readout.
2. **research_assistant body skeleton** — landed in this commit
   (`__init__.py` + `body.py`).
3. **Container spec** — landed in this commit
   (`conf/agents/research-assistant.yaml`).
4. **eval suite manifest** — TBD,
   `docs/exp/_data/research-assistant-labself-v0.1.yaml`, 50
   questions with per-claim ground-truth annotations.
5. **Decoding-surface calibration script** — TBD per F-037 amendment.
6. **Perturbation-twin script** — TBD.
7. **Smoke run** — TBD (6 cells, must pass kill criteria).
8. **GPU calendar** — pueue 237 (EXP-046, ~5h) must complete; pueue
   238 (exp043b) coordinated.
9. **Body-level full implementation** — `_retrieve` / `_claim_extract`
   / `_claim_grade` / `_emit` stubs in body.py have NotImplementedError
   raises today; full implementation lands in a follow-on commit
   (this EXP's pre-reg gates that work).

## Results (2026-07-10 — full sweep, run of record)

Three per-arm dispatches (arm-research-assistant local 3080 Ti, run
`8d2183e9a101`, pueue 107; arm-no-verifier pod-4090 `8f818bd88c4a`,
pueue 105; arm-no-retrieval pod-4090 `2e948636274f`, pueue 106 —
serving substrate per arm recorded; same weights digest 755ced02ce7b,
ollama-class renderer both sides). 1200/1200 cells; 1 error cell (transient ReadTimeout, arm-no-retrieval), 0 poisoned.
Contamination probe ran pre-dispatch — see the 2026-07-10
H6 correction below for its honest status. Calibration passed (F-037;
think_rate 1.0). Suite frozen 2026-07-10T04:24:40Z.

| H | Gate | Result | Verdict |
|---|---|---|---|
| H1.a grounded accuracy | ≥0.70, CI-lower ≥0.60 | **0.3276**, CI95 [0.2069, 0.4483] | **FAIL** |
| H1.b ungraded rate | ≤0.30, CI-upper ≤0.40 | **0.9173**, CI95 [0.8959, 0.9372] | **FAIL** |
| H2 verifier FP-rate | <5% | **0.0000**, CI95 [0, 0] (9 TP, 0 FP) | **PASS** |
| H3 verifier contribution | ≥ +0.10 vs no-verifier | grounded 0.328 vs judge 0.476 | FAIL (mechanism) |
| H4 retrieval contribution | ≥ +0.20 on lookup | **+0.333** (0.3333 vs 0.0000) | **PASS** (mechanism) |
| H5 extraction recall | ≥0.80, CI-lower ≥0.70 | **0.4687**, CI95 [0.4185, 0.5163] | **FAIL** |
| H6 contamination | \|Δ\| < 0.10 | denominator-collapsed | **INCONCLUSIVE** (see correction) |

**DEPLOYABLE = H1 ∧ H2 ∧ H5 ∧ H6 = NO at L1 (deepseek-r1-7b).**

The split is the informative part:

- **The ADR-042 verifier-grounded CONTRACT holds.** When the body
  says `verified`, it is right — 0% false-positive rate on verified
  claims (9/9 correct). The emission-policy machinery (claim-shape
  dispatch, per-tool grading, soft-degrade) works as designed.
- **Retrieval is completely load-bearing** (+33.3pp on lookup;
  literally 0/158 correct without the KB) — the H4 mechanism check
  validates the RAG half of the design emphatically.
- **The L1 driver is the bottleneck, on both drafting and
  extraction** — grounded accuracy 0.33, extraction recall 0.47,
  ungraded rate 0.92. This is the pre-mortem's "L1 too weak" +
  "extraction is the silent failure mode" risks realized, and H5
  caught it exactly as designed: the headline is "extraction is the
  bottleneck", not "the body achieved 33%".
- **Lean stratum infra-degraded** (secondary): the container image
  lacked the Lean toolchain ("lean binary not found"), so 5-stratum
  lean claims soft-degraded to unverified — 8/233 applicable claims
  (3.4%, under the 30% kill). Spec fixed post-run (commit c1d705d:
  elan + Mathlib mounts ported from with-lean.yaml). Uniform across
  arms; does not change any verdict above (excluding lean-unavailable
  claims from H1.a's denominator moves it <0.01).

**Consequences (pre-registered):** ADR-042 stays `proposed`.
Per §Followups the H5-fail + H1-fail-at-L1 branches both point at
**EXP-053b**: L2 driver (`kimi-k2.6-cloud` per ADR-035 tier-2) +
extractor iteration, same frozen suite, same verifier stack. If L2
clears H1/H2/H5, the deployable shape is "research_assistant at L2".

Evidence: `analysis/exp-053/results-arm-*.json` (gates + bootstrap
CIs, 1000×), traces `8d2183e9a101` / `8f818bd88c4a` / `2e948636274f`,
`analysis/exp-053/contamination.json`, `analysis/exp-053/calibration.json`.


## Correction (2026-07-10, same day) — H6 status is INCONCLUSIVE, not PASS

The Results table above initially recorded H6 as "PASS |Δ|=0.06". That
citation was wrong, caught during F-050 authoring. Facts:

1. **Two probe runs wrote the same artifact.** The first probe dispatch
   (pueue 97) was killed seconds in for a missing `--stratified` flag,
   but its container survived the kill (the documented
   pueue-kill-doesn't-kill-container gotcha) and ran to completion
   (trace `952e2db4fb22`, unstratified) alongside the corrected
   dispatch (pueue 98, trace `1fc34cb7ab5d`, stratified). Both wrote
   `analysis/exp-053/contamination.json` ~21s apart; the summary read
   at dispatch-gate time (|Δ|=0.06, pass=true, n_graded_orig=10) was
   later overwritten by the version now committed (|Δ|=0.3059,
   pass=false, n_graded_orig=5).
2. **The pre-registered metric is denominator-collapsed on BOTH runs.**
   With the L1 ungraded rate at 0.92, "verifier-grounded accuracy"
   rests on 5–17 graded cells per side — the probe metric is a
   casualty of the same L1 weakness H1.b measures. Neither summary is
   a meaningful contamination measurement as pre-registered.
3. **No positive contamination signal.** On the robust full-denominator
   judge-answer-accuracy metric, recomputed from both traces: orig
   0.46 → perturbed 0.51 (`952e2db4fb22`) and orig 0.42 → perturbed
   0.52 (`1fc34cb7ab5d`) — perturbed HIGHER in both, the
   anti-contamination direction, corroborated by 0/158 lookup accuracy
   without retrieval (the model cannot answer these from weights).
4. **Consequence:** H6 is INCONCLUSIVE as pre-registered; the
   deployable verdict is unchanged (already NO via H1 ∧ H5). F-050
   carries importance 5 (not 6) per the contamination-gate discipline.
   EXP-053b's fresh probe (stronger driver → higher graded
   denominators) supersedes this measurement for the L2 claim; if its
   metric also collapses, a pre-registered metric amendment (judge-
   accuracy-based Δ) is the honest fix — declared there, not patched
   here.

Both probe traces + both summaries' provenance preserved under
`analysis/exp-053/`. Recorded as claims ep4-20260710T144811Z-5f4b
(discrepancy) and ep4-20260710T143848Z-5183 (superseded H6 line).
