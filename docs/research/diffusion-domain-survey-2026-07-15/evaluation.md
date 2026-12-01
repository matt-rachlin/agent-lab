---
doc_id: diffusion-domain-survey-2026-07-15-evaluation
title: 'Evaluating generative outputs'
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
- diffusion
---

# Evaluating Generative Diffusion Outputs — Metric Survey for a 12 GB Local Lab
*Research note — 2026-07-15. Scope: image / video / audio evaluation metrics, their local footprint on one RTX 3080 Ti (12 GB, Ampere, bf16, no FP8), and how to wire them into pre-registered experiments.*

## TL;DR for a planner
- **The good news for local-first:** almost every *image and audio* metric worth running is a CLIP/BLIP/SigLIP/wav2vec2-class encoder in the 0.4–1.5 GB range. They run *alongside* the generator on 12 GB, or on CPU. The expensive tier is **VLM-as-judge / VQAScore-with-a-big-backbone** and **video (VBench)**, which want a 7B+ VLM.
- **FID is the load-bearing trap.** It needs 20k–50k samples for a stable estimate and reverses rankings in small-sample regimes. For the sample sizes a local lab actually generates (hundreds to low thousands), prefer **CMMD** (CLIP-MMD, unbiased, sample-efficient) or **KID/KAD**. Never report a bare FID on <10k images without a CI.
- **Prompt-following ≠ preference.** Use two orthogonal axes: an *alignment* metric (VQAScore or GenEval/DPG-Bench) and a *human-preference* metric (HPSv2/PickScore/ImageReward). Optimizing one silently degrades the other (verified regression pattern in the reward-model literature).
- **Every learned metric is gameable.** Reward-hacking, contamination and seed variance are the three failure modes to pre-register against.

---

## Image — alignment / prompt-following metrics

| Metric | Backbone / size | Local fit (12 GB) | What it measures / failure mode |
|---|---|---|---|
| **CLIPScore** | CLIP ViT-L/14, ~428M (<1 GB fp16) | Trivial, CPU-capable | Cosine text-image sim. Weak on compositionality, counting, negation; saturates; easy to game. Baseline only. |
| **VQAScore** | orig. CLIP-FlanT5-XXL ~11B; t2v_metrics v3.1 now uses VLM backbones (Qwen2.5-VL 3B/7B, Gemma-3-4b) | 3B–7B backbone quantized fits; XXL/40GB-class needs cloud | P(“Yes” \| “Does this image show {prompt}?”). SOTA text-image alignment, strong on compositional reasoning; the current default for alignment. Backing benchmark **GenAI-Bench** (1,600 compositional prompts) is now used by Google (Imagen 3/4), ByteDance, NVIDIA. |
| **GenEval** | object detector (Mask2Former/Detectron) + CLIP | Trivial GPU | Detection-based: single object, two-object, counting, colors, position, attribute binding. Objective and hard to game, but narrow (only detectable-object skills). **GenEval 2** (2026) addresses benchmark drift/saturation. |
| **DPG-Bench** | VLM/mLLM QA over dense prompts (avg 83.9 CLIP tokens) | needs a VLM | Dense-prompt fidelity; complements GenEval's short prompts. |
| **T2I-CompBench(++)** | BLIP-VQA / detector / CLIP per category | modest GPU | Attribute binding + relational/compositional. Category-specific evaluators; literal alignment. |

**Recommendation:** VQAScore (small Qwen-VL backbone) as the primary alignment number; GenEval as the objective, hard-to-game secondary; DPG/T2I-CompBench only if dense-prompt or compositional stress is the research question.

## Image — human-preference / aesthetic reward models

