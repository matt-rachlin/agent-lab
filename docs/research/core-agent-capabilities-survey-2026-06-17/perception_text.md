---
doc_id: core-agent-capabilities-survey-2026-06-17-perception-text
title: 'Text and Document Perception for LLM Agents: Parsing, Layout Understanding, and Structured Extraction (2024-2026)'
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

# Text and Document Perception for LLM Agents: Parsing, Layout Understanding, and Structured Extraction (2024-2026)

## The problem

LLM agents that need to act on documents - contracts, invoices, scientific papers, financial filings, scanned forms - face a perception bottleneck. Raw PDF byte streams and screenshot pixels do not map cleanly to the token-level reasoning surface of a language model. Tables flatten into gibberish, multi-column layouts interleave, formulas dissolve, figure captions float free of their figures, and handwritten or low-quality scans defeat naive text extraction. The gap between "the model is capable" and "the agent reliably acts on this document" is almost always closed by the parsing/perception layer, not by the LLM itself. Research and tooling from 2024-2026 has converged on three approaches that increasingly blur together: traditional layout-aware OCR pipelines, end-to-end vision-language document models, and hybrid parsers that route between them.

## Layout-aware document parsing: the open-source landscape

A handful of open-source document parsers have become the default building blocks for agent pipelines, and their design choices reveal where the field has settled.

