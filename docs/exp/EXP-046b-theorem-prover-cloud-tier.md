---
doc_id: exp-046b-theorem-prover-cloud-tier
title: 'EXP-046b: THEOREM-PROVER-CLOUD-TIER — miniF2F-valid pass^k on
  Ollama Cloud open-source models (Kimi K2.6, MiniMax M3) gated on
  EXP-046 L1 ceiling confirmation, per ADR-035 §scarcity discipline'
zone: lab
kind: exp
status: parked
owner: m
created: '2026-06-19'
last_updated: '2026-06-29'
last_verified: '2026-06-29'
tags:
- lab
- exp
- theorem-prover
- lean-4
- minif2f
- cloud-tier
- adr-035
- l2-dispatch
- pre-registered
- dispatch-gated
- follow-up-of-exp-046
depends_on:
- kind: doc
  target: exp-046-theorem-prover-001
- kind: doc
  target: adr-029-lean-4-integration
- kind: doc
  target: adr-035-open-source-cloud-driven-agents
- kind: doc
  target: adr-004-reliability-discipline
- kind: code
  target: scripts/exp046_theorem_prover.py
- kind: code
  target: scripts/exp046_analyze.py
- kind: doc
  target: adr-009-scoreboard-objective
- kind: code
  target: scripts/minif2f_perturbed_twin.py
---

# EXP-046b: THEOREM-PROVER-CLOUD-TIER

Date created: 2026-06-19
Status: **parked 2026-06-29** — F-038 cleared trajectory A on miniF2F-valid
(EXP-046's H1_PASS on 2026-06-22) so the L1→L2 promotion this EXP was
designed to gate was first downgraded to "informational rather than
required." After EXP-046d FAILed on miniF2F-test (2026-06-29,
DEPLOYABLE_GATE_FAIL_ON_TEST), the cross-suite verified-trust path
would require a much larger L2 stack (L2 on valid + L2 on test + L2
contamination probe on both = ~$300-500 cloud + 25-40h wall) to lift
F-038 from `validity_passed → verified` via an L2 sibling. The lab
elected on 2026-06-29 to **accept the L1 ceiling at suite-scope**:
F-038 occupies the `math_correctness` row with the per-suite caveat
(miniF2F-valid only), and the lab's energy goes to other deployable
axes rather than pushing this row from caveat-bound to unrestricted.
Un-park conditions: (a) explicit user interest in L2 generalization
on Lean theorem-proving, OR (b) a downstream finding that requires
the cross-suite verified-trust result. See ADR-009 §"Amendment
2026-06-29" and F-038 §"Amendment 2026-06-29" for the decision
context.
Pre-registered: 2026-06-19 commit (still valid; structural design
unchanged from original pre-reg).

## Background

EXP-046 (pueue 209, ~76 min before submission of this pre-reg) measures
**deepseek-r1-7b** (local, Layer 1 per ADR-035) on
`minif2f-valid-v0.1` (244 tasks × N=8 seeds = 1952 cells) via
`scripts/exp046_theorem_prover.py` + `lean_check` direct dispatch.

EXP-046b is the **ADR-035 §scarcity-discipline-mandated L2 follow-up**:
if (when) EXP-046 confirms a local-7B ceiling on miniF2F-valid, the
deployable verdict needs a Layer-2 measurement on the same suite
using Ollama Cloud's open-source frontier pool.

## Tier declaration (ADR-035 — REQUIRED)

| field | value |
|---|---|
| **primary_layer** | `cloud` (L2 — Ollama Cloud open-source) |
| **rationale_for_not_L1** | EXP-046 (pueue 209, sweep-v1.json, 2026-06-19) measured deepseek-r1-7b at <expected near-zero pass^k> on the same suite. The exact pass^k + CI is cited below in the §Hypothesis section after the sweep lands. Local 7B has been shown to fail the deployable bar; promotion to L2 is justified. |
| **rationale_for_not_L3** | L3 (frontier proprietary) is NOT used. The L2 open-source pool (Kimi K2.6, MiniMax M3, GLM-5.1) is the strategic deployment target per the lab's 2026-06-19 charter amendment. L3 dispatch on this EXP requires a separate measurement showing L2 itself fails. |

## Question

