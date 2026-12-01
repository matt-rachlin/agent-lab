---
doc_id: vision-toolbox-survey-2026-07-15-caption-tag-ocr
title: 'Captioning, tagging, OCR'
zone: lab
kind: guide
status: active
owner: m
created: '2026-07-15'
last_updated: '2026-07-15'
last_verified: '2026-07-15'
tags:
- lab
- research
- survey
- vision
- perception
---

# Image Understanding for Diffusion Pipelines — Captioning, Tagging, OCR (survey, 2026-07-15)

Scope: what to adopt on one RTX 3080 Ti (12 GB, sm_86) alongside a diffusion model, under
ADR-074 (safetensors/GGUF only; pickle refused) and a commercial_ok license gate.
Stack assumed: torch 2.9.1+cu128, transformers 5.13.1, diffusers 0.39.0.

---

## 0. Headline conclusions

1. **Florence-2 is not dead — but the repo you'd reach for is.** `microsoft/Florence-2-*` is
   `trust_remote_code` and its remote code is **broken on transformers ≥4.50** (`'Florence2ForConditionalGeneration'
   object has no attribute '_supports_sdpa'`). On transformers 5.13.1 it will not load. The fix is that
   Florence-2 was **merged natively into transformers** (contributed by `ducviet00`), with official converted
   checkpoints at **`florence-community/Florence-2-*`** (updated 2025-09-11). Use
   `Florence2ForConditionalGeneration` with **no trust_remote_code**. This makes Florence-2 the single
   highest-leverage adopt: one 0.23B/0.77B model covers `<CAPTION>`/`<DETAILED_CAPTION>`/`<MORE_DETAILED_CAPTION>`,
   `<OD>`, `<OCR>`, `<OCR_WITH_REGION>`, `<REFERRING_EXPRESSION_SEGMENTATION>`, `<REGION_PROPOSAL>` — i.e. it is
   simultaneously a captioner, a detector, an OCR engine, **and** the agent's eyes.
2. **The booru tagger standard is frozen at v3 and still wins.** `SmilingWolf/wd-eva02-large-tagger-v3`
   (Jul 2024, Apache-2.0, 0.3B, ships `model.safetensors` **and** `model.onnx`, **no pickle**) is still #1 in an
   independent 2025-04 re-benchmark (F1 0.610). No v4 exists; the profile's newest model is Jul 2024. Frozen
   ≠ superseded, but its Danbooru snapshot ends **2024-02-28** — it does not know 2024-2026 characters.
