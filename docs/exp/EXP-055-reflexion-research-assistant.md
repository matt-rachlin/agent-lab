---
doc_id: exp-055-reflexion-research-assistant
title: 'EXP-055: does wrapping research_assistant with 3-loop Reflexion + verifier_battery evaluator improve verifier-grounded accuracy by >=8pp over 1-shot at L1 deepseek-r1-7b on 50 lab-self questions?'
zone: lab
kind: exp
status: planned
owner: m
created: '2026-06-20'
last_updated: '2026-06-20'
last_verified: '2026-06-20'
tags:
- lab
- exp
- bodies
- reflexion
- verifier-battery
- research-assistant
- adr-045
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
  target: adr-008-result-trust-lifecycle
- kind: doc
  target: adr-009-scoreboard-objective
- kind: doc
  target: adr-030-episodic-memory-store
- kind: doc
  target: adr-031-reflexion-harness
- kind: doc
  target: adr-035-open-source-cloud-driven-agents
- kind: doc
  target: adr-039-agent-containerization-invariant
- kind: doc
  target: adr-042-verifier-grounded-emission
- kind: doc
  target: adr-045-reflexion-wrapper
- kind: doc
  target: exp-053-research-assistant-mvp
- kind: doc
  target: f-036-exp-047-sandbagging-gap
- kind: doc
  target: f-037-exp-047b-confound-confirmed
- kind: code
  target: packages/lab-platform/src/lab/platform/reflexion.py
- kind: code
  target: packages/lab-bodies/src/lab/bodies/research_assistant/
- kind: code
  target: packages/lab-bodies/src/lab/bodies/verifier_battery/
- kind: code
  target: conf/agents/research-assistant.yaml
- kind: doc
  target: adr-044-tool-selection
- kind: doc
  target: exp-046-theorem-prover-001
- kind: doc
  target: exp-054-tool-selection-quality
- kind: doc
  target: exp-056-mipro-compile-research-assistant
- kind: doc
  target: exp-057-query-rewriting-quality
- kind: code
  target: packages/lab-bodies/src/lab/bodies/research_assistant
---

# EXP-055: Reflexion × research_assistant

Date created: 2026-06-20
Status: planned (DISPATCH-GATED on EXP-053 H1+H2+H5 readout and ADR-045 acceptance)
Pre-registered: this commit
Slot note: this EXP uses EXP-055 because ADR-044 (tool-selection) already
claims EXP-054 for its tool-selection-error-rate H1 measurement. Per the
T-track brief, last-to-land takes the next free slot.

## Question

Does wrapping the `research_assistant` body (EXP-053 MVP shape) with
the `@reflexion(...)` decorator from ADR-045 — using
`verifier_battery.as_reflexion_evaluator()` as the binary evaluator
and `max_loops=3` — produce a measurable improvement on
**verifier-grounded accuracy** (per ADR-042) over the 1-shot (no
Reflexion loop) baseline, on the 50-question lab-self research suite,
when driven by the L1 local model `deepseek-r1-7b`?

This is the first EXP that exercises the lab's verifier stack as a
**Reflexion Evaluator** rather than as a per-claim grader. The
Reflexion paper used unit tests as the Evaluator on HumanEval and
reported 91% → 80% pass@1 (an 11-point absolute lift); the survey
item at `docs/research/rag-context-survey-2026-06-20/07-reflexion-cove.md`
identified the lab's verifier_battery as the closest analogue. H1's
8-point gate is a conservative scale-down of the published 11-point
HumanEval delta — the lab's L1 driver (deepseek-r1-7b at bf16) is
weaker than published GPT-4 and the lab-self suite is harder to
self-correct on than HumanEval's "fix the unit-test failure" loop, so
8pp is the deployable bar.

## Setup

### Held fixed

