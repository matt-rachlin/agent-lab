---
doc_id: f-070-exp-084-ar-coder-beats-dllm-fim-infill
title: >-
  F-070: EXP-084 (local L1 code fill-in-the-middle, 103 FimTasks x 8 seeds =
  824 matched cells/lane) — an autoregressive 7B coder DECISIVELY beats the
  Dream-Coder-7B Q4 diffusion LM on infill. AR (qwen2.5-coder:7b-instruct-q8_0,
  Ollama FIM) pass^1 0.742 [0.692,0.774] vs Dream-Coder-7B-Q4 dLLM
  (llama-diffusion-cli) pass^1 0.367 [0.337,0.414] — ~2x gap, paired McNemar
  exact 2-sided p=2.83e-50 (387 AR-only vs 78 dLLM-only correct). The
  pre-registered H1 (dLLM competitive on infill) FAILS; H2 (<=2x latency) also
  fails (dLLM ~6.9x slower, 3.8 vs 0.55 s). SECONDARY: the dLLM is
  near-DETERMINISTIC across seeds (pass^8 0.350 ~ pass^1 0.367) so there is no
  best-of-N headroom to exploit. The pre-registered steps sweep {32,64,128,256}
  is DEGENERATE (byte-identical output for all 824 pairs; the decode converges
  <32 steps for these <=20-token fills) so EXP-084 makes NO steps-vs-quality
  claim. Numbers from summary-merged.json (4120 cells, complete).
zone: lab
kind: finding
status: active
owner: m
created: '2026-07-23'
last_updated: '2026-07-23'
last_verified: '2026-07-23'
trust_level: raw
importance: 7
confidence: high
experiment_slug: EXP-084
run_ids:
- exprun-b8e7746d6ba7
tags:
- lab
- finding
- diffusion
- dllm
- language-diffusion
- fim
- infill
- code
- pass-k
- mcnemar
- dream-coder-7b
- qwen2.5-coder
- ar-vs-dllm
- negative-result
- bitter-lesson
- steps-sweep-degenerate
- near-deterministic-decode
- l1-local
- adr-004
- adr-008
- adr-035
- campaign-diffusion-2026-07-15
- exp-084
depends_on:
- kind: doc
  target: exp-084-dllm-draft-infill
- kind: doc
  target: f-068-exp-080-local-t2i-zimage-dominates-flux-sana-draft-tier
- kind: doc
  target: f-069-exp-081-bon-beats-vlm-critique-refine-t2i
- kind: doc
  target: plan-diffusion-domain-expansion-2026-07-15
- kind: doc
  target: adr-004-reliability-discipline
- kind: doc
  target: adr-008-result-trust-lifecycle
- kind: doc
  target: adr-009-scoreboard-objective
- kind: doc
  target: adr-035-open-source-cloud-driven-agents
- kind: code
  target: scripts/exp084_dllm_infill.py
- kind: code
  target: packages/lab-diffusion/src/lab/diffusion/dllm.py
- kind: code
  target: packages/lab-eval/src/lab/tasks/fim_infill.py
- kind: code
  target: conf/sweep/exp-084-dllm-infill.yaml
- kind: artifact
  target: analysis/exp-084/summary-merged.json
---

# F-070: EXP-084 — an AR coder decisively beats the Dream-Coder-7B dLLM on code FIM

