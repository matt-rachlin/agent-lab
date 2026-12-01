---
doc_id: prompt-engineering-survey-2026-06-17-few-shot
title: 'Few-Shot / In-Context Learning: Exemplar Selection, Ordering, Count, and Diversity (2024-2026)'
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

# Few-Shot / In-Context Learning: Exemplar Selection, Ordering, Count, and Diversity (2024-2026)

## 1. Background and Framing

In-context learning (ICL) — providing a model with input-output exemplars in the prompt rather than updating weights — remains a central capability of large language models. Since 2024, research has shifted from "does ICL work?" to fine-grained empirical questions: how many exemplars, how to pick them, how to order them, and how diversity, recency, and source distribution interact with model scale. The arrival of long-context models (Gemini 1.5/2.5, Claude 3.5/3.7/4, GPT-4o/4.1, Llama 3.1) made "many-shot ICL" (hundreds to thousands of exemplars) tractable and reshaped many earlier conclusions drawn under 4-32 shot budgets.

## 2. Number of Exemplars: Few-Shot vs Many-Shot

**Many-shot ICL (Agarwal et al., DeepMind, NeurIPS 2024).** The Google DeepMind "Many-Shot In-Context Learning" paper established that performance on reasoning, translation, and classification continues to improve well beyond the classic 4-32 shot regime — often into the hundreds or low thousands of exemplars — on Gemini 1.5 Pro. Gains were largest on tasks where the model lacked strong prior coverage (low-resource MT, Bengali-to-English summarization, abstract algebra). The paper introduced **Reinforced ICL** (model-generated rationales filtered by correctness) and **Unsupervised ICL** (problems only, no solutions), both of which approached or matched human-curated many-shot performance.

**Diminishing-returns shape.** Follow-up work in 2024-2025 consistently found a log-linear-then-plateau curve: large jumps from 0→8 shots, smaller but real gains 8→128, and a flattening (sometimes slight regression) past 256-512 for many tasks. The plateau point is task- and model-dependent — code/math reasoning saturates earlier than translation or domain classification.

**When few-shot still wins.** Bertsch et al. ("In-Context Learning with Long-Context Models," ACL 2024) showed that for strong instruction-following models on tasks well-represented in pretraining, the marginal value of going past ~32 shots is small relative to the prompt-cost. Their analysis also flagged that retrieval-augmented few-shot can match or beat random many-shot at a fraction of the context cost, an important practical finding.

**Long-context degradation.** Liu et al.'s "Lost in the Middle" (TACL 2024) and follow-ups through 2025 (NoLiMa, RULER, Michelangelo) document that effective ICL capacity is substantially lower than nominal context length. Gemini 1.5 Pro nominally handles 1M tokens but shows accuracy degradation on retrieval-style ICL past ~128k. This means many-shot prompts should not blindly fill the window — past the effective-context threshold, performance drops.

## 3. Exemplar Selection

### 3.1 Random vs Retrieved

The strongest single result from 2024-2025 is that **retrieval-based exemplar selection (kNN-ICL) reliably beats random selection** when (a) the exemplar pool is large and (b) the task has meaningful query-exemplar similarity structure. Liu et al.'s original "What Makes Good In-Context Examples for GPT-3?" finding has been replicated across GPT-4-class and open-source models for tasks ranging from semantic parsing (Spider) to clinical NER to mathematical reasoning.

**Embedding choice matters more than was first appreciated.** Work in 2024-2025 (e.g., Wang et al. on EPR-style learned retrievers, and the UDR/CEIL line) shows that off-the-shelf sentence embeddings (SBERT, E5, BGE) underperform task-tuned retrievers by 3-10 points on hard tasks. Training a small retriever via contrastive learning on (query, helpful-exemplar) pairs is one of the few "feature engineering" steps with consistent ROI.

### 3.2 Similarity vs Diversity