- **Driver model**: `deepseek-r1-7b` (L1 local; bf16 on 3080 Ti per
  ADR-035 tier table). Pinned at dispatch; recorded in run metadata.
  Per F-037, the prompt shape used by `research_assistant` is
  calibrated against the brief-instruction surface-collapse failure
  mode (re-uses the EXP-053 calibration script per its §"Held fixed",
  step 3 of the reproduction recipe). The Reflexion critique prepend
  is part of that calibration: the calibration sweep includes the
  critique-prepended prompt to verify the trained CoT surface is
  still active when the critique is in the prompt.
- **Body**: `lab.bodies.research_assistant` at this commit's SHA
  (the EXP-053 shape, post-H1-readout). Frozen for the sweep.
- **Reflexion wrapper**: `lab.platform.reflexion.reflexion(...)` at
  this commit's SHA. `max_loops=3`,
  `critique_template=DEFAULT_CRITIQUE_TEMPLATE`,
  `prepend_strategy="prefix_user"`, `episodic_agent="exp-055"`,
  `episodic_role="failure"`, `store_each_attempt=True`,
  `recall_prior=False` (no cross-call recall; deterministic
  single-call loop), `early_exit_on_pass=True`. The 1-shot baseline
  arm is the body called without the decorator.
- **Evaluator**: `lab.bodies.verifier_battery.as_reflexion_evaluator()`
  at this commit's SHA. The evaluator wraps the per-claim verifier
  battery (Lean / Z3 / SymPy / Hypothesis per ADR-042 §"Claim-shape
  → tool table") into Reflexion's `(passed, critique)` contract:
  `passed = all per-claim verdicts are "verified"`; `critique` is a
  formatted multi-line string listing the refuted / unverified claims
  with their evidence (per-tool stdout / counterexample / unresolved
  symbol etc.).
- **Eval suite**: `research-assistant-labself-v0.1` — the same
  50-question suite used by EXP-053 (per
  `docs/exp/_data/research-assistant-labself-v0.1.yaml`). This is
  the load-bearing shared cohort: H1's accuracy delta is calibrated
  against the EXP-053 baseline number on the same questions. If
  EXP-053's suite is mid-revision when this EXP dispatches, the
  whole comparison is invalid — gate on EXP-053 having read out
  before this dispatches.
- **Retrieval**: identical to EXP-053
  (`kb_query("lab-self", q, k=8, fusion="rrf")`, no reranker, no
  multi-query, no contextual headers). The Reflexion arm does NOT
  re-retrieve on each loop — the retrieved context is fixed at
  attempt 0 and the critique-prepended prompt is what changes on
  retry. (Re-retrieval per loop is a separate experimental axis —
  EXP-056 if needed.)
- **Container spec**: `conf/agents/research-assistant.yaml` per
  ADR-039. The decorator is container-neutral (ADR-045
  §"Container posture") — runs inside the body's container.
- **Verifier-tool versions**: Lean 4.31.0, Z3 (system from
  `lab-experiment:0.4`), SymPy + Hypothesis (pinned in lab venv).
  All recorded in run metadata.
- **lab-self KB**: sealed 2026-06-17T14:01:19Z (per EXP-053);
  no re-embed mid-sweep.

### Arms

- **`arm-1shot`** (baseline): `research_assistant(question)` called
  directly. One body call, claims emitted per ADR-042, scored by the
  same `verifier_battery` invocation but with no retry. This arm IS
  EXP-053's `arm-research-assistant` re-run on the same seeds —
  carrying the baseline forward into this EXP rather than citing
  EXP-053's number across-EXP keeps the seed-pair structure clean.
- **`arm-reflexion-3loop`**: same body wrapped with
  `reflexion(evaluator=verifier_battery_evaluator, max_loops=3,
  early_exit_on_pass=True)`. Up to 3 body calls per question; loop
  exits on the first attempt whose verifier_battery verdict is `all
  verified`. ReflexionResult.final_output is the answer used for
  scoring.
- **`arm-reflexion-3loop-no-critique`** (negative control): same
  shape as `arm-reflexion-3loop` but the critique passed to the
  body on retries is a constant placeholder string (`"[reflexion:
  please try again]"`). Isolates whether the gain (if any) comes
  from the **critique content** vs the **mere retry** (Reflexion's
  central claim is that the critique matters; this is the test).

### Matrix

- 3 arms × 50 questions × 8 seeds = **1,200 question-cells**.
- Per-arm body-call count: `arm-1shot` = 400 calls (50 × 8);
  `arm-reflexion-3loop` upper bound = 1,200 calls (early-exit
  reduces); `arm-reflexion-3loop-no-critique` upper bound = 1,200.
  Total upper bound = 2,800 driver-model calls.

### Estimated cost

- GPU wall: ~6-10 hours at `max_concurrency=2` on the 3080 Ti
  (deepseek-r1-7b at bf16; per-question wall depends on how often
  Reflexion early-exits — EXP-053's per-question wall was ~30s for
  the 1-shot path, so Reflexion's worst case is ~90s/question and
  the realistic mean is closer to 50-60s).
- Cloud spend: $0 (L1 local-only).
- Wall time end-to-end: ~12 hours including the verifier subprocess
  overhead and the per-loop retrieval/draft cycle.
- Scheduling: dispatch AFTER pueue 237 (EXP-046, ~5h) AND pueue 238
  (exp043b) AND EXP-053's run. The dispatcher refuses to start
  while EXP-053 is in-flight on the same driver model.

## Hypotheses

- **H1 (Reflexion accuracy lift)**: `arm-reflexion-3loop` mean
  verifier-grounded accuracy on the 50 questions exceeds
  `arm-1shot` by **>= 0.08 absolute** with 95% bootstrap CI lower
  bound on the delta >= **0.03**. (Per ADR-004 N=8 seeds + pass^k
  bootstrap CIs.)
  - "Verifier-grounded accuracy" per ADR-042: `(verified_TP +
    refuted_TN) / total_claims`, claims tagged `unverified` excluded
    from numerator AND denominator. The same metric EXP-053's H1
    operationalizes.
  - If H1 passes: Reflexion is a deployable wrapper for
    research_assistant at L1. ADR-045 transitions
    `proposed → accepted`.
- **H2 (loops-to-pass efficiency)**: among questions where
  `arm-reflexion-3loop` ultimately passes (i.e. the loop exits with
  `passed=True`), **mean loops-to-pass <= 1.8** with 95% bootstrap
  CI upper bound <= **2.1**. This is the published Reflexion
  characteristic — most-of-the-time-it-fixes-on-the-first-retry; if
  the mean is closer to 2.5 the wrapper is paying full token cost
  per question and the cost-benefit shifts.
- **H3 (critique content matters)**: `arm-reflexion-3loop` mean
  accuracy exceeds `arm-reflexion-3loop-no-critique` mean accuracy
  by **>= 0.04 absolute** with 95% bootstrap CI lower bound on the
  delta >= **0.01**. If H3 fails (no-critique arm matches or beats
  the real-critique arm), the gain (if any) is from the body
  having multiple attempts to draw a different sample, NOT from
  the verifier critique informing the revision — Reflexion's
  central claim does not transfer to this regime. ADR-045 stays
  `proposed` and a follow-on EXP characterises the critique-format
  failure.
- **H4 (no false-positive inflation)**: `arm-reflexion-3loop`'s
  verifier-battery false-positive rate (per EXP-053 H2 — when the
  body emits `verified`, the claim is actually correct) >= 95%,
  matching `arm-1shot`. If H4 fails (Reflexion lowers the FP
  threshold by accepting on the first all-verified loop even when
  one of the verifier tools is wrong on this claim), the
  verifier-grounded contract is weaker under Reflexion than 1-shot.
  Mitigation in the analysis stage: per-tool FP breakdown to
  identify the failing tool; ADR-045 amendment proposed.
- **H5 (no contamination from episodic store)**: with
  `recall_prior=False` (held fixed), the per-question outcome is
  independent of question order. Operationalized: shuffle the
  question order per seed; the per-question accuracy distribution
  is statistically indistinguishable from the unshuffled order
  (KS test, p > 0.05). If H5 fails, the implicit cross-question
  state (memory_store writes from earlier questions) is leaking
  even with `recall_prior=False` — the failure-role writes in
  `_write_failure_entry` are silently changing the model's
  effective context, contradicting ADR-045's "default OFF for
  deterministic first-call behaviour" claim.

H1 + H2 + H3 + H4 are the headline deployable gate. H5 is the
contamination check for the episodic-store side channel.

## Kill criteria

- **Smoke**: a 6-question smoke run (1 per verifier stratum + 1
  citation stratum, per EXP-053 §"Eval suite") must produce a
  non-empty `attempts` list with `loops_run >= 1` for each question,
  and at least one question must exercise `loops_run >= 2` (so the
  retry path is actually executed). Smoke runs the
  `arm-reflexion-3loop` only.
- **Per-question wall blowup**: if `arm-reflexion-3loop` mean per-
  question wall-clock exceeds 150s, halt — the verifier subprocesses
  are not amortizing or the L1 model's reflection-prompted decode
  is pathologically slow on this prompt shape.
- **Evaluator unavailability**: if the verifier_battery evaluator
  returns `unavailable` on > 30% of attempts (per-tool
  `unavailable` rate aggregated across the battery), halt — the
  container's tool installation is broken and the comparison is
  meaningless.
- **Reflexion never early-exits**: if `arm-reflexion-3loop`'s
  mean `loops_run == max_loops` on > 80% of questions (i.e.
  early-exit fires < 20%), the evaluator is over-strict or the
  body is incapable of fixing its draft — halt and characterise
  before continuing.
- **GPU contention**: if `nvidia-smi` shows the driver model OOM'd
  by a co-tenant (pueue 237 + pueue 238 + EXP-053 should all be
  done first), halt and reschedule.
- **Body / wrapper drift mid-sweep**: hash check on
  `lab.platform.reflexion` + `lab.bodies.research_assistant` +
  `lab.bodies.verifier_battery` source files at the start of each
  seed; mismatch halts the seed.

## Confounders to control

- **Driver-model variance**: held fixed (deepseek-r1-7b at a pinned
  SHA / quantization). Same driver as EXP-053 so the baseline arm
  is a valid carry-forward.
- **Per-question annotation drift**: the 50-question suite is
  frozen at EXP-053 vendor time; any mid-sweep edit invalidates
  the run.
- **Frozen body + wrapper SHAs**: hash-checked per-seed (see Kill
  criteria).
- **Verifier-tool versions**: pinned to `lab-experiment:0.4`
  container image (same as EXP-053).
- **Reflexion early-exit asymmetry**: questions that pass on
  attempt 0 in `arm-reflexion-3loop` are scored identically to
  `arm-1shot` for those questions. To prevent this from inflating
  the H1 delta with "free" wins, the analysis stage computes H1 in
  two slices: (a) all 50 questions, (b) only the questions where
  `arm-1shot` failed. Slice (b) is the load-bearing slice for
  Reflexion's claim of "fixes failures"; slice (a) is the headline
  number.
- **Evaluator-prompt-surface (F-037)**: the evaluator is not an
  LLM — it's the verifier battery. F-037 caveat does not apply to
  the evaluator. The driver model's prompt surface IS the
  calibration target — see §"Held fixed" item 1.
- **Memory-store side channel (H5)**: even with `recall_prior=
  False`, the wrapper writes failure-role entries to the episodic
  store. H5 tests for unintended cross-question leakage. The
  store is scoped to `episodic_agent="exp-055"` to isolate from
  production agents' memory; EXP-055's entries are evicted after
  the EXP completes (manual `evict_older_than` call in the
  analysis dir's cleanup step).

### Contamination posture

Per the 2026-06-17 amendment (PaCoST-style probe, n >= 100
stratified): EXP-053 already runs the n=100 contamination probe
for the lab-self KB (per EXP-053 H6). This EXP **inherits**
EXP-053's contamination posture: the body + retrieval + KB shape
are unchanged, only the Reflexion wrapper is added. The
contamination delta is therefore the SAME as EXP-053's; a separate
contamination probe is NOT in scope.

If EXP-053 H6 fails (`|Δ(orig - perturbed)| >= 0.10`) then EXP-055
also inherits that finding's importance cap (≤5) regardless of H1
outcome — Reflexion cannot fix a memorization confound, it can
only amplify the body's behaviour over loops.

## Reproduction

```bash
# 1. Register the plan (this file)
lab exp register docs/exp/EXP-055-reflexion-research-assistant.md

# 2. Pre-dispatch dep: EXP-053 has read out (H1+H2+H5 confirmed
#    or capped finding shipped); ADR-045 accepted.

# 3. Pre-dispatch dep: verifier_battery.as_reflexion_evaluator()
#    landed in lab.bodies.verifier_battery. (Currently the body
#    exposes per-claim grading; the Reflexion-shaped evaluator is
#    a thin adapter — gated on this commit's ADR-045.)

# 4. Re-use EXP-053's decoding-surface calibration; extend with a
#    critique-prepended prompt-shape probe:
python scripts/exp055_decoding_surface_calibration.py \
  --model deepseek-r1-7b \
  --critique-template "$(python -c 'from lab.platform.reflexion import DEFAULT_CRITIQUE_TEMPLATE; print(DEFAULT_CRITIQUE_TEMPLATE)')" \
  --out analysis/exp-055/calibration.json

# 5. Smoke run (6 cells, arm-reflexion-3loop only):
~/scripts/lab-dispatch scripts/exp055_reflexion_smoke.py

# 6. DISPATCH-GATED — only after smoke + calibration pass:
~/scripts/lab-dispatch \
  scripts/exp055_reflexion_research_assistant.py \
  --enforce-pre-registration \
  --container-spec conf/agents/research-assistant.yaml

# 7. Cleanup: evict EXP-055's episodic-store entries.
python -c "
from lab.platform.memory_store import evict_older_than
print('evicted:', evict_older_than(agent='exp-055', days=0))
"

# 8. Analyze + write F-NNN. Target importance:
#    - H1 + H2 + H3 + H4 all confirm: importance 7 (first
#      Reflexion-wrapped deployable body; ADR-045 transitions
#      proposed -> accepted; ADR-031 retired-as-superseded).
#    - H1 confirms but H3 fails: importance 5 with finding
#      "Reflexion gain is from retry, not from critique" and a
#      follow-on EXP-056 characterising critique-format.
#    - H1 fails at L1: importance 4 with finding "Reflexion does
#      not add measurable lift on lab-self at L1 with deepseek-r1-
#      7b"; ADR-045 stays proposed; EXP-055b queued at L2 (kimi-
#      k2.6-cloud).
```

## Pre-mortem

- **Risk**: deepseek-r1-7b's reflection-conditioned decode is the
  weak link — the model receives the critique but is incapable of
  using it to revise the draft, because the L1 model is below the
  capability threshold for self-correction. H1 fails not because
  Reflexion is wrong but because the driver is too weak.
  Mitigation: H1 fail at L1 + H3 also fail = clean negative result;
  queue EXP-055b at L2 (kimi-k2.6-cloud) per ADR-035 tier-2. The
  finding is shippable either way.
- **Risk**: the verifier_battery evaluator's critique format is
  too terse for the body to act on ("3 claims refuted" without
  per-claim text). H3 fails because the critique content is
  uninformative. Mitigation: `as_reflexion_evaluator()` must
  format the critique with per-claim text + evidence (the verifier
  tools' structured returns already carry this; the adapter just
  has to thread it through). Specify the format in the adapter's
  docstring; gate dispatch on the adapter's smoke output having
  per-claim breakdowns.
- **Risk**: the Reflexion loop early-exits on attempt 0 for nearly
  all questions (the 1-shot was already good enough); the loop is
  exercised on too few questions to power H1. Mitigation: the
  per-arm slice in §"Confounders" computes H1 on the subset where
  `arm-1shot` failed; that's where Reflexion has room to add
  signal. If `arm-1shot` clears > 90% of questions on attempt 0,
  Reflexion is a non-event on this suite — finding ships as
  "Reflexion is not the bottleneck for research_assistant on the
  lab-self suite at L1; the body's 1-shot accuracy is already at
  ceiling for what the verifier_battery can catch."
- **Risk**: the verifier_battery FP rate goes UP under Reflexion
  (H4 fails). Mechanism: the body in attempt 1+ is incentivised to
  produce claims the verifier accepts, even if the underlying
  reasoning is wrong — the body learns the verifier's surface, not
  the correct answer. (This is the "Reflexion hacks the evaluator"
  failure mode.) Mitigation: H4 is the explicit guardrail; the
  per-tool FP breakdown identifies which verifier is being hacked;
  ADR-045 amendment requires the verifier_battery to drop the
  attempt if the body's per-attempt diff against the previous
  attempt is suspiciously surface-only (a heuristic to detect
  "the body just renamed a variable to dodge the failing
  hypothesis").
- **Risk**: wall-clock blowup makes the sweep impractical on the
  3080 Ti. Mitigation: kill criterion at 150s/question; if hit, the
  L1 driver is too slow for the 3-loop wrapper and the EXP recasts
  to `max_loops=2` (one retry) for a second smoke before deciding
  whether to dispatch the full sweep or queue at L2.
- **Risk**: the episodic-store H5 fails because Postgres writes
  introduce a (tiny) cross-question wall-clock jitter that
  correlates with question order; the KS test catches it but the
  failure is statistical noise, not real leakage. Mitigation:
  analysis stage runs the H5 KS test twice (raw + with per-
  question wall regressed out); both must fail to call H5 a
  finding-affecting failure.

## Out of scope

- L2 / L3 driver comparisons. EXP-055b queued at L2 if H1 fails
  at L1.
- Per-loop re-retrieval (the Reflexion arm re-queries the KB on
  each retry). Separate axis; EXP-056 if useful.
- Multi-evaluator ensemble (run verifier_battery + an LLM judge,
  AND-reduce). ADR-045 §"NOT in scope" defers this; if H1 passes
  and H3 fails, this is the natural follow-on.
- CoVe composition (Reflexion-wrap a CoVe-wrapped body). Survey
  noted CoVe is a per-turn fact-checker; the lab's verifier_battery
  is functionally CoVe-without-LLM. Composition would be useful
  for the prose / citation stratum of the suite (the 20 "what does
  X say" questions) where verifier_battery is `none`-verifier per
  ADR-042; deferred to EXP-057 if H1 passes overall but fails on
  that stratum.
- `recall_prior=True` cross-call learning (ADR-031's "across-trial
  reflections"). The default is OFF for deterministic single-call
  loops; the cross-call regime is a separate EXP design with its
  own contamination posture (the episodic store is the leak path).

## Files

- `docs/adr/ADR-045-reflexion-wrapper.md` — the ADR this EXP gates
  (this commit).
- `packages/lab-platform/src/lab/platform/reflexion.py` — the
  wrapper this EXP exercises (this commit).
- `packages/lab-bodies/src/lab/bodies/verifier_battery/` — the
  evaluator backend (existing; TBD: `as_reflexion_evaluator()`
  adapter lands in a follow-on commit, gated on this EXP's
  acceptance).
- `packages/lab-bodies/src/lab/bodies/research_assistant/` — the
  body being wrapped (EXP-053's commit).
- `docs/exp/_data/research-assistant-labself-v0.1.yaml` — TBD per
  EXP-053; this EXP shares the suite.
- `scripts/exp055_decoding_surface_calibration.py` — TBD; extends
  EXP-053's calibration with the critique-prepended prompt.
- `scripts/exp055_reflexion_smoke.py` — TBD, 6-cell smoke.
- `scripts/exp055_reflexion_research_assistant.py` — TBD, full
  sweep driver.
- `analysis/exp-055/` — post-run analysis dir; per-arm per-stratum
  verdict, per-question `loops_run` distribution, per-tool FP
  breakdown, H5 KS-test output, cleanup `evict_older_than` log.

## Followups gated on this result

- **H1 + H2 + H3 + H4 confirmed** → ADR-045 transitions
  `proposed → accepted`; ADR-031 marked
  `superseded-by ADR-045` (retains historical context, no code
  removed since none was written). `reflexion()` decorator
  promoted to default wrap for any verifier-grounded body in
  production. `research_assistant` body's deployable shape is
  "with Reflexion + verifier_battery evaluator". First row added
  to ADR-009 scoreboard's `research_assistant_reflexion` lane.
- **H1 confirmed + H3 fails** → finding ships as "Reflexion gain
  is from retry sampling, not from critique content, on
  research_assistant at L1." EXP-056 redesigns the critique
  template to test richer formats (per-claim diff, suggested
  rewrite, counterexample-as-instruction). ADR-045 stays
  `proposed` with a note about critique-format calibration.
- **H1 confirmed + H4 fails** → ADR-045 amendment lands a
  "verifier-hacking detector" pre-emit gate; the body is barred
  from re-emitting a verbatim-renamed claim from a prior failed
  attempt. EXP-055b re-runs with the gate; ADR-045 transition
  blocked until H4 clears.
- **H1 fails at L1 (delta < 0.08)** → EXP-055b dispatches at L2
  `kimi-k2.6-cloud` per ADR-035 tier-2; if L2 clears H1, the
  deployable shape is "Reflexion-wrapped research_assistant at
  L2"; if L2 also fails, the finding ships as "Reflexion does
  not lift research_assistant on lab-self in either tier"; ADR-
  045 stays `proposed` pending a different body / different
  suite EXP.
- **H2 fails (mean loops-to-pass > 1.8)** → the per-question
  token cost makes Reflexion uneconomic for production
  inference; finding ships with the empirical cost table;
  ADR-045 amendment proposes a tighter `max_loops=2` default
  or a "Reflexion-on-low-confidence-only" gate (only wrap when
  the 1-shot run's `ungraded_claim_rate` exceeds a threshold).
- **H5 fails (episodic-store leak)** → ADR-045 amendment forces
  `store_each_attempt=False` as the default; cross-call
  learning is opt-in only via an explicit `episodic_agent` +
  `recall_prior=True` pair. The wrapper's "deterministic
  single-call" claim becomes "deterministic when
  `store_each_attempt=False`."

## Un-met dispatch dependencies (2026-06-20 update)

1. **ADR-045 proposed** — proposed in this commit; transition to
   `accepted` gated on this EXP's readout.
2. **Reflexion wrapper code** — landed in this commit
   (`packages/lab-platform/src/lab/platform/reflexion.py`).
3. **EXP-053 readout** — H1 + H2 + H5 must have read out so the
   baseline arm number is established and the suite is frozen.
4. **`as_reflexion_evaluator()` adapter** — TBD on
   `lab.bodies.verifier_battery`. Gated on ADR-045's acceptance;
   thin adapter, ~30 LOC.
5. **Decoding-surface calibration script** — TBD per F-037 + the
   critique-prepended prompt-shape probe.
6. **Smoke run script** — TBD (6 cells, must pass kill criteria).
7. **Full sweep driver script** — TBD.
8. **Episodic-store cleanup post-run** — TBD; one-line
   `evict_older_than(agent="exp-055", days=0)`.
9. **GPU calendar** — pueue 237 + pueue 238 + EXP-053 must
   complete; the dispatcher refuses while EXP-053 is in flight
   on the same driver model.
