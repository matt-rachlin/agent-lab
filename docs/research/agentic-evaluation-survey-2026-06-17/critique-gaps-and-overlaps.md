---
doc_id: agentic-evaluation-survey-2026-06-17-critique-gaps-and-overlaps
title: 'agentic-evaluation-survey-2026-06-17: critique-gaps-and-overlaps'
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

## Gaps

### Coding & Software Engineering Beyond SWE-bench
- **LiveCodeBench** (Jain et al., 2024) — competitive programming with temporal hold-out by problem release date; the canonical anti-contamination design for code. Only mentioned in passing under SWE-rebench lineage.
- **BigCodeBench** (Zhuo et al., ICLR 2025) — function-level practical programming with library composition. Absent.
- **RepoBench / CrossCodeEval** — repo-level code completion. Absent.
- **CommitPackFT, CodeContests, APPS** — older but still cited baselines for tracking model trajectory. Absent.
- **Aider's polyglot benchmark** and **WebDev Arena** — actually-used dev workflow evals. Absent.
- **MultiPL-E** — multi-language transpilation/eval. Absent.

### Scientific & Research Agents
- **ScienceQA, ScienceAgentBench, DiscoveryBench** (Majumder et al., 2024) — data-driven hypothesis discovery. ScienceAgentBench mentioned once in HAL list, never characterized.
- **MLE-bench** (OpenAI, 2024) — Kaggle competitions as ML engineering agent eval. Notably missing.
- **PaperBench** (OpenAI, 2025) — reproducing ML papers from scratch. Missing.
- **Lab-Bench** (FutureHouse) — biology research agents. Missing.
- **ChemCrow / ChemBench** — chemistry tool-use. Missing.

