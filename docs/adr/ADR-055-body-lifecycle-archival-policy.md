---
doc_id: adr-055-body-lifecycle-archival-policy
title: 'ADR-055: Body lifecycle — archival policy for unexercised agents'
zone: lab
kind: adr
status: accepted
owner: m
created: '2026-07-04'
last_updated: '2026-07-04'
last_verified: '2026-07-04'
tags:
- lab
- adr
- lifecycle
- archival
- body-verification
- portfolio
depends_on:
- kind: doc
  target: adr-014-composition-multi-agent
- kind: doc
  target: adr-004-reliability-discipline
- kind: code
  target: packages/lab-bodies/src/lab/bodies/_verification_registry.py
- kind: code
  target: analysis/body-verification-audit-2026-06-18.md
---

# ADR-055: Body lifecycle — archival policy for unexercised agents

Date: 2026-07-04
Status: accepted (2026-07-04)

## Status

Accepted. Establishes the lab's first body-retirement policy. No prior ADR
governs removing a body from the active portfolio — ADR-014 and its
2026-06-18 amendment define verification *posture* (REQUIRED/OPTIONAL/NONE),
not lifecycle. This ADR extends that split with a fourth, orthogonal axis:
active vs. archived.

## Context

A portfolio review of all 60 registered bodies under
`packages/lab-bodies/src/lab/bodies/` (2026-07-04) found most were built
during a rapid composition-pattern exploration phase and never followed up
on. Signal, not vibes: even the lab's flagship EXPs backing its most
substantial bodies showed zero local run evidence in `analysis/` for most
sampled cases (3 of 14 flagship EXPs checked had any dispatch output at
all). A clear 17-body tier was unambiguous: exactly 1 commit, zero EXP
reference anywhere in `docs/exp/`, and self-described "skeleton"/"scaffold"
in its own module docstring.

`BodyVerification` (REQUIRED/OPTIONAL/NONE) has no value for "retired" — the
closest, `NONE`, means "probe/scaffold that emits no claims of its own," a
statement about verification applicability today, not about whether the body
should keep existing. Nothing in the registry, its audit test
(`tests/unit/test_body_verification_declarations.py`), or the codebase
distinguishes "actively maintained" from "dead code nobody noticed."

## Decision

**Archive, don't delete.** A body moves to
`packages/lab-bodies/src/lab/bodies/_archive/<name>/` via `git mv` (history
preserved, `git log --follow` still works) rather than being deleted. This
mirrors the existing `scripts/_archive/`, `tests/_archive/`, `conf/_archive/`
precedent (commit `ebceb48`) extended one level down to bodies.

**Trigger for archival without a benchmark run:** 1 commit, zero reference in
any `docs/exp/*.md`, and no external importer beyond the body's own test —
OR the body's own docstring self-describes as a skeleton/scaffold. Static
evidence is sufficient; spending compute to prove what inspection already
shows is waste. Bodies with real code volume or gauntlet-EXP design intent,
even if unexercised, get a benchmark pass before any archival call (see the
2026-07-04 portfolio-benchmark EXP series, follow-up to this ADR).

**Mechanics, all in the same commit:**
1. `git mv` the body directory (and its test file(s)) into `_archive/`.
2. Remove the body's key from `BODY_VERIFICATION`
   (`_verification_registry.py`) — there is no "archived" posture; the
   registry only describes active bodies. `_archive/` directories are
   already excluded from the registry's directory-walk (both
   `test_every_body_has_a_verification_declaration` and
   `test_every_importable_body_has_declaration` skip `_`-prefixed names).
3. Check + fix blast radius: CLI commands wired to the body
   (`packages/lab-cli/src/lab/cli.py`), dispatch tables in other (kept)
   bodies (e.g. `router`), and cross-imports between two bodies being
   archived together (their import paths change from `lab.bodies.<name>` to
   `lab.bodies._archive.<name>`).
4. Bump `test_counts_match_audit_report`'s floor assertions to the new
   (lower) counts and append an amendment section to
   `analysis/body-verification-audit-2026-06-18.md` — the floor is a
   regression guard, not a monotonic-growth requirement; archival is a
   legitimate, deliberate way to lower it.
5. Exclude `_archive/` from ruff, mypy, and pyright (each tool's exclude
   list) — retired code is not maintained against future rule/type-stub
   changes. Exclude `tests/_archive/` from pytest collection
   (`norecursedirs`) for the same reason; archived tests often break on
   stale `monkeypatch.setattr("lab.bodies.<name>...")` string paths that
   aren't worth chasing for code nobody will run again.
6. Still fix internal + cross-archive imports so the archived tree remains
   importable — a historical snapshot should be *browsable*, even if not
   *tested*.
7. Write a `packages/lab-bodies/_archive/README.md` (table: name, why
   archived, when, evidence) matching `scripts/_archive/README.md`'s format.

**Un-archiving** is the mechanical reverse: `git mv` back, re-add the
registry key with a fresh verification declaration, re-wire any CLI/dispatch
entry points, remove the ruff/mypy/pyright/pytest exclusions for that path if
no other archived body remains, and the body must clear a real benchmark
(pass^k, not just "it imports") before returning to REQUIRED/OPTIONAL claim
status.

## Consequences

- The registry's total-body count can now legitimately shrink. Prior
  convention treated the floor test as monotonic ("new bodies are common,
  audit refreshes batch" — see `test_counts_match_audit_report`'s own
  docstring); this ADR makes explicit that archival is the other direction
  the floor moves, and that's fine as long as the audit doc is refreshed in
  the same commit.
- Future body authors get a clearer bar: a body that never gets a real EXP
  and never gets used anywhere is a candidate for this policy, not something
  that lives forever by default. This is a light cultural push toward
  finishing what gets started (or explicitly parking it) rather than
  accumulating scaffolds.
- `_archive/` trees are exempt from `just check`'s active gates. This is a
  deliberate scope-reduction, not an oversight — reviewers should not expect
  archived code to pass CI, and should not "fix" it to make it pass; that
  effort belongs to un-archiving, which requires a real benchmark anyway.

## Considered alternatives

- **Add an `ARCHIVED` value to `BodyVerification`.** Rejected: verification
  posture answers "how should a claim from this body be trusted," which is
  meaningless for a body nobody calls. Conflating the two axes (active/
  archived and verification posture) would force every consumer of
  `BODY_VERIFICATION` to filter archived entries out, rather than the
  registry simply not containing them.
- **Delete outright.** Rejected: matches neither the lab's existing
  `_archive/` convention nor the general preference for reversible actions;
  git history alone is a weaker recovery path than a browsable, still-
  importable archived tree.
- **Leave scaffolds in place, just note they're unexercised.** Rejected:
  this is the status quo that produced 17 dead-code directories in the
  first place; a policy with no enforcement mechanism (the registry-removal
  + floor-test bump) doesn't change behavior.

## Cross-reference

- [ADR-014](ADR-014-composition-multi-agent.md) + its 2026-06-18 amendment —
  the verification-posture axis this ADR adds a lifecycle axis alongside.
- [ADR-004](ADR-004-reliability-discipline.md) — pre-registration discipline;
  the reason "1 commit, 0 EXP reference" is a meaningful, checkable signal
  rather than a vibe.
- `analysis/body-verification-audit-2026-06-18.md` §"Amendment 2026-07-04" —
  the first application of this policy (17 bodies archived).
- `packages/lab-bodies/src/lab/bodies/_archive/README.md` — the archive's
  own record of what moved and why.