Pure top-k similarity retrieval has a well-documented failure mode: redundant exemplars that all illustrate the same surface pattern. Multiple 2024 papers (notably Ye et al.'s "Complementary Explanations" line and the diversity-augmented work in BM25-vs-dense comparisons) confirm that injecting diversity — via Maximal Marginal Relevance (MMR), determinantal point processes (DPP), or k-means cluster-then-pick — improves over pure kNN by 1-4 points on compositional and reasoning tasks. The effect is largest when k is small (4-16 shots) and shrinks in the many-shot regime where coverage emerges naturally.

### 3.3 Difficulty and Informativeness

"Active" selection criteria beyond similarity matured in 2024-2025:

- **Uncertainty-based**: exemplars where the model's own confidence is low (or where a small probe disagrees) carry more signal. EPR, CEIL, and similar methods incorporate this.
- **Influence-functions and gradient-style**: AnaloGPT and related work showed that approximate influence — which training examples most change the model's prediction — outperforms similarity in low-shot regimes.
- **Difficulty stratification**: easy-to-hard ordering combined with difficulty-balanced selection (some easy, some hard) outperformed uniform difficulty in chain-of-thought benchmarks (Fu et al.'s "Complexity-Based Prompting" line, extended in 2024 to multiple reasoning domains).

### 3.4 Dynamic / Per-Query Selection

The dominant deployed pattern as of 2025-2026 is **dynamic few-shot**: a per-query retrieval over a labeled exemplar bank. Microsoft's Azure OpenAI documentation, Anthropic's prompt engineering guidance, and several open implementations (LangChain's `SemanticSimilarityExampleSelector`, LlamaIndex's few-shot modules) treat this as the default. The empirical gain over static prompts on production-style tasks (intent classification, structured extraction, SQL generation) is consistently 2-8 points of accuracy or F1, with the upper end of that range on long-tail / low-frequency classes.

## 4. Exemplar Ordering

**Order sensitivity is real but model-dependent.** Lu et al.'s 2022 "Fantastically Ordered Prompts" finding — that permutation of the same exemplars can swing accuracy by 30+ points on small models — has been refined for larger models. Sclar et al. (ICLR 2024) showed that GPT-4-class models are substantially less order-sensitive than 7B-class models, but not immune; reasoning tasks with 4-8 shots can still vary 3-10 points across permutations.

**Empirical heuristics that have held up:**

1. **Recency bias**: exemplars closer to the query exert more influence. The dominant practical guidance — place the most similar / most relevant exemplar **last** — is robustly supported across 2024-2025 work, especially for retrieval-based selection.
2. **Easy-to-hard curriculum**: ordering exemplars by increasing difficulty modestly improves chain-of-thought tasks. Reverse (hard-to-easy) sometimes wins on adversarial or distribution-shifted evaluations, but the easy-to-hard default is safer.
3. **Class-balanced interleaving**: for classification with class imbalance in the exemplar set, interleaving classes outperforms blocked-by-class ordering.
4. **Label-only sensitivity**: Min et al.'s observation that label correctness matters less than input-label format/distribution still replicates on smaller models, but on GPT-4 and Claude 3.5+, label correctness does matter — incorrect labels degrade performance, contradicting the earlier 2022 finding.

**Order-robustness mitigations.** Self-consistency over multiple orderings (sample-and-vote) is the most reliable mitigation, at the cost of inference. Calibration methods (contextual calibration, batch calibration) are cheaper but only partial fixes.

## 5. Diversity

Diversity operates on three axes that should not be conflated:

1. **Input diversity** — varied surface forms. Most direct effect: broader coverage of the input distribution, reduces overfit to spurious lexical cues.
2. **Label diversity** — class coverage in classification. Critical: omitting a class from the exemplars effectively zero-shots that class. Stratified-by-label retrieval (k per class, possibly weighted by support) is standard in 2024-2025 production setups.
3. **Reasoning-path diversity** — for chain-of-thought tasks, multiple distinct solution strategies. Li et al.'s "Diverse Demonstrations" line (replicated and extended 2024) showed that exemplars with diverse reasoning trajectories outperform similarity-matched but stylistically uniform sets on GSM8K, MATH, and code-reasoning benchmarks.

The interaction with selection: diversity-aware retrievers (MMR, DPP) most help on tasks where reasoning-path diversity matters; pure label-stratification suffices for flat classification.

## 6. kNN-ICL: Mechanics and Tradeoffs

kNN-ICL (or "retrieval-augmented few-shot") has converged on a standard recipe:

- **Index**: dense embeddings of (input, output) pairs, often with separate embeddings of inputs only for retrieval.
- **Retriever**: bi-encoder (E5, BGE, or task-tuned); optional cross-encoder rerank for top-N→top-k.
- **Selection**: top-k with diversity penalty (MMR) or DPP for k>4.
- **Cache**: per-query retrieval cached when queries cluster (chat assistants, repeated forms).

Latency overhead is typically 10-50ms for million-scale exemplar banks with FAISS/HNSW indices — negligible relative to LLM inference. The cost-benefit is dominated by the retriever quality and the exemplar bank's quality; a poorly-curated bank degrades performance below random.

**Failure modes documented in 2024-2025:**

- **Distribution shift**: when query distribution differs from exemplar pool, kNN retrieves spurious matches; out-of-distribution detection on the retrieval similarity score is a useful guard.
- **Test contamination via retrieval**: if the exemplar bank shares samples with the test set, kNN retrieval inflates apparent performance. This is a frequent error in published numbers.
- **Adversarial exemplars**: a poisoned bank with plausible inputs and wrong outputs can be retrieved and degrades target task performance — relevant to RAG-style deployments.

## 7. Dynamic Few-Shot: Production Patterns

For deployed agents and structured-output tasks, the consensus 2024-2026 pattern is:

1. Curate a few hundred to a few thousand high-quality, manually-reviewed exemplars.
2. Embed with a domain-appropriate model; index in FAISS/Qdrant/LanceDB.
3. At query time, retrieve top-N (N≈20-50), rerank or diversity-filter to k (k≈4-16).
4. Order: most-similar last, optionally easy-to-hard.
5. Cache aggressively; refresh exemplar bank as failure modes are observed.

For long-context-capable models, hybrid setups — a large "base" set of 50-200 always-included exemplars plus 4-8 dynamically-retrieved ones — have shown modest gains over either pure approach in 2025 work.

## 8. Interactions with Scale and Model Family

- **Smaller models (≤13B)**: highly sensitive to selection, ordering, and label correctness. kNN-ICL gains are largest. Few-shot saturation occurs earlier (≤64 shots).
- **Mid-tier (30-70B, e.g., Llama 3.1 70B)**: order sensitivity reduces; many-shot continues to help; diversity matters more than similarity past 32 shots.
- **Frontier (Claude 3.5/3.7/4, GPT-4o/4.1, Gemini 1.5/2.5 Pro)**: largely order-robust at 4-8 shots; benefit from many-shot mostly on long-tail / OOD tasks; static well-chosen prompts often competitive with dynamic retrieval on common tasks.
- **Reasoning models (o1, o3, Claude 3.7 thinking)**: the empirical landscape is shifting — early 2025 results suggest few-shot can sometimes *hurt* these models on reasoning tasks because exemplars interfere with internal chain-of-thought. Zero-shot or 1-shot is the safer default; this is one of the more important emerging findings of 2025.

## 9. Practical Takeaways

1. Start with dynamic few-shot via embedding kNN; it is the highest-ROI step.
2. Curate the exemplar bank — quality dominates quantity.
3. Use 4-8 shots for frontier models on familiar tasks; many-shot (100+) only when the task is unfamiliar, low-resource, or has long-tail classes.
4. Place the most similar exemplar last; use class-stratified retrieval for classification.
5. Inject diversity (MMR/DPP) when reasoning-path variety matters or when k is small.
6. For reasoning models, test zero-shot first; few-shot can interfere.
7. Measure order sensitivity on your eval; if it exceeds ~3 points across permutations, use self-consistency or calibration.
8. Audit for retrieval-induced test contamination before reporting numbers.

## 10. Open Questions (as of 2026)

- How to reconcile many-shot ICL gains with reasoning-model interference — is there a principled selection rule that helps both?
- Whether self-improving exemplar banks (model-generated, filtered, re-embedded) match curated banks long-term, or whether quality decay sets in.
- How to robustly defend retrieval-based few-shot against adversarial pool insertion in agent settings — early work exists but no consensus defense.
- Whether the "lost in the middle" effect can be cleanly separated from genuine ICL capacity limits, or whether they share a mechanism.