| Metric | Backbone / training | Size / local fit | Notes |
|---|---|---|---|
| **ImageReward** | BLIP (ViT-L + xformer), 137k expert comparisons | ~1 GB, trivial | Best faithfulness of the CLIP-class rewards (~65% pref-accuracy vs CLIP 54.8%). |
| **PickScore** | CLIP-H/14, 1M Pick-a-Pic crowd prefs | ~4 GB fp16, easy | Improves perceived quality; modest faithfulness gains. |
| **HPSv2** | OpenCLIP ViT-H/14, 798k debiased choices | ~4 GB fp16, easy | Standard preference score; widely reported. |
| **HPSv3** (ICCV 2025) | **Qwen2-VL-7B** VLM, uncertainty-aware ranking loss; HPDv3 = 1.08M pairs / 1.17M comparisons | ~16 GB fp16 → **needs 4-bit quant (~5–6 GB) or offload** to co-reside | Wide-spectrum (low→high quality); the current preference SOTA. Ships CoHP refinement loop. Released 2025-08-06. |
| **LAION aesthetic v2** | CLIP ViT-L + linear head | <1 GB, trivial | Legacy aesthetic scalar; biased toward a specific "AI look". |
| **Aesthetic Predictor v2.5** | **SigLIP** (SoViT-400M) + MLP, Dec 2024 | <2 GB, trivial | 1–10 aesthetic scale, broader domains incl. illustration; 5.5+ = "great". |

**Key confound (verified):** optimizing ImageReward/CLIPScore improves text-image faithfulness *at the cost of aesthetics*; optimizing PickScore/HPSv2 improves perceived quality with only modest faithfulness gains. Always report an alignment metric AND a preference metric — a single scalar is reward-hackable.

## Image — distributional metrics (FID and its successors)

- **FID** (InceptionV3, ~27M — compute is trivial, *statistics* are the problem). Documented limits: needs **20k–50k samples** for stability; noisy and rank-reversing on small samples; Inception's ImageNet-1k features poorly represent modern T2I content; Gaussian assumption gives misleading scores; contradicts human raters and misses gradual improvement (CVPR 2024 "Rethinking FID").
- **KID** (Kernel Inception Distance, MMD-based) — unbiased, better for small samples than FID. Still Inception-featured.
- **CMMD** (CLIP-MMD, Google, CVPR 2024) — squared MMD over CLIP embeddings with RBF kernel; **unbiased, distribution-free, sample-efficient**, memory-efficient JAX impl (also a PyTorch port). The recommended distributional metric for a small-sample local lab.
- **CLIP-FID / SID (Skew Inception Distance)** — incremental fixes; less adopted than CMMD.

**Rule:** for <10k generated images, do not report FID as a point estimate. Use CMMD (or KID) with bootstrap CIs, or skip distributional metrics entirely in favor of per-image reward/alignment scores aggregated with CIs.

## VLM-as-judge patterns (image & video)

- **Pairwise > pointwise.** Pairwise scoring consistently beats pointwise across image gen/edit/video (2025–2026 studies). VLM judges "can rank but cannot score" — trust ordering, distrust absolute values.
- **Position bias** persists (~5%) even with explicit instruction → always **randomize order and swap-debias** (evaluate A/B and B/A, average). PairBench finds symmetry failures in nearly all VLMs.
- **Verbosity bias** has largely faded in current-gen judges (<0.011 on MT-Bench audits) but check per-model.
- **Perceptual judgment bias** — VLM judges can be fooled by low-level perturbations; recent work adds perceptual-perturbation reward modeling as a mitigation.
- Calibrate any judge against a small human-labeled anchor set before trusting it as a lab metric; report judge-model + version + prompt as part of the metric definition.

## Video

- **VBench** (CVPR 2024 Highlight, Vchitect) — **16 disentangled dimensions**: subject/background consistency, temporal flickering, motion smoothness, dynamic degree, aesthetic & imaging quality, object class, multiple objects, human action, color, spatial relationship, scene, temporal/appearance style, overall consistency. Uses a *pipeline* of specialist backbones (DINO, CLIP, LAION-aesthetic, MUSIQ, RAFT optical flow, AMT). Heavy but runs on a single mid-GPU; `pip install vbench`.
- **VBench++** (2024) — adds image-to-video + more dimensions.
- **VBench-2.0** (arXiv 2503.21755, Mar 2025; `pip install vbench2`) — **intrinsic faithfulness**: 5 categories (Human Fidelity, Controllability, Creativity, Physics, Commonsense), 18 fine-grained dims. Integrates **SOTA VLMs/LLMs as generalist judges** + specialist anomaly detectors → the heaviest tier; the VLM component is the cloud/offload pressure point.

