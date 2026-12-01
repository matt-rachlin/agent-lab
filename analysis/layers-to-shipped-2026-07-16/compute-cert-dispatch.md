# Compute-bound cert dispatch prep — CF-02 (EXP-051) + CF-03-compute (EXP-057)

Context Fabric layers-to-shipped. These two runs are **GPU/compute-bound and are
NOT dispatched here** — they are the runs the human scheduled for when the GPU
frees. This document is the exact-command handoff for the GPU scheduler:
what to run, which admission artifacts must exist, which pre-registration
amendments are still owed, the bounded-smoke step, and the expected GPU-hours.
Nothing below has been dispatched. **Proven vs pending is called out per run.**

Do NOT `pueue add` directly — all lab jobs go through `~/scripts/lab-dispatch`
(registers the labjobs card + injects `LABJOBS_JOB_ID`; refuses without an
`ExpRun(...)` + container spec per ADR-039).

---

## CF-02 — EXP-051 admitted contextual-retrieval matrix

**Goal:** mint the first *current* retrieval certification on the fixed
full-corpus BM25 path (post-`0ff9790`). Its verdict is the reference against
which the CF-01-quarantined findings can be re-run.

- Pre-registration: `docs/exp/EXP-051-contextual-retrieval-quality.md`
- Driver: `scripts/exp051_contextual_retrieval.py` (present)
- Admission spec: `conf/sweep/exp-051-contextual-retrieval-quality.yaml`
  (`admission.dispatch_allowed: false` — ADMISSION-ONLY; all model + prompt
  hashes are pinned in it: embedder `Qwen3-Embedding-0.6B` rev `97b0c61…`,
  rerankers `Qwen3-Reranker-0.6B` rev `e61197e…` + `bge-reranker-base` rev
  `2cfc18c…`, prepend driver `qwen3-30b-a3b-moe` Q4_K_M sha `9f1a247…`).

### Admission artifacts required before dispatch (from the sweep YAML)

1. **Bounded one-cell-per-arm smoke** with measured wall + VRAM (see below).
2. **Verify all model + prompt hashes** in the sweep YAML resolve on disk.
3. **Contamination probe passes at n ≥ 100** on arm (a) `raw_hybrid`.

### Pre-reg amendments still owed before dispatch

- **`scripts/minif2f_retrieval_perturbed_twin.py` — MISSING.** The miniF2F-side
  contamination twin generator is not landed. Consequence (per the pre-reg
  §"Contamination posture"): the miniF2F H2 cross-corpus leg runs "untested
  under the contamination amendment" and **H6 (deployable gate) cannot fire**
  until it lands; the lab-self H1+H3+H4+H5 side can still land at importance ≤ 6.
  This is **owed compute-adjacent tooling**, not a pure-doc edit — do not
  hand-wave it.
- `docs/exp/_data/minif2f-valid-retrieval-v0.1.yaml` is **now present** (was TBD
  in the pre-reg); the paired twin YAML `…-twin-v0.1.yaml` is produced by the
  MISSING generator above.
- **No pure-doc pre-reg amendment is safe-to-land-now** for EXP-051: the doc is
  admission-complete; the one substitution the admission block demands — replace
  the unverified "5-7 GPU-hour" estimate with a **measured** smoke wall/VRAM —
  requires the smoke run itself (compute), so it is **owed on compute**, not
  landable as a doc edit now.

### Bounded-smoke step (blocking, cheap)

```bash
# Build the SMOKE contextual KB (<=16 chunks) — NOT the full 250k-chunk build.
python scripts/build_mathlib_retrieval_kb.py \
  --config conf/sweep/exp-051-contextual-retrieval-quality.yaml \
  --smoke                                   # -> ~/db/kb/mathlib4-contextual-smoke
# One cell per arm (raw_hybrid,+contextual,+reranker,+both), measure wall+VRAM:
python scripts/exp051_contextual_retrieval.py --smoke --seeds 1 \
  --kb ~/db/kb/mathlib4-contextual-smoke
```

Record the measured wall + peak VRAM; substitute them for the pre-reg's
unverified 5-7 GPU-hour estimate in the result report.

### Full dispatch (only after the 3 admission gates pass)

```bash
# 1. Build the FULL contextual Mathlib4 KB (one-time, ~50-90 min prepend gen).
python scripts/build_mathlib_retrieval_kb.py \
  --config conf/sweep/exp-051-contextual-retrieval-quality.yaml --full
# 2. Contamination probe, n>=100 stratified, on arm (a) — both suites:
python scripts/lab_self_queries_perturbed_twin.py --n 100 --stratified \
  --target-arm raw_hybrid
python scripts/minif2f_retrieval_perturbed_twin.py --n 100 --stratified \
  --target-arm raw_hybrid            # <-- gated on the MISSING generator
# 3. Admitted dispatch (flip dispatch_allowed only after gates pass):
~/scripts/lab-dispatch scripts/exp051_contextual_retrieval.py \
  --config conf/sweep/exp-051-contextual-retrieval-quality.yaml \
  --seeds 8 --enforce-pre-registration
```

- **Expected GPU-hours:** pre-reg estimate ~5-7 h wall (dominated by the
  one-time ~50-90 min prepend generation + ~22 min re-embed + ~3 h query
  phase); **8 GPU-hour hard cap** (kill criterion). Treat the 5-7 h as
  **unverified** until the smoke measures it. Cloud cost $0 (all local).
