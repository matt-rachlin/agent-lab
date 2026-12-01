---
doc_id: diffusion-domain-survey-2026-07-15-audio-generation
title: 'Generative audio: music, SFX, speech, singing'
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

# Generative Audio (Diffusion / Flow-Matching) — Landscape for a 12 GB Ampere Local Stack

**Date:** 2026-07-15 · **Hardware frame:** 1× RTX 3080 Ti (12 GB, SM86, bf16 yes / FP8 no), 64 GB RAM, ~235 GB disk. **Conclusion up front:** essentially every open audio-diffusion model of interest is *small* by LLM standards (0.15–2.7 B params) and fits comfortably in 12 GB at bf16/fp16 — audio is disk- and latency-cheap, not VRAM-bound. The exceptions are the LLM-backbone *song* models (YuE, and the token-LM stage of CosyVoice) where context length, not weights, drives memory. The lab can run a full local audio-generation stack (music, SFX, foley-from-video, TTS, voice conversion) on this card with room to spare; cloud is only needed for the very newest large song models or for throughput.

---

## (a) Music (text/lyrics → full songs or clips)

| Model | Params | Disk (bf16) | VRAM inference | Output | SR / channels | License | Notes |
|---|---|---|---|---|---|---|---|
| **Stable Audio Open 1.0** | 1.21 B | ~4.6 GB | ~6 GB DiT + up to ~14.5 GB RAM VAE decode | ≤47 s | 44.1 kHz **stereo** | Stability **Community** (non-commercial in 1.0 card wording) | T5 text + DiT + autoencoder; instrumental/loops/SFX, weak on vocals |
| **Stable Audio 3.0** (Small/Medium open) | 459 M (Small/Small-SFX), 1.4 B (Medium), 2.7 B (Large, API-only) | Small ~1 GB, Medium ~3 GB | Small <2 GB, Medium ~4–6 GB | Small ≤2 min; Medium/Large >6 min (Large 6:20) | 44.1 kHz stereo | Stability **Community** (free <$1M rev; Enterprise above); Large not open | Released **2026-05-20**. Unified music+SFX+editing. Trained on licensed data. |
| **ACE-Step (v1 / v1.5)** | v1 3.5 B-class DiT; v1.5 1.7 B Qwen LM + DiT (XL adds 4 B DiT) | v1.5 base ~4–7 GB | **<4 GB** base; XL ≥12 GB w/ offload | up to 4 min | 44.1 kHz stereo | **Apache-2.0** (fully commercial) | DCAE + linear transformer; ~20 s/4-min song on A100, <10 s on 3090. **LoRA-trainable from a few songs.** RapMachine/StemGen/Singing2Accom variants. v1.5 released 2026-01-28. |
| **DiffRhythm / DiffRhythm+ / DiffRhythm2** | ~1.1 B (DiffRhythm+) | ~2–4 GB | fits 12 GB easily | up to **4 min 45 s** | 44.1 kHz stereo | Apache-2.0 (code); check weights | Latent-diffusion full song (lyrics + style prompt) in ~10 s; 16-layer LLaMA-style DiT. Fast, simple pipeline. |
| **YuE** | ~7 B-class LM (two-stage token LM, not diffusion) | large | 8 GB VRAM w/ quantized (deepbeepmeep **YuEGP** "GPU-poor" fork); ≥80 GB for many sessions | up to ~5 min | 44.1 kHz | Apache-2.0 | Lyrics→song, Suno-like quality. AR token-LM (not flow), so heavier + slower than DiffRhythm/ACE-Step. Runs on 12 GB only via the GP fork + quant. |
| **JASCO** (Meta/AudioCraft) | 400 M / 1 B | small | fits easily | ~10 s clips | 32 kHz | code MIT, weights CC (non-commercial) | Flow-matching + **temporal control**: chords, melody, drums, audio. Best for *controllable* short music, not full songs. |
| **MusicGen** (older, 2023, AR) | 300 M–3.3 B | — | fits | ~30 s (extendable) | 32 kHz | code MIT / weights CC-BY-NC | Baseline; superseded on quality by the above. |

**Music takeaways:** For a 12 GB card the sweet spot is **ACE-Step (Apache-2.0, <4 GB, LoRA-trainable)** and **DiffRhythm** (fast full-length). **Stable Audio 3.0 Small/Medium** are strong, license-clean-on-training-data, and open — but the community license restricts commercial use above $1M revenue (fine for lab R&D). YuE is the highest-ceiling open *song* model but is an AR token-LM that only fits via the quantized GPU-poor fork.

---

## (b) Sound effects / Foley (text→SFX, and video→audio)