**Docling**, released by IBM Research in late 2024, has become a strong reference point. The [Docling Technical Report (arXiv:2408.09869)](https://arxiv.org/abs/2408.09869) describes a pipeline that combines a layout analysis model (DocLayNet-trained), a table structure recognition model (TableFormer), and OCR fallback, emitting a unified `DoclingDocument` representation that downstreams can serialize as Markdown, JSON, or HTML. The [Docling repository](https://github.com/docling-project/docling) — now under the LF AI & Data Foundation — emphasizes local CPU execution and explicit format fidelity for tables and reading order. The follow-up [SmolDocling (arXiv:2503.11576)](https://arxiv.org/abs/2503.11576), a 256M-parameter ultra-compact VLM trained jointly with Docling's team, demonstrated that end-to-end document conversion can be done in a single forward pass at competitive quality, generating a structured `DocTags` markup that preserves layout semantics. This is one of the clearest signals that the parser-vs-VLM dichotomy is collapsing.

**Marker**, from [VikParuchuri's repository](https://github.com/VikParuchuri/marker), takes a similar layout-first stance but is optimized for academic PDFs - papers, textbooks - and produces Markdown with strong equation and reference handling. Marker uses the Surya OCR stack and a layout model trained on academic content. In community benchmarks throughout 2025, Marker and Docling traded leads depending on document class: Marker dominated on scientific PDFs with heavy math; Docling was more robust on enterprise documents with complex tables.

**Unstructured** ([Unstructured.io](https://unstructured.io/), [GitHub](https://github.com/Unstructured-IO/unstructured)) takes a different stance, prioritizing breadth over depth. It supports dozens of file formats out of the box, with configurable strategies (`fast`, `hi_res`, `ocr_only`) that trade quality for latency. Its element-typed output (`Title`, `NarrativeText`, `Table`, `ListItem`) maps directly onto RAG chunking pipelines, which is why it became the de facto loader in LangChain and LlamaIndex stacks. The trade-off is that table fidelity lags Docling and Marker on hard layouts.

**LlamaParse** ([docs](https://docs.cloud.llamaindex.ai/llamaparse/)), from LlamaIndex, is a hosted parser that explicitly targets agent and RAG use cases. It supports a "premium" mode that uses VLMs for layout and table understanding and has invested heavily in JSON output schemas designed for downstream LLM consumption. Because it is a service, it absorbed a series of model upgrades through 2025 without forcing users to retune their pipelines - a real operational advantage that pure open-source parsers do not offer.

**MinerU** ([GitHub](https://github.com/opendatalab/MinerU)) from OpenDataLab emerged in 2024 and gained ground in 2025 with its [MinerU 2 technical report (arXiv:2409.18839)](https://arxiv.org/abs/2409.18839). It combines a layout model, formula recognition (UniMERNet), and table recognition, and ships with strong defaults for Chinese-language scientific documents - a non-trivial gap in the English-first ecosystem.

For comparative analysis, the [OmniDocBench (arXiv:2412.07626)](https://arxiv.org/abs/2412.07626) released by OpenDataLab in late 2024 has become the standard benchmark. It evaluates document parsing across nine page-type categories with fine-grained metrics for text, tables, formulas, and reading order. Results published through 2025 consistently show Docling, MinerU, and the strongest VLM-based parsers clustering at the top, with the gap between them depending heavily on document type rather than on a single "best" tool.

## End-to-end vision-language document models

The other major thread is treating document perception as a vision task end-to-end, skipping the parser-then-LLM split entirely.

**Nougat** ([arXiv:2308.13418](https://arxiv.org/abs/2308.13418)) from Meta predates this period but established the recipe: a vision encoder feeding a text decoder, trained to emit Markdown directly from page images. **GOT-OCR2.0** ([arXiv:2409.01704](https://arxiv.org/abs/2409.01704)) extended this approach across handwriting, tables, formulas, and music notation in a single 580M-parameter model. By 2025 the dominant approach was to use general-purpose VLMs - **Qwen2.5-VL** ([arXiv:2502.13923](https://arxiv.org/abs/2502.13923)), **InternVL3** ([arXiv:2504.10479](https://arxiv.org/abs/2504.10479)), and **Llama 3.2 Vision** - which were explicitly trained on document understanding benchmarks like DocVQA, ChartQA, and InfographicVQA. The Qwen2.5-VL report shows competitive performance on document parsing tasks against specialized models, with the advantage of being controllable via natural-language instructions ("extract the line-item table as JSON").

**olmOCR** ([arXiv:2502.18443](https://arxiv.org/abs/2502.18443)) from AI2 is a notable specialized release: a 7B VLM fine-tuned for at-scale PDF linearization, designed to convert millions of PDFs into clean training corpora. Its core contribution is data: AI2 released a 250K-page training set called olmOCR-mix-0225 ([HuggingFace](https://huggingface.co/datasets/allenai/olmOCR-mix-0225)) with carefully curated structured-output annotations.

The benchmark that has shaped this thread is **OCRBench v2** ([arXiv:2501.00321](https://arxiv.org/abs/2501.00321)), which substantially expanded the original OCRBench across 10K human-verified question-answer pairs covering layout, structured extraction, and complex reasoning. Results published through 2025 showed that GPT-4o and Claude 3.5 Sonnet led on holistic understanding while specialized models like GOT-OCR2.0 and olmOCR led on faithful text extraction - a useful split because it maps onto the agent design choice: do you need verbatim text, or do you need a downstream answer?

## Table extraction as a separate hard problem

Tables remain the single hardest layout problem and have warranted dedicated research. **TableFormer** (used inside Docling) and Microsoft's **Table Transformer** ([GitHub](https://github.com/microsoft/table-transformer)) remain strong baselines. The [PubTables-1M dataset](https://arxiv.org/abs/2110.00061) underpins most training. The 2024-2025 wave has been about applying VLMs directly: papers like [Multimodal Table Understanding (ACL 2024)](https://arxiv.org/abs/2406.08100) and follow-ups have shown VLMs can match or exceed specialized models on table-question-answering, though specialized models retain an edge on faithful HTML reconstruction. In agent practice, the operational pattern has become: use a specialized parser for structure extraction, then hand the resulting Markdown/HTML table to the LLM for reasoning.

## OCR for agents: beyond text extraction

For agents specifically - as opposed to RAG indexing - the requirements shift. An agent that processes an invoice needs grounded coordinates (so it can highlight what it cited), structured field extraction (so it can populate a downstream system), and confidence signals (so it can ask for help when unsure). This has driven research toward **document-grounded extraction**.

The [DocLLM paper from JPMorgan (arXiv:2401.00908)](https://arxiv.org/abs/2401.00908) was an early instance: a layout-aware language model that ingests text plus 2D bounding-box positions rather than rendered pixels, sidestepping the cost of a vision encoder while preserving spatial reasoning. Layout-aware text-only encoders like **LayoutLMv3** remain strong baselines for form extraction tasks (FUNSD, CORD, SROIE) and are widely used inside production document-AI pipelines.

For interactive agents that operate on documents through screenshots - particularly in browser and desktop automation - the relevant research has converged on **screen perception** as a sibling problem. [ScreenAgent (arXiv:2402.07945)](https://arxiv.org/abs/2402.07945), [SeeClick (arXiv:2401.10935)](https://arxiv.org/abs/2401.10935), and [UGround (arXiv:2410.05243)](https://arxiv.org/abs/2410.05243) developed VLM-based grounding for UI elements. By 2025 this had merged with general document understanding in models like Anthropic's computer-use Sonnet and OpenAI's CUA, which treat documents and UI surfaces as a single perception problem.

## Practical agent integration patterns

Three patterns have emerged for wiring this into agent stacks:

1. **Pre-process to Markdown, then act.** Use Docling, Marker, or LlamaParse to convert documents to Markdown or structured JSON ahead of time, persist to a store, and let the agent reason over text. This is the dominant RAG pattern and is well-supported by LangChain (`UnstructuredLoader`, `DoclingLoader`), LlamaIndex (`LlamaParse`), and Haystack.

2. **VLM-direct with retrieval over images.** Skip text extraction; index page images with a vision-language embedding model like **ColPali** ([arXiv:2407.01449](https://arxiv.org/abs/2407.01449)), which embeds pages as patch sequences and retrieves visually-relevant pages for direct VLM consumption. ColPali and its successor [ColQwen](https://huggingface.co/vidore/colqwen2-v1.0) have become widely adopted in 2025; the [ViDoRe benchmark](https://huggingface.co/spaces/vidore/vidore-leaderboard) tracks progress. This pattern is especially strong for charts, diagrams, and layout-heavy financial documents where text extraction loses critical signal.

3. **Hybrid: parse for structure, VLM for ambiguity.** Run a fast parser first; route uncertain pages (low OCR confidence, complex tables) to a VLM with a targeted prompt. This is the pattern most production stacks have ended up at because it controls cost while preserving quality.

## Where things are converging

The clearest 2025-into-2026 trend is the **collapse of the parser/VLM distinction**. SmolDocling demonstrated that a small VLM trained to emit structured DocTags can match dedicated parser pipelines. olmOCR showed that mid-size VLMs trained on high-quality structured annotations beat OCR-then-LLM stacks on faithful extraction. General-purpose VLMs like Qwen2.5-VL and InternVL3 keep absorbing document-understanding capabilities. At the same time, dedicated parsers like Docling and Marker keep gaining VLM-based components inside them. The end state looks like: a single small-to-mid VLM, trained or post-trained on document data, emitting structured output that downstream agents can act on directly, with specialized models reserved for the highest-fidelity needs (legal contracts, regulatory filings, scientific equations).

For an agent builder choosing today: Docling or Marker for offline parsing where you control the stack; LlamaParse when you want a managed service; ColPali-style retrieval when documents are layout-heavy and visual; and a strong VLM (Qwen2.5-VL, Claude Sonnet with vision, GPT-4o) as either a fallback or the sole perception layer when latency and cost allow. OmniDocBench and OCRBench v2 remain the right places to ground decisions in evidence rather than vendor claims.

Sources:
- [Docling Technical Report (arXiv:2408.09869)](https://arxiv.org/abs/2408.09869)
- [Docling repository](https://github.com/docling-project/docling)
- [SmolDocling (arXiv:2503.11576)](https://arxiv.org/abs/2503.11576)
- [Marker repository](https://github.com/VikParuchuri/marker)
- [Unstructured GitHub](https://github.com/Unstructured-IO/unstructured)
- [LlamaParse docs](https://docs.cloud.llamaindex.ai/llamaparse/)
- [MinerU repository](https://github.com/opendatalab/MinerU)
- [MinerU technical report (arXiv:2409.18839)](https://arxiv.org/abs/2409.18839)
- [OmniDocBench (arXiv:2412.07626)](https://arxiv.org/abs/2412.07626)
- [Nougat (arXiv:2308.13418)](https://arxiv.org/abs/2308.13418)
- [GOT-OCR2.0 (arXiv:2409.01704)](https://arxiv.org/abs/2409.01704)
- [Qwen2.5-VL (arXiv:2502.13923)](https://arxiv.org/abs/2502.13923)
- [InternVL3 (arXiv:2504.10479)](https://arxiv.org/abs/2504.10479)
- [olmOCR (arXiv:2502.18443)](https://arxiv.org/abs/2502.18443)
- [olmOCR-mix-0225 dataset](https://huggingface.co/datasets/allenai/olmOCR-mix-0225)
- [OCRBench v2 (arXiv:2501.00321)](https://arxiv.org/abs/2501.00321)
- [Table Transformer](https://github.com/microsoft/table-transformer)
- [PubTables-1M (arXiv:2110.00061)](https://arxiv.org/abs/2110.00061)
- [Multimodal Table Understanding (arXiv:2406.08100)](https://arxiv.org/abs/2406.08100)
- [DocLLM (arXiv:2401.00908)](https://arxiv.org/abs/2401.00908)
- [ScreenAgent (arXiv:2402.07945)](https://arxiv.org/abs/2402.07945)
- [SeeClick (arXiv:2401.10935)](https://arxiv.org/abs/2401.10935)
- [UGround (arXiv:2410.05243)](https://arxiv.org/abs/2410.05243)
- [ColPali (arXiv:2407.01449)](https://arxiv.org/abs/2407.01449)
- [ColQwen2 model card](https://huggingface.co/vidore/colqwen2-v1.0)
- [ViDoRe leaderboard](https://huggingface.co/spaces/vidore/vidore-leaderboard)
