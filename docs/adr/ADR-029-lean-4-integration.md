---
doc_id: adr-029-lean-4-integration
title: 'ADR-029: Lean 4 integration — proof-verification tool primitive'
zone: lab
kind: adr
status: accepted
owner: m
created: '2026-06-18'
last_updated: '2026-06-18'
last_verified: '2026-06-18'
tags:
- lab
- adr
- symbolic-reasoning
- lean
- tools
depends_on:
- kind: doc
  target: adr-013-action-authorization
- kind: doc
  target: adr-009-scoreboard-objective
- kind: doc
  target: runbook-lean-4-integration
- kind: doc
  target: research-lean-4-integration-2026-06-17
- kind: doc
  target: adr-008-result-trust-lifecycle
- kind: doc
  target: adr-026-cost-gated-tier-authority-for-cloud-actors
- kind: doc
  target: exp-046-theorem-prover-001
---

# ADR-029: Lean 4 integration

Status: accepted (2026-06-19; see §"Acceptance amendment 2026-06-19" below)
Date: 2026-06-18
Deciders: Matt Rachlin

## Context

The `lean_check` tool landed in Phase 0 (#7, commit 9c3a2f0) at
`packages/lab-agent/src/lab/agent/tools/lean_check.py`. The
[research](../research/lean-4-integration-2026-06-17.md) and
[runbook](../runbooks/lean-4-integration.md) framings exist; what is
missing is **ADR ratification of the tool's classification and scope**
so EXP-046 (THEOREM-PROVER-001) can depend on it and ADR-009 can be
amended to admit a math-correctness scoreboard tier.

The slot was [reserved in `docs/adr/index.md`](index.md) at the
2026-06-17 audit.

## Decision

Lean 4 is admitted as a **tool primitive** with the following
contract:

```python
lean_check(theorem: str, proof: str, *, timeout_sec: int = 30) -> dict
```

Classification:

- **`side_effect = "external_read"`** per ADR-013. The tool spawns the
  `lean` binary in a sandboxed temp dir, reads only the file it
  writes, returns Lean's verdict, and cleans up. No write_local, no
  irreversible. (The tool source already declares this.)
- **Authorization** — any actor allowed `external_read` may call it;
  no extra promotion needed.

Soft-degrade contract:

- If `lean` is not on PATH, the tool returns `{ok: False, reason:
  "lean_unavailable"}` rather than raising. Bodies treat this as a
  tool-call error, not a process crash.
- If Mathlib is not pinned in the workspace, theorems that depend on
  Mathlib return `{ok: False, reason: "mathlib_unavailable"}`. Pure
  core-Lean theorems still verify.
- `timeout_sec` is bounded `[1, MAX_TIMEOUT_SEC]` and enforced
  wall-clock.

Deployment posture:

- Lean toolchain is **not** installed by `just bootstrap`. The
  [runbook](../runbooks/lean-4-integration.md) is the standing
  install recipe; the lab opts in per-host.
- The tool stays a **primitive**: bodies call it directly until
  EXP-046 motivates a dedicated `theorem_prover` body. That body
  (Phase 2) will wrap `lean_check` plus retrieval + reflection,
  but the primitive surface remains the same.

ADR-009 amendment hook:

- A `math_correctness` scoreboard tier is unblocked. The rubric is
  binary on Lean's verdict (`ok=True` ⇒ pass). The tier's evaluator
  category is `correctness`, not `safety`, so ADR-026 local-only
  rules do not apply.

## Consequences

- **Easier**: EXP-046 THEOREM-PROVER-001 can begin pre-reg —
  `lean_check` is the verifier rubric for miniF2F / ProofNet /
  PutnamBench cells.
- **Easier**: the scoreboard (ADR-009) gains a kernel-checked axis,
  the strongest possible reliability signal the lab can produce.
- **Harder**: hosts without Lean see a soft-degraded scoreboard tier.
  Mitigation: the runbook is the install path; gpuw workers are the
  target host.
- **Risk**: Mathlib compile-time is on the order of minutes the first
  run. The bounded `timeout_sec` is the operational ceiling but not a
  cold-start fix. Mitigation: keep a pre-built Mathlib cache on the
  worker host; runbook covers this.

## Considered alternatives

- **Coq / Rocq** — bigger automation library, smaller LLM training
  prior. Lean 4 chosen for the latter (the published LLM benchmarks
  for theorem-proving are Lean-shaped).
- **Isabelle / HOL Light** — strong kernel guarantees but minimal
  modern LLM training prior; pass.
- **Embed Lean as a library, not a subprocess** — would lock the
  toolchain version into the venv. The subprocess boundary lets
  `elan` manage Lean versions independently.
- **Skip the ADR, ship the tool as-is** — leaves the side_effect
  classification informal; downstream EXPs would have to re-justify
  it each time. Ratification is cheaper.

## TBD before acceptance (closed 2026-06-19)

- ~~Pre-built Mathlib cache strategy~~ — resolved below.
- ~~`theorem_prover` body phase decision~~ — resolved below (stays Phase 2).
- ~~ADR-009 amendment text for `math_correctness` tier~~ — drafted below.

## Acceptance amendment 2026-06-19

The three TBD items are resolved as follows:

### 1. Mathlib cache strategy

- **Canonical path**: `/data/lab/datasets/mathlib4/` (git clone of
  `leanprover-community/mathlib4`, pinned tag recorded in
  `conf/runtime/lean.yaml`).
- **Refresh cadence**: monthly (1st of month) via a manual `git pull` +
  re-pin in `conf/runtime/lean.yaml`; the runbook captures the steps.
  Out-of-band refresh is allowed when an EXP's deps require a newer
  Mathlib tag (recorded in the EXP's pre-reg).
- **Pre-built `lake` cache**: a one-time `lake exe cache get` after
  clone primes the gpuw host's Mathlib build cache (~5-10 min wall;
  subsequent `lean_check` calls reuse the cache and run in seconds).
  The runbook records the command + the recovery path if the cache
  invalidates after a Mathlib bump.
- **Hosts**: cache lives on gpuw (the dispatch host for EXP-046 and
  any `lean_check`-using sweep). Other hosts hit the soft-degrade
  contract (`mathlib_unavailable`) if they call the tool — this is the
  documented degradation.

### 2. `theorem_prover` body phase

The `theorem_prover` body stays a **Phase 2** target. EXP-046
THEOREM-PROVER-001 dispatches against the `lean_check` primitive
directly (the primitive surface stays stable per §"Deployment posture"
above); the body wrapper lands when EXP-046's verdict justifies the
extra layer (retrieval + reflection on top of `lean_check`). Earlier-
than-Phase-2 promotion is not warranted before EXP-046 lands a real
verdict on miniF2F-valid.

### 3. ADR-009 `math_correctness` tier — alt-clearance path via `lean_check`

ADR-009 §"Amendment 2026-06-17 — math-correctness tier" already
defines a `math_correctness` tier gated on `pbs-math-prm-v0.1`
(≥0.80 mean, CI lower bound ≥0.70, N≥8 seeds, verified per ADR-008).
That tier exists; ADR-029 does NOT introduce a new tier and does NOT
override the existing one.

What ADR-029 contributes is an **alternative clearance path for the
same tier** via Lean 4 kernel-checked proof verification:

> A deployable also clears `math_correctness` if it scores **pass^8 ≥
> 0.45** on `minif2f-valid-v0.1` (244 hand-formalized math-competition
> theorems) with **bootstrap 95% CI lower bound ≥ 0.35**, AND the
> result is `verified` per ADR-008, AND the cells were graded by
> `lean_check` returning `{ok: True}` (kernel-checked, not LLM-judged).
> The numerical gate is intentionally lower than the PRM gate because
> Lean-formal-proof is a strictly stronger evidence type — a 45% rate
> at kernel-checked is a tighter reliability claim than 80% at LLM-
> judged. The two clearance paths are not additive; either suffices.

Cells where Lean is unavailable (`reason="lean_unavailable"`) or
Mathlib is unpinned (`reason="mathlib_unavailable"`) are excluded from
the tier's denominator and reported as `infra_unavailable` in the
per-cell trace; they do not count as fail and do not count as pass.

The ADR-009 amendment that ratifies this alt-path text follows as a
separate commit; this acceptance lands the text verbatim so EXP-046
can pre-reg against the gate values it already uses (`pass^8 ≥ 0.45`,
CI lower bound `≥ 0.35` — see EXP-046's H1).

### Dispatch impact

EXP-046 Dispatch dep #1 ("ADR-029 accepted") clears with this commit.
Remaining EXP-046 deps as of this acceptance:

- ✅ #2 Lean 4 binary installed (v4.31.0 at `~/.elan/bin/lean`, 2026-06-18).
- 🔲 #3 Mathlib4 cloned at the pinned tag (`git clone` in progress at
  acceptance time to `/data/lab/datasets/mathlib4/`; tag pin lands in
  `conf/runtime/lean.yaml` once the clone completes).
- ✅ #4 miniF2F-valid suite manifest landed
  (`docs/exp/_data/minif2f-valid-v0.1.yaml`, 244 tasks, 2026-06-19).
- 🔲 #5 Mathlib retrieval index — depends on #3.
- 🔲 #6 `scripts/minif2f_perturbed_twin.py` (n=400 stratified by topic).
- ✅ #7 ADR-026 `theorem-prover-eval` actor provisioned (tier-0
  NULL-cap, 2026-06-19).
- 🔲 #8 smoke run — gated on #3, #5, #6.
- 🔲 #9 `math_correctness` scoreboard row wired in eval-dashboard —
  depends on the ADR-009 amendment landing.
