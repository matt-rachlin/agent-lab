---
doc_id: f-050-research-assistant-l1-not-deployable-verifier-contract-holds
title: "F-050: research_assistant is NOT deployable at L1 deepseek-r1-7b (H1.a 0.33, ungraded 0.92, extraction recall 0.47) — the ADR-042 verified-verdict contract shows 0 FP but only on NARROW support (n=9 verified claims, one tool: sympy_eval), and retrieval is fully load-bearing (+33.3pp on lookup)"
zone: lab
kind: finding
status: active
owner: m
created: '2026-07-10'
last_updated: '2026-07-10'
last_verified: '2026-07-10'
trust_level: raw
importance: 5
tags:
- lab
- finding
- deployable-agent
- research-assistant
- verifier-grounded
- rag
- adr-042
- adr-035
- adr-008
- exp-053
depends_on:
- kind: doc
  target: exp-053-research-assistant-mvp
- kind: doc
  target: adr-042-verifier-grounded-emission
- kind: doc
  target: adr-008-result-trust-lifecycle
- kind: doc
  target: adr-009-scoreboard-objective
- kind: doc
  target: adr-035-open-source-cloud-driven-agents
- kind: doc
  target: f-048-steward-first-deployable-agent
- kind: doc
  target: f-049-drafter-grounding-frontier-review-gated
- kind: code
  target: packages/lab-bodies/src/lab/bodies/research_assistant/
- kind: code
  target: conf/agents/research-assistant.yaml
- kind: code
  target: scripts/exp053_research_assistant.py
- kind: code
  target: scripts/research_assistant_perturbed_twin.py
---

> ⚠️ **DO-NOT-CITE (pre-0ff9790 retrieval path)** — retrieval numbers in this document predate the lancedb 10-row BM25 fix (commit `0ff9790`, 2026-07-14); the BM25/sparse half of `hybrid_query` scored against ≤10 rows. Retrieval is load-bearing here (+33.3pp on lookup); the L1 grounded-accuracy readout used the pre-fix BM25 half. Re-run required. The verifier-contract (0 FP) result is retrieval-independent. Disposition ledger: [`analysis/retrieval-evidence-audit-2026-07-16.md`](../../analysis/retrieval-evidence-audit-2026-07-16.md).


# F-050: research_assistant — not deployable at L1; the verifier-grounded contract holds on narrow support (n=9, one tool) and the retrieval pillar validates

trust_level: raw (single sweep; cloud judge for alignment/lookup scoring — see Limitations)

Date: 2026-07-10
Source: EXP-053 (pre-registered research_assistant MVP), full-sweep run of record — runs `8d2183e9a101` / `8f818bd88c4a` / `2e948636274f`

## TL;DR

**The verifier-grounded `research_assistant` body is NOT deployable at L1
(deepseek-r1-7b).** On the 1,200-cell run of record (3 arms × 50 questions × 8
seeds, 1200/1200 cells): H1.a verifier-grounded accuracy **0.3276** CI95
[0.2069, 0.4483] vs the ≥0.70 gate, H1.b ungraded-claim rate **0.9173** CI95
[0.8959, 0.9372] vs ≤0.30, and H5 extraction recall **0.4687** CI95
[0.4185, 0.5163] vs ≥0.80 — all FAIL, decisively.

But the two design pillars validate emphatically:

1. **The ADR-042 verifier-grounded CONTRACT holds — but only on narrow
   support (n=9, one tool).** 0% false-positive rate on `verified` claims
   (9 TP, 0 FP, bootstrap CI95 [0, 0]): every time the body said `verified`,
   the claim was right. This is a promising signal, NOT a demonstrated
   0-FP guarantee — all 9 verified verdicts came through a single verifier
   (`sympy_eval`), so the contract is unproven beyond arithmetic/symbolic
   claims and awaits >9 verdicts across ≥2 verifier tools (see Limitations).
2. **Retrieval is completely load-bearing** — the lookup stratum goes from
   literally **0/158** correct without the KB to **53/159 = 0.3333** with it:
   **+33.3pp** vs the +20pp H4 gate (PASS).

H3 (mechanism) FAILS: verifier grading does not lift answer accuracy over an
LLM judge (grounded 0.328 vs no-verifier judge accuracy 0.476; judge-scored
answer accuracy is 0.4762 vs 0.4761 across the two arms — identical). The
verifier layer adds *trustable verdicts*, not accuracy.

