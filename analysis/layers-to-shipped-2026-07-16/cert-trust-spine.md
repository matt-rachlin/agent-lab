# Trust Spine — real-path certification evidence (T6 / TS-13)

Branch `lts-trust-spine`. This records what was proven ON THE REAL PATH and what
remains PENDING. It is honest: the layer is **not** fully SHIPPED — the family
promotion sub-campaign (TS-09) and the fault-suite rebuild (TS-02) need real
model/container runs that are named below, not faked.

## Signing trust root provisioned (TS-06)

- Campaign Ed25519 key `campaign-2026-07`. Public key committed at
  `conf/trust/authorized-signing-keys.txt`; private seed held only in the `cs`
  secret store as `LAB_TRUST_SIGNING_KEY` (libsecret, persisted) — not on disk,
  not in any agent container. Custody/rotation/revocation/break-glass:
  `docs/runbooks/trust-signing-custody.md`.
- Round-trip proof (`LAB_TRUST_SIGNING_KEYS` -> committed keyring, seed from `cs`):

  ```
  authorized keys loaded: 1
  valid sig verifies: True
  tampered payload rejects: False
  ```

## Signed, evidence-gated, atomic promotion on real Postgres (TS-04/05/07/08)

A synthetic `validity_passed` run (pre-registered, local-tier actor) inserted into
the real migrated schema and rolled back (NO chain pollution):

```
PROOF signed two-hop written: ['reliability_confirmed', 'verified']
final trust_level: verified
PROOF underpowered contamination refused: run '...' cannot be promoted to 'verified': contamination...
rolled back (no chain pollution)
```

- A campaign-signed, FT-adjacent (n=120 stratified clean), verify-`supported`,
  `holds` candidate promotes `validity_passed -> reliability_confirmed -> verified`
  ATOMICALLY through the single legal two-hop path (fixes the illegal single hop
  EXP-076 hand-worked-around).
- The same candidate with an UNDERPOWERED contamination probe (n=20) is refused
  BEFORE any write.

## Bypass refusals proven (unit, no DB — raise before connecting)

`tests/unit/platform/test_trust_hardening.py` (real test output, T2):

- unsigned non-human `verified` (keyless) -> refused (`test_verified_unsigned_refused_keyless`)
- `verified` with a signature that does not verify against the keyring -> refused
  (`test_verified_bad_signature_refused_with_keyring`)
- `finding` remains signing-gated (`test_finding_still_gated`)
- valid signature round-trip verifies; wrong payload does not
  (`test_verify_signature_roundtrip`)

`tests/unit/platform/test_certification.py` (T2): refuted / abstained / supported-
without-evidence / FT-adjacent-without-probe / underpowered / unstratified /
contaminated evidence each refused before any write; the DB two-hop is atomic.

## Enforcement gates proven (unit)

- Pre-registration (TS-11): `tests/unit/test_experiment.py`,
  `tests/unit/scripts/test_lint_exp_prereg.py` — N<8, bare/expired exemption,
  FT-adjacent-without-contamination, and multi-comparison-significance-without-FDR
  all refused at commit; a reasoned expiring exemption stamps non-certifiable.
- Contamination certified mode (TS-04): `tests/unit/test_eval_contamination.py` —
  `run_pacost(certified=True)` fails closed on n<100 / no stratification / <100
  returned pairs, before any model call.
- Scoreboard (TS-02/03/10): `tests/unit/test_scoreboard.py` — (model, config_hash)
  grain, per-config veto, fault recovery never counts as a violation, completion
  oracle feeds a nonzero floor, inert row fails, missing completion is incomplete.
- Completion oracle (TS-03): `tests/unit/test_task_completion.py` — inaction
  scores 0.0 (fail, not skip).
- Promotion coverage (TS-09 backbone): `tests/unit/test_eval_promotion.py` —
  `BOARD_FAMILIES` equals the scoreboard's suite union; membership + duplicate
  refusal; honest `missing_families` gap report.

## PENDING — named, not faked

1. **TS-09 family drivers (real runs).** The registry + protocol ship; the
   individual real batteries — `injection_battery`, `agent_task_battery`
   (PBS hard/brutal/RAG/SQL), `harbor_battery`, `fault_battery` — with
   planted-artifact fixtures, coverage-floor tests, and one container/model smoke
   each persisted through `ExpRun`, plus `EXP-085` pre-registration, are NOT built.
   `missing_families()` currently reports ALL nine families (BFCL's shipped driver
   is not yet wired into the new registry). This is the honest long tail.
2. **TS-02 fault-suite rebuild (FAULT=REBUILD).** The v0.2 majority-fire fault
   tasks + `fault_battery` + the live no-fire-kill container smoke are compute-
   bound and NOT built. `task_completion` (TS-03) shipped; scoreboard fault
   polarity fixed.
3. **Real model/container family smokes + EXP-085 run** (T6 second half) — depends
   on (1)/(2); requires serialized GPU with Media/other live EXPs.
4. **F-019** remains non-deployable (n=20 provisional); an n>=100 stratified rerun
   is unchanged by this work — correctly still blocked.

## Maturity verdict

Trust Spine is **PARTIAL, materially advanced**. Enforcement spine (pre-reg,
contamination, verify-or-abstain, signing, scoreboard grain/polarity/completion,
ladder-correct atomic promotion) is REAL and gate-enforced with real-path proof.
Full SHIPPED is blocked on the TS-09 family-driver sub-campaign and the TS-02
fault rebuild — both compute-bound. Do NOT flip the charter to SHIPPED until (1)
and (2) land with real runs.
