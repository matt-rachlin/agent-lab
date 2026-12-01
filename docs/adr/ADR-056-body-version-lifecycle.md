---
doc_id: adr-056-body-version-lifecycle
title: 'ADR-056: Body version lifecycle — record which version an EXP ran, keep old versions archived and re-accessible'
zone: lab
kind: adr
status: accepted
owner: m
created: '2026-07-05'
last_updated: '2026-07-05'
last_verified: '2026-07-05'
tags:
- lab
- adr
- lifecycle
- versioning
- body-verification
- portfolio
- exp-persistence
depends_on:
- kind: doc
  target: adr-055-body-lifecycle-archival-policy
- kind: doc
  target: adr-004-reliability-discipline
- kind: doc
  target: f-043-agent-portfolio-benchmark-no-further-archival
- kind: code
  target: packages/lab-platform/src/lab/platform/body_versioning.py
- kind: code
  target: packages/lab-bodies/src/lab/bodies/bdi/__init__.py
- kind: code
  target: packages/lab-platform/src/lab/platform/exp_persistence.py
---

# ADR-056: Body version lifecycle — record which version an EXP ran, keep old versions archived and re-accessible

Date: 2026-07-05
Status: accepted (2026-07-05)

## Status

Accepted. Extends ADR-055's lifecycle axis (active vs. archived, at whole-
body granularity) one level finer: a still-active body can now have more
than one live implementation at once, with a defined path for iterating,
recording which one an EXP exercised, and retiring the losers.

## Context

F-043 (portfolio-wide capability benchmark, 2026-07-04/05) found several
bodies with weak or borderline capability signal and recommended a concrete
next step: try an improvement, re-benchmark, compare against the original.
That loop has no support today. Nothing tracks which "version" of a body a
given EXP run exercised — `BodyMetadata`/`BODY_VERIFICATION`
(`_verification_registry.py`) has no version field, there are no git tags
in this repo (`git tag -l` is empty), and `ExpRun`'s trace/checkpoint/MLflow
records (`exp_persistence.py`) carry whatever a driver puts in `params`,
which today never includes a body version or commit sha. If someone edits
`coder.body.code()` in place and re-runs the benchmark, the old result and
the new result are indistinguishable in `analysis/` — "v2 scored 0.85, v1
scored 0.40" is not a claim this lab can currently check.

One real precedent already exists, though, and it works: `lab.bodies.bdi`
keeps v1 (`bdi.py`, top-level, LLM-driven skeleton) and v2 (`v2/` submodule,
symbolic BDI) both live and both importable — "v2 is additive — v1 callers
keep working" (`bdi/__init__.py`). This was done once, ad hoc, for one body.
This ADR generalizes it into a repeatable convention plus the minimal
recording mechanism to make comparisons checkable.

## Decision

**A body's version is where its code lives, not a version string it
carries.** No new field on `BodyMetadata`. No git tags. No database table.
No MLflow Model Registry (present in this stack but unused for anything
version-related, and a poor fit — it's built for model artifacts, not
importable Python source with arbitrary internal imports).

1. **Default stays where it is.** A body not being iterated on looks exactly
   like today: `packages/lab-bodies/src/lab/bodies/<name>/<name>.py`,
   exported from `__init__.py`. Zero change for the ~39 bodies nobody is
   forking right now.
2. **A new iteration lands in a `v{N}/` submodule**, alongside the existing
   top-level implementation — e.g. `coder/v2/coder.py` — importable as
   `lab.bodies.coder.v2.code` without touching the default export. This is
   exactly `bdi`'s existing pattern, applied as a convention instead of a
   one-off: `v2 is additive — v1 callers keep working`.
3. **Promotion**: when `v{N}` is ready to become the default, swap
   `__init__.py`'s export to point at it, and demote the old top-level
   implementation into the version scheme (rename in place to read as its
   own version, or move it into a `v{N-1}/` submodule) so it stays
   independently callable rather than disappearing.
4. **Retirement**: once a version is no longer worth keeping importable in
   the main tree, `git mv` it into `packages/lab-bodies/src/lab/bodies/
   _archive/<name>/v{N}/`, reusing ADR-055's archival mechanics verbatim —
   same "archive, don't delete" principle, same already-landed ruff/mypy/
   pyright/pytest exclusions for `_archive/`, just applied at version
   granularity instead of whole-body granularity. A retired version stays
   `git log --follow`-able and still importable from `_archive`, exactly
   like a retired whole body.