### Reasoning Benchmarks
- **GPQA / GPQA-Diamond** (Rein et al., 2024) — graduate-level "Google-proof" QA, near-universal in 2024-26 model cards. Absent.
- **HLE (Humanity's Last Exam)** (CAIS/Scale, 2025) — the headline frontier-reasoning eval since early 2025. Missing entirely.
- **AIME 2024/2025, MATH-500** — math reasoning ladder. Missing.
- **SimpleBench, MuSR, BIG-Bench Extra Hard, ZebraLogic** — adversarial reasoning probes. Missing.
- **NIAH / RULER / LongBench v2 / BABILong** — long-context evaluation; critical for agents with large trajectories, completely absent.

### Safety, Refusal, and Misuse
- **WMDP** (Li et al., 2024) — bioweapons/chem/cyber knowledge benchmark, central to RSP/Preparedness gating. Absent despite the red-team doc.
- **HarmBench** (Mazeika et al., ICML 2024) — standardized red-teaming. Absent.
- **StrongREJECT, JailbreakBench, AdvBench** — jailbreak evaluation infrastructure. Absent.
- **AgentHarm** (Andriushchenko et al., ICLR 2025) — harmful agent task suite. Missing.
- **AgentDojo** (Debenedetti et al., NeurIPS 2024) — prompt injection benchmark for tool-using agents. Missing entirely — major gap given agentic focus.
- **InjecAgent, ASB (Agent Security Bench)** — agent prompt-injection. Missing.
- **MASK, BackdoorLLM** — sycophancy/honesty/backdoor evals. Missing.
- **SALAD-Bench, SORRY-Bench, XSTest** — refusal calibration. Missing.

### Multi-Agent and Communication
- The attribution doc covers MAST, but **CollaborativeBench, MultiAgentBench, BattleAgentBench, MAgIC** — multi-agent capability/coordination benchmarks — are absent.
- **Social-IQa, SOTOPIA** (Zhou et al., ICLR 2024) — social/strategic agent evals. Missing.
- **MELTING-POT** (DeepMind) — multi-agent social dilemmas. Missing.

### Alignment, Honesty, Sycophancy
- **TruthfulQA** — still cited; absent.
- **MASK** (Center for AI Safety, 2025) — honesty under pressure. Absent.
- **Sycophancy evals** (Sharma et al., Anthropic 2023; follow-ups) — absent.
- **Alignment faking** (Greenblatt et al., Anthropic Dec 2024) — landmark; only obliquely referenced via Apollo scheming.

### Memory, Personalization, Long-Horizon State
- **LoCoMo** (long-conversation memory), **LongMemEval**, **MemoryBench** — agent memory evaluation entirely missing. Noted as gap in GAIA but no benchmarks named.
- **Personalized agent evals** (LaMP, PersonaBench) — missing.

### Retrieval-Augmented and Search Agents
- **CRAG** (Meta, 2024) — comprehensive RAG benchmark. Absent.
- **FreshQA / FreshLLMs** — time-sensitive QA. Absent.
- **BrowseComp** (OpenAI, 2025) — mentioned once in agent_benchmarks intro but never described.
- **HotpotQA, MuSiQue, 2WikiMultihopQA** as RAG baselines — absent.
- **MIRAGE** (medical RAG) — absent.

### Tool/Function Calling Coverage Beyond BFCL/ToolBench
- **API-Bank, ToolEyes, MetaTool, NexusRaven benchmark, T-Eval, RoTBench** — absent.
- **ComplexFuncBench, Seal-Tools, ToolACE** — absent.
- **MCP-specific evals** (MCPBench, MCP-Eval) — mentioned in passing but no characterization.

### Computer-Use Beyond OSWorld
- **WebLINX** (Lù et al., NeurIPS 2024) — conversational web nav. Absent.
- **AssistantBench** — mentioned twice as HAL component, never characterized.
- **WorkArena++** (ServiceNow), **VisualAgentBench** — absent.
- **Mobile-Agent benchmarks** (MobileAgentBench, Mobile3M) — absent.
- **Spider2-V, OfficeBench** — enterprise office task evals. Absent.

### Domain-Specific Operational Agents
- **TheAgentCompany** (CMU, 2024) — mentioned once in intro, never described — major omission given "deployable" framing.
- **τ-bench / TAU-bench** (Sierra) — appears once in HAL list; central customer-service agent benchmark, deserves dedicated coverage.
- **AgentClinic, MedAgentBench, ClinicalAgentBench** — medical agents. Absent.
- **FinanceBench, FinAgentBench** — financial agents. Absent.
- **LegalBench-Agent** — absent.
- **CRMArena** (Salesforce) — absent.

### Process Reward Models — Missing Recent Work
- **OmegaPRM** (Google, 2024) — MCTS-based PRM construction. Absent.
- **Qwen2.5-Math-PRM, Skywork-PRM** — mentioned briefly; not characterized.
- **PRMBench** (2024) — bias-aware PRM benchmark companion to ProcessBench. Absent.
- **Reward modeling for agent trajectories** (ArCHer, GenRM) — absent.

### LLM-Judge — Missing
- **JudgeBench** (Tan et al., ICLR 2025) — challenging judge eval. Absent.
- **RewardBench / RewardBench 2** (AI2) — central reward model leaderboard. Absent.
- **Arena-Hard, Arena-Hard-Auto** — judge-based open evals. Absent.
- **MJ-Bench** (multimodal judge) — absent.
- **PandaLM, Auto-J, Prometheus 2** as open judges — absent.
- **Chatbot Arena / LMSYS Arena** as human preference standard — surprisingly absent.

### Cost-Pareto — Missing
- **InferenceBench**, **vLLM/SGLang throughput benchmarks** — cost-axis infrastructure. Absent.
- **Carbon / energy accounting** (mlco2, ML CO2 Impact) — never mentioned despite being a real "cost" dimension.
- **Latency as eval axis** — not covered.

### Contamination — Missing Methods
- **Min-K%, Min-K%++** (Shi et al., ICLR 2024) — membership inference for contamination. Absent.
- **MIA / DE-COP** — absent.
- **Data Contamination Quiz (DCQ)**, **TS-Guessing**, **CleanEval** — absent.
- **LiveBench** (Abacus.AI, 2024) — rolling-update general benchmark. Absent.

### Red-Team — Missing
- **UK AISI / US CAISI** mentioned but specific benchmarks (Inspect AI evals released, cyber range tasks) not characterized.
- **METR's RE-Bench** mentioned but key result on AI vs human ML researchers not detailed.
- **Cybench, InterCode-CTF, NYU CTF Bench** — cyber agent evals. Briefly noted, not characterized.
- **Frontier Safety Framework** (DeepMind) — alongside RSP/Preparedness, absent.
- **Sleeper agents** (Hubinger et al., Anthropic 2024) — absent.

### Reproducibility / Infrastructure
- **Inspect AI** (UK AISI) — mentioned, never described as framework.
- **EleutherAI lm-evaluation-harness** — absent.
- **HELM v2 / HELM Capabilities / HELM Safety** (Stanford CRFM, 2024-25) — major omission given Liang citation in when_eval.
- **OpenAI Evals, BIG-bench, Holistic Evaluation of Vision-Language Models (HEIM)** — absent.
- **GAIA leaderboard contamination concerns** (post-2024 audits) — absent.

### Statistical Methodology — Missing
- **pass@k vs pass^k** is covered but **AC@k, BoN curves, scaling laws of inference-time compute** (Snell et al., Brown et al. 2024) absent.
- **Item Response Theory for benchmarks** (Polo et al., tinyBenchmarks 2024) — absent.
- **Power analysis for agent evals** beyond N≥8 — not covered.

### Long-Horizon and Real-World Deployment
- **GDPval** (OpenAI, 2025) — economically valuable task eval. Absent.
- **OpenAI's Preparedness evals** beyond mentions — absent.
- **Vending-Bench, Agentic-Bench** — long-horizon real-world. Absent.
- **METR uplift studies** (RCT on developer productivity, Feb 2025) — landmark, absent.

## Overlaps

- **HAL coverage is triple-covered**: when_eval (origin/methodology), cost_pareto (Pareto framing as primary topic), and sota_2026_eval (infrastructure section). Some redundancy on "21,730 rollouts / 9×9×9 grid" framing. Consider consolidating into cost_pareto and cross-referencing.
- **Kapoor et al. "AI Agents That Matter"** is the framing anchor in when_eval, cost_pareto, and referenced in sota_2026_eval. The 100×-cost-for-1%-gain pathology appears in both when_eval and cost_pareto with overlapping framing.
- **Pre-registration / ADR-004 / contamination amendment (PaCoST n≥100)** is restated in when_eval, contamination, human_eval, and sota_2026_eval. Each restates the lab's own protocol; redundant.
- **PaCoST methodology** appears in when_eval (briefly), contamination (in full), and human_eval (mentioned). Contamination doc owns it; others should cross-reference.
- **pass^k vs pass@k** derivation appears in when_eval (full derivation) and sota_2026_eval (statistical methodology section, truncated). Consolidate into when_eval.
- **N≥8 seeds + bootstrap CIs** is repeated across when_eval, sota_2026_eval, and implicitly human_eval (sample size 100-200).
- **OSWorld** is described in agent_benchmarks, browser_eval (implicitly via WebArena lineage), and multimodal_eval (most depth). Multimodal owns it most fully; agent_benchmarks summary is partially redundant.
- **WebArena/VisualWebArena** appears in browser_eval (primary) and multimodal_eval (Mind2Web-Live reference). Mostly complementary, slight redundancy in framing.
- **Mind2Web** is covered in browser_eval (with Mind2Web 2) and multimodal_eval (with Mind2Web-Live). Different angles but the static-trajectory framing is repeated.
- **MAST taxonomy** is owned by attribution_eval but the 25-40% MAS correctness range appears separately. Fine.
- **Position bias / length bias / self-preference** in llm_judge_eval overlaps with human_eval section 2 on blinding and family bias. Human_eval should defer to llm_judge_eval rather than reciting the bias list.
- **Apollo Research scheming / METR doubling-time** is in red_team_eval (depth) and sota_2026_eval (METR doubling time restated with different numbers — 7 months in red_team, 4.3 months / 130 days in sota_2026_eval). The two figures are from different METR reports; flag this explicitly to avoid reader confusion.
- **SWE-bench Verified saturation by 2026** appears in swe_bench (primary) and sota_2026_eval (as HAL benchmark). Minor overlap.
- **Contamination probe amendment (n≥100, n=400)** is mentioned in when_eval, contamination, and human_eval. Should live in contamination only.
- **Princeton CITP / HAL provenance** restated in when_eval and cost_pareto with near-identical framing.
