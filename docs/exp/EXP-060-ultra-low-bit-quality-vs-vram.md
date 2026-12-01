---
doc_id: exp-060-ultra-low-bit-quality-vs-vram
title: 'EXP-060: Ultra-low-bit quality-vs-VRAM curve on miniF2F-paired — does native 1.58-bit BitNet (2B) beat post-training IQ1_S quantization of an 8B at iso-VRAM, and how does scale (70B IQ1_S) bend the curve?'
zone: lab
kind: exp
status: planned
owner: m
created: '2026-06-25'
last_updated: '2026-06-25'
last_verified: '2026-06-25'
tags:
- lab
- exp
- quantization
- bitnet
- 1-bit
- iq1
- theorem-proving
- adr-004
- adr-008
- adr-009
- adr-029
- adr-039
- adr-049
- pre-registered
- dispatch-gated
- contamination-checked
depends_on:
- kind: doc
  target: adr-004-reliability-discipline
- kind: doc
  target: adr-008-result-trust-lifecycle
- kind: doc
  target: adr-009-scoreboard-objective
- kind: doc
  target: adr-029-lean-4-integration
- kind: doc
  target: adr-039-agent-containerization-invariant
- kind: doc
  target: adr-049-harness-design-discipline
- kind: doc
  target: f-038-exp-046-l1-theorem-prover-ceiling
- kind: doc
  target: exp-046c-l1-contamination-probe
- kind: code
  target: scripts/exp046c_contam_probe.py
- kind: code
  target: conf/agents/with-lean.yaml
- kind: code
  target: analysis/exp-046/probe-corpus.jsonl
- kind: code
  target: conf/serving/litellm-config.yaml
---
> **AUDIT NOTE (2026-07-13, ML-4).** This quant quality-vs-VRAM study has NOT run — no analysis dir, no finding. The lab's Q4-over-Q5/Q6 choice is therefore ASSUMED, not measured (except the FT model's Q4 arm, eval'd at N=8 in F-022/023/024). Do not treat the quant ladder as validated until this runs.


Pre-registered: this commit.

## Background

F-038 cleared deepseek-r1-7b + lean_check at pass^k = 0.5725 on
miniF2F-valid (n=400 rows after the EXP-046c row-level rework),
contamination-checked PASS (|Δ|=0.0000, CI=[0.0000, 0.0200]). That
baseline runs at ~5 GB VRAM (Q4_K_M). The natural follow-up is:
**how cheap can the lab go on inference cost (VRAM and tokens-per-
second) without losing the math-correctness capability?**

Microsoft's BitNet b1.58 line is the most aggressive published answer:
ternary {-1, 0, 1} weights at native 1.58 bits per parameter, trained
from scratch. The flagship `microsoft/bitnet-b1.58-2B-4T` ships at
~1.2 GB GGUF for ~2B parameters — five-plus times smaller than F-038's
baseline. The inference framework `bitnet.cpp` (Microsoft) reports
6.17× faster CPU inference vs llama.cpp on x86.

The competing path is **post-training extreme quantization**: take a
normal-precision model and squash it via llama.cpp's IQ1_S / IQ1_M
schemes (~1.5 bits per weight average). No QAT, no retraining; just
post-training quant. Works on any base model — including the cloud
tier the lab uses (Llama-3.3-70B, gpt-oss-120b).

The two paths answer different questions and have not been compared
side-by-side on a kernel-verified eval surface that the lab trusts.
This EXP runs that comparison on the EXP-046c paired corpus.

If native 1.58-bit (BitNet-2B) beats post-training 1.58-bit (Llama-3.1-8B
IQ1) at iso-VRAM, the lab gets a strong reason to chase BitNet weights
as a deployable target. If it doesn't, the lab knows the post-training
quant path is the right place to invest. Either way, the S3 (Llama-3.3-70B
IQ1) point tells us whether parameter scale can recover what extreme
post-training quant loses.

## Question

**Primary (H1, iso-VRAM at ~2 GB).** Does the natively-trained
1.58-bit BitNet-2B (`microsoft/bitnet-b1.58-2B-4T`) match or beat a
post-training 1.58-bit quant of Llama-3.1-8B on the miniF2F-paired
pass^k metric, with CI_lower(Δ) > 0 at B=5000 paired bootstrap?

**Secondary (H2, scale).** Does a post-training 1.58-bit quant of
Llama-3.3-70B clear F-038's pass^k floor of 0.55 (the deployable
threshold the lab uses today)?