**The bottleneck is the L1 7B driver, on BOTH drafting and extraction** — the
pre-mortem's two named risks ("L1 too weak", "extraction is the silent failure
mode") realized, and H5 caught the second exactly as designed: the headline is
"extraction is the bottleneck", not "the body achieved 33%".

**Consequences (pre-registered):** ADR-042 stays `proposed`. The pre-registered
path is **EXP-053b**: L2 driver (`kimi-k2.6-cloud` per ADR-035 tier-2) +
extractor iteration on the same frozen suite.

**H6 contamination is UNRESOLVED at artifact level**: the EXP Results section
records PASS (|Δ|=0.06), but the cited artifact
`analysis/exp-053/contamination.json` records **FAIL/INCONCLUSIVE**
(abs_delta 0.3059 on the pre-registered metric, whose denominator collapsed to
5-vs-17 graded cells because of the same H1.b ungraded-rate failure).
Trace-level recomputation on the full-denominator judge metric shows NO
contamination signal (perturbed scored *higher* than orig in both probe runs).
Importance is held at 5 pending resolution — see Limitations.

## Source & method

- **Source EXP**: `docs/exp/EXP-053-research-assistant-mvp.md` — Results
  section "2026-07-10 — full sweep, run of record".
- **Runs (per-arm dispatch)**: `arm-research-assistant` ExpRun `8d2183e9a101`
  (pueue 107, **local 3080 Ti**), `arm-no-verifier` ExpRun `8f818bd88c4a`
  (pueue 105, RunPod 4090 `deepseek-r1-7b-pod1`), `arm-no-retrieval` ExpRun
  `2e948636274f` (pueue 106, RunPod 4090 `deepseek-r1-7b-pod2`). **Serving
  substrate recorded per arm; same weights digest `755ced02ce7b`,
  ollama-class renderer both sides** (renderer-parity pin, commit `91687c6`).
- **Model / judge**: driver `deepseek-r1-7b` (L1); alignment/lookup scoring by
  **glm-5.2-cloud** (`tier=cloud` judge → judge-dependent axes capped below
  `verified` per ADR-008; this finding is `raw` on a single sweep).
- **Verifier stack**: `lean_check` / `z3_solve` / `sympy_eval` /
  `hypothesis_check` per the ADR-042 claim-shape table, wired as body-internal
  imports (not model-exposed tools); containerized per ADR-039
  (`conf/agents/research-assistant.yaml`).
- **Design**: 3 arms × 50 questions × 8 seeds = 1,200 cells, 1200/1200 run.
  Suite `research-assistant-labself-v0.1` frozen 2026-07-10T04:24:40Z.
  Bootstrap 95% CIs (1000×) per ADR-004. Mean wall 23.74 s/cell (full arm),
  inside the 120 s kill.
- **Pre-dispatch gates**: F-037 decoding-surface calibration PASS (think_rate
  1.0, degenerate 0.0; `analysis/exp-053/calibration.json`); smoke PASS
  (`daf6791cbe42`).
- **Tier (ADR-035)**: the deployable verdict is a **`tier=local` (L1)** claim
  about deepseek-r1-7b. The two ablation arms ran the same L1 weights on cloud
  4090s (substrate recorded); they inform mechanism checks (H3/H4), not a
  cloud-tier deployability claim.
- **Contamination (pre-registered H6)**: probe ran pre-dispatch
  (`scripts/research_assistant_perturbed_twin.py`, n=100 pairs stratified,
  ExpRuns `1fc34cb7ab5d` / `952e2db4fb22`). Artifact
  `analysis/exp-053/contamination.json`: **pass=false, abs_delta 0.3059** on
  the pre-registered verifier-grounded-accuracy metric — but with only 5 orig
  vs 17 perturbed graded cells (CIs [0.2, 1.0] vs [0.1176, 0.5294], fully
  overlapping) because the 0.92 ungraded rate collapsed the denominator. On
  judge answer accuracy (full denominators, n=50 orig / ~100 perturbed per
  run): orig 0.46 → perturbed 0.51 (Δ=0.05, run `952e2db4fb22`) and orig
  0.42 → perturbed 0.5152 (Δ=0.0952, run `1fc34cb7ab5d`) — perturbed HIGHER
  in both, the opposite direction of surface-matching. No positive evidence
  of contamination, but the pre-registered gate is not met as written. The
  EXP Results' "PASS |Δ|=0.06" could not be reproduced from any artifact.

