---
doc_id: exp-084-dllm-draft-infill
title: 'EXP-084: dLLM as a draft/infill sub-engine — Dream-Coder-7B Q4 vs a same-size
  AR coder on code FIM (pass^k × tok/s × step-count Pareto), the Bitter-Lesson boundary
  test (plan EXP-D4)'
zone: lab
kind: exp
status: planned
owner: m
created: '2026-07-15'
last_updated: '2026-07-15'
last_verified: '2026-07-15'
tags:
- lab
- exp
- diffusion
- dllm
- language-diffusion
- fim
- infill
- code
- pareto
- pass-k
- adr-004
- adr-035
- l1-local
- dispatch-gated
- campaign-diffusion-2026-07-15
depends_on:
- kind: doc
  target: plan-diffusion-domain-expansion-2026-07-15
- kind: doc
  target: diffusion-domain-survey-2026-07-15-language-diffusion
- kind: doc
  target: adr-004-reliability-discipline
- kind: doc
  target: adr-008-result-trust-lifecycle
- kind: doc
  target: adr-009-scoreboard-objective
- kind: doc
  target: adr-035-open-source-cloud-driven-agents
- kind: code
  target: packages/lab-diffusion/src/lab/diffusion/dllm.py
- kind: code
  target: packages/lab-eval/src/lab/tasks/fim_infill.py
- kind: code
  target: scripts/exp084_dllm_infill.py
- kind: code
  target: conf/sweep/exp-084-dllm-infill.yaml
---

# EXP-084: dLLM as a draft/infill sub-engine — the Bitter-Lesson boundary test

Date created: 2026-07-15
Status: planned (DISPATCH-GATED — Phase 7 of `plan-diffusion-domain-expansion-2026-07-15`;
blocked on the LLaDA-8B-Instruct + Dream-Coder-7B Q4 GGUFs being downloaded and on a
CUDA-accelerated `llama-diffusion-cli` being available on box. Floats early per plan §8.9 —
it is GPU-light and shares llama.cpp with the existing LLM stack, not the diffusion venv.)
Pre-registered: this commit.

## Question