**Observational (H3-H5).** Quality-vs-VRAM curve across all four
systems; inference speed under each engine; whether ultra-low-bit
quants show more paraphrase sensitivity than the Q4 baseline (a
deployability caveat).

## Setup

### Held fixed (mirrors F-038 + EXP-046c)

* **Eval suite**: `minif2f-valid-v0.1` (244 base tasks) via the
  EXP-046 paired corpus (`analysis/exp-046/probe-corpus.jsonl`).
* **Lean verifier**: `lean_check` body call, 30s per-cell timeout,
  same `with-lean.yaml` container spec EXP-046c + EXP-059 used.
* **Mathlib retrieval**: same smoke retrieval context EXP-046c used
  (assembled against formal_statement, identical across arms).
* **Contamination check**: NOT re-run. EXP-046c just cleared the
  miniF2F-valid surface at n=400 with |Δ|=0.0000. The paraphrase
  arm is included for H5 (per-system paraphrase sensitivity) but
  the suite-level contamination question is already answered.
* **Trust ladder**: ADR-008. Any positive finding from this EXP
  promotes at most to `validity_passed`; `verified` requires
  cross-eval replication on a second suite (followup, gated on H2
  PASS).

### Tier declaration (ADR-049 — REQUIRED)

* **Each system tier**: **H1** (single-call inference per cell).
* **Harness shape**: 4-way model-swap comparison at fixed eval; this
  is a Comparison Harness in ADR-049 §C terms — adds the obligation
  that the comparison axis (VRAM footprint) be measured per-system
  in addition to the headline pass^k metric.

### Systems

| label | model + recipe | VRAM (target) | engine | source |
|---|---|---|---|---|
| **S1** | `microsoft/bitnet-b1.58-2B-4T-gguf` (native 1.58-bit) | ~1.2 GB GPU | `bitnet.cpp` (or llama.cpp fallback) | HF pull |
| **S2** | `meta-llama/Llama-3.1-8B-Instruct` quantized to **IQ1_S** | ~2 GB GPU | llama.cpp | local llama.cpp `quantize` step |
| **S3** | `meta-llama/Llama-3.3-70B-Instruct` at **IQ1_S** | ~19 GB CPU | llama.cpp (CPU only on 12GB GPU box) | pre-baked HF quant (e.g. bartowski/Llama-3.3-70B-Instruct-IQ1_S) |
| **S4** | `deepseek-r1:7b` at Q4_K_M — **F-038 baseline** | ~5 GB GPU | Ollama (existing) | reuse F-038 trace (no re-run) |

S1 vs S2 is the iso-VRAM headline. S3 vs S4 is the "does scale recover
extreme quant loss" axis. S4 ships as zero-cost reference because the
EXP-046c trace already has 9600 deepseek-r1-7b cells on this corpus.

### Matrix

* **Rows**: n = 40 paired corpus rows, sub-sampled deterministically
  from `analysis/exp-046/probe-corpus.jsonl` with seed=`20260625`,
  10 per stratum × 4 strata (`algebra`, `competition`, `induction`,
  `numbertheory`). The 5th stratum (`other`) is excluded for parity
  with the EXP-059 pattern.
* **Floor**: n = 40 is below the 100-row contamination-amendment
  floor by design — the contamination check is NOT this EXP's
  question. The 2026-06-17 amendment's floor applies to FT-eval
  shape claims; this EXP is a quantization comparison on a suite
  that has already cleared the amendment via EXP-046c.
* **Seeds**: N=4 per row per arm per system (lifted from EXP-059's
  sensitivity-aware recut; pass^4 is informative without the
  diminishing-returns cost of pass^8).
* **Arms**: `orig`, `paraphrase_informal` (skip `variable_rename`;
  not the test of interest here).
* **Cells**: 40 rows × 2 arms × 4 systems × 4 seeds = **1280 cells**
  — but S4's 320 cells are reused from F-038's existing trace, so
  the new-cell budget is **960 cells**.
* **Bootstrap**: B=5000 paired-by-row_id (the EXP-046c row-level
  convention).

### Estimated cost

| system | cells | wall/cell | cells wall | engine note |
|---|---|---|---|---|
| S1 (BitNet-2B GPU) | 320 | ~5-10 s | ~30-50 min | small GPU model + Lean |
| S2 (8B IQ1 GPU) | 320 | ~10-20 s | ~1-2 h | small GPU model + Lean |
| S3 (70B IQ1 CPU) | 320 | **~3-8 min** | **~16-43 h** ← bottleneck | CPU only on 12GB GPU box |
| S4 (reuse) | 320 | 0 | 0 | EXP-046c trace |

