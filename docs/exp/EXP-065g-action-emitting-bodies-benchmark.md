---
doc_id: exp-065g-action-emitting-bodies-benchmark
title: 'EXP-065g: action-emitting body cluster (browser, gui_act) — light-pass capability benchmark'
zone: lab
kind: exp
status: complete
owner: m
created: '2026-07-05'
last_updated: '2026-07-10'
last_verified: '2026-07-05'
tags:
- lab
- exp
- agent
- browser
- gui
- computer-use
- reliability
- pass-caret-k
- portfolio-benchmark
depends_on:
- kind: doc
  target: adr-055-body-lifecycle-archival-policy
- kind: doc
  target: exp-050-gui-owl-deploy-smoke
- kind: code
  target: scripts/exp065g_action_emitting_bodies_benchmark.py
- kind: code
  target: packages/lab-bodies/src/lab/bodies/browser/body.py
- kind: code
  target: packages/lab-bodies/src/lab/bodies/gui_act/gui_act.py
---
# EXP-065g: action-emitting body cluster (browser, gui_act) — light-pass capability benchmark

Date created: 2026-07-05
Status: results landed 2026-07-05 (browser only; gui_act out of scope — see § Results)
Pre-registered: this commit (ADR-004, reduced N — see § Method).

## Question

Phase A of the portfolio review (ADR-055) archived 17 bodies by static
inspection. The remaining 40 need real capability evidence before any
further keep/archive call. This EXP covers the **action-emitting** cluster:
two bodies that emit STRUCTURED TYPED ACTIONS rather than text answers —
`browser` (OPTIONAL posture: "emits typed browser actions, not claims") and
`gui_act` (REQUIRED posture: screenshot-grounded GUI action). The sibling
`computer_use` body is covered separately in EXP-065d and is not duplicated
here.

Unlike the reasoning cluster (EXP-065a), a "sensible test" here is not a
closed-form answer but **action grounding**: given a known UI/page state and
a natural-language goal, does the body emit the correct typed action on the
correct element?

## Method

### `browser` — dispatchable now (stub backend + real LLM policy)

The `browser` body is an LLM-driven, WebArena-style typed-action control loop
that is **decoupled from any real browser** by the `BrowserBackend` Protocol.
It ships **no real backend** — the module docstring states the
Playwright/Patchright implementation is a declared follow-up, and there is no
`web-operator.yaml` / browser-capable container spec in this branch
(`conf/agents/` has only text-only + pi-agent + research-assistant specs). So
a real Chromium is neither available nor needed.

Crucially, the body's **planning/action-selection capability lives entirely
in the LLM `policy`** (default: a single-turn `run_agent`-backed caller). The
backend only executes whatever action the policy already chose. Therefore the
meaningful capability benchmark:

- **Backend = seeded stub** implementing `BrowserBackend` — the SAME approach
  the body's own unit tests use (`tests/unit/test_browser_body.py` `_MockBackend`:
  record every `execute()`, return a canned `BrowserState`). No LiteLLM, no
  real browser touched by the backend.
- **Policy = the real, as-shipped default LLM policy** (`_default_policy(model=...)`,
  default `qwen3-4b-ft-toolcall-q4-latest`). This is the actual code path that
  turns goal + page state into a typed action (LLM → `_parse_action` → typed
  `BrowserAction`). Substituting a stub policy would test nothing about the
  body; using the real policy tests exactly the planning/grounding logic.
- **Grade the FIRST emitted action** (`trajectory[0][0]`): correct `op` AND
  the target element's distinctive id appears in the emitted CSS-selector
  target. `guard_enabled=False` and no `navigate` items, so the guard never
  fires and no extra LLM calls happen; `max_steps=2` bounds the loop.

**Suite** (5 grounding items, deterministic page states with uniquely-labelled
elements):

| id | goal | expected op | target token |
|---|---|---|---|
| click_submit | "Click the button labelled 'Submit'…" | click | submit |
| click_login | "Click the 'Log in' link…" | click | login |
| type_search | "Type … into the search box." | type | search |
| click_cart | "Open the shopping cart…" | click | cart |
| click_agree | "Check the 'I agree to the terms' checkbox." | click | agree |

**Grading**: `emitted.op == expected_op` and (case-insensitive) the
`expected_token` substring appears in the emitted action `target` (the id is
distinctive, so the selector is unambiguous). **Stats**:
`lab.analyze.stats.pass_at_1` + `bootstrap_ci` (the shared, canonical module)
per body across all cells, plus `pass_hat_k` (fraction of the 5 items where
ALL seeds passed).

**Depth**: N=3 seeds (light pass) × 5 items × 1 dispatchable body = 15 cells.
Container spec `text-only-litellm-with-lab.yaml` (LiteLLM-completion path with
lab code + Redis — no bespoke spec needed since the backend is stubbed).