> Authoritative numbers throughout come from `analysis/exp-084/summary-merged.json`
> (the canonical re-merge over the full **4,120-cell** design — 824 cells/lane x 5
> lanes; `n_scored=4120, n_skipped=0`, no partial-resume trap here unlike F-067/F-068)
> and were independently re-verified from the frozen `analysis/exp-084/trace-b8e7746d6ba7.jsonl`
> (McNemar table + pass^k + byte-identical check recomputed from raw cells, not the
> driver's aggregator). Both agree.

Date: 2026-07-23
Source: EXP-084 (`docs/exp/EXP-084-dllm-draft-infill.md`), pre-registered at commit
(ADR-004: commit = pre-registration). Single ExpRun `b8e7746d6ba7`, completed
2026-07-23 (wall 12,880 s / 3.6 h), `persistence_degraded=false`. Driver
`scripts/exp084_dllm_infill.py` under `.venv` (torch-less; dLLM via
`llama-diffusion-cli` subprocess, AR via Ollama HTTP). git_sha
`af38eabc32b2c999cbe1af3fdb2e8325eb7b421e`.

## TL;DR — for local code-infill, use an AR coder; the diffusion LM is 2x worse AND deterministic

On the lab-authored `fim-infill-v1` suite (103 fill-in-the-middle tasks x 8 seeds =
**824 matched (task_slug, seed) cells per lane**), a same-size **autoregressive coder
decisively beats** the Dream-Coder-7B Q4 diffusion LM:

- **AR** (`qwen2.5-coder:7b-instruct-q8_0`, Ollama `suffix` FIM) **pass^1 = 0.742**
  [0.692, 0.774] vs **Dream-Coder-7B-Q4 dLLM** (`llama-diffusion-cli` native FIM)
  **pass^1 = 0.367** [0.337, 0.414] — a **~2x gap**, CIs fully separated.
- **Paired McNemar exact 2-sided p = 2.83e-50** over the 824 matched pairs: **387
  AR-only-correct** vs **78 dLLM-only-correct** (465 discordant), 224 both-correct +
  135 both-wrong (359 concordant). The advantage is overwhelmingly one-directional.
- The pre-registered headline hypothesis **H1 (a diffusion LM is competitive with AR
  on infill) FAILS decisively**; the direction is *reversed* (AR wins), not merely a
  tie. H2 (`<=2x latency`) also **fails** — the dLLM is ~6.9x slower.

**This is the Bitter-Lesson read extended to the infill sweet spot on local Q4
hardware.** The survey's honest claim was that dLLMs sit at parity with AR and that
draft/infill is their best shot; on this box, at this size and quant, they do not even
clear the infill bar. Negative results are findings.

## Headline numbers (full merged design: 4,120/4,120 scored, 0 skipped)

From `analysis/exp-084/summary-merged.json`; `pass^k` points carry 95% task-level
percentile-bootstrap CIs (1000 resamples over tasks). The **four dLLM step-configs are
BYTE-IDENTICAL** (see §Secondary) so they collapse to a single dLLM lane (n=824);
representative row shown.

| lane | pass^1 (95% CI) | pass^4 | pass^8 | latency_s mean | tok/s | n cells |
|---|---|---|---|---|---|---|
| **AR — qwen2.5-coder:7b-instruct-q8_0 (Ollama FIM)** | **0.742 [0.692, 0.774]** | 0.596 [0.526, 0.622] | 0.524 [0.456, 0.573] | **0.554** | 94.97 | 824 |
| **dLLM — dream-coder-7b-q4 (llama-diffusion-cli), any steps** | **0.367 [0.337, 0.414]** | 0.359 [0.330, 0.403] | 0.350 [0.320, 0.388] | 3.53–3.86 | ~19.5 | 824/config |

Per step-config latency (means, s): steps32 **3.526** < steps256 3.765 < steps128 3.857
~ steps64 3.858. AR at **0.554 s** is **~6.4–6.9x faster** in wall-clock and ~4.9x
faster in tok/s. Fills are short: dLLM `tokens_out` max 20, median 13, min 1
(`max_length=32` cap rarely binds).

### Paired McNemar contingency (n=824 matched pairs), recomputed from the raw trace

|  | dLLM correct | dLLM wrong | row total |
|---|---|---|---|
| **AR correct** | 224 | **387** | 611 |
| **AR wrong** | **78** | 135 | 213 |
| **col total** | 302 | 522 | 824 |

Discordant 465 (387 vs 78); exact 2-sided McNemar p = **2.828e-50**. AR is the
correct-only lane on 387 tasks, the dLLM on only 78 — a 5.0x asymmetry.

## Hypotheses & verdicts (pre-registered)

| H | Gate | Result | Verdict |
|---|---|---|---|
| **H1 — Dream-Coder beats AR on FIM pass^1 (HEADLINE)** | `pass^1(dream,best-steps)` CI-lo > `pass^1(qwen)` CI-hi | dLLM CI-hi 0.414 << AR CI-lo 0.692; direction reversed | **FAILS DECISIVELY** — AR wins ~2x, McNemar p=2.83e-50. |
| **H2 — …at <=2x latency** | `latency(dream) <= 2 * latency(qwen)` | 3.53–3.86 s vs 0.554 s = **6.4–6.9x** | **FAILS** — dLLM ~6.9x slower, nowhere near the 2x bar. |
| **H3 — step-count Pareto is real** | ∃ `s* < 256`, `pass^1(s*)` CI-overlaps `pass^1(256)` AND `latency(s*) < 0.7*latency(256)` | all 4 step-configs byte-identical output; latency flat (~3.5–3.9 s) | **UNTESTABLE / DEGENERATE** — the swept range is entirely on a plateau (§Secondary); no exploitable knee exists to find. |
| **H4 — Bitter-Lesson tool-calling half** | (pointer, not gated) | not measured by a FIM suite | **NOT TESTED** — pre-registered pointer only; do not over-claim the whole boundary from FIM. |

Net: the pre-reg's **NEGATIVE branch fires** — "AR wins or ties on FIM" — the Bitter-Lesson
read extends even to the infill sweet spot on this hardware. Dream-Coder-7B Q4 is **not**
adopted as the plan §6.6 code-infill draft engine.

## Secondary 1 — the dLLM is near-DETERMINISTIC across seeds (a real deployability property)

The dLLM's low-confidence-remasking decode converges to essentially the same output
regardless of seed: **dLLM pass^8 (0.350) ~ pass^1 (0.367)** — the pass^k curve is
almost flat, so there is **no sampling diversity to exploit**. You cannot best-of-N your
way out of its failures. AR, by contrast, is genuinely stochastic (pass^k declines
0.742 -> 0.596 -> 0.524 as k rises 1->4->8, the usual reliability tax) yet stays
**higher than the dLLM at every k**. So the diffusion LM offers **neither higher
accuracy nor sampling headroom** here — it loses on the mean and has no tail to mine.
This is a deployability property, not a curiosity: an AR coder gives you both a better
point estimate and a knob (temperature/best-of-N) the dLLM decode does not.

## Secondary 2 — the diffusion-steps sweep is DEGENERATE / uninformative (reported honestly)

The pre-registered steps sweep (`steps ∈ {32,64,128,256}`, the intended Pareto axis)
produced **no discriminating signal**:

- For **all 824** (task, seed) pairs the four step-configs produce **byte-identical
  output** (`fill_preview` + `raw_preview` identical: 824/824) and **identical
  correctness** (824/824). Wall-clock is flat (means 3.53–3.86 s); 0/20 of the longest
  fills show >2x wall scaling steps32->steps256.
- **The `--diffusion-steps` flag IS honored** — this is *not* a dropped-param bug.
  `LlamaDiffusionCli.build_argv` (`packages/lab-diffusion/src/lab/diffusion/dllm.py:398`)
  passes `--diffusion-steps str(params.steps)`, and steps32 runs marginally faster
  (3.526 s mean) than steps64/128/256 (3.77–3.86 s), proving the parameter has a
  measurable effect on compute.
- **Root cause:** Dream-Coder's decode **converges within 32 steps** for these
  `<=20`-token fills (max `tokens_out`=20, median 13), so the swept range 32->256 sits
  entirely on a **plateau**. The extra denoising steps refine nothing once the short
  span is resolved.
- **Therefore EXP-084 makes NO steps-vs-quality claim.** The 4 configs collapse to one
  dLLM lane (n=824). This is a **mis-scoped sweep range**, honestly reported. To
  characterize steps-vs-quality you must sweep **below 32** (e.g. 4/8/16) or lengthen
  generations so the step cap binds — the decisive followup below.

### Dropped lane — llada-8b-instruct-q4 (capability gap, not a result)

The pre-registered secondary dLLM lane `llada-8b-instruct-q4` is **unloadable** on box:
the GGUF declares arch `"diffuse"`, `llama_model_load` returns rc=1 (~50 historical skip
cells). This is a runtime/packaging capability gap, not a measured negative — reported,
not silently absorbed.

## Tier (ADR-035) — `tier=local` (L1)

Both lanes run **on-box**: the dLLM via `llama-diffusion-cli` (llama.cpp GGUF Q4), the
AR baseline via the resident Ollama server (`qwen2.5-coder:7b-instruct-q8_0`). The
entire question is 12 GB-card behaviour; there is no cloud arm. This finding grounds
**L1 local** deployability only — "for local code-infill on this box, use an AR coder,
not a diffusion LM." It makes no cloud/frontier claim.

## Contamination check

`contamination_check: not-required`. EXP-084 **trains no model** — it measures the
infill capability of two pretrained models — so the 2026-06-17 FT contamination
amendment (which binds **FT** EXPs) does not apply; there is no train/eval overlap
surface introduced by this EXP.

The pre-reg does flag a subtler, non-FT confound: `fim-infill-v1` snippets are canonical
textbook algorithms (factorial, gcd, fibonacci), so a model can pass by **name-completion
memory** rather than genuine infilling. That confound is real but **the headline of this
finding is contamination-invariant by construction**: it is a *within-suite paired
AR-vs-dLLM delta* — both lanes see the **identical** (task_slug, seed) matrix and the
**identical** deterministic exec grader. Memorization of a canonical body would inflate
*both* lanes' absolute pass rates roughly equally, so the **relative** delta (AR ~2x
dLLM; McNemar p=2.83e-50; 387 vs 78 discordant) is robust to it. The pre-registered
paired-perturbation run (rename `factorial->fn_a`, `n->x0`, n>=100) remains the named
escalation path **before any ABSOLUTE infill-capability claim** is made from either
lane's raw pass rate — but it is not owed for the relative comparison this finding
grounds. Importance 7 rests on the paired delta, not on an absolute capability number.