Total new-cell wall: **~18-46 hours**, 2-4 12h-container relays.
S3 is the dominant cost. If S3's per-cell wall exceeds 10 min in
smoke (300 tokens/min CPU on Llama-3.3-70B IQ1_S is borderline),
consider downgrading to S3' = `Qwen3-30B-A3B-MoE` at IQ1 — same
"big model squashed" intent at ~3× faster inference.

### Container architecture (ADR-039)

* **Container spec**: `conf/agents/with-lean.yaml` (existing).
* **Inference routing**: S1, S2, S3 served on the host (outside the
  container) by their respective inference engines:
  * S1: `bitnet.cpp` binary running an OpenAI-compatible server.
  * S2, S3: `llama.cpp` server (`llama-server` binary).
  All three exposed through `lab-litellm` aliases. The agent
  container calls them via `lab_completion` exactly as for any
  litellm-aliased model — no in-container inference code, no
  ADR-039 amendment needed.
* **New litellm aliases** required (added before dispatch):
  * `bitnet-1.58-2b` → `openai/bitnet-1.58-2b-4t` via the bitnet.cpp
    server endpoint.
  * `llama3.1-8b-iq1` → `openai/llama-3.1-8b-instruct-IQ1_S` via
    the llama-server endpoint.
  * `llama3.3-70b-iq1` → `openai/Llama-3.3-70B-Instruct-IQ1_S` via
    the llama-server endpoint.
  * S4 already aliased (`deepseek-r1-7b`).

## Hypotheses

### H1 (PRIMARY — iso-VRAM)

**Claim.** On the `orig` arm, paired by row_id,

    pass^k(S1: BitNet-2B native 1.58-bit)
      - pass^k(S2: Llama-3.1-8B post-training IQ1_S)
      > 0,
    CI_lower(Δ) > 0 at B=5000 paired bootstrap.

Sign is the gate, not magnitude (the question is "does native 1.58-bit
pre-training beat post-training at iso-VRAM", and any positive lift
counts; a 5 pp answer is informative).

* **PASS**: Δ > 0 AND CI_lower(Δ) > 0. Native 1.58-bit pre-training
  earns a deployable-investment recommendation. ADR-009 scoreboard
  gains a "1-bit-pretraining" row for the math_correctness tier.
* **FAIL**: Δ ≤ 0 OR CI_lower ≤ 0. Post-training IQ1 of a 4×-bigger
  model is at least as good as native 1.58-bit. Lab focuses on the
  IQ1 path going forward.
* **INCONCLUSIVE**: Δ > 0 but CI_lower ≤ 0 (positive point estimate,
  CI brackets 0). n insufficient; re-dispatch at n=80 OR accept the
  marginal verdict.

### H2 (GATE — does scale recover post-training quant loss)

**Claim.** S3 (Llama-3.3-70B IQ1_S) clears F-038's pass^k floor:

    pass^k(S3) > 0.55  AND  CI_lower(pass^k(S3)) > 0.50

where 0.55 is F-038's measured pass^k and 0.50 is the deployable
floor per ADR-009 math_correctness alt-path's CI lower bound.

* **PASS**: a 70B at extreme post-training quant is still deployable
  for math. This is a strong signal for the IQ1 path on bigger
  models (e.g. could we ship gpt-oss-120b IQ1 on this hardware?).
* **FAIL**: post-training IQ1 quant breaks the math capability even
  at 70B. Caps the IQ1 path at this scale; native pre-training (or
  higher-bit quant like Q4) is needed for math-deployable.

### H3 (OBSERVATIONAL — quality-vs-VRAM curve)

Plot pass^k vs VRAM (GB) across the 4 systems on the orig arm.
Report monotonicity (does more VRAM always buy more quality?) and
the slope. If S1 (cheap native) plots above the line connecting
S2 and S3, that's the visual case for native 1-bit pre-training.

### H4 (OBSERVATIONAL — inference speed)

Per-cell mean elapsed_ms by system. Specifically:

* `tok/sec(S1) / tok/sec(S2)` at iso-VRAM — bitnet.cpp's headline
  6.17× CPU speedup claim, validated or refuted on this box's
  hardware.