## Audio

| Metric | Backbone | Local fit | Notes / failure mode |
|---|---|---|---|
| **FAD** | VGGish ~72M (default) or **CLAP/LAION-CLAP** ~190M | Trivial (CPU/GPU) | Reference-free distributional. **VGGish backbone correlates poorly with human perception** (<0.1 Spearman on environmental sound); switch to CLAP/PANNs backbones. Per-song FAD detects outliers. **KAD** (Kernel Audio Distance) is the unbiased MMD-based successor. |
| **CLAP-score** | LAION-CLAP ~190M | Trivial | Audio-text alignment (analog of CLIPScore); reference-free, correlates with perception for text-to-audio. |
| **UTMOS** | wav2vec2 SSL + BiLSTM, ~300M | Trivial, CPU-fine | Neural MOS proxy (naturalness). VoiceMOS-2022 winner; the default TTS MOS proxy. |
| **UTMOSv2** | EfficientNetV2 (spectrogram) + wav2vec2 SSL | Trivial | VoiceMOS-2024 Track1 SOTA (1st in 7/16 metrics). Best current single MOS predictor for high-quality synthetic speech. |
| **Speaker similarity (SIM)** | **ECAPA-TDNN** ~20M | Trivial | Cosine sim of speaker embeddings vs reference; voice-cloning fidelity. |
| **WER / intelligibility** | **Whisper-large-v3** ~1.5 GB | Fits easily | ASR transcription error rate. **Confound (2026):** best-of-N TTS eval is biased by ASR-family alignment — the TTS and the WER-ASR sharing lineage inflates scores. Fix by using an independent ASR. |
| **TTSDS2** (2025) | multi-factor benchmark | modest | Newer holistic TTS benchmark; consider as a suite rather than a single scalar. |

---

## Wiring into pre-registered experiments (the lab discipline)

1. **Two-axis rule (image/video):** pre-register one *alignment* metric (VQAScore or GenEval) + one *preference* metric (HPSv2/PickScore/ImageReward). Report both; a movement in one at the expense of the other is the signature of reward-hacking, not progress.
2. **Sample size + CIs.** Learned per-image scores (VQAScore, HPS, ImageReward) are per-sample → bootstrap CIs over the prompt set are cheap and mandatory. Distributional metrics (CMMD/KID) need enough samples; report the estimator's own variance. **N≥8 seeds** per generation config (ADR-004) because diffusion output is seed-sensitive; the metric's between-seed variance often exceeds the model-vs-model gap.
3. **Never a bare FID.** If a distributional number is needed at <10k samples, use CMMD/KID with a CI and state the sample count.
4. **Judge metrics are versioned artifacts.** Pin VLM-judge model + version + exact rubric prompt in the pre-registration; randomize pair order + swap-debias; anchor to a human-labeled calibration subset. Treat the judge as software under configuration control.
5. **Contamination / gaming (per-metric):**
   - CLIPScore/PickScore/HPS: directly optimizable → if the generator was RLHF'd on the *same* reward model, that metric is contaminated for eval. Hold out a different preference model.
   - GenEval: bounded skill set → models can overfit "detectable object" prompts; pair with dense-prompt (DPG) coverage.
   - FAD/FID: reference-set choice determines the score → fix and document the reference set; report the backbone.
   - WER for TTS: use an ASR from a different family than any ASR in the TTS training loop.
   - Benchmark drift/saturation: GenEval→GenEval 2, VBench→VBench-2.0 exist because the originals saturated; check you're on the current version.

---

