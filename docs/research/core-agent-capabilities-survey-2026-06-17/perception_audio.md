---
doc_id: core-agent-capabilities-survey-2026-06-17-perception-audio
title: 'Audio Perception for Agents: State of the Field (2024-2026)'
zone: lab
kind: guide
status: active
owner: m
created: '2026-06-17'
last_updated: '2026-06-17'
tags:
- lab
- research
- survey
---

# Audio Perception for Agents: State of the Field (2024-2026)

## Executive Summary

Audio perception in agentic AI has shifted from "transcribe-then-LLM" pipelines to native audio-in language models that reason over speech, prosody, and acoustic context end-to-end. Three forces drive the shift: (1) Whisper-class STT is now commoditized and runs in real time on commodity hardware; (2) frontier multimodal models (Gemini 2.5, GPT-4o, Voxtral) ingest raw audio tokens, eliminating transcription loss; (3) speech-to-action agents that bypass text entirely are appearing in production, particularly in voice assistants and contact-center automation.

## 1. Speech-to-Text: Whisper and its Successors

OpenAI's **Whisper** (v3-large, late 2023) remains the open-weights baseline. Its encoder-decoder transformer, trained on 680k hours of weakly-supervised multilingual audio, set WER baselines that the field still references. In 2024-2025 the action moved to derivatives:

- **Distil-Whisper** (HuggingFace): 6× faster, 49% smaller, within 1% WER of large-v3 on out-of-distribution speech. Enables real-time streaming on a single 3080-class GPU.
- **WhisperX**: adds forced alignment via wav2vec2 plus VAD-based chunking, producing word-level timestamps that Whisper's native decoder hallucinates. Standard for any downstream task needing time alignment (subtitle generation, diarization, agent timing).
- **Faster-Whisper / CTranslate2**: int8 quantized inference, ~4× speedup with negligible accuracy loss. Real-time factor (RTF) below 0.1 on consumer GPUs.
- **Whisper-large-v3-turbo** (Sept 2024): 4 decoder layers instead of 32, ~8× faster than v3 with comparable WER on most languages.

WER on LibriSpeech-clean has saturated near human parity (~2-3%); 2024-2026 progress is on noisy/accented/domain-shifted speech, code-switching, long-form, and non-English. NVIDIA's **Canary-1B** (2024) and **Parakeet-TDT** (2024-25) topped the HuggingFace Open ASR Leaderboard with WER ~6-7% averaged across the leaderboard suite, beating Whisper-large-v3 while running 2-3× faster via TDT (token-and-duration transducer) decoding.

## 2. Native Audio LLMs: The Voxtral / Gemini / GPT-4o Generation

The decisive 2024-2026 architectural shift: instead of `audio → text → LLM`, models accept audio tokens directly into the LLM's context window.

**Voxtral** (Mistral, July 2025) ships in 3B (edge) and 24B (production) variants under Apache-2.0. Key properties: 32k context (~30 minutes audio), native multilingual ASR plus speech-grounded question answering, function calling triggered directly from spoken input, and summarization without an intermediate transcript. On FLEURS, Mistral reports Voxtral matching or beating Whisper-large-v3 while doing tasks Whisper structurally cannot (semantic Q&A over audio). For a 12 GB lab card, Voxtral-Mini-3B at int8 fits and is genuinely usable for local speech agents — a meaningful unlock.

**Gemini 2.0/2.5 audio** (Google) accepts up to ~9.5 hours of audio per request in the 2M-token context. The Live API exposes bidirectional streaming with sub-second latency and is the production substrate for Project Astra-style assistants. Gemini understands non-speech audio (music, ambient sound, laughter) and prosodic cues, not just lexical content. The 2.5 series added "audio-out" with controllable voice and emotion.

**GPT-4o and GPT Realtime** (OpenAI) introduced the speech-to-speech paradigm at scale (May 2024, refined through 2025-2026). Audio in, audio out, ~320ms median latency, with the model perceiving tone, pace, and background sound. The Realtime API exposes this with WebRTC/WebSocket transports. Voice Mode in ChatGPT became the reference UX for end users.

**Qwen2-Audio** and **Qwen2.5-Omni** (Alibaba, 2024-25) are the strong open-weights competitors, with similar speech-input + text-output capabilities and competitive AIR-Bench and MMAU scores. For lab work, Qwen2-Audio-7B-Instruct is the most accessible open baseline for "ask the model questions about an audio clip."