* `tok/sec(S3)` — does 70B CPU IQ1 actually finish in reasonable
  per-cell time, or is it cost-of-shipping prohibitive?

### H5 (OBSERVATIONAL — paraphrase sensitivity at low bit)

The per-system paraphrase sensitivity:

    paraphrase_drop(sys) = pass^k(sys, orig) - pass^k(sys, paraphrase)

For each system, report this drop. Hypothesis: low-bit quants show
LARGER paraphrase_drop than the Q4 baseline (the model is "less
robust" because the quantization has compressed surface-form
sensitivity). If paraphrase_drop(S2 or S3) > paraphrase_drop(S4) +
0.05, that's a deployability caveat for low-bit quants (they may
overfit to the specific phrasing of the training distribution).

EXP-046c established that S4 has paraphrase_drop ≈ 0.0 at n=400.
So H5 is asking whether low-bit quants give up that contamination
robustness.

## Verdict matrix

| H1 | H2 | Outcome |
|---|---|---|
| PASS | PASS | **Both paths work.** Native 1.58-bit is the small-model deployable; post-training IQ1 70B is the big-model deployable. Lab invests in both. |
| PASS | FAIL | Native 1.58-bit wins at small scale; post-training IQ1 doesn't scale up. Lab chases BitNet weights for math-deployable. |
| FAIL | PASS | Post-training IQ1 is the right path at any scale. Lab doesn't chase BitNet pretrains; instead invests in better IQ1 pipelines. |
| FAIL | FAIL | Neither path clears at extreme quant. Lab keeps Q4 as the floor for math-deployable; revisits when newer 1-bit techniques publish. |

## Kill criteria

* If S3's smoke (4 cells) exceeds 15 min/cell wall, halt and amend
  the pre-reg to substitute S3' = `Qwen3-30B-A3B-MoE` IQ1 — same
  "big-model-post-training-quant" question at ~3× faster inference.
* If S1's bitnet.cpp inference produces malformed proofs >50% of
  the time on smoke (proof block extraction fails), halt and
  investigate — the model may need a different prompt template
  than F-038's `theorem_prover` body uses.
* The EXP-059 fast-bail guard (>50 cells share the same error
  prefix → halt) is lifted into this runner from day one.

## Confounders to control

* **Different inference engines.** S1 (bitnet.cpp), S2/S3 (llama.cpp
  server), S4 (Ollama). Differences in sampling, KV cache, BOS
  handling could confound the per-system pass^k. Mitigation: fix
  temperature=0.6 + max_tokens=4096 + standard chat template across
  all four; verify the engines' OpenAI-compatible servers honor
  these consistently in a one-off "echo back the seed" smoke.
* **CPU vs GPU inference path.** S3 runs CPU, S1/S2/S4 run GPU. CPU
  inference has different numerical determinism behavior. We don't
  control for this — the comparison is "what each system actually
  delivers in deployment shape" not "what each model produces at
  fixed kernel". Document as a known confound, not a fixable one.
* **HF1.58 vs Microsoft BitNet checkpoints.** Several community
  BitNet checkpoints exist (`1bitLLM/bitnet_b1_58-large`, etc.).
  We pin Microsoft's `bitnet-b1.58-2B-4T` because it is the largest
  *official* native release. The community variants are
  underspecified; pinning to MS keeps the comparison defensible.
* **Llama-3.3-70B IQ1_S quantization parameters.** Different
  imatrix sources produce different IQ1 quants. We pin to
  `bartowski/Llama-3.3-70B-Instruct-GGUF` (`IQ1_S` variant)
  if available; else quantize ourselves with the standard imatrix
  from the bartowski repo.

## Reproduction