## Trust (ADR-008) — `raw`

Enters at **`raw`**, not `validity_passed`, on the merits:

- **Reproducible-in-principle, not yet independently re-derived from a clean room.**
  The McNemar table, pass^k, and the byte-identical check in this finding were
  recomputed here directly from the frozen `trace-b8e7746d6ba7.jsonl` (not via the
  driver's aggregator) and match `summary-merged.json` exactly — a strong validity
  signal. But there is no independent from-raw re-derivation of the bootstrap CIs
  outside the driver's code path yet (the same `raw -> validity_passed` blocker F-069
  carries).
- The paired evidence (McNemar p=2.83e-50, n=824; pass^k with separated CIs) **would
  qualify this for `validity_passed`** on the next promotion pass — a deterministic,
  re-runnable code-execution grader with no LLM judge anywhere. Held at `raw` pending
  that clean-room re-derivation; the pre-reg trust ceiling is `validity_passed` anyway
  (no cross-run diffusion battery exists -> never `verified`).

**Blocker to `validity_passed`:** an independent from-scratch re-derivation of the
pass^k CIs + the McNemar exact p directly from `analysis/exp-084/trace-b8e7746d6ba7.jsonl`
(deduped by (model, config, task_slug, seed), scoped to the 8-seed design), NOT importing
the driver's aggregator — the F-067 precedent.

