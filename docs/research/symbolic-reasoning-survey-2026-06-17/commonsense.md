---
doc_id: symbolic-reasoning-survey-2026-06-17-commonsense
title: 'commonsense'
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

# commonsense

I have enough material. Let me synthesize.

# Commonsense Reasoning: ATOMIC, ConceptNet, CSKG, and Where LLMs Still Fail (2024-2026)

## 1. The classical knowledge-graph foundation

Commonsense reasoning research has rested on three complementary symbolic resources, each with a different angle on "what people obviously know."

**ConceptNet** is the oldest and broadest. It is a multilingual semantic network connecting words and phrases with edges like `IsA`, `UsedFor`, `CapableOf`, `AtLocation`, `Causes`, `HasProperty`. It is general-purpose, taxonomic, and mostly *static facts* ("a knife is used for cutting"). ConceptNet 5.5 remains the canonical reference and continues to be the substrate of choice for graph-augmented QA systems and for "injecting" structured commonsense into multilingual LLMs through adapters, particularly for low-resource languages.

**ATOMIC** is the inferential/social complement. Rather than encoding facts about things, it encodes *if-then knowledge about events* — 24k short event phrases tied to nine relations covering causes, effects, intents, reactions, mental states, and pre/post-conditions of the people involved. This is the resource that makes a model able to reason that "PersonX gave PersonY a gift" implies PersonX wanted to be kind and PersonY will feel grateful. **ATOMIC 2020** (Hwang et al., AAAI 2021) expanded coverage to ~1.33M tuples across social, physical, and eventive dimensions, explicitly chosen to cover knowledge that is *not* readily recoverable from pretrained LM probing.

**COMET** is the neural-symbolic bridge. COMET-ATOMIC 2020 fine-tunes a seq2seq model (originally GPT-2, then BART/T5) to take a head event and a relation as input and *generate* the tail. The 2020 paper's headline finding still anchors the field: a 440M-parameter BART trained on ATOMIC 2020 beat 175B-parameter GPT-3's few-shot commonsense generation by ~12 absolute points — strong evidence that scale alone does not subsume curated commonsense and that targeted, structured supervision still matters.

**CSKG** (Ilievski et al., ESWC 2021) consolidates seven sources — ConceptNet, ATOMIC, WordNet, Wikidata-CS, Roget, Visual Genome, FrameNet — into a single graph with 13 unified knowledge dimensions. CSKG is referenced through 2025 as the de-facto integrated backbone, notably in 2025 work on neurosymbolic visual reasoning (Khan, Ilievski, Breslin, Curry, 2025) that uses CSKG to enrich scene graphs with semantic and inferential structure.

## 2. How these resources interact with LLMs in 2024-2026

The relationship has flipped twice. In 2020-2022 the question was "can we inject KG knowledge into LMs to make them smarter?" (QA-GNN, MHGRN, GreaseLM). In 2023-2024 it became "do we still need KGs given GPT-4-class models?" The 2025-2026 consensus is more nuanced:

- **LLMs subsume the easy parts of ConceptNet/ATOMIC** — taxonomic facts and typical-event inference are largely covered by frontier models.
- **LLMs do not subsume the structured, multi-hop, or counterfactual parts.** Graph-augmented retrieval is now back in vogue, but as **RAG over commonsense KGs** rather than as parameter-level injection. Surveyed approaches in 2025 (Think-on-Graph 2.0 at ICLR 2025; ZEBRA's retrieve-case-reason-introspect framework; ProgRAG's hallucination-resistant progressive KG retrieval; S-Path-RAG for multi-hop) explicitly target commonsense QA where chain-of-thought alone hallucinates.
- **LLMs are now used to build/extend KGs**, not just consume them. Recent work uses LLMs for KG generation, large-scale KG quality assessment, and bidirectional contrastive pre-training that pushes commonsense from LLMs back into densified ATOMIC variants (e.g., Dense-ATOMIC; the 2025 bi-directional contrastive pretraining work in *Information Processing & Management*).
- **Adapter-based commonsense injection** (Gurgurov et al., 2025) revives the integration angle specifically for low-resource multilingual settings where the LLM's pretraining data does not cover the target language's lexicon — ConceptNet remains the cheapest source of structured priors there.