| Model | Params | VRAM | Output | SR / ch | License | Notes |
|---|---|---|---|---|---|---|
| **Stable Audio Open Small** | **341 M** | <2 GB (runs on **Arm CPU / phones**) | ≤11 s | 44.1 kHz stereo | Stability Community (free <$1M rev) | 10 s of audio in ~7 s on mobile; near-real-time on GPU. Great local SFX/loops. Released 2025-05 with Arm. |
| **Stable Audio 3.0 Small-SFX** | 459 M | <2 GB | ≤2 min | 44.1 kHz stereo | Stability Community | Purpose-built SFX variant, 2026-05. |
| **TangoFlux** | **515 M** | ~2–3 GB | ≤30 s | 44.1 kHz (mono) | **research / non-commercial** (training data derived — verify before commercial use) | Flux-style MMDiT+DiT, flow matching + CLAP-ranked DPO. 30 s in 3.7 s on A40; 25–50 steps. ICLR 2026. Very strong text→SFX faithfulness. |
| **AudioLDM 2** | ~350 M–750 M (variants) | ~3–4 GB | ~10 s | 16 kHz (upsampled) | CC-BY-NC (non-commercial) | 2023-era; latent diffusion, general audio + speech + music. Lower SR; largely superseded by TangoFlux / Stable Audio Open for quality. |
| **MMAudio** (Sony/HKUST) | **157 M** (also larger variants) | ~2–4 GB | 8 s (extendable) | — | MIT / open | **Video→audio (foley) SOTA.** MM-DiT with CLIP + Synchformer sync features; 8 s clip in 1.23 s. Frame-level A/V synchronization. CVPR 2025. Best local foley-from-video. |
| **AudioX** (HKUST) | DiT (~1 B-class) | fits 12 GB | variable | 44.1 kHz | open (HF: HKUSTAudio/AudioX) | **Anything-to-audio**: text/video/image/audio → audio or music, inpainting/completion. Unified but jack-of-all-trades; MMAudio still leads pure V2A sync. Mar 2025. |

**SFX/Foley takeaways:** **Stable Audio Open Small** (341 M, CPU-capable) for cheap text→SFX; **MMAudio** (157 M) for video→foley with tight sync; **TangoFlux** for the highest-fidelity text→SFX *but flag the non-commercial license*. All fit trivially on 12 GB.

---

## (c) Speech — what diffusion / flow-matching adds over the lab's XTTS-v2

The lab already runs **XTTS-v2** (autoregressive, 24 kHz, good multilingual cloning). Diffusion / flow-matching TTS adds: (1) **no AR error accumulation** → more stable on long passages; (2) **constant time-to-first-audio** regardless of length; (3) often better zero-shot clone fidelity from very short refs. Trade-off: needs N sampling steps (though sway-sampling / distillation cut this to ~7 steps).

| Model | Type | Params | VRAM | Clone ref | SR | License | Notes |
|---|---|---|---|---|---|---|---|
| **F5-TTS** | Flow-matching DiT | ~500 M | **2–3 GB** (fp16) | 5–15 s | 24 kHz | code MIT / weights CC-BY-NC (Emilia data) | Rivals ElevenLabs on clone fidelity. Sway sampling → **7-step, RTF 0.03 on 3090**. E2-TTS = encoder-free variant. **Best drop-in diffusion TTS for 12 GB.** Fine-tunable. |
| **E2-TTS** | Flow-matching (grapheme-direct) | ~similar | 2–3 GB | 5–15 s | 24 kHz | research | Simpler than F5, feeds graphemes directly; lower hallucination on long text. |
| **MaskGCT** (Amphion) | Masked generative codec transformer (NAR, diffusion-like) | **2.2 B** | ~6–8 GB | short | — | code MIT / weights CC-BY-NC | Two-stage semantic→acoustic token gen; strong zero-shot. Heavier than F5. ICLR 2025. |
| **CosyVoice 2** | LLM (Qwen2.5-0.5B) + **flow-matching** token→mel | 0.5 B | ~3–4 GB | short | 24 kHz | Apache-2.0 | Streaming, bilingual+, instruction control. Token-LM stage is the memory driver. |
| **CosyVoice 3** | same, scaled | **1.5 B** | ~5–6 GB | short | 24 kHz | Apache-2.0 (Fun-CosyVoice3-0.5B-2512 on HF) | Released **2025-12-15**; 1M hrs, 9 langs + 18 dialects; better prosody. Fits 12 GB. |
| **Chatterbox** (Resemble AI) | Llama-arch backbone (0.5 B) | 0.5 B | ~2–3 GB | few sec | **MIT** | Emotion-exaggeration control; 23-lang multilingual (2025-09); built-in PerTh watermark. Chatterbox **Turbo** = faster. Very permissive license — good default. |

