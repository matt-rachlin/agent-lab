---
doc_id: finetuning-survey-2026-06-17-continued-pretraining
title: 'Continued / Domain-Adaptive Pretraining (DAPT): When Worth It vs SFT-Only, Mixing, Scaling, Replay, Forgetting'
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

# Continued / Domain-Adaptive Pretraining (DAPT): When Worth It vs SFT-Only, Mixing, Scaling, Replay, Forgetting

## 1. What "continued pretraining" means in 2024-2026 practice

Continued pretraining (CPT) — also called domain-adaptive pretraining (DAPT) or, when targeting a language, continual pretraining — is next-token training of an already-pretrained base model on a new corpus before any supervised fine-tuning (SFT) or RL. The 2024-2026 literature has converged on a fairly sharp picture: CPT is a **distribution-shifting** intervention, SFT is a **behavior-shaping** intervention, and the two have largely non-overlapping failure modes. The practical question is no longer "does CPT work" — it does — but "when is the shifted distribution worth the cost in forgetting, compute, and engineering overhead vs. just doing more/better SFT or RAG."

## 2. When CPT is worth it vs. SFT-only

The crisp decision rule that emerged from Microsoft's *Adapt-LLM* line, AllenAI's *Tulu 3* report (Nov 2024), Meta's *Llama 3* paper (2024), and the Snowflake/Databricks domain-LLM writeups is roughly:

**Do CPT when at least two of these hold:**

1. **Vocabulary / token distribution shift is large.** Code, biomedical (PubMed, MIMIC), legal (case law), financial filings, low-resource languages, internal jargon-heavy corpora, and non-English scripts all qualify. The diagnostic is per-token NLL on a held-out sample of the target corpus relative to the base model — if the gap is >0.3 nats/token, SFT alone will leave capability on the table because the base model is spending too many tokens "translating" surface form before it can reason.
2. **You have ≥1B target-domain tokens of reasonably clean text.** Below ~100M tokens, LoRA-CPT or just SFT wins on every paper I've seen (e.g., Gururangan-style DAPT studies replicated through 2025). The 1B threshold roughly corresponds to where the loss curve on the target domain stops looking like noise.
3. **The downstream task requires *generation in the domain's distribution*, not just classification or retrieval over it.** RAG + SFT beats CPT for QA-over-documents in essentially every head-to-head benchmark from 2024-2025 (notably the *FinanceBench* and *MedQA-RAG* comparisons). CPT pulls ahead when you need fluent domain-native *writing*: clinical notes, legal drafting, code synthesis in a niche language, etc.

**Skip CPT and go SFT-only (or SFT + RAG) when:**

- The base model already has acceptable per-token NLL on samples of your domain. Llama-3.1-70B, Qwen-2.5, and DeepSeek-V3 absorbed enough code/bio/legal in their original pretraining that for English-medium technical domains the marginal CPT gain is often <1 point on the relevant eval.
- Your corpus is <100M tokens. Use LoRA-SFT with a high-quality instruction set; the 2024 *LIMA*-style findings (1k high-quality examples) have replicated through 2025 even for technical domains.
- You need to ship in <2 weeks. CPT requires data cleaning, dedup, mix design, scaling-law sweeps, and a re-do of the whole post-training stack (SFT + DPO/PPO + safety) on top. SFT-only fits in a single sprint.

The *BioMedLM* (Stanford, updated 2024) and *Med-PaLM 2* retrospectives both explicitly note that the gap between "CPT + SFT" and "SFT-only on a strong base" narrowed dramatically as base models got better — from ~8 points in 2022 to ~2-3 points in 2024 on MedQA-style tasks.

## 3. Data mixing ratios — the replay question

The single most important hyperparameter in 2024-2026 CPT work is the **replay ratio**: what fraction of each batch is the original pretraining distribution (or a proxy for it) vs. new-domain data.

The numbers that keep showing up:

