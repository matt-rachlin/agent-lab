---
doc_id: llmops-agentops-survey-2026-06-17-deployment-serving
title: 'llmops-agentops-survey-2026-06-17: deployment_serving'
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

## The Framework Landscape

### vLLM — The De Facto Baseline

vLLM, originating from UC Berkeley's Sky Computing Lab, became the default open-source serving framework on the strength of **PagedAttention**, an OS-paging-inspired KV cache allocator that eliminated the 60-80% memory fragmentation typical of naive KV caches. By 2025, vLLM achieves **14-24x higher throughput than vanilla Hugging Face Transformers** and 2.2-3.5x over early TGI for Llama variants. Its strengths are: (1) the broadest hardware coverage in open source (NVIDIA, AMD ROCm, Intel Gaudi, AWS Neuron, Apple Silicon experimental), (2) the most active model-architecture support, and (3) chunked prefill + speculative decoding as first-class features. vLLM v1 (late 2025) rearchitected the scheduler around a "zero-overhead" Python loop, eliminating a key bottleneck identified in the 0.x series.

### SGLang — The Throughput Leader for Structured Workloads

SGLang's signature contribution is **RadixAttention**: a radix-tree-indexed KV cache that automatically detects and reuses shared prefixes across requests. For multi-turn chat, agent traces, and eval suites that hit the same system prompt thousands of times, this delivers up to **5-6.4x throughput and 3.7x lower latency** versus vLLM. SGLang is now the **fastest framework for DeepSeek-V3/R1** (3.1x over vLLM) due to deep MLA (Multi-head Latent Attention) and MoE kernels, and reportedly serves **trillions of tokens daily across 400,000+ GPUs** in production. Its March 2025 integration into the PyTorch Foundation cemented governance. The February 2026 GB300 NVL72 benchmark showed **25x DeepSeek-R1 throughput vs H200**.

### TensorRT-LLM — The Tuned NVIDIA Ceiling