```bash
# 1. Pre-flight: pull weights + build engines.
huggingface-cli download microsoft/bitnet-b1.58-2B-4T-gguf \
    --local-dir /data/lab/models/bitnet-b1.58-2B-4T
huggingface-cli download bartowski/Llama-3.3-70B-Instruct-GGUF \
    --include "*IQ1_S*" \
    --local-dir /data/lab/models/llama-3.3-70b-iq1
# bitnet.cpp: clone + build per https://github.com/microsoft/BitNet
git clone https://github.com/microsoft/BitNet ~/code/external/bitnet.cpp
cd ~/code/external/bitnet.cpp && cmake -B build && cmake --build build

# 2. Start inference servers (host, outside the container).
~/code/external/bitnet.cpp/build/llama-server \
    -m /data/lab/models/bitnet-b1.58-2B-4T/ggml-model-i2_s.gguf \
    --port 9100 &
llama-server -m /data/lab/models/llama-3.3-70b-iq1/Llama-3.3-70B-Instruct-IQ1_S.gguf \
    --port 9101 --threads 16 &
# llama3.1-8b-iq1 server similar.

# 3. Add litellm aliases (conf/serving/litellm-config.yaml) for the
#    three new model_names, restart lab-litellm.

# 4. Smoke (2 rows × 2 seeds × 4 systems × 2 arms = 32 cells).
lab-dispatch scripts/exp060_low_bit.py --smoke

# 5. Full dispatch (1280 cells; 960 new + 320 from F-038 reuse).
lab-dispatch scripts/exp060_low_bit.py

# 6. Analyzer (lift from scripts/exp046c_analyze.py + EXP-059 patterns;
#    output H1 PASS/FAIL/INCONCLUSIVE + H2 verdict + the H3 curve
#    + H4 speed table + H5 paraphrase-drop table).
python scripts/exp060_analyze.py
```

## Pre-mortem (top risks)

| risk | likelihood | mitigation |
|---|---|---|
| S3 (70B CPU IQ1) per-cell wall blows past 15 min, EXP becomes multi-week | high | Kill criterion #1 above; substitute Qwen3-30B-A3B-MoE IQ1. |
| bitnet.cpp server doesn't speak OpenAI-compatible properly | medium | Validate during pre-flight with a 1-cell smoke against the running server before adding the litellm alias. |
| BitNet-2B's chat template differs from Llama; F-038's `_build_prompt` doesn't transfer cleanly | medium | Per-system prompt template overrides in the runner (configurable; default to F-038's prompt). |
| IQ1 quantization corrupts proofs in a way that's hard to distinguish from "model just got dumber" | medium | H5 paraphrase_drop metric distinguishes capability collapse (drop on both arms) from surface-form-overfit (drop on paraphrase only). |
| 70B IQ1 download (~19 GB) takes hours over the box's connection | low | Bartowski pre-baked quants on HF mirror to most CDNs; ~30 min on typical connections. |

## Out of scope

* Native 1.58-bit at >2B params (no public weights exist at this scale
  in mid-2026; revisit when Microsoft / Falcon / Llama release larger
  BitNet checkpoints).
* Cross-eval replication on a second Lean suite (gated on this EXP's
  H1 / H2 verdict + a separate EXP-060b).
* Inference engine speed optimization (we measure tok/sec observationally
  but do not tune compilation flags, threading, KV-cache strategies).
* Cost comparison vs cloud-tier inference (gpt-oss-120b API). Out of
  scope; ADR-026 cost-gated discipline applies if a follow-up EXP
  wants to dispatch against cloud.

## Files

* This pre-reg.
* `scripts/exp060_low_bit.py` — sweep runner (TO AUTHOR; lift from
  `scripts/exp059_iterated_debate.py` + drop the iterated_debate
  shape; add per-system litellm-model routing).
* `scripts/exp060_analyze.py` — analyzer (TO AUTHOR; lift from
  `scripts/exp059_analyze.py`).
* `analysis/exp-060/` — trace + result + analysis dir (TO CREATE).
* New litellm aliases in `conf/serving/litellm-config.yaml`.

## Followups gated on this result

* **H1 PASS** → "BitNet weights as deployable target" track. Author
  ADR-NNN on native-low-bit-as-deployable; add a `1-bit-pretraining`
  row to ADR-009 scoreboard.
* **H2 PASS** → "IQ1_S at 70B+" track. Could push gpt-oss-120b IQ1
  next, see if scale continues to bend the curve.
* **H5 shows large paraphrase_drop on low-bit** → caveat finding;
  any deployable-at-low-bit claim needs its own contamination probe
  per the 2026-06-17 amendment.
* **All FAIL** → publish the negative finding; honest "1-bit isn't
  ready for math-deployable on this hardware in 2026-Q2" record.

## Un-met dispatch dependencies (2026-06-25)

* `microsoft/bitnet-b1.58-2B-4T-gguf` and Llama-3.3-70B IQ1_S
  weights not yet on disk. ~20 GB total download.
* `bitnet.cpp` not yet built on host.
* New litellm aliases not yet in config.
* `scripts/exp060_low_bit.py` does not yet exist.
* EXP-059 (pueue 306) still running. Run EXP-060 sequentially after
  to avoid GPU + Ollama contention on a 12 GB envelope.