## Sources
- [HPSv3 project page](https://mizzenai.github.io/HPSv3.project/), [arXiv 2508.03789](https://arxiv.org/abs/2508.03789), [HF weights](https://huggingface.co/MizzenAI/HPSv3) — ICCV 2025 primary source; Qwen2-VL-7B backbone, dataset sizes, release date.
- [VQAScore project](https://linzhiqiu.github.io/papers/vqascore/), [arXiv 2404.01291](https://arxiv.org/abs/2404.01291), [t2v_metrics repo](https://github.com/linzhiqiu/t2v_metrics) — primary; backbones, VRAM note ("most models need 40GB+, use qwen3-vl-2b for limited VRAM"), GenAI-Bench adoption.
- [ImageReward arXiv 2304.05977](https://arxiv.org/pdf/2304.05977); reward-model comparison figures via [ReNO](https://arxiv.org/html/2406.04312v1) and [Beyond Text-Image Alignment](https://arxiv.org/pdf/2507.19002) — preference-accuracy numbers and the faithfulness-vs-aesthetic tradeoff.
- [Aesthetic Predictor v2.5 repo](https://github.com/discus0434/aesthetic-predictor-v2-5/) — SigLIP backbone, scale, Dec 2024 release.
- [Rethinking FID (CVPR 2024)](https://openaccess.thecvf.com/content/CVPR2024/papers/Jayasumana_Rethinking_FID_Towards_a_Better_Evaluation_Metric_for_Image_Generation_CVPR_2024_paper.pdf), [arXiv 2401.09603](https://arxiv.org/abs/2401.09603), [CMMD PyTorch port](https://github.com/sayakpaul/cmmd-pytorch) — FID limits (20k–50k sample requirement, rank reversal) and CMMD definition; authoritative.
- [GenEval 2: Addressing Benchmark Drift](https://www.researchgate.net/publication/398851070) and DPG/T2I-CompBench descriptions via [UniGenBench++](https://arxiv.org/html/2510.18701) / [SnapGen](https://arxiv.org/pdf/2412.09619) — benchmark task definitions and token-length stats.
- [VBench project](https://vchitect.github.io/VBench-project/) + [repo](https://github.com/Vchitect/VBench) (CVPR 2024, 16 dims); [VBench-2.0 arXiv 2503.21755](https://arxiv.org/abs/2503.21755) + [project](https://vchitect.github.io/VBench-2.0-project/); [VBench++ arXiv 2411.13503](https://arxiv.org/html/2411.13503v1) — primary; dimension lists, VLM-judge integration.
- [Frechet Audio Distance overview](https://www.emergentmind.com/topics/frechet-audio-distance-fad) + [Adapting FAD for music](https://www.researchgate.net/publication/379817367) — VGGish-vs-CLAP backbone correlation, KAD, per-song FAD (secondary aggregator, but cites primary studies).
- [UTMOSv2 repo](https://github.com/sarulab-speech/UTMOSv2) + [HF](https://huggingface.co/sarulab-speech/UTMOSv2), [T05 system arXiv 2409.09305](https://arxiv.org/pdf/2409.09305) — VoiceMOS-2024 results; primary.
- [Best-of-N TTS eval confounded by ASR family (arXiv 2607.08256)](https://arxiv.org/html/2607.08256v1), [TTSDS2 (arXiv 2506.19441)](https://arxiv.org/html/2506.19441v2) — WER/SIM definitions and the ASR-family confound.
- [VLM Judges Can Rank but Cannot Score (arXiv 2604.25235)](https://arxiv.org/html/2604.25235), [LLM-Judge bias guides 2026](https://futureagi.com/blog/evaluating-llm-judge-bias-mitigation-2026/), [Perceptual judgment bias (arXiv 2606.02578)](https://arxiv.org/pdf/2606.02578) — position/verbosity/perceptual bias, pairwise>pointwise, swap-debias.

*Confidence: high on model families, sizes, release dates, and FID/CMMD/FAD facts (primary sources). Medium on exact fp16 VRAM figures for HPSv3/VQAScore backbones — derived from parameter counts, not measured on-box; verify empirically before pre-registration. Gaps: no on-3080-Ti throughput numbers found for the metric encoders (they are cheap relative to generation, so unlikely to bottleneck); GenEval 2 details are from a single secondary source pending the primary paper.*
