---
doc_id: finetuning-survey-2026-06-17-data-curation
title: 'Data Curation for Fine-Tuning: Quality, Quantity, and the 2025-2026 Frontier'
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

# Data Curation for Fine-Tuning: Quality, Quantity, and the 2025-2026 Frontier

## Executive Summary

The 2025-2026 period has crystallized what was previously contested: **for fine-tuning small-to-mid scale models, data quality dominates quantity by a wide margin**, but only when "quality" is operationally defined. The field has moved beyond LIMA-style aphorisms ("less is more") into a more nuanced position — quality matters most for capability targeting, while quantity still matters for robustness and generalization breadth. Meanwhile, deduplication has bifurcated into syntactic (MinHash) and semantic (SemDedup, D4) pipelines that are now considered table stakes. Contamination filtering has become a publishing requirement after the wave of leakage scandals in 2024-2025. Synthetic data scaled from Phi-1 (2023) into industrial pipelines (Phi-4, Nemotron-CC, Llama-Nemotron) that now produce the majority of fine-tuning tokens at frontier labs. This report synthesizes the state of practice as of mid-2026.

## Quality vs. Quantity

The dominant 2025 result, replicated across multiple labs, is that **for SFT (supervised fine-tuning) of a strong base model, 1K-10K carefully curated examples typically match or beat 100K+ uncurated examples** on downstream benchmarks — provided the small set has high diversity and the base model already possesses the latent capability being elicited. This was the LIMA hypothesis (Zhou et al., 2023), now repeatedly validated.

The 2025 nuances:

- **LIMA's limits.** The "1K is enough" claim holds for instruction-following style and format alignment. It does NOT hold for new capability acquisition (e.g., teaching a base model to do tool use it has never seen, or domain-specific reasoning chains). For these, the threshold rises into the 10K-100K range with diminishing returns past 100K for most narrow tasks.
- **Quality dimensions.** Modern curation pipelines decompose quality into: (1) instruction complexity, (2) response correctness, (3) format/style consistency, (4) coverage of intent space, (5) absence of refusals/hedging where unwanted. Single-axis filtering (e.g., perplexity-only) is now considered insufficient.
- **The IFEval / MT-Bench split.** Curation that optimizes for IFEval (instruction-following) often slightly degrades MT-Bench (multi-turn quality), revealing that "quality" is task-relative. Modern pipelines hold out both.
- **Reasoning data has its own scaling law.** Post-DeepSeek-R1 (Jan 2025), the dominant view is that long-CoT reasoning traces scale differently — quality of the trace (correct intermediate steps, productive backtracking) matters more than raw count, but counts of 100K-1M are still needed because correctness signal is sparse. The OpenThoughts (Feb 2025) and s1 (Feb 2025) results showed 1K curated reasoning traces from Gemini/R1 can reach competitive math scores on Qwen base models, but only because the traces themselves are extraordinarily dense.

The s1 paper specifically — "Simple test-time scaling" (Muennighoff et al., 2025) — demonstrated that **1,000 carefully selected reasoning traces** plus a budget-forcing inference technique reached o1-preview-level math performance on Qwen2.5-32B-Instruct. This has become the canonical "less is more" reference for the reasoning era, replacing LIMA.

## Deduplication

Deduplication is no longer optional. The 2025 standard pipeline does both syntactic and semantic dedup.

### MinHash + LSH (syntactic)

The canonical pipeline (used by RefinedWeb, FineWeb, Dolma, RedPajama-v2):

- Compute MinHash signatures over n-gram shingles (typically 5-grams of words, 13-grams of bytes).
- Use Locality-Sensitive Hashing (LSH) with ~9-14 bands at threshold ~0.7-0.8 Jaccard similarity.
- Cluster near-duplicates and keep one exemplar per cluster.

**FineWeb-Edu (Penedo et al., 2024) and FineWeb-2 (2025)** established that aggressive global MinHash dedup (across the entire corpus, not per-snapshot) gives stronger downstream models than per-snapshot dedup, despite removing more data — counter to earlier intuitions. This was a significant 2024 finding that has settled the question.

For SFT data specifically, MinHash is run between candidate examples AND against the eval suites (BBH, MMLU, GSM8K, HumanEval, MATH, GPQA) — this is now the standard contamination check.

### SemDedup (semantic)

Abbas et al. (Meta, 2023, refined 2024) introduced semantic deduplication:

- Embed each document (typically with a small sentence encoder — `all-MiniLM-L6-v2` or similar, increasingly with stronger encoders like `bge-m3` in 2025).
- Cluster with k-means (k ~ √N is a common heuristic).
- Within each cluster, compute pairwise cosine similarity and remove near-duplicates above a threshold (typically 0.85-0.95).

SemDedup catches paraphrases and translations that MinHash misses. For instruction data, this is critical because many synthetic generators produce semantically-identical instructions with surface-level rewording.