## Gates & verdicts (run of record, 1,200 cells)

| H | Gate | Result | Verdict |
|---|---|---|---|
| H1.a grounded accuracy | ≥0.70, CI-lower ≥0.60 | **0.3276**, CI95 [0.2069, 0.4483] | **FAIL** |
| H1.b ungraded rate | ≤0.30, CI-upper ≤0.40 | **0.9173**, CI95 [0.8959, 0.9372] | **FAIL** |
| H2 verifier FP-rate | <5% | **0.0000**, CI95 [0, 0] (9 TP, 0 FP) | **PASS** (n=9 — see Limitations) |
| H3 verifier contribution | ≥ +0.10 vs no-verifier | grounded 0.328 vs judge 0.476 | FAIL (mechanism) |
| H4 retrieval contribution | ≥ +0.20 on lookup | **+0.333** (0.3333 vs 0.0000; 53/159 vs 0/158) | **PASS** (mechanism) |
| H5 extraction recall | ≥0.80, CI-lower ≥0.70 | **0.4687**, CI95 [0.4185, 0.5163] | **FAIL** |
| H6 contamination | \|Δ\| < 0.10 | artifact: 0.3059 FAIL/INCONCLUSIVE (5-vs-17 graded); judge-metric recompute: no drop (perturbed higher, Δ 0.05 / 0.0952) | **UNRESOLVED** |

**DEPLOYABLE = H1 ∧ H2 ∧ H5 ∧ H6 = NO at L1 (deepseek-r1-7b).**

## Headline numbers & what the failure actually is

- **The contract asymmetry is the most informative single number.** Of 58
  graded claims (full arm): 9 TP, 0 FP, 10 TN, **39 FN**. When the body says
  `verified` it is right 9/9; when it says `refuted` it is wrong **39/49**
  (the "refuted" claim was actually correct). The FN mass is consistent with
  the L1 extractor mis-formalizing true claims into expressions the verifier
  correctly evaluates as false-as-formalized — the verifier is honest, the
  formalization feeding it is bad. This is a driver/extractor failure, not a
  verifier failure, and it is what drags H1.a to 0.33.
- **The ungraded rate is the body's real state at L1**: 0.9173 of claims land
  `unverified` (643 of 701 claims in the full arm; 9 verified, 49 refuted).
  The verifier stack barely gets to touch the output. All 9 `verified`
  verdicts came via `sympy_eval`; `z3_solve` produced no verified verdicts,
  `hypothesis_check` none, and `lean_check` graded zero claims (infra — see
  below).
- **Retrieval validates the RAG half of the design emphatically.** 0/158
  correct on lookup without the KB — the model knows nothing about the lab
  from pre-training alone (also indirect evidence against contamination) —
  vs 53/159 with `kb_query` (k=8, RRF, sealed lab-self KB). Extraction recall
  also rises with retrieval (0.3098 no-retrieval → 0.4687 full).
- **H3's null result is a scope statement for ADR-042, not a refutation.**
  Judge-scored answer accuracy is statistically identical with and without
  the verifier layer (0.4762 vs 0.4761). The verifier layer's value on this
  evidence is *calibrated trust on the claims it grades* (the H2 pillar), not
  lift in answer accuracy. ADR-042's readout should frame the contract that
  way.
- **Lean stratum infra-degraded (secondary, does not change verdicts)**: the
  container image lacked the Lean toolchain ("lean binary not found"), so the
  5-question lean stratum soft-degraded to `unverified` — 8/233 applicable
  claims (3.4%, under the 30% kill criterion). Spec fixed post-run (commit
  `c1d705d`: elan + Mathlib mounts). Uniform across arms; excluding
  lean-unavailable claims moves H1.a by <0.01.
- **Ablation-arm bookkeeping**: no-verifier arm 400/400 cells, 0 errors;
  no-retrieval arm 400/400 with 1 recorded cell error (per
  `results-arm-no-retrieval.json`); full arm 400/400, 0 errors.

## Relationship to prior findings