The survey's honest read (`language-diffusion` §3 + the "Bitter Lesson of dLLMs for Agentic
Workflows" preprint, arXiv 2601.12979) is that current diffusion LLMs sit at **parity** with
autoregressive models on raw quality, and that their sweet spot is **draft/infill
sub-engines** inside an AR agent loop — **not** top-level tool-callers. This EXP measures the
draft/infill half of that boundary on **local Q4 GGUF hardware** (the survey flags that
*nobody has measured LLaDA/Dream at Q4 on a 3080-Ti-class card* — confidence gap #1):

On the lab-authored `fim-infill-v1` code-infilling suite, does a **diffusion code model
(Dream-Coder-7B Q4)** beat a **same-size autoregressive coder (qwen2.5-coder:7b-instruct-q8_0,
already on box)** on fill-in-the-middle `pass^1` at **≤2× latency**, using the dLLM's native
bidirectional infilling? And where on the **step-count × latency Pareto** does the dLLM's
quality/speed dial (the knob AR lacks) land?

## Method

### Tier declaration (ADR-035 — REQUIRED)

| field | value |
|---|---|
| **primary_layer** | `local` (L1) |
| **rationale_for_not_L1** | n/a — primary_layer IS local. Every subject is an on-box GGUF: the dLLMs via `llama-diffusion-cli` (llama.cpp), the AR baseline via ollama. The entire question is 12 GB-card behaviour; Mercury/Gemini Diffusion are explicitly out of scope (plan §1.5, closed models). |
| **rationale_for_not_L2** | n/a — primary_layer is not `frontier`/`cloud`. No cloud arm. |

### Models (all local L1)

| model | layer | quant | infill path | license | role |
|---|---|---|---|---|---|
| Dream-Coder-7B | local | GGUF Q4 | `llama-diffusion-cli` native FIM (adapted from Qwen2.5) | Apache-2.0 | **subject / dLLM code draft** |
| LLaDA-8B-Instruct | local | GGUF Q4 | `llama-diffusion-cli` masked infill | MIT | secondary dLLM (general-purpose, reversal-curse pedigree) |
| qwen2.5-coder:7b-instruct-q8_0 | local | Q8_0 (ollama) | ollama `/api/generate` `suffix` FIM | Apache-2.0 | **AR baseline (pinned, already on box)** |

**dLLM decode surface IS swept** (unlike EXP-080, where it was frozen): the step count is the
diffusion-specific quality/speed dial (survey §1), so each dLLM runs at
**steps ∈ {32, 64, 128, 256}** at a fixed remasking algorithm (`LOW_CONFIDENCE`, LLaDA's +
the CLI's default) and block length 32. That step sweep IS the Pareto axis. The AR baseline
has no step knob (single config). FIM sentinel tokens per model are pinned in the driver
(`lab.diffusion.dllm` templates) and echoed into the trace — **flagged for empirical
confirmation once the GGUFs are on box** (the Qwen-family tokens are inherited but the exact
strings need a live check; a wrong sentinel silently degrades a dLLM lane and is the first
thing to verify on the smoke run).

### Suite / tasks

- Suite **`fim-infill-v1`** (`FIM_SUITE`, `lab.tasks.fim_infill`) — **103** deterministic,
  self-contained python code-infilling tasks, each masking a middle span (expression / return
  / condition / loop body / function body / statement) and graded **objectively**: 98 by an
  exec harness (reconstruct `prefix + fill + suffix`, run behavioural `assert`s,
  HumanEval-style) and 5 by exact-match on a canonical literal. Task ids are deterministic and
  content-stable (`{category}-{sha1(prefix\0hole\0suffix)[:8]}`), so the seed×task matrix is
  reproducible across machines.
- **No LLM judge anywhere.** Grading is a code-execution predicate (pass/fail), deterministic
  given the fill — no ADR-029/036/037/038 verifier-substitution is owed and there is no
  free-text `LLM-judged` channel.

### Metrics + scoring

| metric | definition | axis |
|---|---|---|
| `pass^1` | mean per-task correctness over resamples (ADR-004 reliability floor) | **quality (headline)** |
| `pass^k` (k=4,8) | unbiased C(c,k)/C(n,k) — P(all k resamples pass); reliability | quality (reliability) |
| `tok_per_s` | generation throughput (llama.cpp perf line / ollama eval_count) | latency |
| `latency_s` | wall-clock per fill | latency |
| `steps` | dLLM denoising step count (Pareto x-axis) | speed dial |

`pass^k` is the ADR-004 statistic (binary machine-checkable outcome → pass^k is the natural
form here, unlike EXP-080's perceptual continuous metrics). 95% **task-level percentile
bootstrap CI** (1000 resamples over tasks) on every `pass^k` per (model, config) arm.

### Matrix

- **~103 tasks × N=8 seed/temperature resamples** per (model, config) cell.
- Dream-Coder + LLaDA: 4 step-configs each → 8 dLLM arms; AR baseline: 1 arm. **9 arms** total
  ⇒ ~103 × 8 × 9 ≈ **7,400 cells** at the full sweep (a `--limit`/`--steps` subset is the smoke).
- Resamples use temperature 0.2 (greedy would collapse the 8 samples to one); seeds `{0..7}`
  shared across models so the noise draw is comparable.

### Reliability discipline (ADR-004)

- **N = 8 resamples** per (model, config, task) — the ADR-004 floor; the pre-registered
  `≥8 resamples per task`.
- `pass^k` (k=1,4,8) with 95% task-bootstrap CI per arm. Bare `pass^k` applies directly (the
  outcome is binary machine-checkable), so no written continuous-metric justification is owed
  (contrast EXP-080).

## Hypothesis

- **H1 — Dream-Coder-7B Q4 beats the AR coder on FIM `pass^1` (HEADLINE).** At its best
  step-config, Dream-Coder-7B `pass^1` mean exceeds qwen2.5-coder-7b `pass^1` mean with
  **non-overlapping 95% bootstrap CIs**.
  **H1 GATE:** `pass^1(dream-coder, best-steps)` CI-lower > `pass^1(qwen-coder)` CI-upper.
- **H2 — …at ≤2× latency.** Dream-Coder's `latency_s_mean` at that best step-config is
  **≤ 2×** the AR baseline's `latency_s_mean` (the survey's honest caveat is that vanilla
  dLLMs often *lag* AR wall-clock without KV-cache tricks — this gate tests whether Q4 GGUF on
  Ampere clears the 2× bar). **H2 GATE:** `latency(dream-coder, best-steps) ≤ 2 · latency(qwen)`.
- **H3 — the step-count Pareto is real.** `pass^k` increases monotonically (within CI) with
  steps for at least one dLLM, and there exists a knee step-config that is CI-indistinguishable
  from the 256-step quality at materially lower latency — i.e. the quality/speed dial AR lacks
  is genuinely exploitable on this card. **H3 GATE:** ∃ steps `s* < 256` with
  `pass^1(s*)` CI-overlapping `pass^1(256)` AND `latency(s*) < 0.7 · latency(256)`.
- **H4 — Bitter-Lesson boundary (directional, NOT gated here).** The *tool-calling* half of
  the boundary — that these same dLLMs **lose** to the AR baseline on tool-calling-shaped tasks
  — is asserted by the survey but is **not** measured by this FIM suite. It is called out as
  the paired follow-up (a `bfcl-`/tool-call suite arm), NOT scored in EXP-084; H4 here is a
  **pre-registered pointer**, not a tested hypothesis, so the FIM result cannot be
  over-claimed as the whole boundary.

4 hypotheses (3 gated + 1 pointer) — well under the >10 house threshold, no BH-FDR owed.

## Contamination posture

**REAL here** (unlike EXP-080, where it was N/A): `fim-infill-v1` is a **self-authored suite
written 2026-07-15** and never published, so leakage into any model's pretraining is **LOW by
construction** — the snippets did not exist on the internet before this commit. But the risk is
non-zero in a subtler sense: the snippets are *canonical textbook algorithms* (factorial, gcd,
fibonacci, list comprehensions), so the **solutions** — not the exact prompt strings — are
massively represented in every code model's training mix. A model can pass by reciting the
canonical body from the surrounding function name (e.g. `def factorial(n):`), which is
capability-relevant but confounds "infilling skill" with "name-completion memory".

**Declared mitigation option (paired perturbation, per the 2026-06-17 contamination
amendment):** a paired orig/perturbed run at **n≥100** — rename every function/variable to a
semantically-neutral token (`factorial`→`fn_a`, `n`→`x0`) and, where the harness allows,
perturb constants — then measure `|Δ pass^1|` between the original and renamed twins. A large
drop on the renamed twins would indicate name-completion memory rather than genuine
infilling. This paired suite is **pre-registered as the escalation path**: it is REQUIRED
before any finding this EXP grounds is scored **above importance 5**. For the primary run it is
an option (both dLLM and AR lanes are graded on the *same* snippets with the *same* grader, so
the cross-model comparison is contamination-comparable to first order regardless).

## Success / failure criteria

- **CONFIRMED (dLLM is a viable local FIM draft engine):** H1 ∧ H2 pass. Dream-Coder-7B Q4
  becomes the plan §6.6 code-infill draft engine on measured evidence; the finding files the
  Pareto table.
- **PARTIAL (quality wins, latency loses):** H1 passes, H2 fails (dLLM slower than 2×). The
  honest finding: parity/quality is there but the Q4-GGUF-on-Ampere latency is not competitive
  without Fast-dLLM-style KV-cache tricks (survey §3) — names the Fast-dLLM-at-Q4 follow-up
  (plan open-question 4) as the unblock.
- **NEGATIVE (AR wins or ties on FIM):** H1 fails. A genuinely useful negative result —
  the Bitter-Lesson read extends even to the infill sweet spot on this hardware; dLLMs are
  parked as a research curiosity, not a deployable sub-engine. Negative results are findings.
- **H3 fails:** the step dial buys no exploitable knee → the dLLM's one structural advantage
  over AR (tunable compute) does not survive Q4 on this card; named as a plan correction.

## Kill criteria

- **Weights absent / binary lacks diffusion support:** if the GGUFs are not downloaded or the
  on-box `llama-diffusion-cli` lacks the `--diffusion-steps` flag, the dLLM lanes are recorded
  as **skipped** (not crashed) and the run degrades to an AR-only baseline table — this is a
  designed graceful path, not a kill, but a full-skip run does NOT ground H1–H3.
- **FIM sentinel mismatch:** if the smoke shows the dLLM emitting the prompt tokens back or
  empty fills, the FIM template is wrong for that GGUF → fix the template (single point of
  change in `dllm.py`) before the full sweep; a silent-degradation lane is worse than a skip.
- **VRAM OOM / box-crash risk:** a 7–8B Q4 fits 12 GB with an LLM unloaded; any OOM or
  foreground-load box-killer → halt (the twice-seen box-killer, plan §7). Loads run detached +
  mem-capped.
- **Grader nondeterminism:** the driver's own unit test asserts every canonical fill passes its
  own grader — if that regresses, the eval floor is meaningless → halt and fix the suite first.

## GPU budget + queueing honesty

- Card-time estimate: dLLM denoising at 128 steps on a Q4 7-8B is the cost driver; ~7,400
  cells at mixed step counts is **hours of card-time**, but WALL-CLOCK is unbounded under
  contention. **Diffusion + dLLM are yielding tenants** (queued behind the image EXPs and the
  incumbent campaign, plan §4 GPU priority; the dLLMs are GPU-light but still queue). A
  `--limit 20 --steps 64,128` smoke is the first dispatch to confirm sentinels + latency
  before the full sweep.
- The dLLMs run through `llama-diffusion-cli` (its own process per generation → VRAM release
  provable); the AR baseline through the resident ollama server. Orphan `podman ps` check N/A
  (no container here — llama.cpp + ollama are host processes), but a `pueue kill` orphan-check
  on the CLI subprocess still applies.

## Trust lifecycle (ADR-008)

Runs enter at `raw`; eligible for `validity_passed` on clean completion + an analysis re-run
from the frozen `trace.jsonl`. There is a **battery discipline** here in spirit (the grader is
a deterministic code-execution predicate, re-runnable), but no cross-run diffusion battery
exists yet, so the trust ceiling is `validity_passed` — honest measured FIM baselines, not
`verified`-tier. A finding above importance 5 additionally requires the paired-perturbation
contamination run (above).

## Scoreboard contribution (ADR-009)

Up to 9 `local`-tier FIM rows (per model×config), keyed on
`(pass^1, pass^8, tok/s, latency_s, steps)` with 95% CIs, PENDING the run — the board's first
**language-diffusion** entries, labelled with the honest `validity_passed` ceiling. Does not
enter any verified-only view.

## Persistence + dispatch invariants

- Sweep runs under `lab.platform.exp_persistence.ExpRun` (incremental `trace.jsonl` per cell,
  atomic checkpoint, MLflow run) + `lab.platform.labjobs.Job` (progress bar) — both enforced by
  the dispatch-gate lints on `scripts/exp*.py`. Driver: `scripts/exp084_dllm_infill.py`.
- Dispatched via `lab-dispatch` under the torch-less `.venv` — **this EXP does NOT need
  `.venv-diffusion`** (no torch/diffusers; the dLLM path is a subprocess to a native binary,
  the AR path is an HTTP call). This is the one diffusion-campaign driver that runs on the
  standard dispatch path.
- **No agent tool surface** → ADR-039 containerization N/A (pure inference + a code-execution
  grader; the grader runs model output in a `subprocess` with a timeout — HumanEval-style
  containment-lite — not a model-driven tool surface).

## Dispatch dependencies (must clear before sweep dispatch)

1. Pre-reg committed + registered (`lab exp register`, slug `EXP-084`).
2. **GGUFs downloaded** to the discovery dir (`--gguf-dir`, default
   `settings.diffusion_hf_cache`): a LLaDA-8B-Instruct Q4 GGUF and a Dream-Coder-7B Q4 GGUF
   (exact HF repos in the Phase-7 report; ~11 GB combined per plan §3).
3. **`llama-diffusion-cli` with diffusion support present** — the on-box binary at
   `/data/apps/_vendor/llama.cpp/build/bin/llama-diffusion-cli` exists (2026-07-15 probe) but
   is a **Vulkan** build (CPU-only fallback here — "No devices found"); a **CUDA** build of the
   diffusion CLI is the load-bearing dependency for realistic latency (the CUDA tree ships only
   `llama-server` today). The driver's `--dry-run` reports lane readiness.
4. **FIM sentinel confirmation** on a `--limit 20` smoke before the full sweep.
5. AR baseline reachable: `qwen2.5-coder:7b-instruct-q8_0` pulled in ollama (already on box).

## Out of scope

- **Tool-calling** — the other half of the Bitter-Lesson boundary (H4 pointer) is a separate
  suite, not this FIM run.
- **Fast-dLLM KV-cache acceleration** — plan open-question 4; this EXP measures the *vanilla*
  llama.cpp diffusion sampler at Q4 first, to establish the un-accelerated baseline the
  Fast-dLLM follow-up improves on.
- **BD3-LM/MDLM from-scratch interp** — the mech-interp decoding-order angle (plan §1.5) is a
  separate research spike feeding lab-interp.
- **Any `verified`-tier promotion** — no diffusion battery exists.

## Reproduction

```bash
lab exp register docs/exp/EXP-084-dllm-draft-infill.md --slug EXP-084
# preflight (no GPU): report lane readiness + matrix size
.venv/bin/python scripts/exp084_dllm_infill.py --dry-run \
  --gguf-dir ~/.cache/huggingface-diffusion
# smoke (sentinel + latency check) then full sweep, via lab-dispatch (.venv):
~/scripts/lab-dispatch scripts/exp084_dllm_infill.py -- --limit 20 --steps 64,128
~/scripts/lab-dispatch scripts/exp084_dllm_infill.py
lab analyze report EXP-084
```

## Followups gated on this result

- H1 ∧ H2 pass → Dream-Coder wired as the plan §6.6 code-infill draft engine inside the AR
  coder loop; the paired-perturbation contamination run dispatched to lift the finding above
  importance 5.
- H2 fail (latency) → the Fast-dLLM-at-Q4 validation EXP (plan open-question 4) is the unblock.
- Any dLLM lane skipped for the whole run → the CUDA `llama-diffusion-cli` build + GGUF
  download become the concrete Phase-7 unblock items (reported, not silently absorbed).
