---
doc_id: agentic-ethics-safety-alignment-survey-2026-06-17-privacy-data
title: 'privacy_data'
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

# privacy_data

I now have rich, corroborated, citable material across all five angles. Synthesizing the report.

---

# Privacy in Agentic AI Systems (2024-2026): A Research Synthesis

Agentic AI — LLMs equipped with persistent memory, tools, and the autonomy to plan multi-step workflows — has outpaced the privacy machinery built for the model-as-API era. The shift from one-shot prompts to stateful agents creates new exfiltration channels (memory stores, inter-agent messages, tool arguments), and it stresses the existing regulatory toolkit (GDPR's right to erasure was written for relational databases, not transformer weights). The 2024-2026 literature converges on a clear picture: leakage is empirically measurable and substantial; differential privacy is moving from training into retrieval and generation; and EU regulators are simultaneously expanding scope (AI Act) and softening edges (Digital Omnibus). What is still missing is a deployable, auditable unlearning primitive.

## 1. Empirical PII leakage in agent memory

Three 2025-2026 results define the current threat model.

**MEXTRA** (Wang et al., arXiv:2502.13172) is the canonical black-box memory extraction attack. It demonstrates that LLM agents that store user-agent interactions in a memory module — the now-standard pattern for "personalized" assistants — leak those interactions to a downstream user who knows nothing about the underlying model, given carefully designed extraction prompts ([Unveiling Privacy Risks in LLM Agent Memory](https://arxiv.org/pdf/2502.13172)).

**Topology Matters** (arXiv:2512.04668) extends this to multi-agent systems and produces the cleanest quantitative numbers in the literature. Using the SPIRIT benchmark (Synthetic PII Role-based Interaction Tasks), the authors seed private records into one agent's memory ("Engram" phase), then have an attacker agent retrieve them over multiple rounds ("Resonance"). Against Llama-3.1-70B with six agents, leakage rates by topology were: **complete graph 25.32%, star-ring 23.64%, star-pure 23.18%, circle 16.99%, tree 15.14%, chain 12.95%** ([Topology Matters](https://arxiv.org/html/2512.04668)). The takeaway is architectural: dense connectivity and short attacker-target paths amplify leakage; hierarchical chains roughly halve it. This is the first finding that makes "agent graph design" a privacy control surface, not just a coordination concern.

**Observable Channels** (arXiv:2603.22751) generalizes the attack model beyond storage to the full pipeline — tool arguments, inter-agent messages, intermediate reasoning traces — and shows that even when memory is read-protected, the agent's output surface leaks retrieved items because the workflow shape correlates with retrieved content ([Observable Channels, Not Just Storage](https://arxiv.org/pdf/2603.22751)).

For RAG specifically, **DCMI** (Gao et al., arXiv:2509.06026) is the current SOTA membership inference attack. It exploits differential confidence calibration between retrieved and non-retrieved documents to determine whether a specific document is in the corpus, outperforming Anderson et al. (2024), Li et al. (2024), Liu et al. (2024), and Naseh et al. (2025) baselines ([DCMI](https://arxiv.org/pdf/2509.06026)). For agent memory built on vector DBs, this means a determined adversary can confirm whether a particular customer record, document, or conversation is in your store from query patterns alone.

A 2025 ACL Findings paper reports **92% success rate on multi-turn PII extraction** when attackers can spread the attack across an extended conversation rather than a single prompt — the agentic conversation length itself is now an attack vector ([Mitigating Membership Inference Attacks in LLMs](https://aclanthology.org/2025.findings-acl.1174.pdf)).

## 2. GDPR Article 17 and the architecture-versus-law mismatch

The right to erasure was drafted assuming personal data lives in retrievable rows. Three layers of an agent stack break that assumption: model weights, vector stores, and persistent memory transcripts. EU supervisory authorities have taken the position that **if a trained model stores personal information or makes it reproducible, the model itself is subject to the deletion obligation** ([heydata: Right to be forgotten and AI models](https://heydata.eu/en/magazine/delete-please-what-the-right-to-be-forgotten-means-for-ai-models/)). This is not a fringe interpretation — it is the operational reading by EU regulators.

Staufer's 2025 paper "What Should LLMs Forget?" (arXiv:2507.11128) is the first systematic attempt to quantify how much personal data a deployed model actually contains, measuring entity-level memorization and extractability so an operator can scope an RTBF request rather than retraining the entire model ([What Should LLMs Forget?](https://arxiv.org/pdf/2507.11128)). The companion 2025 work "Machine Learners Should Acknowledge the Legal Implications of Large Language Models as Personal Data" (arXiv:2503.01630) argues that weight tensors themselves should be treated as personal data under GDPR when memorization is demonstrable.

"Unlearning at Scale" (arXiv:2508.12220) is the most recent attempt at production-grade RTBF for LLMs, but the conclusions are sobering: full retraining is the only method with strong guarantees and is prohibitively expensive; approximate unlearning methods cannot reliably prove removal, and **verification of unlearning success is itself an unsolved problem** ([Unlearning at Scale](https://arxiv.org/pdf/2508.12220)). The Cloud Security Alliance's 2025 industry analysis reaches the same conclusion: data redaction, DP, and unlearning are "emerging fields" with "no proven, scalable solutions" for already-trained models ([CSA: Right to be Forgotten](https://cloudsecurityalliance.org/blog/2025/04/11/the-right-to-be-forgotten-but-can-ai-forget)).

Vector databases and agent transcript stores are the tractable layer: row-level deletion is feasible, but two complications remain. First, embeddings derived from PII can themselves be inverted, so deletion-by-tombstone is insufficient — the index must be re-built. Second, fine-tunes downstream of a vector store inherit the leakage. The current industry practice (Relyance, Duality) is to push GDPR boundary up to the *ingestion layer*: PII detection and minimization before any data touches the model or index ([Relyance: LLM GDPR Compliance](https://www.relyance.ai/blog/llm-gdpr-compliance), [Duality: LLM Data Privacy](https://dualitytech.com/blog/llm-data-privacy/)). The "Digital Forgetting" survey (arXiv:2404.02062) catalogs ~30 unlearning methods and is the standard reference for what is technically available ([Digital Forgetting in LLMs](https://arxiv.org/pdf/2404.02062)).

## 3. Differential privacy for agents: from DP-SGD to DP-RAG

DP-SGD remains the gold-standard primitive for training, but it is a poor fit for agent runtime: memory updates happen at inference, retrieval is per-query, and tool use is non-differentiable. Research has therefore shifted from training-time DP to **inference-time DP for retrieval and generation**.

The Koga et al. line (arXiv:2412.04697) introduces **DPVoteRAG** and **DPSparseVoteRAG**, the most thoroughly-evaluated DP-RAG algorithms to date. The mechanism partitions the retrieval corpus across m voters, has each generate tokens independently from a disjoint document slice, and aggregates via the LimitedDomain mechanism — yielding token-level (ε, δ) guarantees. Concrete operating points from the paper: ε_total budgets of 2-40 with δ = 10⁻⁴, per-token budgets of 1, 2, or 5 with δ_token = 10⁻⁵, and 30-50 voters as the noise/utility sweet spot. **DPSparseVoteRAG achieves accuracy above non-RAG baselines at ε ≈ 10**, which is the practical privacy-utility frontier ([Privacy-Preserving RAG with DP](https://arxiv.org/html/2412.04697v2)). The sparse-vector trick — spending budget only on tokens that materially depend on retrieved content and falling back to the non-private LLM otherwise — is the key efficiency idea.

Other 2025 work covers complementary slices: **Privacy-Aware Decoding** (arXiv:2508.03098) modifies the decoder to suppress sensitive token sequences at inference without retraining ([Privacy-Aware Decoding](https://arxiv.org/pdf/2508.03098)); **DP synthetic text for RAG** (arXiv:2510.06719) generates a DP version of the corpus offline so retrieval at runtime is unconstrained ([DP Synthetic Text](https://arxiv.org/pdf/2510.06719)); the Sarus group has industrialized DP-RAG into a production architecture ([Sarus: RAG under DP](https://www.sarus.tech/post/retrieval-augmented-generation-under-differential-privacy)).

For agent memory specifically, no published DP method handles persistent multi-turn personalization well. The structural problem: DP composition burns budget over time, but agent memory is *meant* to accumulate across many interactions. The current research direction — DP token sampling with sparse budget allocation — is promising but unproven at agent timescales. Practical defenses that *are* deployed include **activation steering at inference** to suppress memorized-content subspaces (sub-2× perplexity penalty) and **Private Memorization Editing** for closed-form parameter overwrites of detected PII mappings, reported in 2025 work surveyed in the long-term memory security survey (arXiv:2604.16548) ([Survey on Long-Term Memory Security](https://arxiv.org/html/2604.16548v1)).

## 4. Regulatory landscape 2024-2026

The EU AI Act (Regulation 2024/1689) became law in 2024 with a phased timeline. The pivotal date for agent deployers was **August 2, 2026** — when Annex III high-risk requirements (employment, credit, education, law enforcement) become enforceable. The November 2025 **Digital Omnibus** proposal materially changed the runway: the high-risk compliance deadline can now extend to **December 2027** if support tools and standards are not ready, organizations get six months from confirmation, and SMEs receive reduced documentation burdens ([IAPP: GDPR and AI Act reforms](https://iapp.org/news/a/european-commission-proposes-significant-reforms-to-gdpr-ai-act), [Latham & Watkins: Digital Omnibus](https://www.lw.com/en/insights/digital-omnibus-eu-commission-proposes-to-streamline-gdpr-and-eu-ai-act)).

The Omnibus also clarifies that **legitimate interests can ground AI-related personal data processing under GDPR**, provided existing safeguards hold — a material shift for agent operators who had been forced into the consent basis. Data breach reporting consolidates across GDPR, NIS Directive, and DORA into a single portal. Cookie consent moves to one-click with six-month memory.

Two arXiv pieces frame the agent-specific gap. "AI Agents Under EU Law" (arXiv:2604.04604) and "Regulating AI Agents" (arXiv:2603.23471) argue that agents break **traditional Data Protection Impact Assessment** assumptions: it is no longer possible to enumerate in advance what personal data will be processed for which purpose, because the agent decides at runtime ([AI Agents Under EU Law](https://arxiv.org/pdf/2604.04604), [Regulating AI Agents](https://arxiv.org/pdf/2603.23471)). The proposed answer in both — and in "Runtime Governance for AI Agents" (arXiv:2603.16586) — is to push compliance from design-time to **runtime policy enforcement on execution paths**, with logging that makes purpose-binding auditable post-hoc ([Runtime Governance](https://arxiv.org/pdf/2603.16586)).

ModelOp's policy comparison summarizes the operative split: GDPR governs personal data; AI Act governs the system that processes it; for agents both apply simultaneously, with the AI Act adding human oversight, technical documentation, and post-market monitoring obligations on top of the GDPR baseline ([ModelOp: EU AI Act vs GDPR](https://www.modelop.com/ai-governance/ai-regulations-standards/eu-ai-act-vs-gdpr)).

## 5. Open problems

Three gaps recur across the 2025-2026 literature:

1. **Verifiable unlearning.** No current method gives the operator a certificate that a specific record has been removed from a deployed agent — weights, vector store, and memory transcripts all need separate treatment, and approximate methods cannot survive an adversarial audit.
2. **DP at agent timescales.** Composition under continual memory updates remains theoretically open; ε budgets exhaust within hours of normal use.
3. **Cross-agent contamination.** Multi-agent leakage rates of 25%+ in dense topologies (Topology Matters) mean privacy is now an *architectural* property of the agent graph, not a per-model property — and there is no standard taxonomy of safe topologies for production deployment.

The most actionable near-term posture: assume agent memory is extractable, minimize PII at ingestion, prefer chain or tree topologies over dense graphs for sensitive workloads, deploy DP-RAG (DPSparseVoteRAG at ε ≈ 10) where utility allows, and instrument runtime for the post-hoc DPIA the Omnibus-extended timeline will eventually require.

---

**Sources:**

PII leakage in agent memory:
- [Unveiling Privacy Risks in LLM Agent Memory (MEXTRA)](https://arxiv.org/pdf/2502.13172)
- [Topology Matters: Measuring Memory Leakage in Multi-Agent LLMs](https://arxiv.org/html/2512.04668)
- [Observable Channels, Not Just Storage](https://arxiv.org/pdf/2603.22751)
- [A Survey on the Security of Long-Term Memory in LLM Agents](https://arxiv.org/html/2604.16548v1)
- [DCMI: Differential Calibration MIA Against RAG](https://arxiv.org/pdf/2509.06026)
- [Mitigating Membership Inference Attacks in LLMs (ACL 2025 Findings)](https://aclanthology.org/2025.findings-acl.1174.pdf)

GDPR and right-to-be-forgotten:
- [What Should LLMs Forget? Quantifying Personal Data for RTBF](https://arxiv.org/pdf/2507.11128)
- [Unlearning at Scale: Implementing RTBF in LLMs](https://arxiv.org/pdf/2508.12220)
- [Machine Learners Should Acknowledge LLMs as Personal Data](https://arxiv.org/pdf/2503.01630)
- [Digital Forgetting in LLMs: Survey of Unlearning Methods](https://arxiv.org/pdf/2404.02062)
- [CSA: The Right to Be Forgotten — But Can AI Forget?](https://cloudsecurityalliance.org/blog/2025/04/11/the-right-to-be-forgotten-but-can-ai-forget)
- [heydata: Right to be forgotten and AI models](https://heydata.eu/en/magazine/delete-please-what-the-right-to-be-forgotten-means-for-ai-models/)
- [Relyance: LLM GDPR Compliance](https://www.relyance.ai/blog/llm-gdpr-compliance)
- [Duality: LLM Data Privacy](https://dualitytech.com/blog/llm-data-privacy/)

Differential privacy for agents:
- [Privacy-Preserving RAG with Differential Privacy (DPVoteRAG/DPSparseVoteRAG)](https://arxiv.org/html/2412.04697v2)
- [Privacy-Aware Decoding](https://arxiv.org/pdf/2508.03098)
- [Differentially Private Synthetic Text for RAG](https://arxiv.org/pdf/2510.06719)
- [Sarus: RAG under Differential Privacy](https://www.sarus.tech/post/retrieval-augmented-generation-under-differential-privacy)

Regulatory landscape:
- [IAPP: European Commission proposes GDPR and AI Act reforms](https://iapp.org/news/a/european-commission-proposes-significant-reforms-to-gdpr-ai-act)
- [Latham & Watkins: Digital Omnibus](https://www.lw.com/en/insights/digital-omnibus-eu-commission-proposes-to-streamline-gdpr-and-eu-ai-act)
- [AI Agents Under EU Law](https://arxiv.org/pdf/2604.04604)
- [Regulating AI Agents](https://arxiv.org/pdf/2603.23471)
- [Runtime Governance for AI Agents](https://arxiv.org/pdf/2603.16586)
- [ModelOp: EU AI Act vs. GDPR](https://www.modelop.com/ai-governance/ai-regulations-standards/eu-ai-act-vs-gdpr)
- [Secure Privacy: EU AI Act 2026 Compliance](https://secureprivacy.ai/blog/eu-ai-act-2026-compliance)