## Scoreboard (ADR-009)

Up to 2 `local`-tier FIM rows (AR + the collapsed dLLM lane) keyed on
`(pass^1, pass^8, tok/s, latency_s)` with 95% CIs — the board's first
**language-diffusion** entries, at the honest `raw` label. **No MLflow run exists** to
auto-populate them (see §Source artifacts); entry is manual/deferred. Does not enter any
verified-only view.

## Limitations

1. **`raw` trust** — verified against the frozen trace but not independently re-derived
   in a clean room yet (§Trust).
2. **No MLflow run** — the MLflow experiment `EXP-084` was auto-created (id 200) but the
   run-open failed silently, so 0 runs are logged; evidence is the on-disk ExpRun
   artifacts (frozen `trace-b8e7746d6ba7.jsonl`, `checkpoint-b8e7746d6ba7.json`) + the
   merged summary + commit sha. Per ADR-008 the validity bar is analysis reproducibility,
   not scoreboard presence.
3. **Steps sweep degenerate** — the swept range {32,64,128,256} is entirely on a plateau
   for these short fills; EXP-084 makes NO steps-vs-quality claim (§Secondary 2).
4. **Short fills only** (`tokens_out` max 20, median 13) — the FIM suite masks short
   spans; a long-generation regime where the step cap binds is untested and could move
   the dLLM (up or down).
5. **One dLLM, one quant, one card** — Dream-Coder-7B **Q4** GGUF via the *vanilla*
   llama.cpp diffusion sampler (no Fast-dLLM KV-cache). A different model / quant /
   accelerated sampler is untested; the llada-8b lane never loaded (§dropped lane).
6. **Name-completion confound un-perturbed** — the absolute pass rates may be inflated by
   canonical-body memory (the relative delta is invariant; §Contamination). The
   paired-perturbation run is the named followup for any absolute claim.
7. **AR quant advantage** — the AR baseline is Q8_0, the dLLM Q4. This is a deliberate
   deployable-baseline choice (Q8 qwen-coder is already on box), not a matched-quant
   ablation; a Q4 AR arm would sharpen the like-for-like read.

## Recommendations

