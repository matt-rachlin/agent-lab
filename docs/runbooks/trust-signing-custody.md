---
doc_id: runbook-trust-signing-custody
title: 'Trust-promotion signing key: custody, rotation, break-glass (TS-06)'
zone: lab
kind: guide
status: active
owner: m
created: '2026-07-16'
last_updated: '2026-07-16'
last_verified: '2026-07-16'
tags:
- lab
- guide
- trust
- adr-008
- security
---

# Trust-promotion signing key — custody (TS-06)

ADR-008 requires that promotion to the upper trust rungs (`verified` / `finding`)
be authorized by a credential the **agent runtime identity does not hold**. The
Trust Spine's signing gate (`lab.platform.trust.record_transition`) enforces this
when a keyring is configured; this runbook is the custody policy that makes the
keyring real.

## The key

- **Algorithm:** Ed25519.
- **Key id:** `campaign-2026-07`.
- **Public key (non-secret):** committed at
  `conf/trust/authorized-signing-keys.txt` (hex, one per line). Safe to read,
  copy, and commit.
- **Private seed (secret):** held ONLY in the `cs` secret store as
  `LAB_TRUST_SIGNING_KEY` (`cs set LAB_TRUST_SIGNING_KEY --persist`; libsecret,
  encrypted at rest by the desktop keyring). It is NOT on disk in the repo, NOT
  in `.env`, and NOT available to any containerized agent runtime (ADR-039
  containers do not receive it).

## Enforcement wiring

Set the keyring path so the signing gate enforces signatures:

```bash
export LAB_TRUST_SIGNING_KEYS=/data/lab/code/conf/trust/authorized-signing-keys.txt
```

With this set, `record_transition` refuses any non-human `verified` / `finding`
transition whose signature does not verify against an authorized public key. A
promoter signs the canonical payload (`lab.platform.trust._signing_payload`) with
the private seed and passes the hex signature to `certification.promote(...,
signature=...)`. Without the env var the gate runs in the documented **keyless
interim** mode: a signature is still required for non-human upper-rung promotion
but is recorded unverified.

## Custodian

- **Custodian:** `m` (box owner). The private seed lives in the owner's libsecret
  keyring and is used only by an explicitly-invoked promoter, never by an
  autonomous agent.

## Rotation

1. Generate a new Ed25519 keypair; store the new private seed as
   `LAB_TRUST_SIGNING_KEY` in `cs` (overwrite; keep the old one under a dated
   name until step 3 completes).
2. Append the new public key to `conf/trust/authorized-signing-keys.txt` with a
   new key id (`campaign-YYYY-MM`). Keep the old public key present during the
   overlap so in-flight signed evidence still verifies.
3. After all promoters use the new key, remove the retired public key line and
   `cs drop` the retired private seed.

Rotate on: suspected compromise, custodian change, or annually.

## Revocation

Remove the compromised public key line from
`conf/trust/authorized-signing-keys.txt` and `cs drop LAB_TRUST_SIGNING_KEY`.
Any transition signed only by the revoked key stops verifying immediately; the
hash chain is unaffected (revocation does not rewrite history — it withdraws
future authority). Audit prior `verified`/`finding` rows signed by the revoked
key via `lab audit trust` and re-verify or retract as needed.

## Break-glass

If the signing key is unavailable but a promotion must be recorded (e.g. an
incident retraction), use an explicit, audited **human override**:
`record_transition(..., is_human=True)`. This is the only bypass of the signing
gate; it is itself recorded in the append-only, hash-chained row with
`is_human=true` so the exception is visible in the audit. Do NOT weaken the gate
or share the private seed as a break-glass measure.