**Phi-4-multimodal** (Microsoft, 2025) added speech as a first-class input alongside vision and text, in a 5.6B model — notable because it ranked #1 on the OpenASR leaderboard at launch while remaining edge-deployable.

The strategic point for agent builders: a native audio LLM eliminates a whole class of cascading failures — punctuation/casing errors in STT corrupting downstream NLU, lost prosody dropping the intent signal, latency stacking through pipeline stages. The cost is provider lock-in or larger local models.

## 3. Real-Time STT and Streaming

Three patterns now dominate real-time speech for agents:

**Streaming Whisper variants.** **WhisperLive**, **whisper-streaming**, and **whisper_streaming** (Macháček et al., LocalAgreement-2 algorithm, 2023, still the dominant approach) achieve ~300ms latency by maintaining an audio buffer and emitting tokens once two consecutive decoder passes agree. The LocalAgreement-n family is the standard chunked-streaming approximation when the underlying model is non-streaming.

**Purpose-built streaming ASR.** NVIDIA NeMo's streaming Conformer/FastConformer-Transducer models offer true streaming with fixed lookahead. Deepgram's Nova-3 (2025) ships sub-300ms streaming WER competitive with Whisper-large.

**Speech-to-speech with no explicit ASR.** **Moshi** (Kyutai, late 2024) is the reference research artifact: a 7B full-duplex speech model with ~200ms theoretical and ~160ms practical latency. Two streams (user / model) run continuously, enabling true interruption and back-channeling. **Mini-Omni** (open-source, 2024) demonstrated the pattern at smaller scale. **Hume EVI** and **Sesame's CSM** (2025) productized emotionally-aware voice with similar latency budgets.

For lab agents on the 3080 Ti: faster-whisper-large-v3-turbo + Silero VAD + a small streaming buffer is the pragmatic stack — RTF ~0.05, sub-500ms perceived latency, hands-off operation. Moshi-class full-duplex on 12 GB is borderline (Moshi inference wants ~16 GB at fp16).

## 4. Speaker Diarization

"Who spoke when" is the persistent unsolved problem of meeting and multi-party audio.

- **pyannote.audio 3.x** (2024) remains the open-weights default: pipeline of segmentation → embedding → clustering, with DER around 9-12% on AMI and ~7% on AISHELL-4 in the standard benchmark setups.
- **NVIDIA Sortformer** (2024) is end-to-end neural diarization with permutation-invariant training, integrated with NeMo Canary for joint ASR+diarization. State-of-the-art on CALLHOME, DIHARD-III.
- **WhisperX + pyannote** is the practical recipe: Whisper transcribes, pyannote diarizes, then time-align with forced alignment to assign words to speakers. Most "meeting summarizer" startups ship some variant of this.
- **AssemblyAI** and **Deepgram** offer hosted diarization with continuously improving accuracy; for production agents that don't need on-prem, hosted is usually the right call as of 2025-26.

Open challenges: overlapping speech (cocktail party), unknown speaker count, speaker re-identification across sessions. Target-speaker ASR (TS-ASR) approaches — condition the ASR model on a speaker embedding — are gaining ground over the pipeline approach.

## 5. Prosody, Paralinguistics, Emotion

Lexical content is ~7% of communicative signal in many speech contexts (the often-misquoted Mehrabian figure overstates this, but the direction is right). Prosody — pitch contour, energy, timing, voice quality — carries intent, emotion, sarcasm, urgency, turn-taking cues.

Three streams of work:

**Paralinguistic feature extraction.** **openSMILE** (eGeMAPS feature set) remains the standard handcrafted baseline. Self-supervised models — **wav2vec 2.0**, **HuBERT**, **WavLM**, **WavLM-large**, and **EnCodec** representations — produce embeddings that downstream classifiers use for emotion (SER), age, gender, accent, speaker, intent. WavLM-large pretrained features are the de-facto baseline on the SUPERB benchmark.

**Emotion recognition.** MSP-Podcast and IEMOCAP remain the workhorse benchmarks. State of the art uses fine-tuned WavLM or HuBERT-large; unweighted accuracy on 4-class IEMOCAP sits around 75-80%. Cross-corpus generalization is poor, which limits production deployment. **Emotion2Vec** (2024) is the current open-weights pretrained emotion encoder of note.