1. **For local code fill-in-the-middle on this box, use the AR coder**
   (`qwen2.5-coder:7b-instruct-q8_0` via Ollama FIM) — ~2x higher pass^1, ~6.9x faster,
   and it gives you a best-of-N knob the dLLM lacks. **Do not deploy Dream-Coder-7B Q4
   as the plan §6.6 code-infill draft engine.**
2. **Do not best-of-N the dLLM** — its decode is near-deterministic across seeds
   (pass^8 ~ pass^1), so resampling buys essentially nothing (§Secondary 1).
3. **Re-run the steps sweep with a corrected range** (steps 4/8/16/32) and/or long-fill
   tasks so the step cap binds — the current {32..256} range is uninformative. This is
   the decisive followup for any dLLM steps-vs-quality claim.
4. **Fix the llada-8b-q4 `"diffuse"`-arch load** (or drop the lane) — a capability/
   packaging gap, not a result.
5. **Promote to `validity_passed`** via an independent from-raw re-derivation of the
   pass^k CIs + McNemar p (§Trust blocker).
6. Flip EXP-084 doc status `planned -> done` and register the run in the DB experiments
   table.

## Followups (named, none committed)

1. **Corrected-range steps sweep** (steps 4/8/16/32) or long-generation FIM tasks — the
   decisive test of whether the dLLM's tunable-compute advantage survives once the step
   cap binds.
2. **Paired-perturbation contamination run** (rename identifiers, n>=100) — required
   before any *absolute* infill-capability claim from either lane.
3. **Independent from-raw re-derivation** of pass^k CIs + McNemar p -> `raw ->
   validity_passed`.
4. **H4 tool-calling arm** (a bfcl-/tool-call suite) — the *other* half of the
   Bitter-Lesson boundary, asserted by the survey but not measured here.
5. **Fast-dLLM-at-Q4** accelerated sampler — the only path that could close the ~6.9x
   latency gap; even if it did, H1 (accuracy) still fails, so this is secondary.

## Source artifacts

- EXP: `docs/exp/EXP-084-dllm-draft-infill.md` (pre-reg = commit).
- Driver: `scripts/exp084_dllm_infill.py` (`.venv`, dispatched via `lab-dispatch`;
  dLLM = `llama-diffusion-cli` subprocess, AR = Ollama HTTP). git_sha
  `af38eabc32b2c999cbe1af3fdb2e8325eb7b421e`.
- dLLM CLI arg builder: `LlamaDiffusionCli.build_argv`,
  `packages/lab-diffusion/src/lab/diffusion/dllm.py:398` (`--diffusion-steps` pass-through
  verified).
- Suite: `fim-infill-v1` (`FIM_SUITE`, `lab.tasks.fim_infill`) — 103 deterministic python
  FIM tasks, graded by a deterministic exec predicate (98 exec-harness + 5 exact-match).
  **No LLM judge anywhere.**
- Config: `conf/sweep/exp-084-dllm-infill.yaml`.
- ExpRun run-of-record: **`b8e7746d6ba7`** (`analysis/exp-084/trace-b8e7746d6ba7.jsonl`,
  4,122 lines incl. run_start/run_end; `checkpoint-b8e7746d6ba7.json`). run_end
  `persistence_degraded=false`, wall 12,880 s.
- **Authoritative numbers: `analysis/exp-084/summary-merged.json`** (canonical re-merge,
  `n_scored=4120, n_skipped=0` — complete, no partial-resume trap). The three smoke traces
  (`trace-0245bf94fa0d/0661bfa6e98c/42309e77deee.jsonl`, 52 lines each) are pre-full-run
  and superseded.
- **MLflow: NONE** — experiment `EXP-084` auto-created (id 200) but 0 runs logged
  (run-open failed silently despite `persistence_degraded=false`, which refers only to
  on-disk trace/checkpoint persistence). Evidence is the frozen ExpRun trace + merged
  summary + commit sha, per the F-068 precedent.
- Cross-links: sibling diffusion negative/baseline findings **F-068**
  (`docs/findings/F-068-exp-080-local-t2i-zimage-dominates-flux-sana-draft-tier.md`) and
  **F-069** (`docs/findings/F-069-exp-081-bon-beats-vlm-critique-refine-t2i.md`);
  diffusion campaign plan `plan-diffusion-domain-expansion-2026-07-15`;
  `docs/adr/ADR-004-*` (N>=8 floor), `ADR-008-*` (trust ladder), `ADR-035-*` (tier=local).
</content>
</invoke>