- **GPU envelope:** disjoint phases fit 12 GB — prepend driver (~6 GB, unloaded
  after build), then embedder (~1.2 GB) + reranker (~0.7-1.2 GB) at query time.

**Proven vs pending:** driver + admission spec + pinned hashes + lab-self suite
+ miniF2F suite YAML are **present**. **Pending:** the miniF2F twin generator,
the bounded smoke (wall/VRAM), the n≥100 contamination probe, and the run
itself — all GPU-scheduled. Nothing about EXP-051's retrieval lift is proven.

---

## CF-03-compute — EXP-057 L2 query-rewrite value gate

**Goal:** the ADR-047 value gate — does HyDE / multi-query lift recall@10 ≥ 5pp
(H1), and does it stack with EXP-051's contextual retrieval (H2)? Its verdict is
what CF-04 needs to certify a rewrite mode (until then every non-`raw` mode is
hard-disabled — see `query_rewrite.CERTIFIED_MODES`).

- Pre-registration: `docs/exp/EXP-057-query-rewriting-quality.md`
- Driver: `scripts/exp057_query_rewriting.py` (present; constructs
  `HyDERewriter`/`MultiQueryRewriter` **directly**, so the CF-04 `make_rewriter`
  production gate does not block the measurement path).
- **Analysis leg: `scripts/exp057_analyze.py` — LANDED this batch (CF-03 code).**
  It is a pure offline analyzer (no GPU/model/dispatch), verified against a
  synthetic trace fixture and against the empty state (prints "no EXP-057 run
  recorded yet", exit 0). This closes the analysis dependency in the pre-reg's
  §Reproduction step 6.

### Dispatch gates (from the pre-reg §Status)

1. **EXP-051 landed** the contextual lab-self build (arms a′-d′ need
   `~/db/kb/lab-self-contextual`). ⇒ **CF-02 must complete first.**
2. **Contamination probe passes** on arm (a) `raw_query` (reuses
   `scripts/lab_self_queries_perturbed_twin.py`, present — no new generator).
3. **Rewriter model digests verified** (`kimi-k2.6-cloud` L2, `qwen3:8b` L1).

### Pre-reg amendments

- **Landed now (pure-doc, safe):** EXP-057 §"Amendment 2026-07-16 (CF-03)"
  records that `scripts/exp057_analyze.py` is landed + offline-verified and the
  analysis leg is unblocked. (Done in this batch.)
- **Owed on compute:** the H1/H2/H3/H5/H6/H7 verdicts and the "split-head
  deviation resolved" note the pre-reg still owes require the run itself.

### Bounded-smoke step

```bash
# Enumeration validator — stub retriever + stub rewriter, NO GPU / NO LLM.
python scripts/exp057_query_rewriting.py --validate --arms a,b,c,d --seeds 1
# Real bounded smoke (after gate 1): 1 seed, small n, real KB + L2 rewriter.
~/scripts/lab-dispatch scripts/exp057_query_rewriting.py \
  --arms a,b,c,d --seeds 1 --n-queries 20 --rewriter-tier L2 \
  --kb-naive ~/db/kb/lab-self
```

### Full dispatch (only after the 3 gates pass)

```bash
# Contamination probe on arm (a), primary suite:
python scripts/lab_self_queries_perturbed_twin.py --n 100 \
  --stratify-by query_type --out docs/exp/_data/exp057-contam-probe.jsonl
# Primary 4-arm + H2 stacking arms (a'-d' need EXP-051's contextual KB):
~/scripts/lab-dispatch scripts/exp057_query_rewriting.py \
  --suite lab-self-queries-v0.1 --arms a,b,c,d --seeds 8 \
  --rewriter-tier L2 --kb-naive ~/db/kb/lab-self
# H4 rewriter-tier sub-sample on L1:
~/scripts/lab-dispatch scripts/exp057_query_rewriting.py \
  --arms b,c,d --seeds 4 --n-queries 100 --rewriter-tier L1 \
  --kb-naive ~/db/kb/lab-self --out-suffix h4-l1
# Analysis (offline, now landed):
python scripts/exp057_analyze.py --in analysis/exp-057 \
  --out docs/exp/_results/exp057-readout.md
```

Note: the driver as present implements the **primary a,b,c,d arms**; the a′-d′
stacking arms are gated on EXP-051's `lab-self-contextual` build and are the
driver work owed for H2.

- **Expected GPU-hours:** ~0.5-0.75 h wall (~30-45 min), dominated by ~1,672 L2
  rewriter calls (Ollama Cloud Pro, 4-way cap) + ~21k hybrid retrievals. GPU
  envelope ~8 GB (embedder ~1.2 GB + L1 fallback `qwen3:8b` Q4 ~5-7 GB in the
  H4 leg). **Hard cap 1 GPU-hour + $5 cloud** (kill criterion); estimate ~$0.50.

**Proven vs pending:** the analysis leg (`exp057_analyze.py`) is **landed +
offline-verified**; the primary-arm driver + the arm-(a) contamination twin are
**present**. **Pending:** EXP-051 landing first (gate 1), the a′-d′ stacking
arms, the rewriter-digest verification, and the run itself — all GPU-scheduled.
No rewrite mode is certified until this passes; CF-04 keeps every non-`raw` mode
hard-disabled in the meantime.