- **Contrasts F-048 (steward, 5/5 CONFIRMED) and F-049 (drafter, 4/5
  review-gated).** Those bodies succeed at L1 gemma4-12b on
  transcribe-and-summarize workloads. The research_assistant asks the L1
  driver to do something harder — draft accurate technical prose AND
  formalize its own claims for machine verification — and fails on both.
  The deployable frontier ordering at L1 is now: tool-transcription
  (steward, passes) < dense-summary grounding (drafter, borderline) <
  draft-and-formalize (research_assistant, fails hard).
- **First full exercise of the ADR-042 emission contract.** The claim-shape
  dispatch, per-tool grading, and soft-degrade machinery all ran end-to-end
  across 1,200 cells with zero contract violations (no false `verified`).
  ADR-042 stays `proposed` because H1/H5 failed, not because the contract
  broke.
- **F-007/EXP-004c retrieval defaults hold up**: plain `kb_query` k=8 RRF
  (no reranker, no multi-query) carried the entire +33.3pp lookup effect.

## Evidence links

- **EXP pre-reg + results**: `docs/exp/EXP-053-research-assistant-mvp.md`
  (Results 2026-07-10 — full sweep, run of record).
- **Runs**: ExpRun `8d2183e9a101` (arm-research-assistant, pueue 107, local),
  `8f818bd88c4a` (arm-no-verifier, pueue 105, pod-4090), `2e948636274f`
  (arm-no-retrieval, pueue 106, pod-4090). Traces + checkpoints under
  `analysis/exp-053/`. (No MLflow run ids are recorded in the results files
  or ExpRun traces/checkpoints for these runs.)
- **Per-arm gates + bootstrap CIs**:
  `analysis/exp-053/results-arm-research-assistant.json`,
  `results-arm-no-verifier.json`, `results-arm-no-retrieval.json`.
- **Contamination probe**: `analysis/exp-053/contamination.json` (artifact
  verdict FAIL/INCONCLUSIVE — see Limitations); probe ExpRuns
  `1fc34cb7ab5d`, `952e2db4fb22`.
- **Calibration**: `analysis/exp-053/calibration.json` (F-037 gate PASS).
- **Body**: `packages/lab-bodies/src/lab/bodies/research_assistant/`;
  container spec `conf/agents/research-assistant.yaml`; Lean-toolchain fix
  commit `c1d705d`.
- **Suite**: `docs/exp/_data/research-assistant-labself-v0.1.yaml` (frozen
  2026-07-10T04:24:40Z).

## Limitations & honest framing

- **`trust_level: raw`.** Single sweep; the lookup/alignment axes and the
  contamination-probe answer metric depend on a single cloud judge
  (glm-5.2-cloud) with no independent re-judge (ADR-008 cloud-judge cap).
- **H6 is UNRESOLVED and gates this finding's importance.** The EXP-053
  Results section records "H6 PASS, |Δ| = 0.06, n=100 stratified" citing
  `analysis/exp-053/contamination.json` — but that artifact (committed,
  `e4ca84c`) records `pass: false, abs_delta: 0.3059,
  verdict: FAIL/INCONCLUSIVE`. The 0.06 figure is not reproducible from any
  on-disk artifact (closest: Δ=0.05 on judge answer accuracy in probe run
  `952e2db4fb22`). Substantively, the probe is *inconclusive, not failed*:
  the pre-registered metric's denominator collapsed (5 vs 17 graded cells,
  fully-overlapping CIs) as a casualty of the same 0.92 ungraded rate, and
  the full-denominator judge metric moves in the anti-contamination
  direction in both probe runs (perturbed ≥ orig), corroborated by 0/158 on
  no-retrieval lookup. But per the pre-registered H6-fail branch and the
  contamination amendment, **importance is held at 5** until either (a) the
  0.06 provenance is located and appended to the EXP doc, or (b) a re-probe
  with adequate graded denominators (or a pre-registered switch of the probe
  metric to judge answer accuracy) resolves H6. The EXP doc's Results
  section needs a correction either way.
- **The H2 pillar has narrow support: n=9, one tool.** All nine `verified`
  verdicts came from `sympy_eval`; the bootstrap CI95 [0, 0] on 9/9 is a
  resampling artifact — an exact binomial upper bound on the FP rate at
  n=9, 0 failures is ≈0.28–0.34. "The contract held in every observed case"
  is true; "FP rate <5% is established" is not. Per the ADR-036/037 verifier
  tiers, this is `symbolic_correctness`-tier evidence only; no
  Lean-kernel-checked (`math_correctness`) or Hypothesis
  (`property_correctness`) verdicts contributed (lean 0 claims graded —
  infra; hypothesis 0 verified verdicts, so no `n_examples` declaration
  applies).