Does **the L2 open-source pool (Kimi K2.6, MiniMax M3)** on
miniF2F-valid reach **pass^k ≥ 0.45** at k=8 (the ADR-009 §"Amendment
2026-06-19" Lean-alt-path gate) with **95% paired-bootstrap CI lower
bound ≥ 0.35**, AND does the per-stratum pass^k pattern match what
the published miniF2F leaderboard reports for similar-scale models?

## Hypothesis (ADR-004 reliability discipline)

- **H1 (deployable gate)**: best-of-L2 model mean pass^k at k=8 on the
  244-task suite ≥ **0.45** with 95% paired-bootstrap CI lower bound
  ≥ **0.35** (B=5000 over (task, seed)). If H1 PASSES, the lab has a
  deployable theorem-prover via L2 + lean_check direct dispatch;
  promotes to ADR-009 `math_correctness` tier via the Lean alt-path.
  Ships F-NNN at importance 7.

- **H2 (model-pool dispersion)**: the L2 pool's pass^k vector
  (per-model) clusters within ±0.10 of the leader. Wide dispersion
  signals model-specific tuning rather than the L2 pool as a whole
  being deployable; ships at importance 5 with the leader-model
  named explicitly.

- **H3 (stratum coverage)**: at least 4 of 5 miniF2F strata (algebra,
  competition, numbertheory, induction, other) clear pass^k ≥ 0.20
  at k=8. If one stratum carries the headline (e.g., algebra at
  0.70 but competition at 0.05), the deployable claim is
  domain-specific; the F-NNN annotation states which.

- **H4 (delta vs L1)**: best-of-L2 minus best-of-L1 (deepseek-r1-7b
  from EXP-046) is ≥ +0.30pp on the headline. Demonstrates the lab's
  L1→L2 promotion delivers real lift, not just compute spending.

Pre-registered for transparency: these gates are stable BEFORE the
sweep runs. The H1 / H4 numbers may be revised once EXP-046's pass^k
is known (the L4 delta needs the L1 number), but the structural
hypotheses are locked.

## Method

### Held-fixed (inherited from EXP-046)

- **Suite**: `minif2f-valid-v0.1` (244 tasks, 5 strata) — unchanged.
- **Verifier**: `lean_check` direct (no theorem_prover body — still
  Phase 2). Lean 4.31.0 + Mathlib4 pinned per ADR-029.
- **Retrieval**: Mathlib full index at `~/db/kb/mathlib4/` (pueue 210
  builds this — EXP-046b dispatch dep). Falls back to smoke index if
  full hasn't landed.
- **N seeds = 8**, paired-bootstrap CI (B=5000) per ADR-004.
- **Driver**: `scripts/exp046_theorem_prover.py` with `--model
  <cloud-id>`. Already migrated to `lab_completion` per ADR-035.
- **Verifier prompt**: identical to EXP-046 (same prompt template,
  same retrieval context format) so any pass^k delta is
  attributable to model capability, not prompt engineering.

### Cohort (L2 only)

- **arm-kimi**: `kimi-k2.6-cloud` (current L2 reasoning leader on most
  cohorts)
- **arm-minimax**: `minimax-m3-cloud` (math-strong reasoner)
- **arm-glm**: `glm-5.1-cloud` (if available in our LiteLLM config at
  dispatch time; otherwise dropped without ceremony)

3 × 244 × 8 seeds = 5856 cells (drops to 3904 if `arm-glm` is unavailable).

### Matrix

- **Models**: 2-3 (cohort above)
- **Seeds**: [1..8]
- **Total cells**: 3904-5856
- **Wall-clock estimate**: cloud reasoning at ~30-60s/call × 5856
  cells × parallelism=4 = ~12-24 hours. Cloud cost: ~$50-100 (under
  the `theorem-prover-eval` actor's tier-0 NULL cap — local-only
  declared in the original pre-reg is wrong for this follow-up; the
  cap stays NULL but the spend is real).

### Estimated cost

- **Cloud calls**: ~$50-100 (5856 chat-completion calls at
  ~$0.01-0.02 each on Ollama Cloud Pro).
- **GPU-hours**: 0 (no local model; lean_check runs CPU-bound).
- **Wall**: 12-24 hours sequential, ~4-8 hours with parallelism=4.

## Success / failure criteria

Success (finding ships at importance per the verdict mapping below).
Failure (kill criteria fire — sweep aborts mid-run).

## Kill criteria

- **Mid-sweep model_error rate > 30%** on any single arm → halt that
  arm, ship the others if cohort holds, postmortem the failed model.
- **lean_check soft-degrade rate > 10%** (lean_unavailable or
  mathlib_unavailable) → infrastructure not properly set up; halt the
  whole sweep, fix, re-dispatch.
- **First 200 cells per arm show pass_rate = 0.000** → confirms the
  arm is below 0.05 pass^k and is not worth the full N=8 burn for
  the headline; ship the partial measurement as evidence at
  importance 3.

## Confounders to control

- **Retrieval index version**: same Mathlib snapshot for all arms
  (pinned in `conf/runtime/mathlib_retrieval.yaml`).
- **lean_check timeout**: 30s per call across all arms.
- **Temperature**: 0.6 across all arms (same as EXP-046; documented
  as a confound for any model that needs higher temperature for
  reasoning surface).
- **Per-model max_tokens**: 4096 across all arms (same as EXP-046).
  Per the [[feedback-reasoning-prompt-surface-confound]] memory note,
  this is the canonical "long-reasoning" budget; reasoning-trained
  models that need >4096 tokens will be truncated and undercounted.

## Reproduction

```bash
# 1. Wait for EXP-046 (pueue 209) to land. The Mathlib full rebuild
#    (pueue 210) will fire automatically and produce ~/db/kb/mathlib4.

# 2. Dispatch via lab-dispatch (gates the labjobs lint):
cat > /tmp/exp046b-dispatch.sh <<'EOF'
#!/usr/bin/env bash
# LABJOBS_EXEMPT: inner python wires labjobs
set -e
source ~/scripts/labjobs.sh
js_install_default_traps
cd /data/lab/code
export LAB_LITELLM_KEY=$(grep "^LITELLM_MASTER_KEY=" .env | cut -d= -f2)
export LAB_LITELLM_URL=http://localhost:4000
for model in kimi-k2.6-cloud minimax-m3-cloud; do
    /home/user/lab/code/.venv/bin/python scripts/exp046_theorem_prover.py \
        --model "$model" \
        --n-tasks 244 \
        --n-seeds 8 \
        --out "analysis/exp-046b/sweep-v1-${model}.json"
done
EOF
chmod 755 /tmp/exp046b-dispatch.sh
lab-dispatch --bash /tmp/exp046b-dispatch.sh

# 3. Analyze each arm + cross-arm comparison
for model in kimi-k2.6-cloud minimax-m3-cloud; do
    python scripts/exp046_analyze.py \
        --in-json "analysis/exp-046b/sweep-v1-${model}.json" \
        --out-json "analysis/exp-046b/sweep-v1-${model}-analysis.json" \
        --out-md "analysis/exp-046b/sweep-v1-${model}.md"
done

# 4. Author F-NNN-l2-theorem-prover-deployable.md citing both
#    EXP-046 (L1 ceiling) and EXP-046b (L2 lift).
```

## Pre-mortem

It's 2026-06-21 and EXP-046b failed badly. Plausible reasons:

- **Risk**: Ollama Cloud rate-limits — 5856 cells × parallelism=4 hits
  the 4-parallel-per-model limit; sweep takes 24h+ wall and burns
  more than expected. **Mitigation**: pre-warm by hitting the proxy
  with a smoke before dispatch; tune parallelism per arm if needed.

- **Risk**: lean_check hangs on a malformed proof from the cloud
  model (cloud reasoning often emits extra prose around the proof
  block). **Mitigation**: existing `_extract_proof_block` in
  `scripts/exp046_theorem_prover.py` strips chrome aggressively;
  smoke run should catch any new failure modes.

- **Risk**: cloud reasoning models trained on the public web have
  contaminated miniF2F-valid (it's a widely-known benchmark). pass^k
  inflated by memorization. **Mitigation**: the contamination probe
  (`scripts/minif2f_perturbed_twin.py`) runs on the cloud arm too;
  the probe verdict gates F-NNN importance ≥ 5 per the 2026-06-17
  amendment.

## Out of scope

- L3 frontier dispatch (Claude / GPT-5 / Gemini). Per ADR-035
  scarcity, that requires a separate measurement showing L2 itself
  fails — not on the EXP-046b critical path.
- The `theorem_prover` body wrapper (Phase 2). Same as parent.
- Alternate Lean dialects (Mathlib 4 vs Lean 4 core). Same as parent.

## Followups gated on this result

- **H1 PASS**: F-NNN-l2-theorem-prover-deployable lands at importance
  7; `math_correctness` scoreboard `tier=cloud` row populates with
  Kimi/MiniMax pass^k.
- **H1 PARTIAL (one model passes, others below)**: ships at
  importance 5 with the leader model named; promotes a `theorem_prover`
  body wrapping that one model.
- **H1 FAIL (all L2 arms below 0.45)**: ships at importance 3 as
  "L2 not deployable on miniF2F-valid at single-shot"; promotes the
  Phase-2 `theorem_prover` body design (iterative refinement +
  Mathlib hammer / sledgehammer integration) as the path forward,
  not an L3 frontier dispatch.

## Dispatch dependencies

1. **EXP-046 (pueue 209) lands** with H1 verdict (PASS/BELOW_GATE/NEAR_ZERO).
   Cite the exact pass^k + CI from `analysis/exp-046/sweep-v1-analysis.json`
   in this doc's §Tier declaration + H4 hypothesis. **NOT YET LANDED**
   (in flight at pre-reg commit time).
2. **Mathlib full retrieval index (pueue 210) lands** at
   `~/db/kb/mathlib4/`. The driver script auto-selects full vs smoke
   index; full is preferred for the L2 sweep. **NOT YET LANDED**
   (pueue 210 fires after 209).
3. **Smoke run on each L2 model** (12 cells × N=1) returns non-null
   `lean_check` verdicts. Validates the cloud model emits parseable
   proofs in our `_extract_proof_block` parser shape. **NOT YET RUN**.

## Amendments

(none — pre-reg this commit)
