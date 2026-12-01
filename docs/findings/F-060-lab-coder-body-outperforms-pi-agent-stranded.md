---
doc_id: f-060-lab-coder-body-outperforms-pi-agent-stranded
title: >-
  F-060: A stranded, unverified 2026-07-04 head-to-head — the lab `coder` body
  outperformed the off-the-shelf Pi agent on localized bug-fixes (7/8 vs 1/8 on
  BOTH qwen3.5-9b and qwen3.6-35b-a3b, N=1, off-main). Note: the direction is
  the OPPOSITE of the 2026-07-14 audit's "Pi 6/7 vs 1/7" phrasing. trust_level
  raw — single run, no pre-registration, evidence is a session memory note only,
  the code branch is stale.
zone: lab
kind: finding
status: active
owner: m
created: '2026-07-14'
last_updated: '2026-07-14'
last_verified: '2026-07-14'
trust_level: raw
importance: 3
confidence: low
tags:
- lab
- finding
- pi-agent
- coder-body
- harness-comparison
- stranded-result
- unverified
- off-main
- qwen3.5-9b
- adr-008
- adr-039
depends_on:
- kind: doc
  target: adr-004-reliability-discipline
- kind: doc
  target: adr-008-result-trust-lifecycle
- kind: doc
  target: adr-039-agent-containerization-invariant
- kind: code
  target: scripts/pi_bench_lab_regressions.py
  mode: reference
- kind: code
  target: conf/agents/pi-agent.yaml
  mode: reference
---

# F-060: Lab `coder` body outperformed the off-the-shelf Pi agent on localized bug-fixes (stranded, unverified)

trust_level: **raw** — a single, off-main, never-pre-registered N=1 run whose
numeric results survive **only in a session memory note** (no committed result
artifact, no MLflow run). NOT citable above `raw` (ADR-008 floor). This finding
exists to *formalize a stranded result and name exactly what re-verification it
needs* — not to assert a validated comparison.

Date of the underlying run: **2026-07-04**. Date filed: 2026-07-14.

## TL;DR