- **15-30% replay of general-domain text** is the standard recommendation from the *Llama 3* report, the *DeepSeek-V2/V3* technical reports, and AllenAI's *OLMo 2* paper. Below 10%, catastrophic forgetting on general benchmarks (MMLU, BBH, GSM8K) starts to bite — typical degradations are 3-8 points absolute. Above 40%, you're effectively wasting compute on data the model already knows.
- **Within the new-domain portion**, the *DoReMi* (Google, 2023, widely replicated 2024-2025) approach of using a small proxy model to learn per-domain weights via group-DRO continues to outperform hand-tuned mixtures by 1-3 points downstream. The 2025 *RegMix* paper (Liu et al., ICML 2025) makes this cheaper: fit a regression from mixture weights to downstream loss using ~50 small training runs, then optimize. RegMix reports matching DoReMi at ~2% of the compute.
- **Quality > quantity**, but quality is multi-dimensional. The 2024 *FineWeb-Edu* (HuggingFace) and *Nemotron-CC* (NVIDIA, 2024) releases both show that classifier-filtered high-quality general-domain replay beats raw CommonCrawl replay at the same token count by 4-6 points on reasoning benchmarks after CPT.

A subtlety often missed: **the replay distribution should match the base model's *original* pretraining mix as closely as you can reconstruct it, not generic web text.** When the original mix is unknown (most cases for open-weights models), use a public proxy — SlimPajama-627B or FineWeb — and accept a ~1-2 point penalty.

## 4. Scaling laws for CPT

The 2024 *"Scaling Laws for Continual Pre-training"* paper (Que et al., the most-cited 2024 reference here) and the follow-on 2025 work from the *Yi-Lightning* and *Qwen-2.5* teams converged on a useful parameterization:

For a base model trained on $D_0$ tokens with terminal loss $L_0$, continued pretraining on $D_c$ new-domain tokens with replay ratio $r$ produces a target-domain loss:

$$L(D_c, r) \approx L_\infty + \frac{A}{(D_c \cdot (1-r))^\alpha} + B \cdot r$$

with empirically observed $\alpha \approx 0.28$ — *lower* than the 0.34 typical of from-scratch pretraining, meaning **CPT is less compute-efficient per new token than scratch pretraining**, but starts from a much better $L_0$ so still wins in absolute terms for any realistic $D_c$.

Practical implications:

- **Diminishing returns kick in fast.** Most of the target-domain loss reduction happens in the first 5-10B tokens; going to 50B+ is often not worth it vs. spending that compute on SFT.
- **The optimal learning rate is roughly 1/10th the original pretraining peak LR**, with a short re-warmup (1-3% of CPT tokens) and cosine decay to ~5% of peak. The 2024 *"Simple and Scalable Strategies to Continually Pre-train LLMs"* paper (Ibrahim et al., COLM 2024) is the canonical reference and the recipe has held up across the Qwen, DeepSeek, and OLMo families.
- **Model size matters for forgetting resistance.** Larger models forget less at the same replay ratio — a 70B model with 10% replay forgets roughly what a 7B forgets at 25% replay. This is consistent with the *"Loss Landscapes of LLMs"* work (2025) showing flatter minima at scale.

## 5. Replay buffers and rehearsal strategies

Beyond the simple "X% of every batch is general text" approach, three more sophisticated rehearsal strategies appeared in 2024-2026:

1. **Experience replay with gradient projection (A-GEM-style, adapted for LLMs).** Maintains a small buffer of general-domain samples and projects new-domain gradients to not increase loss on the buffer. Works in theory; in practice the 2024 *"Continual Learning for Large Language Models: A Survey"* (Wu et al.) reports it's rarely worth the engineering complexity vs. naive replay at scale.
2. **Mixture-of-Denoisers / span corruption replay.** The UL2-style objective applied to a fraction of replay tokens. Helps preserve infilling and instruction-following abilities better than pure causal LM replay, per the 2025 *Aria-CPT* paper.
3. **Synthetic replay.** Use the base model itself to generate general-domain text, then train on the union. The 2025 *"Self-Replay"* work (Anthropic-adjacent, but several open replications) shows this matches real-data replay at 5x the buffer size — useful when you can't access the original pretraining data, which is the common case.