## 3. Benchmarks: saturation, then re-fracture

The classical commonsense suite — **PIQA** (physical), **SIQA** (social), **HellaSwag** (sentence-completion / event continuation), **CommonsenseQA**, **WinoGrande**, **COPA / X-COPA**, **OpenBookQA** — is essentially saturated for frontier models. GPT-4o-class systems hit ~90% on HellaSwag against a 95.6% human ceiling; open-source ~80%. Two responses define the current benchmark landscape:

**(a) Robustness and adversarial extensions.** HellaSwag-Pro (2025) perturbs the original to expose surface-pattern matching. Similar contrast-set and counterfactual variants exist for PIQA and SIQA. The pattern: when distractors are constructed adversarially or when the surface n-gram statistics are scrambled, scores drop 10-25 points even on GPT-4-class models — strong evidence that a meaningful fraction of "passing" was lexical heuristics, not reasoning.

**(b) New axes of difficulty.** Three recent benchmarks matter:

- **Global PIQA** (Ben Cohen et al., arXiv 2510.24081, EMNLP 2025 MRL shared task, 335 researchers / 65 countries / 116 language varieties / 14 language families / 23 scripts). Over 50% of the non-parallel split references culturally specific foods, customs, or traditions. Headline result: frontier models that look saturated on English PIQA show substantial gaps on culturally grounded physical commonsense in mid- and low-resource languages — everyday knowledge is an unsolved capability, not just expert knowledge.
- **Com2** (Causal-guided Complex Commonsense, arXiv 2506.07064). Probes multi-concept integration — problems that require composing several commonsense facts under a causal frame. LLMs degrade sharply versus single-concept SIQA-style items.
- **BrainBench** and the "Car Wash Test" line of work. Diagnostic items that expose **surface-heuristic substitution**: when asked whether to walk or drive to return a rental car, most 2025 frontier models recommended walking, treating it as a distance-optimization problem and ignoring the constraint that the object (the car) must travel *with* the agent. Failure mode = ignoring an implicit physical constraint when the textual frame matches a different, more frequent template.

## 4. Where LLMs still fail (2024-2026)

Six categories survive scaling:

1. **Implicit-constraint physical reasoning.** When a constraint is physically obvious but not lexically salient — the car-wash case, fitting a couch through a door, what happens to a cup of coffee when you tilt the cup — models fall back on the frame's most frequent template. PIQA's adversarial variants and the Com2 results show this is systematic, not anecdotal.
2. **Multi-hop / multi-concept integration.** Single-concept commonsense is solved; composing 3-5 facts under a causal or temporal frame is not. This is the explicit gap Com2 was built to measure.
3. **Counterfactual and negation-heavy reasoning.** "What would *not* happen if X" remains worse than "what would happen if X" by margins that don't shrink with scale.
4. **Cultural and low-resource commonsense.** Global PIQA is the clearest demonstration: everyday physical reasoning in Yoruba, Quechua, or Burmese trails English by margins comparable to the reasoning gap between GPT-3 and GPT-4 in English. The pretraining-data distribution is the bottleneck.
5. **Abstract relational commonsense.** The Navigating Semantic Relations work (arXiv 2502.14086) shows LLMs handle concrete `IsA`/`PartOf` relations well but degrade on abstract relations (`SimilarTo`, `DistinctFrom`, `MannerOf`) that ConceptNet encodes explicitly — exactly the relations a KG-augmented system can supply cheaply.
6. **Robustness under paraphrase / distractor perturbation.** HellaSwag-Pro and contrast-set work continue to demonstrate that "passing" is partly memorization or surface matching. This is the central methodological critique of treating saturated benchmarks as solved capability.

## 5. Practical takeaways for a deployable-agent lab

