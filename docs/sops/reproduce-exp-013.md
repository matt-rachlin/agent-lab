---
doc_id: sops-reproduce-exp-013
title: 'SOP: Reproducing EXP-013 (FT-TOOLCALL-001)'
zone: lab
kind: sop
status: active
owner: m
created: '2026-06-15'
last_updated: '2026-06-15'
last_verified: '2026-06-15'
depends_on:
- kind: doc
  target: exp-013
- kind: doc
  target: exp-013-r3-hard-n8
tags:
- lab
- sop
- fine-tuning
- reproducibility
---

# SOP: Reproducing EXP-013 (FT-TOOLCALL-001)

**Purpose:** capture every host-specific assumption baked into
`/data/lab/ft/train_toolcall_qlora.py` so the recipe can be re-run on a
clean box, and so a future audit can verify the lineage.

Added by 2026-06-15 audit P3.11. A full byte-for-byte capture of the
exact recipe + build digests is deferred to audit step P4.9; this SOP
is the minimum env-var contract.

---

## Required env vars

The training script reads these at import time (before `unsloth` /
`transformers` load):

| Var                     | Default                            | Purpose                                                              |
|-------------------------|------------------------------------|----------------------------------------------------------------------|
| `LAB_HOME`              | `/data/lab`                        | Lab data root; used to derive HF + llama.cpp paths when unset.       |
| `HF_HOME`               | `${LAB_HOME}/cache/hf`             | Hugging Face cache (model weights, tokenizer, datasets).             |
| `MLFLOW_TRACKING_URI`   | `http://localhost:5050`            | MLflow server; must be reachable from the training host.             |
| `MLFLOW_EXPERIMENT_NAME`| `FT-TOOLCALL-001`                  | Pinned experiment name; do not change for replays.                   |
| `LLAMACPP_PATH`         | `${LAB_HOME}/vendor/llama.cpp`     | Path to a built `llama.cpp` checkout (provides `convert_hf_to_gguf.py` + `build/bin/llama-quantize`). |
| `TOKENIZERS_PARALLELISM`| `false`                            | Silences tokenizer-vs-dataloader fork warnings.                      |

Secrets that may also be needed for adjacent steps (data fetch, MLflow
auth, registry pushes):

- `LAB_PG_DSN`, `LAB_MLFLOW_URL`, `LAB_S3_*`, `OLLAMA_API_KEY` —
  see `.env.example`.

Validate with: `uv run lab env doctor`.

---

## Layout assumptions

- **HF cache** layout: standard `~/.cache/huggingface/`-style tree
  (hub/, transformers/, datasets/). `unsloth/Qwen3-4B` and the Qwen3
  tokenizer must already be warm; otherwise the run will attempt a
  network pull on first import.
- **llama.cpp build**: a sibling checkout with `convert_hf_to_gguf.py`
  at the top level and a CMake build under `build/bin/`. The
  GGUF-export step shells out to:
  - `python ${LLAMACPP_PATH}/convert_hf_to_gguf.py …`
  - `${LLAMACPP_PATH}/build/bin/llama-quantize …`
  with `LD_LIBRARY_PATH=${LLAMACPP_PATH}/build/bin`.
- **Output dir** defaults to `/data/lab/ft/out/` (overridable via
  `--out`). Subdirs: `checkpoints/`, `lora/`, `merged_fp16/`, plus the
  final `*.gguf` files.

**Pinned llama.cpp build hash: TBD.** The actual SHA used for the
EXP-013 publication run was not captured at recipe-time. P4.9 will
backfill the exact hash; until then, replays may drift if the upstream
GGUF tokenizer mapping changes for Qwen3.

---

## Datasets

The training mix lives at `/data/lab/ft/data/train_mix.jsonl` (path
default; override with `--data`). It is the output of
`/data/lab/ft/build_mix.py`. The mix combines:

- **lab-trajectories slice** (~659 verified-successful agent
  trajectories from prior lab runs, STaR/RFT-style)
- **frontier-teacher slice** (~62 episodes from
  HARD-BENCH-CLOUD-001)
- **public-mix slice** (~40% tool-calling, e.g. xLAM-style)

Once the dataset cards exist under `docs/datasets/`, link them here. As
of 2026-06-15 the cards are still pending P5 capture.

---

## Run

```bash
# preflight
uv run lab env doctor

# queue under pueue gpu group (NEVER run while a sweep is using the GPU)
pueue add -g gpu -w /data/lab/ft -- \
  uv run python train_toolcall_qlora.py \
    --data /data/lab/ft/data/train_mix.jsonl \
    --out  /data/lab/ft/out \
    --run-name qwen3-4b-toolcall-qlora-v1
```

Verify the run lands in MLflow under `FT-TOOLCALL-001`. The expected
walltime on a single 12 GB Ampere card is ~6-9 h depending on the mix
size.

---

## Cross-reference

- Experiment doc: [EXP-013](../exp/EXP-013-ft-toolcall.md)
- Audit row: `_audit/20260615T164700Z/findings/A3-reproducibility.md` §F-12.