TensorRT-LLM remains the highest absolute throughput option **when you have the engineering bandwidth to tune it**. Compiled engines, FP8 (Hopper) and FP4 (Blackwell) kernels, and tight Triton integration give it the lowest p95 TTFT under high concurrency (1,280 ms at 100 concurrent vs vLLM's 1,450 ms in published benchmarks). Its 2025 push has been **disaggregated serving**, separating prefill and decode onto distinct GPU pools with KV cache transferred over UCX/NIXL — the same pattern productionized by DeepSeek. TensorRT-LLM is the engine underneath **NVIDIA Dynamo**, NVIDIA's 2025 distributed serving orchestrator that adds smart routing, KV-aware load balancing, and conditional disaggregation. The cost is brittleness: engine rebuilds per model/quant/shape combination and slow time-to-market on new architectures.

### NVIDIA Triton Inference Server

Triton is the orchestration layer, not an inference engine itself. It hosts TensorRT-LLM, vLLM, ONNX, and custom backends behind a uniform gRPC/HTTP API with **model ensembling**, multi-model GPU sharing, and Kubernetes-native scaling. The 2025 story is the merging of Triton with **NVIDIA Dynamo** for disaggregated LLM workloads — Triton handles the protocol surface; Dynamo handles the routing intelligence.

### LMDeploy — The Underdog with Real Numbers

InternLM's LMDeploy ("TurboMind" backend) consistently posts surprising benchmarks: **up to 1.8x higher request throughput than vLLM**, ~4000 tok/s decode at 100 concurrent users, and best-in-class TTFT at low concurrency. Its "persistent batching" is functionally equivalent to continuous batching, with blocked KV cache and dynamic split-and-fuse for prefill chunks. LMDeploy is less broadly adopted in the West but is the de facto choice in the Chinese LLM ecosystem for InternLM, Qwen, and DeepSeek deployments.

### MLC LLM — The Cross-Platform Compiler

MLC LLM uses Apache TVM to compile models for **anywhere**: NVIDIA, AMD, Apple Silicon (Metal), WebGPU in the browser, iOS/Android. It's the only framework on this list that can put a quantized 7B model on a phone. The trade-off is operational maturity — nightly-only releases, less production tooling, narrower model coverage. For **edge deployment of small models**, it's still without serious competition.

## KV Cache: the Dominant Engineering Surface

The KV cache is now the central engineering problem in LLM serving, because:

- For a 70B model at fp16 with 8K context per request, **per-request KV** can exceed 1 GB.
- At batch 32 this is 32 GB — more than the model weights themselves.
- Memory bandwidth (not compute) is the decode bottleneck.

Three management paradigms now coexist:

1. **PagedAttention (vLLM)** — fixed-size physical KV blocks, virtual-to-physical mapping per sequence. Eliminates fragmentation; enables copy-on-write for parallel sampling.
2. **RadixAttention (SGLang)** — a radix tree of token-prefix → KV-block pointers, with LRU eviction. Automatic prefix sharing across unrelated requests with no application-level annotation.
3. **Hierarchical KV (LMCache, Mooncake, NVIDIA Dynamo KV manager)** — three-tier hierarchy: HBM → CPU DRAM → NVMe/RDMA-attached pool. Allows KV reuse across **disaggregated nodes** and across **conversation turns hours apart**. Mooncake (Moonshot/Kimi) and LMCache both report 3-10x effective context throughput on long-conversation workloads.

## Batching Strategies in 2025-2026

**Continuous (in-flight) batching** is now table stakes across vLLM, SGLang, TensorRT-LLM (under the name "in-flight batching"), LMDeploy ("persistent batching"), and TGI. Requests join and leave the batch every decode step rather than waiting for the slowest sequence — eliminating the head-of-line blocking that crippled static batching.

The frontier work is one level above:

- **Chunked prefill** — splitting long-prompt prefill into chunks interleaved with decode steps, so a 32K-token prompt doesn't stall ongoing generations. Standard in vLLM and SGLang.
- **Prefill/decode disaggregation** — separating the compute-bound prefill phase from the memory-bandwidth-bound decode phase onto different GPU pools, transferring KV over RDMA. Pioneered by DeepSeek and Mooncake; now in TensorRT-LLM beta and SGLang.
- **Fairness-aware scheduling** — 2025 papers like FairBatching argue that pure-throughput continuous batching starves long-prompt requests; production schedulers increasingly weight queue time alongside batch fill rate.
- **Speculative decoding** as a batched primitive — vLLM, SGLang, and TensorRT-LLM now support Medusa, EAGLE-2/3, and ngram drafters integrated into the continuous batch, with verifier rejection sampling handled by the same scheduler.

## Empirical Picture for the 12 GB Lab Box

On a single RTX 3080 Ti (Ampere, no FP8), the practical hierarchy for serving an 8B-class model is:

- **vLLM** — easiest setup, broadest model support, good throughput. Default choice for the lab.
- **SGLang** — better when serving agents with shared system prompts (the lab's body-agent composition pattern), better DeepSeek family support.
- **TensorRT-LLM** — overkill for single-GPU; the disaggregation and FP8/FP4 advantages don't apply on Ampere.
- **LMDeploy** — surprisingly competitive on Qwen/InternLM; worth benchmarking if those become primary.
- **MLC LLM** — relevant only if pushing models to a phone or browser.

For MoE models (DeepSeek-V3, Llama-4 Scout/Maverick, Mixtral-style experts), no single GPU is sufficient at any reasonable quantization; the question becomes which framework you'll target on rented multi-GPU capacity, and the 2025-2026 answer is **SGLang for DeepSeek-family, TensorRT-LLM for Llama-family on Hopper/Blackwell**.

## Outlook

The next 12 months will likely consolidate around three trends: (1) **disaggregated serving** moving from beta to default for any deployment serving >10 RPS, with NIXL/UCX as the KV transport standard; (2) **hierarchical KV caching** with RDMA-attached NVMe pools becoming standard infrastructure, treating conversations like database sessions with persistent state; (3) **schedulers as the differentiator** — once kernels and KV layouts converge across frameworks, the win condition shifts to smarter batching, fairness, SLO-aware admission control, and speculative-decoding integration. Expect vLLM and SGLang to remain the leading open-source choices, with TensorRT-LLM + Dynamo dominating large NVIDIA deployments and LMDeploy holding its niche in the Chinese ecosystem.

Sources:
- [Comparing the Top 6 Inference Runtimes for LLM Serving in 2025 — MarkTechPost](https://www.marktechpost.com/2025/11/07/comparing-the-top-6-inference-runtimes-for-llm-serving-in-2025/)
- [vLLM, SGLang, or TensorRT-LLM? Picking an Inference Engine — Jarvislabs](https://jarvislabs.ai/blog/vllm-sglang-trtllm-comparison)
- [vLLM vs TensorRT-LLM vs SGLang: H100 Benchmarks (2026) — Spheron](https://www.spheron.network/blog/vllm-vs-tensorrt-llm-vs-sglang-benchmarks/)
- [Best LLM Inference Engines (2026) — Yotta Labs](https://www.yottalabs.ai/post/best-llm-inference-engines-in-2026-vllm-tensorrt-llm-tgi-and-sglang-compared)
- [LLM Engineer's Almanac — Modal](https://modal.com/llm-almanac/advisor)
- [SGLang 2026: High-Performance Inference Engine — Programming Helper](https://www.programming-helper.com/tech/sglang-2026-high-performance-llm-inference-framework)
- [SGLang Production Deployment Guide — Spheron](https://www.spheron.network/blog/sglang-production-deployment-guide/)
- [What Is SGLang? Architecture, Performance — Yotta Labs](https://www.yottalabs.ai/post/what-is-sglang-architecture-performance-and-when-to-use-it)
- [SGLang Documentation](https://docs.sglang.io/)
- [Disaggregated Serving — TensorRT-LLM](https://nvidia.github.io/TensorRT-LLM/1.2.0rc6/features/disagg-serving.html)
- [Disaggregated Serving in TensorRT-LLM Tech Blog](https://nvidia.github.io/TensorRT-LLM/blogs/tech_blog/blog5_Disaggregated_Serving_in_TensorRT-LLM.html)
- [Beyond the Buzz: A Pragmatic Take on Inference Disaggregation (arXiv 2506.05508)](https://arxiv.org/pdf/2506.05508)
- [Not All Prefills Are Equal: PPD Disaggregation for Multi-turn LLM Serving (arXiv 2603.13358)](https://arxiv.org/pdf/2603.13358)
- [LMDeploy on GitHub](https://github.com/InternLM/lmdeploy)
- [LMDeploy Documentation](https://lmdeploy.readthedocs.io/)
- [vLLM vs TensorRT-LLM vs HF TGI vs LMDeploy — MarkTechPost](https://www.marktechpost.com/2025/11/19/vllm-vs-tensorrt-llm-vs-hf-tgi-vs-lmdeploy-a-deep-technical-comparison-for-production-llm-inference/)
- [Benchmarking LLM Inference Backends — Sean Sheng, TDS](https://medium.com/data-science/benchmarking-llm-inference-backends-6c8ae46e72e4)
- [Best LLM Inference Engine? TensorRT vs vLLM vs LMDeploy vs MLC-LLM](https://medium.com/@zaiinn440/best-llm-inference-engine-tensorrt-vs-vllm-vs-lmdeploy-vs-mlc-llm-e8ff033d7615)
- [Static, dynamic and continuous batching — BentoML](https://bentoml.com/llm/inference-optimization/static-dynamic-continuous-batching)
- [FairBatching: Fairness-Aware Batch Formation for LLM Inference (arXiv 2510.14392)](https://arxiv.org/pdf/2510.14392)
- [TensorRT-LLM | NVIDIA Developer](https://developer.nvidia.com/tensorrt-llm)
- [Cost-Effective Deployment of DeepSeek R1 with Intel Xeon 6 on SGLang — LMSYS](https://www.lmsys.org/blog/2025-07-14-intel-xeon-optimization/)