### D4 (Tirumala et al., 2023)

D4 combines SemDedup with SSL prototypes to additionally remove "redundant" (not just duplicate) examples — examples that are too close to the cluster centroid and thus add little information. Reported ~20% pretraining efficiency gain. For 2025-2026 SFT pipelines, D4-style "diversity selection" appears in DEITA, INSTAG, and the Nemotron-4 340B post-training pipeline.

### The 2025-2026 consensus pipeline

1. Exact-match dedup (hash on normalized text).
2. MinHash + LSH near-dup (Jaccard ~0.7-0.8).
3. SemDedup with a strong sentence encoder (cosine ~0.9).
4. Optional: D4-style diversity pruning or coreset selection.
5. Eval-suite contamination check (next section).

## Contamination Filtering

After the GSM8K, MMLU, and HumanEval contamination scandals of 2024 (Phi-3, Mistral-large, several Chinese open models all caught with eval leakage), contamination filtering became a publishing requirement at NeurIPS/ICML 2025.

### Detection methods

- **N-gram overlap** (the original LLaMA-2 method): flag any training document containing a 13-gram from any eval question or answer. Simple, cheap, high recall, low precision.
- **PaCoST** (EMNLP 2024): paired confidence on original vs. perturbed eval items. If the model is significantly more confident on the originals, contamination is implied. Requires n≥50 per category for statistical power; n≥100 is the 2025-2026 standard, n=400 ideal.
- **Min-K% Prob** (Shi et al., 2024): for a candidate eval item, look at the lowest-probability tokens under the model. Uncontaminated items have lower min-k% probability than contaminated ones.
- **DE-COP** (Duarte et al., 2024): multiple-choice probe asking the model to distinguish original eval text from paraphrases.
- **LLM-as-judge contamination scoring**: a strong model (Claude/GPT-4 class) evaluates whether a training document is semantically equivalent to an eval item. Expensive but high precision.

### Filtering pipelines

For SFT data, the 2025 standard is:

1. Hash-based filter against verbatim eval questions and answers.
2. N-gram (13-gram) overlap against eval suites.
3. SemDedup against eval embeddings at a tight threshold (~0.95).
4. For high-stakes claims (paper, leaderboard submission): PaCoST or DE-COP on the trained model.

Many groups now publish a `contamination-report.md` alongside model cards detailing which eval suites were filtered against and at what threshold. This is the direction the field is moving — contamination is now considered a reproducibility issue, not just an ethics issue.

## Synthetic Data (Phi-style and Successors)

The Phi line (Microsoft, 2023-2025) established that **synthetic "textbook-quality" data** could produce small models punching far above their weight on benchmarks. The trajectory:

- **Phi-1 (2023)**: 1.3B model trained on synthetic Python textbooks + filtered code. Beat much larger models on HumanEval.
- **Phi-2 (2024)**: 2.7B, generalized the approach beyond code.
- **Phi-3 (2024)**: scaled the synthetic pipeline; first to face serious contamination concerns.
- **Phi-4 (Dec 2024)**: 14B, ~40% of training tokens were synthetic, generated using GPT-4o with elaborate prompt scaffolding (problem rewriting, multi-perspective generation, validation chains).

### What "Phi-style" actually means in 2026

A maturing recipe:

1. **Seed selection.** Curate a seed set of high-quality real documents (textbooks, academic papers, top-tier code, well-formed Q&A).
2. **Transformation prompts.** Use a strong model (GPT-4o, Claude Opus, Gemini Ultra, increasingly Llama-405B and Qwen-72B for OSS pipelines) to rewrite seeds into pedagogically-clearer versions, generate exercise/solution pairs, produce dialogues, vary difficulty.
3. **Multi-stage filtering.** LLM-as-judge quality scoring, perplexity filtering, instruction-complexity scoring (INSTAG / DEITA), diversity selection (SemDedup + clustering).
4. **Verification loops for verifiable domains.** Code: execute and check; math: symbolic check or self-consistency; factual: retrieve-and-verify. This is where MetaMath, MAmmoTH, OpenMathInstruct-2, and the AceMath/AceReason pipelines diverged from generic synthetic generation.
5. **Persona / topic seeding.** Persona Hub (Tencent, 2024) — 1B personas seeded into synthetic generation prompts to ensure diversity. Now standard.

### Industrial synthetic pipelines (2025-2026)

- **Nemotron-4 340B (NVIDIA, 2024)** was released specifically as a synthetic-data generator with a permissive license. Used for Llama-3.1-Nemotron and many downstream.
- **Nemotron-CC (2025)** rewrote Common Crawl with NeMo-Curator + Llama-405B to produce a 6.3T-token rewritten corpus.
- **Llama-Nemotron (2025)** combined Llama-3 backbones with extensive synthetic reasoning data and showed competitive results with closed reasoning models.
- **OpenMathInstruct-2 (2024) and AceMath (2025)** for math; AceCoder (2025) for code.