5. **Recording**: `lab.platform.body_versioning.resolve_version_tag(path)`
   (new, this ADR) takes a body module's `__file__` (or its package
   directory) and returns `"<folder>@<repo-head-sha>"` —
   e.g. `"v2@a3f9c1e"` or `"default@a3f9c1e"`. The **folder** (`default` /
   `v{N}`) is the load-bearing part: it names which implementation ran and
   is what a v1-vs-v2 comparison keys on; it's derived purely from the path,
   no git needed. The **sha** is the repo HEAD short sha, read **directly
   from the `.git` plain files** (`HEAD` → ref → loose ref or
   `packed-refs`), **not** via the `git` binary — because the ADR-039
   sandbox images bodies run in do not ship git, but they DO bind-mount the
   repo (`.git` included) read-only, so the plain-file read works in-container
   exactly as on the host. The HEAD sha pins the whole tree, so it's a
   fully-reproducible "check out exactly this and re-run" identifier —
   chosen over a per-path last-touch sha precisely because it's both more
   reproducible AND readable without the git binary. Falls back to
   `"<folder>@unknown"` if the sha can't be read; never raises. (First real
   use: EXP-066, 2026-07-05 — where an initial per-path-sha-via-`git-binary`
   design returned `default@unknown` in-container because the image has no
   git; this `.git`-plain-file design is the fix.)
6. **Convention, not schema change**: EXP drivers call `resolve_version_tag`
   once per body under test and add the result to `ExpRun`'s existing
   free-form `params` dict — `params={"body_versions": {"coder":
   "v2@a3f9c1e"}}`. `ExpRun.params: dict[str, Any]` already flows this
   straight into the trace header, checkpoint, and MLflow params
   (`exp_persistence.py:106-153`) with no code change to `ExpRun` itself.
   New EXP drivers should include `body_versions` in `params` from now on;
   this is a documented expectation, not a lint-enforced gate (see
   "Considered alternatives").

**Floor rule**: don't fork a body into `v{N}` unless you're prepared to
re-run its existing benchmark suite against both versions before promoting
— a fork that never gets compared is scope creep with an extra import path,
not an improvement.

## Consequences

- Iterating on a weak body (F-043's follow-up) now has a defined shape:
  fork into `v2/`, re-run the same EXP suite with `body_versions` recorded,
  compare pass@1/CI side by side, promote or discard based on the numbers
  — not vibes.
- `analysis/exp-*/result.json` files from before this ADR have no
  `body_versions` field. That's fine — they're all `"default@<sha-at-the-
  time>"` implicitly, and nothing here requires backfilling them.
- A body can accumulate `v2/`, `v3/`, ... over its lifetime without ever
  archiving anything, if there's ongoing reason to keep multiple versions
  comparable. This ADR doesn't force retirement; it just makes retirement
  cheap and consistent with ADR-055 when it happens.
- Body authors get one more thing to remember (thread `body_versions`
  through new EXP drivers) — mitigated by keeping it a plain dict key, not
  a new required parameter or class.

## Considered alternatives

- **Git commit sha only, no in-tree duplication** (check out historical
  commits to re-run an old version). Rejected: re-running an old version
  becomes a `git worktree`/checkout dance instead of a plain import, and
  running two versions in the same process (needed for a clean A/B compare
  in one dispatch) isn't possible at all without materializing two working
  trees. The `vN/`-submodule scheme gets the same reproducibility (the sha
  is still recorded) with none of that friction.
- **A version field on `BodyMetadata`/`BODY_VERIFICATION`.** Rejected: that
  registry answers "how should a claim from this body be trusted" (ADR-014),
  a question about the CURRENT default only — bolting a version string onto
  it conflates two independent axes the same way ADR-055 already rejected
  an `ARCHIVED` posture value for the same reason.
- **MLflow Model Registry.** Rejected: unused today for anything version-
  related in this codebase, and its unit is a registered model artifact
  blob, not an importable Python module with its own internal imports and
  dependencies — using it would mean materializing source back out of an
  MLflow artifact before you could import from it again, strictly worse
  than a plain `git checkout`-free in-tree import.
- **Lint-enforce `body_versions` in every `ExpRun.params` the way
  `lab-dispatch` enforces `Job`/`ExpRun` usage itself.** Rejected for now:
  most EXPs don't touch a forked body, so a hard gate would false-positive
  on every unrelated driver. Revisit if `body_versions` omission turns out
  to actually bite (a v2 result silently mis-attributed to v1, say).

## Cross-reference

- [ADR-055](ADR-055-body-lifecycle-archival-policy.md) — the whole-body
  archival mechanics this ADR reuses verbatim at version granularity.
- [ADR-004](ADR-004-reliability-discipline.md) — the N≥8 pass^k discipline
  that makes a v1-vs-v2 comparison meaningful in the first place; this ADR
  is plumbing for that comparison, not a substitute for it.
- [F-043](../findings/F-043-agent-portfolio-benchmark-no-further-archival.md)
  — the finding whose recommended follow-up ("come up with strategies to
  improve them, update them, then rerun them") this ADR makes actionable.
- `lab.bodies.bdi` (`packages/lab-bodies/src/lab/bodies/bdi/__init__.py`) —
  the existing ad hoc v1/v2 pattern this ADR generalizes.
- `packages/lab-platform/src/lab/platform/body_versioning.py` — the
  `resolve_version_tag` implementation.
