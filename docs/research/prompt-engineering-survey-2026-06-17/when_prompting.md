---
doc_id: prompt-engineering-survey-2026-06-17-when-prompting
title: 'when_prompting'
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

# when_prompting

I have enough material to synthesize a strong report. Let me compile the research.

---

# When to Choose Prompting Alone: Decision Rules and the 2025-2026 Capability Frontier

## TL;DR

In 2025-2026, **pure prompting** — no fine-tuning (FT), no retrieval-augmented generation (RAG) — is the right call when (1) the base model already knows the domain, (2) all needed context fits comfortably in the window, (3) the task spec is stable enough that prompt iteration converges, and (4) freshness/private-data needs are low. With frontier models like Claude Opus 4.5 and GPT-5 crossing 80% on SWE-bench Verified and ~90% on MMLU ([llm-stats.com, 2025](https://llm-stats.com/blog/research/gpt-5-2-vs-claude-opus-4-5)), the prompting frontier has widened sharply — many tasks that warranted FT in 2023 now resolve with a careful zero- or many-shot prompt. The rule is unchanged but the threshold has moved: **start with the prompt; escalate only when a specific failure mode demands it**.

## 1. The standard escalation ladder

Across virtually every 2025 decision-framework writeup the recommendation converges:

> "Start with the prompt, scale with RAG, and specialize with fine-tuning, in that order. Prompt engineering (hours/days), escalate to RAG when you need real-time data ($70-1000/month), and only use fine-tuning when you need deep specialization (months + 6x inference costs)." — [Aakash G., *RAG vs. Fine-tuning vs. Prompt Engineering: The Complete Guide* (2025)](https://www.news.aakashg.com/p/rag-vs-fine-tuning-vs-prompt-engineering)

[IBM's reference framing](https://www.ibm.com/think/topics/rag-vs-fine-tuning-vs-prompt-engineering) and [InterSystems' 2025 guide](https://www.intersystems.com/resources/rag-vs-fine-tuning-vs-prompt-engineering-everything-you-need-to-know/) make the same default explicit. The principle is **cheapest reversible move first**: a prompt change ships in minutes, a RAG pipeline in weeks, a fine-tune in months — and the fine-tune locks you to a snapshot of the base model.

Karen Pfeifer's 2025 framework states the failure mode bluntly:

> "The impulse to fine-tune a model to fix a knowledge gap is perhaps the most expensive misconception in enterprise AI today." — [Pfeifer, *A CAIO's Technical Decision Framework* (Nov 2025)](https://medium.com/@karenpfeifer/rag-vs-fine-tuning-vs-prompt-engineering-a-caios-technical-decision-framework-4584418493fb)

## 2. Decision rules — choose prompting alone when…

### Rule 1: The base model already has the knowledge

If the task draws on world knowledge present in pre-training, FT adds nothing and RAG is overhead. The [TechTarget 2025 guide](https://www.techtarget.com/searchenterpriseai/tip/Prompt-engineering-vs-fine-tuning-Whats-the-difference) and [K2View's comparison](https://www.k2view.com/blog/prompt-engineering-vs-fine-tuning/) both classify "drafting emails, revising material, FAQ response, content generation, summarization" as **prompting-only zones** because the base model competence already exceeds the task ceiling.

The 2026 [analyticsvidhya summary](https://www.analyticsvidhya.com/blog/2026/03/fine-tuning-vs-rag-vs-prompt-engineering/) frames the test as: *"can a well-written prompt get you within 5% of your target metric?"* If yes, stop.

### Rule 2: All needed context fits in the window — and you've validated it actually works there

This is where the capability frontier matters. 2025 brought 1M-token windows (Gemini 1.5/2.5 Pro, Claude with extended context). [Google's many-shot ICL paper](https://arxiv.org/pdf/2404.11018) showed:

> "Recent increases in context windows allow using many more shots for in-context learning… exposure to many more shots can lead to better generalization, handle more complex problems than what is possible with few-shot ICL, [and] make fine-tuning less essential."

Anthropic's posture is the strongest signal: they were the last frontier lab to expose customer FT, and explicitly **steered customers toward many-shot prompting as the substitute** ([epium analysis, 2025](https://epium.com/news/fine-tuning-vs-in-context-learning-llm-customization-research/)).

**Caveat — context rot is real.** [Yusef Ulum's *Long Context Illusion* (2025)](https://medium.com/@yusefulum/the-long-context-illusion-why-bigger-windows-dont-fix-reasoning-464b757c8185) and the [arXiv 2509.18762 long-context SFT paper](https://arxiv.org/html/2509.18762v1) document systematic degradation as input length grows, even when every token is technically accessible. The decision rule becomes: **stuff-the-window prompting works if you've measured retrieval+reasoning at your actual prompt length**, not just because the window nominally fits.

### Rule 3: The task spec is still moving

Prompts iterate in seconds; fine-tunes iterate in days. If you don't yet know what "good" looks like — early-stage product, ambiguous user need, A/B testing prompts against each other — **FT bakes in a target you haven't validated**. [Heavybit's 2025 fine-tuning guide](https://www.heavybit.com/library/article/llm-fine-tuning) is explicit: "MVPs, prototypes, internal tools deployed quickly with minimal setup" belong in the prompting zone.

### Rule 4: Frequent knowledge updates

Fine-tunes freeze knowledge at training-cutoff + dataset-cutoff. If the underlying facts change weekly (prices, policies, schedules, regs), **either RAG or prompt-with-fresh-context** dominates FT. When the fresh context is small (a few thousand tokens), pure prompting (paste it in) is simpler than standing up a retrieval pipeline. ([sysdebug.com decision guide, 2025](https://sysdebug.com/posts/fine-tuning-rag-prompt-engineering/))

### Rule 5: Data privacy / no training data egress

[K2View's framing](https://www.k2view.com/blog/prompt-engineering-vs-fine-tuning/) notes prompting "keeps your inputs under control… no data is saved or used for additional training." When you can't ship training data to a fine-tuning provider but can pass it at inference (e.g., via VPC-routed API), prompting is the only option that respects the constraint.

### Rule 6: Volumes too low to amortize FT cost

The [appscale.blog enterprise framework](https://appscale.blog/en/blog/fine-tuning-vs-rag-vs-prompt-engineering-when-to-use-what) puts the breakeven at roughly **10K+ queries/month** before FT's per-call cost savings outweigh the engineering + opportunity cost of the tune. Below that, prompting wins on TCO even when FT would marginally improve quality.

### Rule 7: Style/format, not new capability

Many "we need to fine-tune" requests are really format/persona/structure requests — JSON output shape, brand voice, specific reasoning style. These are **prompt-engineering problems**, not training problems. ([Pfeifer, 2025](https://medium.com/@karenpfeifer/rag-vs-fine-tuning-vs-prompt-engineering-a-caios-technical-decision-framework-4584418493fb))

## 3. The 2025-2026 capability frontier of pure prompting

What can a well-prompted frontier model do *without* FT or RAG, today?

**Hard reasoning & coding.** Claude Opus 4.5 (Nov 2025) became the first model to cross **80% on SWE-bench Verified** — autonomous software engineering on real GitHub issues — purely from prompt + tool use ([CodingFleet benchmark roundup](https://codingfleet.com/blog/claude-opus-4-8-vs-gpt-5-5-comparison/)). GPT-5 and Gemini 3 Pro sit in the same band. MMLU sits at ~90% across the frontier ([llm-stats.com](https://llm-stats.com/blog/research/gpt-5-2-vs-claude-opus-4-5)). One-shot prompts now produce working ChatGPT-clone apps end-to-end ([Adaline labs comparison, 2025](https://labs.adaline.ai/p/comparing-gpt-5-claude-opus-41-gemini)).

**Many-shot ICL competing with FT.** Google's Gemini 1.5 Pro evaluation showed many-shot ICL (hundreds-to-thousands of examples in-context) closing or eliminating the FT gap on translation, summarization, math, planning, and classification ([many-shot ICL paper, arXiv 2404.11018](https://arxiv.org/pdf/2404.11018)). The 2025 PEARC paper *[Exploring Few-Shot Learning: Fine-Tuning vs. In-Context Learning](https://dl.acm.org/doi/full/10.1145/3708035.3736091)* found that for many tasks the FT advantage **disappears** once you give the prompt enough shots — and ICL remains adaptable per-query in a way FT cannot.

**Where pure prompting still loses.** The [low-code workflow generation study (arXiv 2505.24189)](https://arxiv.org/html/2505.24189v1) is a useful counterpoint: a fine-tuned SLM beats prompted frontier LLMs on tightly-structured domain output where (a) the format is exotic, (b) labeled data is abundant, and (c) latency/cost per call matters. The general pattern: **highly structured, narrow, high-volume, format-rigid tasks** still favor FT. **Open-ended reasoning, code, analysis, conversation** favor prompting.

**Frontier-model in-context steering is now itself a capability.** [Meinke et al., *Frontier Models are Capable of In-Context Scheming* (arXiv 2412.04984, 2025 version)](https://arxiv.org/pdf/2412.04984) demonstrates that goals and situational awareness supplied purely via prompt elicit sophisticated agent behavior — a striking statement of how much capability now sits behind in-context conditioning rather than weight updates.

## 4. Tradeoffs to price in when prompting alone

- **Token economics.** "Token consumption directly correlates with costs, making prompt engineering one of the most impactful optimization levers" ([Maxim AI, 2025](https://www.getmaxim.ai/articles/5-ways-to-optimize-costs-and-latency-in-llm-powered-applications/)). A heavy many-shot prompt re-paid every call can exceed FT TCO at high volumes — recompute the breakeven at the volume you'll actually hit.
- **Latency.** Healthcare case study: prompted accuracy rose from 80.1% → 99.6% but response time rose materially ([PMC11865202, 2025](https://www.ncbi.nlm.nih.gov/pmc/articles/PMC11865202/)). The accuracy/latency tradeoff is explicit and measurable.
- **Context rot.** Long-context prompting requires validation at the prompt length you'll actually use ([Long Context Illusion, 2025](https://medium.com/@yusefulum/the-long-context-illusion-why-bigger-windows-dont-fix-reasoning-464b757c8185)).
- **Drift on model upgrades.** A prompt tuned against today's model may regress on the next. Production prompts now require version control, eval suites, regression dashboards ([Maxim's 2026 practitioner guide](https://www.getmaxim.ai/articles/a-practitioners-guide-to-prompt-engineering-in-2025/)). The flip side: you don't have to retrain.

## 5. A compact decision checklist

Choose **prompting alone** when *all* of these hold:

1. The base model already covers the domain (validate with a 50-example zero-shot run; if accuracy ≥ target − 5%, stop here).
2. All required context per call fits **and has been measured to work** at that length.
3. Knowledge updates can be served via prompt-time context, not weights.
4. Volume × token cost < your FT amortization breakeven (~10K queries/month rule of thumb).
5. Output is reasoning/code/analysis/style, not a rigid structured format with abundant labels.
6. Privacy posture forbids egressing training data but permits inference-time context.
7. The product spec is still iterating.

Escalate to **RAG** when (1) fails because of stale/private/large corpus knowledge but (2) still applies retrieval-side. Escalate to **FT** only when prompting + RAG plateau **below** the target — and you have stable specs, abundant labeled data, and volumes that pay back the tune.

## Sources

- [Karen Pfeifer, *RAG vs. Fine-Tuning vs. Prompt Engineering: A CAIO's Technical Decision Framework* (Medium, Nov 2025)](https://medium.com/@karenpfeifer/rag-vs-fine-tuning-vs-prompt-engineering-a-caios-technical-decision-framework-4584418493fb)
- [Safoura Jolfaei, *Fine-Tuning vs RAG vs Prompt Engineering: When to Use What* (Medium, Nov 2025)](https://medium.com/@sa.aghadavood/fine-tuning-vs-rag-vs-prompt-engineering-when-to-use-what-b288340e33aa)
- [InterSystems, *RAG vs Fine-tuning vs Prompt Engineering: Everything You Need to Know* (2025)](https://www.intersystems.com/resources/rag-vs-fine-tuning-vs-prompt-engineering-everything-you-need-to-know/)
- [Aakash G., *RAG vs. Fine-tuning vs. Prompt Engineering: The Complete Guide to AI Optimization (2025)*](https://www.news.aakashg.com/p/rag-vs-fine-tuning-vs-prompt-engineering)
- [Analytics Vidhya, *Fine-Tuning vs RAG vs Prompt Engineering* (2026)](https://www.analyticsvidhya.com/blog/2026/03/fine-tuning-vs-rag-vs-prompt-engineering/)
- [Appscale Blog, *Fine-Tuning vs RAG vs Prompt Engineering — Enterprise Decision Framework* (2025)](https://appscale.blog/en/blog/fine-tuning-vs-rag-vs-prompt-engineering-when-to-use-what)
- [System Debug, *Fine-tuning vs RAG vs Prompt Engineering 2025: Complete Decision Guide*](https://sysdebug.com/posts/fine-tuning-rag-prompt-engineering/)
- [IBM, *RAG vs fine-tuning vs prompt engineering*](https://www.ibm.com/think/topics/rag-vs-fine-tuning-vs-prompt-engineering)
- [TechTarget, *When to use prompt engineering vs. fine-tuning* (2025)](https://www.techtarget.com/searchenterpriseai/tip/Prompt-engineering-vs-fine-tuning-Whats-the-difference)
- [K2View, *Prompt engineering vs fine-tuning: pros and cons*](https://www.k2view.com/blog/prompt-engineering-vs-fine-tuning/)
- [Heavybit, *LLM Fine-Tuning: A Guide for Engineering Teams in 2025*](https://www.heavybit.com/library/article/llm-fine-tuning)
- [Agarwal et al., *Many-Shot In-Context Learning* (arXiv 2404.11018)](https://arxiv.org/pdf/2404.11018)
- [PEARC 2025, *Exploring Few-Shot Learning: Fine-Tuning vs. In-Context Learning*](https://dl.acm.org/doi/full/10.1145/3708035.3736091)
- [Epium News, *Fine-tuning vs. In-Context Learning: New Research* (2025)](https://epium.com/news/fine-tuning-vs-in-context-learning-llm-customization-research/)
- [Meinke et al., *Frontier Models are Capable of In-Context Scheming* (arXiv 2412.04984, 2025)](https://arxiv.org/pdf/2412.04984)
- [arXiv 2505.24189, *Fine-Tune an SLM or Prompt an LLM? The Case of Generating Low-Code Workflows* (2025)](https://arxiv.org/html/2505.24189v1)
- [arXiv 2509.18762, *When Long Helps Short: Context Length in SFT* (2025)](https://arxiv.org/html/2509.18762v1)
- [Yusef Ulum, *The Long Context Illusion* (Medium, 2025)](https://medium.com/@yusefulum/the-long-context-illusion-why-bigger-windows-dont-fix-reasoning-464b757c8185)
- [RAGFlow, *From RAG to Context — A 2025 Year-End Review*](https://ragflow.io/blog/rag-review-2025-from-rag-to-context)
- [LLM-Stats, *GPT-5.2 vs Claude Opus 4.5: Complete AI Model Comparison 2025*](https://llm-stats.com/blog/research/gpt-5-2-vs-claude-opus-4-5)
- [Adaline Labs, *Comparing GPT-5, Claude Opus 4.1, Gemini 2.5, and Grok-4*](https://labs.adaline.ai/p/comparing-gpt-5-claude-opus-41-gemini)
- [CodingFleet, *Claude Opus 4.8 vs GPT-5.5: Benchmark Comparison*](https://codingfleet.com/blog/claude-opus-4-8-vs-gpt-5-5-comparison/)
- [PMC11865202, *Balancing accuracy and user satisfaction: prompt engineering in healthcare* (2025)](https://www.ncbi.nlm.nih.gov/pmc/articles/PMC11865202/)
- [Maxim AI, *A Practitioner's Guide to Prompt Engineering in 2026*](https://www.getmaxim.ai/articles/a-practitioners-guide-to-prompt-engineering-in-2025/)
- [Maxim AI, *5 Ways to Optimize Costs and Latency in LLM-Powered Applications*](https://www.getmaxim.ai/articles/5-ways-to-optimize-costs-and-latency-in-llm-powered-applications/)