### The synthetic data risk

**Model collapse** (Shumailov et al., Nature 2024) demonstrated that recursive training on synthetic data degrades distributional coverage. The 2025-2026 mitigations: (1) always mix synthetic with real, (2) verify synthetic outputs against ground-truth (executable code, symbolic math), (3) use stronger teacher models than the student, (4) ablate the synthetic fraction. The empirical sweet spot for SFT is generally 30-70% synthetic, with the rest being human-written or human-validated.

## Ablations

Curation choices must be ablated. The 2025-2026 minimum-ablation-set:

- **Quantity ablation** at logarithmically-spaced sizes (1K, 10K, 100K, 1M) holding curation constant.
- **Filter ablation**: each filter on/off (e.g., perplexity, LLM-judge, length, language ID, toxicity) to attribute downstream effect.
- **Synthetic fraction ablation**: 0%, 25%, 50%, 75%, 100%.
- **Source ablation**: which seed corpus contributed what.
- **Deduplication threshold ablation** (especially for SemDedup): sweep cosine threshold to find quality plateau.

Pre-registered seeds (N≥8 in lab convention, ADR-004) with bootstrap CIs are now standard for any data-curation claim that grounds a finding above moderate importance. The 2024-era practice of single-seed ablations is no longer publishable at top venues.

## Automated Quality Filtering

Quality filtering has moved from heuristic (length, perplexity, language ID) to model-based.

### Heuristic filters (still used as first pass)

- Length bounds, punctuation ratios, alphanumeric ratios.
- Language ID (fastText, GlotLID).
- Perplexity under a small reference model (KenLM in the FineWeb pipeline).
- Boilerplate / repetition detection.

### Model-based quality classifiers

- **FineWeb-Edu classifier (2024)**: a Llama-3-70B annotated 500K Common Crawl pages on a 0-5 educational-value scale; this trained a small classifier that re-scored the full corpus. The "edu-filtered" subset (~1.5T tokens) substantially outperformed FineWeb's unfiltered version.
- **DCLM-Baseline (2024) and DCLM-Pro (2025)**: used fastText classifiers trained on positive examples from OpenHermes + r/ExplainLikeImFive, demonstrating that small, fast classifiers can match much heavier LLM-judge pipelines.
- **Ask-LLM (2024) / QuRating (2024)**: direct LLM-as-judge prompts on each document, scoring on educational value, expertise required, required-knowledge, and writing style.

For SFT specifically:

- **DEITA (Liu et al., 2024)** scored instructions on complexity and responses on quality, then selected a Pareto-optimal subset. 6K DEITA-selected examples matched 300K random.
- **INSTAG (Lu et al., 2024)** tagged instructions with intent labels (~7K unique tags) and selected for tag coverage. Tag coverage > raw count.
- **MAGPIE (Xu et al., 2024)** generated SFT data by prompting aligned models with empty system prompts; quality filtering done by reward models.
- **Reward-model-based filtering**: increasingly common to filter SFT data through a reward model and keep only top-quartile responses. Reward bench leakage is a real concern but the technique works.

### The 2026 frontier

- **Influence functions / data attribution** at scale (e.g., LESS, DataInf, MATES): identify which training examples most influence target eval performance and select for those. Still computationally expensive but tractable up to ~10B models.
- **Active curation**: train a small proxy model, identify weak capabilities, generate targeted synthetic data for those, repeat. Closes the loop between eval and curation.
- **Diversity-aware scoring**: combine per-example quality with corpus-level diversity (entropy of cluster assignments) — DEITA's combined score has been generalized.

## Practical Recommendations

For a single-GPU lab fine-tuning a 7B-32B base model in 2026:

1. **Start with 1K-10K high-quality examples**, not 100K mediocre ones. Iterate on examples, not hyperparameters.
2. **Always dedup against eval suites** before training. Always.
3. **Apply MinHash + SemDedup** to the candidate pool. SemDedup catches surface paraphrases that matter for SFT diversity.
4. **Use LLM-as-judge scoring** (DEITA-style) to select a Pareto front of complexity × quality, then verify with manual spot-checks (10-20 random samples).
5. **For synthetic generation**, use a teacher stronger than the student, validate outputs in verifiable domains, ablate the synthetic fraction.
6. **Pre-register the ablation matrix** (per ADR-004) before training. Single-seed claims will not survive contact with the scoreboard.
7. **Run a contamination probe** (PaCoST or n-gram overlap + paired eval) before claiming a benchmark result. Without it, the result cannot ground a high-importance finding.

The field's mid-2026 position: data curation is the highest-leverage axis available to a small lab. Architecture innovations are gated by compute; curation innovations are gated only by taste and instrumentation. The right data, deduplicated and decontaminated, with synthetic augmentation in verifiable domains, will beat a larger model trained on web slurry — and will do so on a single 3080 Ti.