- For an agent doing real workflows, the parts of commonsense that *still hurt* are (a) implicit physical constraints in tool-use planning, (b) multi-step social/causal inference where wrong inferences silently chain, and (c) cultural/locale-specific defaults. Frontier LLMs handle the rest.
- KG-RAG over a CSKG-style consolidated graph is the most promising mitigation pattern for (a) and (b): retrieve the relevant ATOMIC tuples or ConceptNet edges, surface them in-context as structured evidence, and prefer them over the model's prior when they conflict. ProgRAG and Think-on-Graph 2.0 are the reference architectures.
- COMET-ATOMIC 2020 remains a useful *small* model for cheap commonsense-tuple generation when round-tripping to a frontier API is too slow or expensive — its 12-point lead over GPT-3 on ATOMIC-style generation is the canonical evidence that targeted supervision beats scale on this narrow distribution.
- Evaluation discipline: do not declare commonsense "covered" using saturated English benchmarks. Use Global PIQA, Com2, HellaSwag-Pro, and a contamination-checked custom probe relevant to the agent's actual deployment domain.

## Sources

- [ATOMIC: An Atlas of Machine Commonsense for If-Then Reasoning (Sap et al.)](https://arxiv.org/pdf/1811.00146)
- [COMET-ATOMIC 2020: On Symbolic and Neural Commonsense Knowledge Graphs (Hwang et al., AAAI 2021)](https://arxiv.org/abs/2010.05953)
- [Dense-ATOMIC: Towards Densely-connected ATOMIC](https://arxiv.org/pdf/2210.07621)
- [SocialIQA: Commonsense Reasoning about Social Interactions](https://arxiv.org/pdf/1904.09728)
- [ConceptNet 5.5 (AAAI 2017)](https://dl.acm.org/doi/10.5555/3298023.3298212)
- [CSKG: The CommonSense Knowledge Graph (Ilievski et al., ESWC 2021)](https://arxiv.org/pdf/2012.11490)
- [CSKG tutorial (ISWC 2020)](https://usc-isi-i2.github.io/ISWC20/)
- [A survey of neurosymbolic visual reasoning with scene graphs and common sense knowledge (Khan, Ilievski, Breslin, Curry, 2025)](https://journals.sagepub.com/doi/10.3233/NAI-240719)
- [Amplifying commonsense knowledge via bi-directional relation integrated graph-based contrastive pre-training from LLMs (IPM 2025)](https://www.sciencedirect.com/science/article/abs/pii/S030645732500010X)
- [Injecting Commonsense Knowledge into multilingual LLMs (Gurgurov, 2025)](https://github.com/d-gurgurov/Injecting-Commonsense-Knowledge-into-LLMs)
- [Navigating Semantic Relations: Challenges for LMs in Abstract Common-Sense Reasoning (arXiv 2502.14086)](https://arxiv.org/pdf/2502.14086)
- [Global PIQA: Evaluating Commonsense Reasoning Across 100+ Languages and Cultures (arXiv 2510.24081, EMNLP 2025 MRL)](https://arxiv.org/abs/2510.24081)
- [Global PIQA dataset (Hugging Face)](https://huggingface.co/datasets/mrlbenchmarks/global-piqa-nonparallel)
- [Com2: A Causal-Guided Benchmark for Complex Commonsense Reasoning (arXiv 2506.07064)](https://arxiv.org/html/2506.07064)
- [HellaSwag in 2025 (Graphlogic)](https://graphlogic.ai/blog/utilities/hellaswag-understanding-the-llm-benchmark-for-commonsense-reasoning/)
- [HellaSwag benchmark guide (Deepgram)](https://deepgram.com/learn/hellaswag-llm-benchmark-guide)
- [Knowledge Graph + RAG for Enhancing LM Reasoning: A Survey (AJST 2025)](https://drpress.org/ojs/index.php/ajst/article/view/29613)
- [ProgRAG: Hallucination-Resistant Progressive Retrieval over KGs (arXiv 2511.10240)](https://arxiv.org/pdf/2511.10240)
- [Retrieval-augmented KG Reasoning for Commonsense QA](https://www.researchgate.net/publication/371393108_Retrieval-augmented_Knowledge_Graph_Reasoning_for_Commonsense_Question_Answering)
- [KG-LLM-Papers reading list (zjukg)](https://github.com/zjukg/KG-LLM-Papers)
- [Commonsense reasoning in AI systems (IJSRA 2025)](https://journalijsra.com/sites/default/files/fulltext_pdf/IJSRA-2025-0865.pdf)