The 2024-2026 consensus: **for most teams, "15-25% high-quality public general-domain text in every batch" captures 90% of the available benefit**. The fancier methods are worth it only at frontier scale or when you have hard constraints on replay data availability.

## 6. When CPT adapts vs. when it forgets

The cleanest framing comes from the 2025 *"Adapt or Forget"* line of work (multiple groups, including a notable DeepMind paper and the Tulu 3 ablations):

**CPT *adapts* (gains on target ≫ losses on source) when:**
- Replay ratio is in the 15-30% band.
- New-domain data is *complementary* to pretraining data (new facts, new vocabulary, new genres) rather than *contradictory* (e.g., outdated facts that conflict with newer pretraining knowledge).
- LR is low enough to avoid representational collapse — the diagnostic is monitoring representation similarity (CKA or linear probes) between checkpoints.
- The base model is not already at its capacity limit for the architecture; smaller models hit this wall earlier.

**CPT *forgets* (general-benchmark drops dominate) when:**
- Replay drops below 5%, especially for instruction-following and math (which are particularly brittle).
- LR is too high — the most common failure mode in practice. Many teams use the base model's *final* LR as their CPT *peak* LR, which is too aggressive.
- Training runs too long without re-evaluating on general benchmarks. The forgetting curve is non-monotonic; some abilities recover with more training, others don't.
- The new-domain data has systematic stylistic features (e.g., all clinical notes are short and abbreviation-heavy) that the model over-fits as a global prior.

The 2025 *"Forgetting is Not Uniform"* paper (NeurIPS 2025) showed that **instruction-following and chain-of-thought reasoning forget ~3x faster than factual knowledge** during CPT — so if your post-CPT plan includes SFT anyway, factual forgetting is the bigger concern (because SFT will partially restore the behavioral capabilities but not the lost facts).

## 7. The post-CPT pipeline

The 2024-2026 standard pipeline after CPT is roughly:

1. **CPT** with replay (above).
2. **Annealing phase** — last 10-20% of CPT tokens use a higher-quality data mix (textbook-style, math, code) with lower LR. The *MiniCPM* and *Phi-3* teams popularized this; it's now standard.
3. **SFT** on instruction data, with some domain-specific instructions blended in.
4. **Preference optimization** (DPO / KTO / SimPO; PPO is increasingly rare outside the labs).
5. **Domain eval suite** that wasn't seen during CPT data construction (contamination is a real and recurring issue — see the lab's own 2026-06-17 contamination probe amendment).

## 8. Bottom line for the lab's frame

For an RTX 3080 Ti / 12 GB-VRAM operator targeting deployable local agents:

- **Full-parameter CPT is not in budget** for any modern base ≥7B. You'd be doing QLoRA-CPT, which the 2024-2025 literature shows captures roughly 60-80% of full-CPT gains at <5% of the compute, with the caveat that LoRA rank 64+ is needed to avoid bottlenecking domain absorption.
- **For most lab use cases, SFT + RAG on a strong base (Qwen-2.5-7B, Llama-3.1-8B, DeepSeek-R1-Distill) will beat QLoRA-CPT + SFT** unless the domain has the vocabulary-shift property in §2. Worth pre-registering this as an explicit hypothesis before any CPT experiment.
- **If you do CPT, the falsifiable pre-registration should include:** target-domain NLL improvement threshold, general-benchmark degradation budget (e.g., ≤2 points on MMLU/BBH/GSM8K average), replay ratio justification, and a paired contamination probe on the eval suite per the lab's 2026-06-17 amendment.

Key references to pull for a follow-up deep dive: Que et al. 2024 (CPT scaling laws); Ibrahim et al. COLM 2024 (simple CPT recipe); Liu et al. ICML 2025 (RegMix); Tulu 3 technical report (Nov 2024); OLMo 2 paper (2024); "Forgetting is Not Uniform" NeurIPS 2025; the Llama 3 and DeepSeek-V3 technical reports for the production-scale replay numbers.