On 2026-07-04 a containerized [Pi coding agent](https://github.com/earendil-works/pi)
(`@earendil-works/pi-coding-agent`) was set up as a local agent and run
head-to-head against the lab's purpose-built `coder` body on an 8-task
break→fix "lab-regressions" suite, same model + same endpoint + same grader.

- **Lab `coder` body: 7/8** on **both** `qwen3.5-9b` and `qwen3.6-35b-a3b`.
- **Pi (out-of-the-box config): 1/8** on **both** models.

i.e. **the lab body won decisively; Pi lost.** The stated mechanism: Pi located
the right file/region but did not land the precise one-line fix, whereas the
`coder` body's constrained `propose_patch` (`old_text` → `new_text`) + `repo_map`
scaffold suits localized fixes for weak local models. A bigger model did **not**
rescue Pi (a first 35B run that showed "Pi 3/7" was a stale-`.pyc` false-pass
artifact, corrected by purging `__pycache__` + `python -B` before grading).

The recorded user decision that day was: *"the lab coder body is far more capable
than expected and will NOT be replaced by an off-the-shelf harness"* — a decision
that is only coherent if the lab body won.

## ⚠️ Direction correction vs the 2026-07-14 audit

The `2026-07-14-lab-state-audit.md` report (Exec summary item 6; Bodies §) and
the campaign task that commissioned this finding both phrase the result as
**"Pi-agent 6/7-vs-1/7"**, implying **Pi won**. That framing is **reversed and
mis-numbered** relative to the primary evidence:

- The primary artifact (the `project_pi_agent_bench` memory note, written by the
  session that ran the benchmark) states **lab coder 7/8, Pi 1/8** on an 8-task
  suite — the lab body is the winner.
- The user decision recorded alongside it ("the lab coder body … will NOT be
  replaced") corroborates that direction; a Pi win would have prompted the
  opposite decision.

This finding follows the primary evidence. The audit's "6/7 vs 1/7 (Pi wins)"
should be treated as a transcription error to be corrected on its next edit. The
substantive point the audit was making — "a striking, never-formalized result is
stranded on a dead branch" — stands; only the *winner* and the *fraction* are
wrong in the audit's phrasing.

## Headline numbers (as recorded — unverified)

| Arm | qwen3.5-9b | qwen3.6-35b-a3b |
|---|---|---|
| Lab `coder` body | **7/8** | **7/8** |
| Pi agent (out-of-the-box) | **1/8** | **1/8** |

N=1 per cell (single seed, single run). No CIs — the run was never seeded or
re-run, so no interval can be stated. Same model + endpoint + grader across arms
(a genuine harness comparison, not a model comparison).

## Scope of the claim (do NOT over-read)

- **What it says:** Pi's *out-of-the-box* config was worse than the *purpose-built*
  `coder` body at *localized* bug-fixes for *weak local models*, on *this* 8-task
  suite, in *one* run. The harness design (constrained edit surface) dominated raw
  model size.
- **What it does NOT say:** nothing about Pi tuned/configured, nothing about
  non-localized or larger tasks (SWE-bench proper was blocked — see below),
  nothing about frontier models, and nothing durable — it is a single run.

## Why this is `raw` and what re-verification is missing

Per ADR-008, a result is citable above `raw` only after it clears the validity
and reliability gates. This run clears **none** of them. Concretely missing:

1. **No pre-registration (ADR-004).** No committed EXP doc, no hypotheses, no
   declared success/kill criteria. It was an exploratory session run.
2. **N=1, no seeds, no CIs.** ADR-004 requires N≥8 seeds + pass^k with bootstrap
   CIs. This is a single unseeded run per cell; the 7/8 and 1/8 are point reads
   with unknown run-to-run variance.
3. **Not on the current harness / not on main.** The code lives only on the
   abandoned `feat/web-agent-stack` branch (see Evidence). It has never been run
   under the current (post-2026-07-08 CI rehabilitation) harness, and the commit
   itself notes it is "not yet lint-clean against the rehabilitated CI."
4. **No committed result artifact.** The numbers exist only in the session memory
   note. No MLflow run, no `analysis/` CSV, no trace.jsonl. The benchmark data
   directory (`_pi-bench/work/`) is empty on disk (archived under
   `_archive/dead-siblings-2026-07-08/_pi-bench/`, results not preserved).
5. **The branch is stale / effectively unrecoverable as-is.** `feat/web-agent-stack`
   is ~357 commits behind main (per the audit) and carries only config + harness
   scripts (commit `370bc79d`), **not** the result data. Reproduction means
   re-running, not restoring.
6. **SWE-bench-proper grading was blocked at the time** (the `lab-agent-sandbox`
   image had no `git`; the grader sandbox had no PyPI egress), so the comparison
   never extended past the small lab-regression suite.

To reach even `validity_passed`, this needs a fresh, pre-registered EXP: N≥8
seeds, the current harness on `main`, both arms containerized (ADR-039), a
committed `ExpRun` trace + MLflow run, and the stale-`.pyc` grading hazard
explicitly controlled (the original run hit it and produced a false pass).

## Evidence links (thin — that is the point)

- **Primary (numbers + decision):** auto-memory note `project_pi_agent_bench`
  (`~/.claude/projects/-home-m-lab/memory/project_pi_agent_bench.md`), recorded
  2026-07-04 by session `2f3fbca5-…`. This is the *only* source for the 7/8 vs
  1/8 numbers.
- **Code (off-main):** branch `feat/web-agent-stack`, commit **`370bc79d`**
  ("wip(pi-agent): land uncommitted pi-agent config + benchmark scripts",
  2026-07-08) — adds `conf/agents/pi-agent.yaml`, `conf/agents/pi-agent/Containerfile`,
  `scripts/pi_bench_lab_regressions.py`, `scripts/pi_smoke_swebench_mini.py`. Commit
  contains config + harness **only, no result data**.
- **Suite (archived):** `lab-regressions.yaml` (8 tasks) + the template-fixed
  `qwen3.5-9b-fixed.gguf`, now at
  `/data/lab/_archive/dead-siblings-2026-07-08/_pi-bench/` (the `work/` output dir
  is empty).
- **Corroborating (secondary, direction-garbled):** `2026-07-14-lab-state-audit.md`
  Exec summary item 6 + Bodies § (states the result exists and is stranded; states
  the winner backwards — see the correction section above).

No MLflow run id, no committed analysis artifact, no EXP slug — because none were
ever created. The importance-≥7 evidence-link rule is not triggered (importance 3).

## Reusable serving gotchas (carry forward, independent of the score)

These are the durable, still-useful bits regardless of the unverified score
(recorded in the memory note; worth preserving before the branch decays further):

- **Pi headless MUST run `--offline` / `PI_OFFLINE=1`** or it hangs on startup
  network ops (silent, zero output). Provider config `~/.pi/agent/models.json`,
  `"api": "openai-completions"` (NOT `"openai"`), baseUrl `.../v1`, key via
  `--api-key`.
- **qwen3.5 / qwen3.6 default to thinking-on** → starves the tool-call budget
  (empty content). Disable via a LiteLLM `ollama_chat/` alias with `think: false`
  (the `/v1` route ignores `think`; `ollama_chat` routes to native `/api/chat`
  which honors it). Same family as the F-037 reasoning-surface confound.
- **qwen3.5-9b Ollama GGUF template 500s** on some multi-step tool loops
  (`raise_exception('No user query found in messages')`). Fix = rewrite the GGUF
  `tokenizer.chat_template` via `gguf_new_metadata`, then `ollama create`. The
  35B template does not carry that `raise`.

## Recommendations

1. **Cite this as `raw` only**, and always with the direction correct: *the lab
   `coder` body won 7/8 vs Pi's 1/8* (N=1, off-main). Do NOT repeat the audit's
   "Pi 6/7 vs 1/7" phrasing.
2. **Correct the 2026-07-14 audit** on its next edit (Exec summary item 6 + Bodies
   §): flip the winner and fix the fraction to 7/8 vs 1/8.
3. **If the comparison matters enough to trust, re-run it as a pre-registered EXP**
   (§"what's missing"): N≥8 seeds, current harness on `main`, both arms
   containerized, committed `ExpRun`/MLflow, stale-`.pyc` controlled. Otherwise
   leave it filed as a `raw` historical data point and move on.
4. **Do not act on the 2026-07-04 "will not replace the coder body" decision as if
   it were validated evidence** — it was a reasonable judgment on a single
   exploratory run, and the `coder` body's own deployable status is gated
   elsewhere (it is a `REQUIRED`-verification body with no verifier stage wired,
   per the roadmap).

## Followups (named, none committed)

1. Pre-registered re-run EXP (Pi-tuned vs `coder` body, N≥8, current harness,
   on `main`) — the only path off `raw`.
2. Correction edit to `2026-07-14-lab-state-audit.md` (direction + fraction).
3. Salvage the three serving gotchas above into a durable body/serving note before
   `feat/web-agent-stack` decays past reference.

## Source artifacts

- Primary: memory `project_pi_agent_bench.md` (2026-07-04, session `2f3fbca5-…`)
- Code: branch `feat/web-agent-stack` @ `370bc79d`
  (`conf/agents/pi-agent.yaml`, `scripts/pi_bench_lab_regressions.py`,
  `scripts/pi_smoke_swebench_mini.py`)
- Suite (archived): `/data/lab/_archive/dead-siblings-2026-07-08/_pi-bench/lab-regressions.yaml`
- Corroborating: `docs/reports/2026-07-14-lab-state-audit.md`
- Governing ADRs: ADR-004 (pre-reg), ADR-008 (trust ladder), ADR-039 (containerization)
</content>