**Native LLM prosody understanding.** This is the more interesting 2025-2026 direction: Gemini 2.5 Native Audio and GPT-4o can answer questions like "did the speaker sound frustrated?" or "is this person rushing?" without a separate SER head. The accuracy ceiling is unclear (no standard benchmark) but the integration win is large — a single model can route a frustrated customer to a human escalation based on tone alone.

For the lab, the deployable pattern is: WavLM-base embedding → small MLP classifier for specific paralinguistic targets (urgency, valence), running alongside ASR. Specific-purpose classifiers beat general SER models on production traffic.

## 6. Speech-to-Action Agents

The interesting agentic frontier: speech directly drives tool calls and software actions, with the LLM mediating but never producing user-facing text.

Architecture patterns observed in 2024-2026:

**Voice-first function calling.** Voxtral, Gemini Live, and GPT Realtime all support function/tool calling triggered from spoken input. The pattern: VAD detects speech → model processes audio → model emits tool_call → execution → optional spoken confirmation. Latency budget end-to-end ~800ms-1.5s for a single tool call is achievable.

**Pipeline agents.** STT (faster-whisper) → LLM with tools (Claude, GPT-4, local Qwen) → TTS (Kokoro-82M, XTTS-v2, Piper, ElevenLabs). Modular, debuggable, swap-friendly. Disadvantages: prosody dropped at STT boundary, latency stacking (often 2-3s p50). This is what most production "voice agents" still ship as of 2026 — companies like Vapi, Retell, Bland AI, LiveKit Agents wrap this stack.

**LiveKit Agents and Pipecat** are the dominant open frameworks for orchestrating realtime voice agents — VAD, turn detection, interruption handling, function-calling glue. LiveKit's WebRTC infrastructure handles transport. Pipecat's turn-detection model (Smart Turn, 2025) addresses one of the persistent UX problems: not interrupting the user mid-sentence.

**Full-duplex speech-to-speech.** Moshi, GPT Realtime, Sesame CSM. No explicit STT/TTS stages, model handles turn-taking implicitly. Best UX, hardest to debug, weakest tool-calling story as of mid-2026 because the speech-out path is not yet well-conditioned on tool_call tokens.

**Ambient / always-on agents.** Project Astra (Gemini), Rabbit r1, Humane Pin (now defunct). The hardware swing was premature; the software pattern — continuous audio + visual context, low-friction invocation — is correct and resurfacing as a smartphone OS feature in 2026.

## 7. Implications for Lab Agents

For the agent-lab program on a 3080 Ti, a defensible audio-agent stack as of 2026-06:

- **STT**: faster-whisper-large-v3-turbo int8 + Silero VAD. ~1 GB VRAM, RTF <0.1.
- **Native audio understanding** (when needed): Voxtral-Mini-3B int8 or Qwen2-Audio-7B int4. ~4-6 GB VRAM. Use for "answer questions about this clip" or "did the user sound urgent" without a separate SER model.
- **Diarization**: pyannote 3.x for offline; skip for single-speaker agents.
- **TTS**: Kokoro-82M (Apache, runs on CPU at real-time) for budget; XTTS-v2 for voice cloning; Piper for embedded. Skip TTS entirely for agents whose output is software actions, not speech.
- **Orchestration**: LiveKit Agents or Pipecat if real-time matters; otherwise a plain async loop is fine.

The remaining hard problems for deployable speech agents are not perception accuracy — that's largely solved at the lab's scale. They are: (1) turn detection that doesn't cut the user off, (2) tool-calling reliability conditioned on noisy real-world speech, (3) recovering gracefully from STT errors mid-conversation, (4) prosody-aware routing (escalate frustrated callers) without a separate SER pipeline, (5) speaker identity persistence across sessions for personalization. These are the right places to put EXP effort.

Native audio LLMs are the clear long-term trajectory: they collapse the pipeline, capture prosody natively, and integrate cleanly with the tool-calling agentic loop that the rest of the lab stack is built around. The next 12 months should see the open-weights gap to GPT-4o/Gemini close further, making fully-local speech agents on a single 3080 Ti a realistic deployment target rather than a research curiosity.