### `gui_act` — NOT dispatchable in this light-pass (known gap)

`gui_act(*, screenshot_path, instruction, model='gui-owl-7b-bf16', seed=0)`
lazily loads a **16 GB bf16 GUI-Owl-7B** checkpoint (`device_map="cuda"`,
weights at `/data/lab/models/gui-owl-7b-bf16`, confirmed present — 16 GB, five
~3.9 GB safetensors). This is out of scope here for a concrete, already-proven
reason, not a guess:

1. **The bf16 fit already FAILED and is documented.** EXP-050
   (`docs/exp/EXP-050-gui-owl-deploy-smoke.md`) is `status: parked` with
   "bf16 12 GB fit FAILS (OOM @ 11.09 GiB load); see 2026-06-19 amendment."
   The single RTX 3080 Ti (12 GB) cannot host the bf16 weights. Forcing a
   16 GB load into a lightweight benchmark container would OOM on first call.
2. **The fittable path is not wired into this body.** A Q4 GGUF exists
   (`/data/lab/models/gui-owl-7b-q4`, 5.7 GB) and is EXP-050b's scope
   (`EXP-050b-gui-owl-q4-deploy-smoke.md`), but `gui_act()` hard-rejects any
   `model != "gui-owl-7b-bf16"` — the Q4 path is served via llama-swap, not
   the transformers loader in this body.
3. **It already has real EXP coverage.** `gui_act` is the subject of EXP-050
   (bf16, parked-on-fit) and EXP-050b (Q4). Re-benchmarking it in a
   light-pass text-only container is neither feasible nor additive.

**Honest framing:** `gui_act` = **needs-infra-not-in-this-branch** —
specifically the served gui-owl Q4 endpoint (llama-swap) with GPU-lease
coordination, or a bf16 fit that EXP-050 already showed is impossible on this
GPU. It stays in the portfolio on the strength of its existing EXP-050/050b
pre-reg + design intent; this cluster contributes a `browser` data point and a
documented gap for `gui_act`, which is itself a valid Phase B finding.

## Hypotheses

- **H1 (browser per-body signal, not a pass/fail gate at this N):** report
  pass@1 + bootstrap CI for `browser`. No fixed threshold — the point is to
  establish whether the shipped body + default policy actually grounds a
  natural-language goal to the correct typed action, vs failing at
  action-selection entirely (a stronger archive signal than "never
  benchmarked").
- **H2 (outlier detection):** if `browser` scores near-zero across all 5
  grounding items at light N — despite being the *only* action-emitting body
  with a fully dispatchable code path — that is a concrete archive candidate
  for Phase C, since the default policy/parse loop would be demonstrably
  non-functional.
- **H3 (gui_act gap is infra, not capability):** the reason `gui_act` yields
  no cell here is a documented VRAM/wiring constraint (EXP-050 parked), not a
  capability failure — so it is NOT an archive candidate on the strength of
  this EXP; its keep/archive call defers to EXP-050/050b.

## Results

Dispatched 2026-07-05 alongside 7 sibling clusters (`gui_act` intentionally
uncollected — see § Method). First pass: 15 cells, 7 `ReadTimeout` errors.
Re-dispatched alone to separate cross-cluster contention from a genuine
result; the re-run showed the identical error pattern (9/15 timeouts, same
3 of 5 question ids: `click_submit`, `click_login`, `type_search`), so
this is **not** cross-experiment contention — it is specific to those 3
prompts under the shipped default policy model
(`qwen3-4b-ft-toolcall-q4-latest`) and its tool-call timeout budget.

| body | pass@1 | 95% CI |
|---|---|---|
| browser | 0.00 | [0.00, 0.00] |

Per-question breakdown (both passes agree): 0/6 on `click_submit`,
`click_login`, `type_search` (both runs timed out on all 6 combined
seeds); 0/6 on `click_cart`, `click_agree` (both runs completed cleanly
but emitted the wrong typed action). So of the 5 grounding items, 2 give
a clean, confirmed capability signal (wrong action emitted against the
stub backend + real default policy) and 3 are **inconclusive** —
consistently timing out even in isolation points at the default model's
tool-call latency/timeout budget for those specific prompts, not
necessarily the body's planning logic. Phase C should re-run
`click_submit`/`click_login`/`type_search` with a longer per-call timeout
before treating `browser`'s 0.00 as a clean archive signal; the 2 clean
misses (`click_cart`, `click_agree`) do stand as real evidence that the
shipped default policy's action-selection needs work, independent of the
timeout question.

Status flip 2026-07-08: results recorded in F-043 (see findings index).