**Speech recommendation:** Add **F5-TTS** as the diffusion complement to XTTS-v2 — best clone fidelity, 2–3 GB, 7-step fast sampling, fine-tunable. Add **Chatterbox (MIT)** where license cleanliness + emotion control matter. **CosyVoice 3 (Apache-2.0)** for multilingual/dialect + streaming. Note F5/MaskGCT weights are **CC-BY-NC** (Emilia dataset) — Chatterbox and CosyVoice are the commercially-clean options.

---

## (d) Voice conversion & singing

| Model | Task | Params | VRAM | License | Notes |
|---|---|---|---|---|---|
| **Seed-VC** (Plachtaa) | Zero-shot VC + **singing VC**, real-time | small (DiT diffusion core) | ~3–4 GB | open (GitHub) | Diffusion-transformer VC; interchangeable content encoders (XLSR/Whisper/HuBERT) + BigVGAN/HIFT vocoder. **F0 conditioning + semitone shift** for singing; beats RVCv2-f0 on M4Singer. Knobs: diffusion-steps, CFG, F0. Real-time capable. |
| **RVC (v2)** | Voice conversion (trained per-voice) | small | ~2–4 GB | MIT-ish | Mature, huge community, needs per-voice training. Baseline; Seed-VC is zero-shot alternative. |
| **DiffSinger / DiTSinger** | Singing voice **synthesis** (score→vocals) | small–mid | fits | open (MIT/Apache per repo) | DiffSinger (AAAI-2022, OpenVPI-maintained, 4.7k★) is the standard diffusion SVS; **DiTSinger** (ICASSP 2026) scales it with a diffusion transformer + implicit alignment. Needs musical score input (not lyrics-only). |
| **ACE-Step Singing2Accom / RapMachine** | vocal↔accompaniment, lyric2vocal | (see music) | <4 GB | Apache-2.0 | Singing capabilities bundled in the ACE-Step app map. |

**Singing takeaways:** For **singing voice *conversion*** use **Seed-VC** (zero-shot, real-time, F0-aware) — strictly better UX than training RVC per voice. For **singing *synthesis* from a score**, DiffSinger/DiTSinger. For **lyrics→full song with vocals**, that's the music section (DiffRhythm / ACE-Step / YuE), not a dedicated SVS model.

---

## Cross-cutting facts a planner must hold

- **Stability AI Community License terms (applies to Stable Audio Open, Open Small, and SA3 Small/Medium):** free for research + individuals + companies **under $1M annual revenue**; above that requires an Enterprise license. You own your outputs. SA1.0's original card said non-commercial; SA3 explicitly grants commercial use under the community tier. **ACE-Step (Apache-2.0), Chatterbox (MIT), CosyVoice (Apache-2.0), MMAudio (MIT)** are the fully-permissive alternatives.
- **CC-BY-NC weights (non-commercial):** F5-TTS, MaskGCT, AudioLDM2, MusicGen weights, likely TangoFlux — fine for lab research, not for shipped commercial assets.
- **Sample rate:** music/SFX models are 44.1 kHz stereo; most TTS/VC are 24 kHz mono. XTTS-v2 stays 24 kHz.
- **Disk:** the entire recommended stack (SA-Open-Small, ACE-Step, DiffRhythm, MMAudio, F5-TTS, Seed-VC, Chatterbox) is well under ~40 GB total — trivial against the 235 GB budget.

---

## Sources

