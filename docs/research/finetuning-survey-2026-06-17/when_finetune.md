---
doc_id: finetuning-survey-2026-06-17-when-finetune
title: 'when_finetune'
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

# when_finetune

I have enough material. Let me compose the doc.

# When to Use Fine-Tuning: A 2026 Decision Framework

Fine-tuning is the most invasive lever you can pull on an LLM — it changes the weights — and in 2026 it is also the most over-applied. With long-context windows now routinely above 200k tokens, retrieval-augmented generation (RAG) stacks mature, and prompt-engineering cookbooks well established, the case for fine-tuning has narrowed but sharpened. This doc lays out concrete signals that should push you toward fine-tuning, and equally concrete signals that should push you somewhere cheaper.

The headline: **fine-tune for behavior, retrieve for knowledge, prompt for one-shots, and stuff context when the corpus is small enough to fit.** The four are not a ladder of sophistication — they are different tools for different problems.

## The four-way decision

The 2026 consensus splits LLM customization into four levers:

1. **Prompt engineering** — modify the input, not the model. Days to ship, near-zero infra cost.
2. **RAG** — give the model retrieved context at inference time. Days-to-weeks to ship, $70–$1,000/month typical TCO for low-to-mid traffic.
3. **Long context** — paste the whole corpus into the window. Works up to ~200k tokens before latency degrades sharply.
4. **Fine-tuning** (full FT, LoRA, QLoRA, or distillation) — change the weights. Weeks to ship, and a 10×–50× higher total cost of ownership per experiment than a well-architected RAG system, per [Karen Pfeifer's CAIO decision framework](https://medium.com/@karenpfeifer/rag-vs-fine-tuning-vs-prompt-engineering-a-caios-technical-decision-framework-4584418493fb).

[The New Stack](https://thenewstack.io/prompting-vs-rag-vs-fine-tuning-why-its-not-a-ladder/) frames the right mental model: this is not a maturity escalator where you graduate from prompts to RAG to fine-tuning. It's a portfolio. The most sophisticated 2026 systems route requests to whichever lever fits — and per the same source, roughly 60% of production LLM projects in 2025–2026 use both fine-tuning and RAG together.

## The signal that actually justifies fine-tuning: behavior, not knowledge

The single sharpest decision rule in the recent literature, from [Alex Bobes' real-cost writeup](https://alexbobes.com/artificial-intelligence/rag-vs-fine-tuning/):

> **Fine-tune when the model's behavior is wrong, not when its knowledge is lacking.**

Concretely:

- If users complain the model **doesn't know** something — facts about your product, the contents of a contract, last quarter's revenue — that's a RAG problem. Fine-tuning bakes knowledge in at training time and goes stale; per [Arthi Rajendran](https://arthirajendran.substack.com/p/fine-tuning-llms-in-2025-is-retrieval), if your data updates weekly or faster, a fine-tuned model is the wrong tool.
- If users complain the model **doesn't act right** — wrong tone, wrong format, missing required fields, breaking JSON, refusing tasks it should accept, accepting tasks it should refuse — that's a fine-tuning candidate.

The diagnostic test from Bobes: *"If you catch yourself writing thousand-word system prompts to control output format, that's usually a signal that fine-tuning would clean things up."*

## Concrete fine-tuning signals

### 1. Behavior consistency at scale

[AI Dev Day's 2026 guide](https://aidevdayindia.org/blogs/fine-tuning-llms-lora-qlora/fine-tuning-llms-lora-qlora.html) makes the volume argument crisp: prompt engineering produces variable results, and "at a thousand requests per day, 'mostly follows the format' becomes hundreds of malformed outputs." Fine-tuning collapses that variance.

**Signal:** you have >~1,000 requests/day and a prompt-engineered solution that's 95% reliable. The 5% tail is what fine-tuning fixes.

### 2. Latency budget excludes a retrieval round-trip

[Synthmetric's tools-vs-RAG-vs-FT breakdown](https://synthmetric.com/when-to-use-tools-vs-rag-vs-fine%E2%80%91tuning/) calls this out directly: *"When the latency budget is tight and you can't afford a retrieval round-trip — a fine-tuned model answers in one shot."* Every context lookup and tool call adds latency. The [Redis RAG-vs-long-context analysis](https://redis.io/blog/rag-vs-large-context-window-ai-apps/) notes that long-context prefill can hit 3–10 seconds on a single H100 at 20k–130k tokens because of O(n²) attention.

**Signal:** sub-second p99 latency requirement + a workflow that would otherwise need >10k tokens of retrieved context or system prompt.

### 3. Style or voice the brand depends on

[Let's Data Science's LoRA guide](https://letsdatascience.com/blog/fine-tuning-llms-with-lora-and-qlora-complete-guide) puts it bluntly: *"You want every output to sound like your brand's voice, not a generic assistant."* No amount of prompt engineering reproduces a tone the way a few hundred curated examples can.

**Signal:** you have a style guide, a voice, or a customer-facing surface where "generic LLM output" is a brand liability.

### 4. Specialized vocabulary or output schema the base model fumbles

For regulated domains, [IntuitionLabs' pharma comparison](https://intuitionlabs.ai/articles/llms-fine-tuning-vs-distillation-vs-prompting) notes that fine-tuning "excels at preserving a model's depth, making it ideal for domain-specific specialization." If your domain has structured outputs (FHIR, HL7, legal citations, internal JSON schemas) the base model produces 80% correctly, fine-tuning closes the gap.

**Signal:** schema adherence below ~98% after prompt engineering, with structured-output mode enabled, on a held-out eval set.

### 5. Cost at high volume

[The Dataletter's $10K decision guide](https://www.thedataletter.com/p/choosing-between-fine-tuning-rag) and [SFAI Labs' distillation case](https://sfailabs.com/guides/the-ai-project-distillation-case-when-a-smaller-fine-tune-beats-a-bigger-model) both make the inverted-economics argument: at high enough volume, a fine-tuned 7B beats prompting a frontier model. SFAI Labs reports the 2026 cost band for a narrow-workload distillation project at **$35,000–$120,000**, with monthly inference savings of $46,000–$48,500 — payback in roughly three months.

**Signal:** monthly LLM API spend > ~$20k on a workload where >70% of the traffic is the same task shape.

## Concrete signals against fine-tuning

### 1. Knowledge changes weekly or faster

[Sprinklenet's framework](https://sprinklenet.com/rag-vs-fine-tuning-vs-prompting-how-to-choose) and the [InterSystems guide](https://www.intersystems.com/resources/rag-vs-fine-tuning-vs-prompt-engineering-everything-you-need-to-know/) converge here: fine-tuned models go stale. Pricing, inventory, policy, news, support docs that change with releases — RAG, every time.

### 2. You need source attribution

RAG produces auditable citations; fine-tuning bakes information into weights with no provenance. For regulated environments — government, healthcare, finance — this is a hard requirement, not a preference (InterSystems).

### 3. You have fewer than ~500 high-quality examples

[Manali Somani's 2025 analysis](https://manalisomani099.medium.com/fine-tuning-vs-rag-in-2025-which-approach-wins-99dca6fd00df) puts the empirical floor at **500–5,000 high-quality examples** for reliable fine-tuning results. Below 500, you'll either overfit or produce a model indistinguishable from the base. [DigitalOcean's LoRA tutorial](https://www.digitalocean.com/community/tutorials/fine-tune-llms-with-lora-for-custom-domains) notes that LoRA in particular "is especially sensitive to inconsistencies, noise, and poorly structured examples" because it has so few parameters to work with — bad data does more damage proportionally.

### 4. Your entire corpus fits in long context

[Preksha Dewoolkar's tradeoff guide](https://medium.com/@officialpreksha2166/rag-vs-fine-tuning-vs-long-context-when-to-use-what-and-why-most-teams-get-it-wrong-388cc446ff3c) gives a useful threshold: if your total knowledge base fits under roughly 200,000 tokens (~150,000 words), stuffing the whole thing into a long context window can be faster and cheaper than building retrieval infrastructure. With Claude's 200k+ windows and Gemini's million-token windows now standard ([elvex's 2026 comparison](https://www.elvex.com/blog/context-length-comparison-ai-models-2026)), this raises the bar for when you actually need RAG, let alone fine-tuning.

The caveat: long context has its own latency penalty. [The Redis context-overflow piece](https://redis.io/blog/context-window-overflow/) notes that time-to-first-token grows roughly with context length, and developers have reported "latencies approaching minutes" near the hundreds-of-thousands-of-tokens mark.

### 5. The task is exploratory or one-off

If you're still figuring out what the task even is, fine-tuning locks you into a particular formulation. Stay in prompt-engineering land until the workload stabilizes.

## The 2026 hybrid: fine-tune for behavior, RAG for facts

The dominant 2026 pattern is hybrid. From [Imagera's LoRA guide](https://imagera.ai/guides/what-is-lora-guide-ai-model-fine-tuning-2026):

> **For specialized applications like a medical Q&A assistant: LoRA trains the model to use clinical tone and follow documentation standards, while RAG provides current drug interactions and clinical guidelines.**

[Seldo's "2026 is the year of fine-tuned small models"](https://seldo.com/posts/2026-is-the-year-of-fine-tuned-small-models/) names AirBnB and Cursor as production examples: different parts of the interaction get routed to different small, fine-tuned models, each one cheap to run because it's narrow. The frontier model is reserved for the routing decision and the hard cases.

## A diagnostic checklist

Before opening a fine-tuning ticket, run through this:

| Question | If "yes" lean toward |
|---|---|
| Does the model lack knowledge that changes weekly? | **RAG** |
| Do you need source citations? | **RAG** |
| Does the corpus fit in 200k tokens and rarely change? | **Long context** |
| Is the prompt < 2k tokens and accuracy already high enough? | **Prompting** |
| Is your traffic < ~1,000 req/day on this task? | **Prompting + RAG** |
| Do you have 500+ curated, high-quality examples? | (Pre-req for FT) |
| Does behavior matter more than the specific facts in the output? | **Fine-tuning** |
| Is monthly LLM spend > ~$20k on a narrow task shape? | **Fine-tuning / distillation** |
| Is your p99 latency budget incompatible with retrieval? | **Fine-tuning** |
| Do you need brand voice, style, or schema adherence > 98%? | **Fine-tuning** |

If three or more "fine-tuning" rows light up, start with **LoRA or QLoRA on a 7B–14B base model**. Per the [AI Dev Day 2026 guide](https://aidevdayindia.org/blogs/fine-tuning-llms-lora-qlora/fine-tuning-llms-lora-qlora.html), a single consumer GPU can specialize a 7B on domain data in an afternoon — updating ~0.1% of parameters and compressing the rest to 4-bit integers. Don't reach for full fine-tuning unless LoRA leaves measurable headroom on your eval set.

And per the [agami.ai context-engineering vs FT analysis](https://blog.agami.ai/context-engineering-vs-fine-tuning-vs-distillation-how-to-decide/) and [SFAI Labs](https://sfailabs.com/guides/the-ai-project-distillation-case-when-a-smaller-fine-tune-beats-a-bigger-model): **lock the eval set before you start.** Synthetic evaluations whose inputs were derived from the artifact under test are a smoke signal, not evidence. The trap that kills most fine-tuning projects is declaring victory on a benchmark the fine-tuned model was effectively trained against.

## Bottom line

Fine-tuning in 2026 has a narrower but sharper indication than it did in 2023. The lever to pull when:

- The behavior — tone, format, schema, refusal patterns — is the problem.
- You have ≥500 high-quality examples that represent that behavior.
- Volume is high enough that per-call savings justify a project.
- Knowledge is stable enough that you won't retrain every week.

Everything else — fresh facts, citations, exploration, low volume — is better served by retrieval, long context, or a sharper prompt.

## Sources

- [RAG vs. Fine-Tuning vs. Prompt Engineering: A CAIO's Technical Decision Framework — Karen Pfeifer, Nov 2025](https://medium.com/@karenpfeifer/rag-vs-fine-tuning-vs-prompt-engineering-a-caios-technical-decision-framework-4584418493fb)
- [Prompting vs. RAG vs. fine-tuning: Why it's not a ladder — The New Stack](https://thenewstack.io/prompting-vs-rag-vs-fine-tuning-why-its-not-a-ladder/)
- [RAG vs Fine-tuning vs Prompt Engineering — InterSystems](https://www.intersystems.com/resources/rag-vs-fine-tuning-vs-prompt-engineering-everything-you-need-to-know/)
- [Fine-Tuning LLMs in 2025: Is Retrieval-Augmented Generation the Better Bet? — Arthi Rajendran](https://arthirajendran.substack.com/p/fine-tuning-llms-in-2025-is-retrieval)
- [Choosing Between Fine-Tuning, RAG, and Prompt Engineering: A $10K Decision Guide — The Dataletter](https://www.thedataletter.com/p/choosing-between-fine-tuning-rag)
- [RAG vs. Fine-Tuning vs. Prompting: How to Choose — Sprinklenet](https://sprinklenet.com/rag-vs-fine-tuning-vs-prompting-how-to-choose)
- [RAG vs Large Context Window: Real Trade-offs for AI Apps — Redis](https://redis.io/blog/rag-vs-large-context-window-ai-apps/)
- [Context Window Overflow in 2026 — Redis](https://redis.io/blog/context-window-overflow/)
- [RAG vs Fine-tuning vs Long Context: When to Use What — Preksha Dewoolkar](https://medium.com/@officialpreksha2166/rag-vs-fine-tuning-vs-long-context-when-to-use-what-and-why-most-teams-get-it-wrong-388cc446ff3c)
- [Context Length Comparison: Leading AI Models in 2026 — elvex](https://www.elvex.com/blog/context-length-comparison-ai-models-2026)
- [Fine-Tune LLMs with LoRA and QLoRA: 2026 Guide — AI Dev Day](https://aidevdayindia.org/blogs/fine-tuning-llms-lora-qlora/fine-tuning-llms-lora-qlora.html)
- [Master LoRA and QLoRA: Fine-Tuning LLMs on Consumer GPUs — Let's Data Science](https://letsdatascience.com/blog/fine-tuning-llms-with-lora-and-qlora-complete-guide)
- [What Is LoRA? AI Model Fine-Tuning for Stable Diffusion Explained (2026) — Imagera AI](https://imagera.ai/guides/what-is-lora-guide-ai-model-fine-tuning-2026)
- [Parameter-Efficient Fine-Tuning with LoRA Using Custom Data — DigitalOcean](https://www.digitalocean.com/community/tutorials/fine-tune-llms-with-lora-for-custom-domains)
- [Fine-Tuning vs Distillation vs Prompt Engineering in Pharma — IntuitionLabs](https://intuitionlabs.ai/articles/llms-fine-tuning-vs-distillation-vs-prompting)
- [The AI Project Distillation Case: When a Smaller Fine-Tune Beats a Bigger Model — SFAI Labs](https://sfailabs.com/guides/the-ai-project-distillation-case-when-a-smaller-fine-tune-beats-a-bigger-model)
- [2026 is the year of fine-tuned small models — Seldo](https://seldo.com/posts/2026-is-the-year-of-fine-tuned-small-models/)
- [Context Engineering vs Fine-Tuning vs Distillation — Agami](https://blog.agami.ai/context-engineering-vs-fine-tuning-vs-distillation-how-to-decide/)
- [Fine-Tuning vs RAG in 2025: Which Approach Wins? — Manali Somani](https://manalisomani099.medium.com/fine-tuning-vs-rag-in-2025-which-approach-wins-99dca6fd00df)
- [RAG vs Fine-Tuning: When to Use Each (With Real Cost Data) — Alex Bobes](https://alexbobes.com/artificial-intelligence/rag-vs-fine-tuning/)
- [When to Use Tools vs. RAG vs. Fine‑Tuning — Synthmetric](https://synthmetric.com/when-to-use-tools-vs-rag-vs-fine%E2%80%91tuning/)
