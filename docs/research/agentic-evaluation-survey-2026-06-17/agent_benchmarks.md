---
doc_id: agentic-evaluation-survey-2026-06-17-agent-benchmarks
title: 'agent_benchmarks'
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

# agent_benchmarks

I have enough material. Synthesizing now.

# General Agent Benchmarks (2024–2026): Coverage Map and Gaps

The agent-benchmark landscape that matured between late 2023 and mid-2026 broke from the static QA / single-turn paradigm of MMLU and HellaSwag toward **multi-step, tool-using, environment-grounded evaluation**. The named benchmarks cluster into roughly four axes: knowledge-work assistants (GAIA), tool-use environments (AgentBench), domain-specific operational agents (MLAgentBench, AgentClinic, TheAgentCompany), computer-use / GUI (OSWorld), and information-retrieval-as-research (BrowseComp). Each illuminates one slice of "deployable agent" capability and leaves systematic blind spots.

## GAIA — knowledge-work generalist

Introduced by Mialon et al. (Meta/HuggingFace, Nov 2023; ICLR 2024), [GAIA](https://arxiv.org/abs/2311.12983) is 466 questions across three difficulty levels, with 300 answers held private to power a [HuggingFace leaderboard](https://pricepertoken.com/leaderboards/benchmark/gaia). Questions demand multi-modal reasoning, browsing, file handling, and tool chaining. The headline gap is dramatic: humans hit 92%, GPT-4 with plugins originally hit ~15%. As of mid-2026, top models (GPT-5 Mini ~44.8%, Claude 3.7 Sonnet ~43.9%) still trail humans by ~50 absolute points. GAIA's strength is conceptual purity — answers are single, objectively verifiable strings, so scoring is cheap and tractable. Its weakness is fragility to web drift (questions that depend on live pages decay) and that "real-world" is approximated through curated questions rather than authentic workflows.

**Coverage**: tool-orchestrated knowledge work, single-shot. **Gap**: no stateful environment; no long-horizon trajectory; no multi-session memory.

## AgentBench — eight-environment tool harness

[AgentBench](https://arxiv.org/abs/2308.03688) (Liu et al., Tsinghua/THUDM, ICLR 2024) was the first systematic LLM-as-agent benchmark, spanning 8 environments grouped as code (OS, DB, Knowledge Graph), game (Digital Card Game, Lateral Thinking Puzzle, House-Holding), and web (WebShop, MindToWeb). The 2024 evaluation across 29 models surfaced the still-recurring finding: a large gap between commercial APIs (GPT-4 leading) and open-source ≤70B models, attributed mostly to **long-horizon reasoning, decision-making, and instruction-following**, not single-step tool calls. AgentBench's eight-environment shape became the template (subsequent work like [Tool Decathlon](https://arxiv.org/pdf/2510.25726) extends the same logic).

**Coverage**: breadth across tool modalities. **Gap**: episodes are short; environments are largely toy; no production-grade interfaces; nothing tests recovery from rare/adversarial states.

## MLAgentBench — research-agent self-improvement

[MLAgentBench](https://arxiv.org/abs/2310.03302) (Huang, Vora, Liang, Leskovec; ICML 2024) gives an agent a starter ML codebase and asks it to improve test accuracy by ≥10% over baseline. 13 tasks span CIFAR-10 to BabyLM and Kaggle-derived problems. Evaluation is two-dimensional: **competence** (fraction of runs that beat the baseline threshold) and **efficiency** (tokens + wall-clock). Claude 3 Opus topped early results. This benchmark uniquely measures the *meta-skill of doing ML research*, but the success criterion is binary and the action space (read/write files, run Python) doesn't probe the full lifecycle — no literature review, no rigorous experiment design, no writeup.

**Coverage**: code-grounded scientific exploration. **Gap**: no statistical rigor about agent runs themselves (seed variance, multiple-restart confounds), no notion of pre-registration, no replication check.

## OSWorld — computer-use GUI agents

[OSWorld](https://os-world.github.io/) (Xie et al., NeurIPS 2024 D&B) is **the** desktop-GUI standard: 369 tasks plus 43 Windows extras, real Ubuntu/Windows/macOS VMs, execution-based scoring across LibreOffice, Chrome, VS Code, Thunderbird, VLC, GIMP, OS Terminal, and multi-app workflows. Humans complete 72.4% of tasks; the original best model achieved 12.2%, mostly bottlenecked on **GUI grounding** (pixel-to-action mapping) and **operational knowledge** (knowing which menu does what). Through 2025–2026 the gap closed substantially via specialized vision-action stacks ([Agent S2](https://arxiv.org/pdf/2504.00906), AgentStore, [UltraCUA](https://arxiv.org/pdf/2510.17790)), but headline scores remain well below human.

**Coverage**: real computer use, execution-verified. **Gap**: tasks are short (<10 min); no enterprise authentication; no persistence across sessions; the VM reset model precludes long-running workflows.

## TheAgentCompany — simulated enterprise

[TheAgentCompany](https://arxiv.org/abs/2412.14161) (Xu, Neubig et al., CMU; NeurIPS 2024 submission) stages a self-contained software company with GitLab, Plane (project management), RocketChat, and ownCloud as Docker services, pre-populated with realistic data. Tasks span SWE, PM, HR, finance, admin work. Agents (built on OpenHands) browse, run code in Jupyter, execute shell commands, and chat with simulated LLM "co-workers." The top agent at release completed **30%** of tasks autonomously — the first realistic look at "could an agent replace a junior knowledge worker?" The answer in late 2024 was: trivial tasks yes, multi-step coordination no.

**Coverage**: full enterprise stack, multi-app, multi-day-feeling workflows. **Gap**: simulated chat colleagues remove the messy human-in-the-loop dynamics; no real performance/cost trade-offs (no GPU/quota pressure on the agent); evaluation is per-task pass/fail rather than calibrated quality.

## BrowseComp — deep-research browsing

[BrowseComp](https://openai.com/index/browsecomp/) (Wei et al., OpenAI, April 2025) is a paradoxically simple benchmark: **1,266 questions whose answers are short strings but require deep, persistent, multi-hop browsing to find**. Construction reverses the usual pattern — researchers find an obscure fact (e.g., "the player from country X who scored in tournament Y in year Z") and write a question only solvable by chasing fragmented sources. At launch, GPT-4o hit 0.6% (1.9% with browsing); OpenAI's Deep Research hit 51.5% single-pass / 78% with retries. By early 2026, Claude reportedly reached ~85.9% and Gemini ~79.3% per third-party reports; the [BrowseComp-Plus](https://arxiv.org/html/2508.06600v1) variant and [BrowseComp-ZH](https://arxiv.org/html/2504.19314v2) (Chinese) extend the format.

**Coverage**: search persistence, query reformulation, evidence assembly. **Gap**: only retrieval — no synthesis judged for quality, no action beyond reading, no calibration on confidently-wrong answers; saturation curve looks steep.

## AgentClinic — clinical multimodal

[AgentClinic](https://arxiv.org/abs/2405.07960) (Schmidgall et al., 2024; published [npj Digital Medicine 2026](https://www.nature.com/articles/s41746-026-02674-7)) reformulates medical QA as sequential interaction: patient agents reveal information under questioning, tools (labs, imaging) cost queries, and diagnosis must be reached under incomplete information. Nine specialties, seven languages; AgentClinic-NEJM adds image interpretation. The striking finding: MedQA accuracy drops to <10% of its static-QA value when re-framed as sequential decision-making, exposing how much "medical reasoning" benchmark gains were really reading-comprehension gains. Claude 3.5 generally led at publication.

**Coverage**: sequential diagnostic reasoning under uncertainty, multimodal, multilingual. **Gap**: simulated patients are themselves LLMs — they leak structure, hallucinate symptoms, and don't capture real-patient ambiguity; no EHR system-of-record interaction (that's covered by the separate [MedAgentBench](https://ai.nejm.org/doi/full/10.1056/AIdbp2500144)).

## Cross-cutting coverage map

| Capability axis | Best-covered by |
|---|---|
| Single-turn tool orchestration | GAIA |
| Tool breadth (code/DB/web/game) | AgentBench, AgentBench-successors |
| Long-running workflows | TheAgentCompany (partially) |
| GUI / screen grounding | OSWorld, VisualWebArena |
| Web research persistence | BrowseComp, GAIA-L3 |
| Code modification | SWE-bench (not in scope but adjacent) |
| Domain operational reasoning | AgentClinic (med), MLAgentBench (ML) |
| Multi-agent collaboration | TheAgentCompany (lightly) |

## Systematic gaps

Surveys ([Yehudai et al. 2025](https://arxiv.org/html/2503.16416v2), [Eval Survey 2025](https://arxiv.org/html/2507.21504v1), [UltraHorizon](https://arxiv.org/pdf/2509.21766)) converge on the same blind spots:

1. **Ultra-long horizon**. Most benchmarks cap at minutes/hours. Real deployment (days-long projects, persistent state) is absent. UltraHorizon and the [Tool Decathlon](https://arxiv.org/pdf/2510.25726) are early attempts.
2. **Statistical rigor**. Single-seed numbers dominate. Pass^k, bootstrap CIs, and multi-trial sweeps are rare (the [Holistic Agent Leaderboard](https://arxiv.org/pdf/2510.11977) addresses some of this).
3. **Safety + adversarial robustness**. Most public benchmarks score capability, not refusal-under-pressure, prompt injection, or compounding-error recovery. Reported tool-safety scores stay below 60%.
4. **Contamination**. Frontier models likely saw GAIA, WebArena, MLAgentBench tasks in pre-training. None of the headline benchmarks publishes paired orig/perturbed evals at n≥100 (the [PaCoST](https://arxiv.org/abs/2405.07960)-style probe).
5. **Cost-normalized capability**. Headline accuracies typically omit tokens/dollars/wall-clock. Deep Research's 78% on BrowseComp is at unreported retry cost; OSWorld winners use multi-pass scaffolds.
6. **Human-in-the-loop**. None of the headline benchmarks evaluates collaborative work with a real human — simulated colleagues (TheAgentCompany) or patients (AgentClinic) substitute.
7. **Multi-agent composition**. Few benchmarks probe agent-to-agent handoffs, role-specialization, or supervisor patterns at task level.
8. **Drift / live web**. GAIA L3 and BrowseComp depend on the open web; questions silently decay. No standard for re-validation.
9. **Trust-grade verification**. No benchmark certifies "this agent should be allowed to act unsupervised." Pass-rate is not deployability.
10. **Memory and continual learning**. Episodes are stateless. Real assistants need cross-session memory; benchmarks like [ReasoningBank](https://arxiv.org/pdf/2509.25140) gesture at this but the eval format hasn't standardized.

For an "agent-lab"-style program whose unit of success is a deployable local agent, the practical implication is that **no single benchmark is sufficient**. A defensible eval suite would combine GAIA (tool orchestration), a stripped-down OSWorld subset (GUI grounding), TheAgentCompany (multi-app workflow), BrowseComp (research persistence), plus locally-relevant operational tasks scored with N≥8 seeds and a contamination probe — exactly the discipline ADR-004 and the 2026-06-17 contamination amendment in this zone already require.

Sources:
- [GAIA paper (Mialon et al. 2023)](https://arxiv.org/abs/2311.12983)
- [GAIA leaderboard 2026](https://pricepertoken.com/leaderboards/benchmark/gaia)
- [AgentBench paper (Liu et al. ICLR 2024)](https://arxiv.org/abs/2308.03688)
- [MLAgentBench paper (Huang et al. ICML 2024)](https://arxiv.org/abs/2310.03302)
- [OSWorld paper / site (Xie et al. NeurIPS 2024)](https://os-world.github.io/)
- [OSWorld arXiv](https://arxiv.org/abs/2404.07972)
- [TheAgentCompany paper](https://arxiv.org/abs/2412.14161)
- [TheAgentCompany GitHub](https://github.com/TheAgentCompany/TheAgentCompany)
- [BrowseComp announcement (OpenAI)](https://openai.com/index/browsecomp/)
- [BrowseComp paper](https://arxiv.org/html/2504.12516v1)
- [BrowseComp-Plus](https://arxiv.org/html/2508.06600v1)
- [BrowseComp-ZH](https://arxiv.org/html/2504.19314v2)
- [AgentClinic paper](https://arxiv.org/abs/2405.07960)
- [AgentClinic npj Digital Medicine 2026](https://www.nature.com/articles/s41746-026-02674-7)
- [Eval of LLM Agents survey (Yehudai et al. 2025)](https://arxiv.org/html/2503.16416v2)
- [Evaluation and Benchmarking of LLM Agents (2025)](https://arxiv.org/html/2507.21504v1)
- [UltraHorizon (long-horizon benchmark)](https://arxiv.org/pdf/2509.21766)
- [Tool Decathlon](https://arxiv.org/pdf/2510.25726)
- [Holistic Agent Leaderboard](https://arxiv.org/pdf/2510.11977)
- [MedAgentBench (NEJM AI)](https://ai.nejm.org/doi/full/10.1056/AIdbp2500144)
- [VisualWebArena](https://github.com/web-arena-x/visualwebarena)
- [Agent S2](https://arxiv.org/pdf/2504.00906)
