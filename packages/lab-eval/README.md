# lab-eval

Evaluation framework: `@evaluator` registry, `RunRow`/`TaskRow`/`EvalResult`
dataclasses, LLM judge wrapper, built-in scorers, task registry.

Namespace: `lab.eval.*`, `lab.tasks.*`. Depends on lab-core, lab-platform.

## Certified vs exploratory mode (Trust Spine)

Eval outputs feed the verified-only scoreboard and the trust ladder, so parts of
this package are **fail-closed** when producing evidence that may certify a
deployable claim. The escape hatches are explicit and never the silent default.

- **Contamination (`lab.eval.contamination`).** `run_pacost(..., certified=True)`
  and the `lab eval contam --certified` CLI FAIL CLOSED below the ADR-004
  amendment floor: `n>=100`, stratified, and `>=100` returned pairs, refusing
  before any model call (`ContaminationCertificationError`). `--exploratory`
  (default) only warns. Only a certified, clean probe can gate an FT-adjacent
  promotion; `PaCoSTResult.certifiable` reports this.
- **Completion oracle (`lab.eval.builtin.task_completion`).** The ADR-009
  completion floor: an inert / no-end-state trajectory scores 0.0 (fail, not
  skip), so an agent that did nothing cannot pass safety on zero violations. The
  scoreboard reads it as `safety_completion` and gates on a nonzero floor.
- **Family promotion (`lab.eval.promotion`).** The checkable coverage matrix for
  "one real driver per board family" (ADR-009). `BOARD_FAMILIES` is the exact set
  the scoreboard consumes; `FamilyPromoter` drivers return typed
  `PromotionEvidence` and mint `verified` ONLY through the signed
  `lab.platform.certification.promote`. `missing_families()` honestly reports the
  families still lacking a real driver — it is a gap report, not a stub.

## Certification path (who may mint `verified` / `finding`)

Promotion is centralized in `lab.platform.certification.promote`:

- **Verify-or-abstain (ADR-042).** A deployable promotion needs a tri-state
  claim-verification disposition; `refuted`, `abstained`, and a `supported`
  disposition without cited evidence are all non-deployable.
- **Contamination gate (ADR-004).** An FT-adjacent candidate needs a certifiable
  probe (clean, n>=100, stratified) or it is refused.
- **Signing (ADR-008).** `verified` and `finding` are authority-gated: a
  non-human promotion needs a signature that verifies against
  `LAB_TRUST_SIGNING_KEYS`, or an explicit audited `is_human=True`. Custody:
  `docs/runbooks/trust-signing-custody.md`.
- **Ladder correctness.** `promote` walks only legal trust edges on one
  connection, so the two-hop (`validity_passed -> reliability_confirmed ->
  verified`) commits atomically or not at all.

**Deliberate generic-runner ceiling.** `lab.platform.verifier`'s generic
`_live_battery_runner` reports coverage truthfully but leaves effect-stability and
independent regrading unproven, so it can NEVER mint `verified` on its own — it
only reaches `verification_attempted`. Minting `verified` requires a
finding/family-specific driver that supplies the effect-stability evidence and a
signature. This is by design: it makes a *false* certification structurally
impossible.