3. **The obvious successor is an ADR-074 blocker.** `pixai-labs/pixai-tagger-v0.9` (Apache-2.0, Danbooru
   through Jan 2025, character-tag F1 **0.865 vs wd-eva02's ~0.61**) ships **`model_v0.9.pth` — pickle only,
   no safetensors, no ONNX**. As published it is **REFUSED by the registry gate**. This is the single most
   valuable model in the survey that we cannot adopt as-is.
4. **OCR: use PaddleOCR-VL-1.6.** 0.9B, **Apache-2.0**, safetensors, transformers-compatible, 96.33% on
   OmniDocBench v1.6 (SOTA, released 2026-05-28). It beats the alternatives on the axis we care about
   (permissive + tiny + no native compile). dots.ocr and DeepSeek-OCR-2 are stronger names but cost more.
5. **A dedicated tagger genuinely beats our VLMs** for one specific job (below). Keep both.

---

## 1. Booru tags vs natural language — the actual rule

This is not a style preference; it is a **distribution-matching** constraint. A LoRA's captions must be drawn
from the same text distribution the base model's text encoder was conditioned on during pretraining.

| Base model | Text conditioning | Caption your dataset with |
|---|---|---|
| SD1.5 anime, **Illustrious**, **NoobAI**, AnimagineXL | Danbooru tag strings | **Booru tags** (wd-eva02) |
| **Pony Diffusion v6** | booru tags + `score_9`-style quality tags | **Booru tags** + score prefix |
| SDXL base, SD3 | CLIP-L/G (+T5 for SD3) on alt-text prose | **Natural language** |
| **Flux.1** | T5-XXL prose | **Natural language** (JoyCaption / Qwen3-VL) |

Mismatch failure mode is concrete: caption an Illustrious LoRA with JoyCaption prose and the LoRA learns to
respond to a conditioning surface the base model never saw — you get weak trigger response and style bleed.
Caption a Flux LoRA with bare tags and you throw away the compositional/relational signal T5 can use.

**Hybrid is standard practice** for tag-based models: concatenate `wd-eva02 tags, + one short prose sentence`.
JoyCaption exposes a `Booru-Like Tag List` and `Danbooru tag list` mode precisely to serve this, but see §3.

---

## 2. Captioners

| Model | Params | VRAM (bf16) | License | Format / integration | Verdict |
|---|---|---|---|---|---|
| **florence-community/Florence-2-base** | 0.23B | ~0.5 GB | **MIT** | safetensors, **native transformers** | **Adopt.** Co-resident, multi-task |
| **florence-community/Florence-2-large** | 0.77B | ~1.6 GB | **MIT** | safetensors, **native** | **Adopt.** Better captions/OD |
| microsoft/Florence-2-* | same | same | MIT | remote code — **broken ≥4.50** | **Do not use** |
| **fancyfeast/llama-joycaption-beta-one-hf-llava** (on box, 17 GB) | 8B | ~17 GB | **Apache-2.0** | safetensors, native `LlavaForConditionalGeneration` | **Keep, must swap.** Best prose for diffusion |
| **Qwen3-VL-2B-Instruct** | 2B | ~4.5 GB | **Apache-2.0** | safetensors, native | **Adopt.** Best co-resident VLM |
| Qwen3-VL-4B / 8B | 4B/8B | ~9 / ~17 GB | Apache-2.0 | native | 4B = swap-ish; 8B = swap |
| Qwen2.5-VL-3B/7B (on box) | 3B/7B | ~7 / ~15 GB | Apache-2.0 (3B: research-ish) | native | Superseded by Qwen3-VL |
| **SmolVLM2-500M-Video-Instruct** | 0.5B | ~1 GB | **Apache-2.0** | safetensors, native | Adopt if you need a floor-cost VLM |
| moondream/moondream3-preview | 9B MoE (2B act.) | ~18 GB | **BSL-1.1** ⚠ | safetensors, `trust_remote_code` | **License flag** — not Apache/MIT |
| BLIP-2 / CogVLM | — | — | — | — | **2023-era. Skip.** Strictly dominated |

Notes:
- **JoyCaption is Apache-2.0** (weights, per the project repo) and is still at **Beta One** in 2026 — no 1.0
  shipped. Our downloaded copy is current, not stale. It has **11 modes**: Descriptive, Straightforward,
  Stable Diffusion Prompt, MidJourney, Danbooru tag list, e621 tag list, Rule34 tag list, Booru-Like Tag List,
  Art Critic, Product Listing, Social Media Post. It is purpose-built for diffusion captioning and uncensored
  (equal SFW/NSFW coverage) — the reason it beats Qwen3-VL for dataset work despite being older.
- **Qwen3-VL** (2B/4B/8B/32B, Instruct+Thinking, Oct 2025, Apache-2.0, 256k ctx) is the general-purpose
  workhorse: OCR in 32 languages, chart/table parsing, **UI grounding**, video. The 2B is the sweet spot for
  co-residency.
- Florence-2's own card warns the non-`-ft` base checkpoints "might not be trained well" for downstream use —
  prefer **`-ft` variants** for captioning/OD.

## 3. Taggers — where a dedicated tagger beats a VLM (honest answer)

We have JoyCaption (which *can* emit Danbooru tags) and Qwen2.5-VL. A 0.3B tagger still wins on:

1. **Closed vocabulary / exact tokens.** wd-eva02 emits exactly the ~10.8k Danbooru strings the anime base
   model was conditioned on. A VLM emits *near*-tags: "azure hair" instead of `blue_hair`. For distribution
   matching that is a silent quality loss — the trainer needs the literal token.
2. **Character + copyright identity.** wd-eva02 has dedicated character/copyright heads over thousands of
   named characters. VLMs either refuse, hallucinate, or generic-ify. pixai's headline gain is precisely here
   (char F1 0.865 vs 0.61) — which is *why* the pickle blocker hurts.
3. **Calibrated per-tag probabilities.** One sigmoid vector → tunable threshold (v3's P=R threshold is
   0.5296, F1 0.4772 on their val set; the independent re-scoring with artist/rating tags removed gives
   **0.610**). A VLM gives you a string and no confidence. Threshold tuning is how you trade recall for
   precision per-dataset; you cannot do that with prose.
4. **Speed and determinism.** Single forward pass over a 448px image vs autoregressive decoding of ~200
   tokens. Order-of-magnitude difference, and the tagger is deterministic/reproducible — for a 10k-image LoRA
   dataset this is the difference between minutes and hours.
5. **12 GB co-residency.** 0.3B (≈0.6 GB fp16, or run the ONNX on CPU at zero VRAM) sits next to SDXL.
   JoyCaption at 17 GB cannot even sit next to *itself* on this card.

**Where the VLM wins:** prose, spatial relations, counting, text-in-image, and any non-anime domain (wd-* is
Danbooru-only — it is useless on photographs). Run both; concatenate.

| Tagger | Params | License | Format | Status |
|---|---|---|---|---|
| **SmilingWolf/wd-eva02-large-tagger-v3** | 0.3B | **Apache-2.0** | **safetensors + ONNX**, no pickle | **Adopt.** Still #1 (F1 0.610) |
| SmilingWolf/wd-vit-large-tagger-v3 | 0.3B | Apache-2.0 | safetensors + ONNX | Fallback, F1 0.595, faster |
| pixai-labs/pixai-tagger-v0.9 | ~0.3B | Apache-2.0 | **.pth PICKLE ONLY** ⚠ | **BLOCKED by ADR-074** |
| Camais03/camie-tagger-v2 | 143M | **GPL-3.0** ⚠ | safetensors + ONNX | Copyleft flag; 70.5k tags |

- **camie-tagger-v2** self-reports micro-F1 **67.3%** (70,527 tags, incl. artist/meta/year heads). But the
  independent benchmark scored **camie v1 at 0.426 vs wd-eva02 0.610**. Self-reported-on-own-test-set vs
  independent-on-Danbooru-ground-truth are not comparable — **treat 67.3% as unverified**. GPL-3.0 is also a
  live question for our commercial_ok gate.
- **pixai remediation path:** it's a frozen wd-eva02 encoder + a trained classification head, Apache-2.0. A
  one-time offline `torch.load` → `safetensors.save_file` conversion in a throwaway container, then register
  the *converted* artifact, satisfies ADR-074's intent. Worth doing — it's the only thing that fixes the
  2024-02-28 character cutoff.

## 4. OCR / document understanding

| Model | Params | VRAM | License | Format / integration | Verdict |
|---|---|---|---|---|---|
| **PaddlePaddle/PaddleOCR-VL-1.6** | 0.9B | ~2 GB | **Apache-2.0** | safetensors, transformers-compatible | **Adopt.** 96.33% OmniDocBench v1.6, SOTA, 2026-05-28 |
| rednote-hilab/dots.ocr | 1.7B LLM / 3B total | ~6.7 GB | **MIT** | safetensors, `trust_remote_code` + flash_attn | Strong (100+ langs) but heavier + remote code |
| deepseek-ai/DeepSeek-OCR-2 | 3B MoE (~570M act.) | ~6.7 GB | **Apache-2.0** | safetensors, `trust_remote_code` + **flash-attn==2.7.3 pin** | 2026-01-28. **Needs a container** (native compile) |
| allenai/olmOCR-2-7B-1025 | 7B | ~15 GB | **Apache-2.0** | safetensors (Qwen2.5-VL-7B base) | English print PDFs, 82.4 olmOCR-Bench. Swap-only |
| stepfun-ai/GOT-OCR-2.0-hf | 0.6B | ~1.5 GB | Apache-2.0 | **native `GotOcr2ForConditionalGeneration`** (since 2025-01-31) | Good tiny fallback; formulas/tables/music |
| datalab-to/surya | — | — | **OpenRAIL-M (revenue-gated)** ⚠ | code Apache-2.0, **weights are not** | **License blocker** for commercial_ok |
| Florence-2 `<OCR>` / `<OCR_WITH_REGION>` | 0.77B | ~1.6 GB | MIT | native | **Free with the captioner** — use for text-in-image QA |
| TrOCR / EasyOCR / PaddleOCR 3.x (classic) | — | — | — | — | Superseded by VLM-OCR. Skip |

**For our actual use case** (text-in-image QA on *generated* images — "did the model render the sign
correctly?"), this is short scene text, **not** document parsing. Florence-2's `<OCR_WITH_REGION>` already
covers it at zero marginal cost. PaddleOCR-VL-1.6 is the escalation for real documents. The 2025 OCR arms race
(dots/DeepSeek/olmOCR) is optimizing **document parsing** — a benchmark we don't compete in.

**Note on the "FP8" trap:** `allenai/olmOCR-2-7B-1025-FP8` exists but **sm_86 has no FP8** — it would fall back
to emulation or fail. Ampere = bf16 only.

---

## 5. Sources

- [florence-community org](https://huggingface.co/florence-community) — official converted Florence-2 transformers checkpoints (authoritative; HF org)
- [transformers docs: Florence-2](https://huggingface.co/docs/transformers/en/model_doc/florence2) — native `Florence2ForConditionalGeneration`, task-prompt list (primary; HF docs v5.14.0)
- [microsoft/Florence-2-large](https://huggingface.co/microsoft/Florence-2-large) — original card: MIT, 0.77B, trust_remote_code (primary)
- [transformers issue #39974](https://github.com/huggingface/transformers/issues/39974) + [#41622](https://github.com/huggingface/transformers/issues/41622) — `_supports_sdpa` breakage on new transformers (primary; upstream tracker)
- [transformers issue #36886](https://github.com/huggingface/transformers/issues/36886) — Florence-2 broke at 4.50.0 (primary)
- [SmilingWolf/wd-eva02-large-tagger-v3](https://huggingface.co/SmilingWolf/wd-eva02-large-tagger-v3) + [file tree](https://huggingface.co/SmilingWolf/wd-eva02-large-tagger-v3/tree/main) — Apache-2.0, 0.3B, safetensors+ONNX, Danbooru ≤2024-02-28 (primary)
- [SmilingWolf profile](https://huggingface.co/SmilingWolf) — no v4; newest is Jul 2024 (primary)
- [understanding anime taggers (l4.pm)](https://l4.pm/wiki/Personal%20Wiki/AI%20stuff/understanding%20anime%20taggers.html) — independent 2025-04 F1 benchmark: wd-eva02 0.610 > wd-vit-large 0.595 > camie-v1 0.426 (secondary; personal wiki, but the only independent re-scoring found)
- [pixai-labs/pixai-tagger-v0.9](https://huggingface.co/pixai-labs/pixai-tagger-v0.9) + [file tree](https://huggingface.co/pixai-labs/pixai-tagger-v0.9/tree/main) — Apache-2.0, char F1 0.865, **.pth pickle only** (primary)
- [Camais03/camie-tagger-v2](https://huggingface.co/Camais03/camie-tagger-v2) — GPL-3.0, 143M, safetensors+ONNX, self-reported 67.3% micro-F1 (primary, self-reported)
- [fancyfeast/llama-joycaption-beta-one-hf-llava](https://huggingface.co/fancyfeast/llama-joycaption-beta-one-hf-llava) + [fpgaminer/joycaption](https://github.com/fpgaminer/joycaption) — Apache-2.0 weights, 8B, LlavaForConditionalGeneration, 11 caption modes, still Beta One (primary)
- [QwenLM/Qwen3-VL](https://github.com/qwenlm/qwen3-vl) — 2B/4B/8B/32B, Apache-2.0, Oct 2025, 256k ctx, OCR 32 langs (primary)
- [PaddlePaddle/PaddleOCR-VL-1.6](https://huggingface.co/PaddlePaddle/PaddleOCR-VL-1.6) — Apache-2.0, 0.9B, safetensors, 96.33% OmniDocBench v1.6, 2026-05-28 (primary)
- [PaddleOCR-VL-1.5 paper (arXiv 2601.21957)](https://arxiv.org/html/2601.21957v1) — 0.9B multi-task doc parsing (primary)
- [rednote-hilab/dots.ocr](https://huggingface.co/rednote-hilab/dots.ocr) + [arXiv 2512.02498](https://arxiv.org/abs/2512.02498) — MIT, 1.7B, trust_remote_code + flash_attn (primary)
- [deepseek-ai/DeepSeek-OCR-2](https://huggingface.co/deepseek-ai/DeepSeek-OCR-2) — Apache-2.0, 2026-01-28, flash-attn 2.7.3 pin (primary)
- [allenai/olmOCR-2-7B-1025](https://huggingface.co/allenai/olmOCR-2-7B-1025) + [Ai2 blog](https://allenai.org/blog/olmocr-2) + [arXiv 2510.19817](https://arxiv.org/pdf/2510.19817) — Apache-2.0, 82.4 olmOCR-Bench (primary)
- [transformers docs: GOT-OCR2](https://huggingface.co/docs/transformers/model_doc/got_ocr2) — native since 2025-01-31 (primary)
- [datalab-to/surya](https://github.com/datalab-to/surya) — code Apache-2.0, **weights OpenRAIL-M revenue-gated** (primary)
- [moondream/moondream3-preview](https://huggingface.co/moondream/moondream3-preview) — BSL-1.1, 9B MoE/2B active, trust_remote_code (primary)
- [HuggingFaceTB/SmolVLM2-2.2B-Instruct](https://huggingface.co/HuggingFaceTB/SmolVLM2-2.2B-Instruct) — Apache-2.0, Feb 2025 (primary)

## 6. Confidence + gaps

- **High:** licenses, file formats, param counts, native-vs-remote-code status — all read off primary model
  cards / file trees / upstream docs.
- **Medium:** the Florence-2 native path works on **transformers 5.13.1** specifically. The docs render at
  v5.14.0 and the checkpoints date to 2025-09-11, so 5.13.1 should contain it — but **verify with a local
  `from transformers import Florence2ForConditionalGeneration`** before registering.
- **Low / unverified:** all **speed** numbers. I found no trustworthy 2026 throughput benchmarks for these on
  Ampere; the tagger-vs-VLM speed claim is architectural reasoning (single forward pass vs autoregressive
  decode), not measured. **Benchmark locally before quoting.** All VRAM figures are params×2 bytes estimates,
  excluding activations/KV-cache — treat as lower bounds.
- **Conflict:** camie-tagger-v2's self-reported 67.3% micro-F1 vs the independent benchmark's 0.426 for
  camie-v1. Different test sets and tag filtering (the independent eval drops artist/rating tags). I weight
  the independent benchmark higher for *ranking* but it only covers v1. Unresolved.
- **Conflict:** one search snippet claimed a SmilingWolf update on 2026-04-16; the profile and repo file tree
  both show nothing newer than Jul 2024. I weight the profile/file-tree higher — the snippet likely refers to
  the `wd-tagger` **Space**, not the weights.
- **Not investigated:** MiniCPM-V 4.x, InternVL3, Ovis2, GLM-OCR (spotted in a transformers commit but not
  surveyed), and the e621/furry tagger line (JTP/PILOT2) — the last matters only if datasets go that way.