- [Stability AI — Stable Audio Open Small + Arm](https://stability.ai/news/stability-ai-and-arm-release-stable-audio-open-small-enabling-real-world-deployment-for-on-device-audio-control) — vendor announcement (341 M, license, mobile speed).
- [HF: stabilityai/stable-audio-open-small](https://huggingface.co/stabilityai/stable-audio-open-small) — primary model card.
- [HF: stabilityai/stable-audio-open-1.0](https://huggingface.co/stabilityai/stable-audio-open-1.0) + [VRAM discussion](https://huggingface.co/stabilityai/stable-audio-open-1.0/discussions/3) — 1.21 B, VRAM, license.
- [Stability AI — Stable Audio 3.0](https://stability.ai/news-updates/meet-stable-audio-3-the-model-family-built-for-artistic-experimentation-with-open-weight-models) + [HF stable-audio-3-medium](https://huggingface.co/stabilityai/stable-audio-3-medium) + [the-decoder coverage](https://the-decoder.com/stability-ai-launches-stable-audio-3-0-with-up-to-six-minute-tracks-and-open-weights/) — SA3 family, params, lengths, open-weight tiers (vendor + secondary).
- [ACE-Step GitHub](https://github.com/ace-step/ACE-Step) + [ACE-Step-1.5](https://github.com/ace-step/ACE-Step-1.5) + [project page](https://ace-step.github.io/) — Apache-2.0, <4 GB, LoRA, RapMachine. Authoritative repo.
- [DiffRhythm GitHub](https://github.com/ASLP-lab/DiffRhythm) + [arXiv 2503.01183](https://arxiv.org/abs/2503.01183) + [DiffRhythm+ 2507.12890](https://arxiv.org/pdf/2507.12890) — params, 4:45 length, latent diffusion. Primary.
- [YuE GitHub](https://github.com/multimodal-art-projection/YuE) + [YuEGP GPU-poor fork](https://github.com/deepbeepmeep/YuEGP) + [arXiv 2503.08638](https://arxiv.org/abs/2503.08638) — AR song model, 8 GB quantized. Primary.
- [JASCO — AudioCraft docs](https://github.com/facebookresearch/audiocraft/blob/main/docs/JASCO.md) + [arXiv 2406.10970](https://arxiv.org/abs/2406.10970) — 400 M/1 B, flow matching, temporal control, license. Primary.
- [TangoFlux GitHub](https://github.com/declare-lab/TangoFlux) + [arXiv 2412.21037](https://arxiv.org/abs/2412.21037) — 515 M, flow matching, 30 s/3.7 s. Primary (ICLR 2026).
- [MMAudio — CVPR 2025](https://openaccess.thecvf.com/content/CVPR2025/html/Cheng_MMAudio_Taming_Multimodal_Joint_Training_for_High-Quality_Video-to-Audio_Synthesis_CVPR_2025_paper.html) + [Sony AI blog](https://ai.sony/blog/unlocking-the-future-of-video-to-audio-synthesis-inside-the-mmaudio-model) — 157 M, V2A sync. Primary + vendor.
- [AudioX — HF HKUSTAudio/AudioX](https://huggingface.co/HKUSTAudio/AudioX) + [arXiv 2503.10522](https://arxiv.org/html/2503.10522v3) — anything-to-audio DiT. Primary.
- [F5-TTS topic overview](https://www.emergentmind.com/topics/f5-tts) + [Cross-Lingual F5-TTS arXiv 2509.14579](https://arxiv.org/abs/2509.14579) — 500 M, 2–3 GB, 7-step RTF 0.03. Secondary + primary.
- [MaskGCT — ICLR 2025 (OpenReview)](https://openreview.net/pdf?id=ExuBFYtCQU) + [aimodels.fyi](https://www.aimodels.fyi/models/huggingFace/maskgct-amphion) — 2.2 B, masked codec transformer.
- [CosyVoice GitHub](https://github.com/FunAudioLLM/CosyVoice) + [CosyVoice 3 page](https://funaudiollm.github.io/cosyvoice3/) + [HF Fun-CosyVoice3-0.5B-2512](https://huggingface.co/FunAudioLLM/Fun-CosyVoice3-0.5B-2512) — flow-matching TTS, 1.5 B, Dec 2025. Primary.
- [Chatterbox GitHub](https://github.com/resemble-ai/chatterbox) + [HF chatterbox-turbo](https://huggingface.co/ResembleAI/chatterbox-turbo) + [Resemble AI](https://www.resemble.ai/learn/models/chatterbox) — 0.5 B, MIT, emotion control. Primary + vendor.
- [Seed-VC GitHub](https://github.com/Plachtaa/seed-vc) + [arXiv 2411.09943](https://arxiv.org/pdf/2411.09943) + [EVAL.md](https://github.com/Plachtaa/seed-vc/blob/main/EVAL.md) — zero-shot VC + SVC, F0, M4Singer. Primary.
- [DiffSinger GitHub](https://github.com/MoonInTheRiver/DiffSinger) + [OpenVPI](https://github.com/openvpi) — diffusion SVS baseline. Primary.

### Confidence + gaps
- **High confidence:** param counts and licenses for Stable Audio family, ACE-Step, DiffRhythm, MMAudio, TangoFlux, Chatterbox, CosyVoice (all from vendor cards / repos / papers).
- **Medium / verify before commercial ship:** exact license of **TangoFlux weights** (training-data-derived NC likely, not directly confirmed on the card here); F5-TTS/MaskGCT are CC-BY-NC via Emilia. SA3 Small VRAM figures are inferred from param count, not a measured card number.
- **Unmeasured on 3080 Ti specifically:** most speeds cited are A100/A40/3090. 3080 Ti (SM86, same gen as 3090) should land within ~1.3–1.7× of 3090 numbers; treat as estimates, benchmark before relying.