- **H3/H4 cross-arm comparisons span serving substrates** (local 3080 Ti vs
  RunPod 4090s). Same weights digest `755ced02ce7b` and renderer-parity pin
  mitigate this; it is recorded per arm, not controlled by design.
- **Negative deployable verdicts are robust to the caveats above.** H1/H5
  fail by 22–37pp with CIs nowhere near the gates; no plausible resolution of
  H6 or the judge caps flips NOT-DEPLOYABLE at L1.

## Recommendations

- **Do not deploy `lab ask` (research_assistant) as a trusted surface at L1.**
  If kept available, label output as draft-grade with only `verified`-tagged
  claims trustworthy.
- **Dispatch EXP-053b** (pre-registered branch): L2 driver
  `kimi-k2.6-cloud` + extractor iteration (structured-output prompt), same
  frozen suite, same verifier stack. If L2 clears H1/H2/H5, the deployable
  shape is "research_assistant at L2" per ADR-035 (a `tier=cloud` claim — a
  separate L1 measurement stays required for local deployability).
- **Resolve H6**: locate the |Δ|=0.06 provenance or re-probe; correct the
  EXP-053 Results section to match `contamination.json` (or vice versa).
  This finding's importance can be revisited (5 → 6) once resolved.
- **Fix the refuted-verdict channel**: 39/49 refutals were false negatives.
  Either suppress `refuted` emission when the formalization confidence is
  low, or treat `refuted` as "formalization failed" rather than "claim
  false" in the emission policy — an ADR-042 amendment candidate.
- **Re-run the lean stratum** under the fixed spec (commit `c1d705d`) before
  EXP-053b so all four verifier tools carry weight in the next readout.

## Followups (none committed yet)

- EXP-053b: L2 `kimi-k2.6-cloud` + extractor iteration (pre-registered path).
- H6 resolution: provenance of the 0.06 figure, or re-probe with graded
  denominators; EXP-053 Results correction.
- ADR-042 amendment: `refuted`-verdict semantics (false-negative channel).
- Lean toolchain verification run under the c1d705d spec.
- Per-tool verifier characterization once >9 verified verdicts exist.

## Source artifacts

- EXP: `docs/exp/EXP-053-research-assistant-mvp.md` (Results 2026-07-10)
- Runs: `8d2183e9a101` / `8f818bd88c4a` / `2e948636274f`; pueue 107 / 105 /
  106; traces + checkpoints under `analysis/exp-053/`
- Results: `analysis/exp-053/results-arm-{research-assistant,no-verifier,no-retrieval}.json`
- Probe: `analysis/exp-053/contamination.json`; ExpRuns `1fc34cb7ab5d`,
  `952e2db4fb22`
- Calibration: `analysis/exp-053/calibration.json`; smoke `daf6791cbe42`
- Body: `packages/lab-bodies/src/lab/bodies/research_assistant/`; spec
  `conf/agents/research-assistant.yaml`
- Suite: `docs/exp/_data/research-assistant-labself-v0.1.yaml`
- Prior findings: F-048 / F-049 (L1 deployable-frontier contrast), F-007 /
  EXP-004c (retrieval defaults)

## Amendment (2026-07-10, same day) — the pre-registered L2 path was tried and gate-blocked

EXP-053b (L2 `kimi-k2.6-cloud`, byte-identical extractor per its
pre-reg) was registered, calibrated (F-037 PASS) and smoked the same
day: its own smoke gate blocked the 400-cell sweep — with the frozen
extractor prompt, the L2 driver labels ~100% of claims
`citation`/`prose`, leaving ZERO verifier-gradable surface (probe
corroborates at scale: 15 cells / 20 claims / 0 graded). Combined with
this finding's L1 numbers, the two-tier contrast sharpens the headline:
**the binding constraint on the ADR-042 pipeline is the extractor's
free-choice kind policy, not driver capability.** Successor:
EXP-053c — suite/verifier-DIRECTED kind assignment. See
`docs/exp/EXP-053b-research-assistant-l2.md` §Results. The
`lab ask` CLI surface remains available as an EXPERIMENTAL
(non-certified) interface; no deployable tag at either tier.
