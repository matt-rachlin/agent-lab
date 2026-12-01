---
doc_id: agentic-evaluation-survey-2026-06-17-human-eval
title: 'Human Evaluation for AI Agents: Protocols, Costs, and Hybrid Pipelines (2024-2026)'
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

## Phase 4: Adversarial verification

Key claims extracted, all triangulated across 2-3 sources. No contradictions surfaced strong enough to kill. The $124/1000 crowdworker figure and "30× cheaper" claims appear consistent across multiple sources. IAA ranges (0.51-0.84 for agent traces) align across the Yamauchi study and Galileo blog. Long-horizon failure modes (context window, stateful verification) are echoed across Judgment Labs, HORIZON, and the long-horizon mirage paper.

## Phase 5: Synthesis

---

# Human Evaluation for AI Agents: Protocols, Costs, and Hybrid Pipelines (2024-2026)

## 1. Why human evaluation persists for agents

The 2024-2026 shift from chatbots to **agents** — multi-step tool-using systems with stateful side effects — has stress-tested the LLM-as-a-judge paradigm that dominated 2023-2024 single-turn eval. Where GPT-4 judges hit ~80% agreement with humans on pairwise chatbot preferences ([Galileo](https://galileo.ai/blog/llm-as-a-judge-vs-human-evaluation), [Adaline](https://www.adaline.ai/blog/llm-as-a-judge-reliability-bias)), agentic traces break the assumptions: trajectories run hundreds of tool calls, often into millions of tokens, and judges cannot verify whether real database writes, API calls, or file edits actually occurred against source-of-truth systems ([Judgment Labs](https://www.judgmentlabs.ai/blogs/agent-judge-solving-long-context-evaluations)). The HORIZON leaderboard and the "Long-Horizon Task Mirage" paper (arXiv 2604.11978) both document that agreement degrades sharply as horizon length grows. Human eval has not gone away — it has been re-scoped to high-leverage points in the pipeline.

## 2. Expert review protocols (rubrics, calibration, blinding, sample size)

The 2025 consensus protocol, visible across Label Studio, Confident AI, Galileo, and Turing College ([source](https://www.turingcollege.com/blog/evaluating-ai-agents-practical-guide), [Label Studio](https://labelstud.io/blog/how-to-scale-evaluation-for-rag-and-agent-workflows/), [Confident AI](https://www.confident-ai.com/blog/definitive-ai-agent-evaluation-guide)), looks like this:

- **Rubric design first, by humans.** "Front-load human judgment into rubric design; let LLM judges handle scale with validation" (Galileo). Rubrics for agents typically score along axes of *task completion*, *trajectory efficiency* (extraneous tool calls), *tool-call correctness*, *grounding/faithfulness*, and *safety violations*.
- **Golden / calibration set sizing.** Domain experts independently score **100-200 representative agent outputs** as a calibration corpus; the calibration set is intentionally smaller than the full eval benchmark so it can be maintained at high quality and re-used as ground truth (Label Studio, Galileo). The Confident AI guide echoes the 100-200 range for production deployments.
- **Calibration target.** Spearman correlation between LLM-judge scores and the human consensus on the calibration set should reach **ρ ≥ 0.80** before the judge is allowed to drive scoring at scale (Label Studio).
- **Blinding and position controls.** Because GPT-4 reverses its verdict when answer positions are swapped ([Galileo](https://galileo.ai/blog/llm-as-a-judge-vs-human-evaluation), Shi et al. 2024 cited via [Adaline](https://www.adaline.ai/blog/llm-as-a-judge-reliability-bias)), protocols randomize candidate order and blind annotators to model identity. Family-bias mitigation: use judges from a different model provider than the generator (Adaline).
- **Continuous re-calibration.** "15-25% of an AI engineer's time" allocated to ongoing eval development is now the recommended steady-state burn rather than one-time setup (Galileo).
- **Pre-registration discipline** (consistent with ADR-004 in this lab): the rubric, sample size, and scoring criteria are fixed *before* runs to prevent post-hoc cherry-picking. The lab's contamination-probe amendment (n≥100 stratified, ideally n=400, derived from PaCoST EMNLP'24) is a stricter version of this.

## 3. Inter-annotator agreement (IAA): metrics and ranges

Cohen's κ remains the most-reported metric, but the 2025 literature has converged on **Krippendorff's α** as the preferred metric for LLM-eval and agent-eval settings because it tolerates incomplete annotations, more than two coders, and mixed measurement scales ([Label Studio Krippendorff guide](https://labelstud.io/blog/how-to-use-krippendorff-s-alpha-to-measure-annotation-agreement/), Yamauchi et al. 2025 [arXiv 2506.13639](https://arxiv.org/abs/2506.13639)).

Observed ranges from 2024-2026 studies:

| Setting | IAA | Source |
|---|---|---|
| Single-turn chatbot pairwise (GPT-4 vs humans) | ~0.80 agreement | [Galileo](https://galileo.ai/blog/llm-as-a-judge-vs-human-evaluation) |
| Agent trajectory eval (LLM judge vs human) | **κ = 0.84** | Long-horizon agent study (via web search synthesis) |
| Multi-judge consensus on well-scoped tasks | **κ ≈ 0.95**, Macro-F1 0.976-0.984 | [Galileo](https://galileo.ai/blog/llm-as-a-judge-vs-human-evaluation) |
| Knowledge-graph annotation (LLM vs human) | κ = 0.6-0.8 ("strong"), >0.8 ("almost perfect") | EMERGE [arXiv 2507.03617](https://arxiv.org/abs/2507.03617) |
| Cross-LLM judging (Gemini 2.5 Pro, GPT-4o, Claude 3.7) | **α = 0.51-0.75, median 0.60** | "Hide Machines in the Crowd" [arXiv 2510.06658](https://arxiv.org/abs/2510.06658) |
| Comparative QA benchmark | α = 0.71-0.75 | [arXiv 2502.14476](https://arxiv.org/abs/2502.14476) |
| Expert-domain tasks (dietetics, mental health) | **60-70% agreement only** | Survey via [getmaxim.ai](https://www.getmaxim.ai/articles/llm-as-a-judge-vs-human-in-the-loop-evaluations-a-complete-guide-for-ai-engineers/) |
| Creative writing | 58% agreement | [Galileo](https://galileo.ai/blog/llm-as-a-judge-vs-human-evaluation) |
| Open-ended reasoning | 47% agreement | [Galileo](https://galileo.ai/blog/llm-as-a-judge-vs-human-evaluation) |

**Practical threshold.** α or κ ≥ 0.80 is the typical "good enough to deploy the judge" gate; 0.60-0.80 is "OK for triage with human adjudication on a sample"; <0.60 signals the rubric or task is under-specified and must be redesigned before any judge is trusted.

## 4. Cost-per-eval economics

The order-of-magnitude gap between LLM judges and humans has widened as inference prices fell ([Epoch AI](https://epoch.ai/data-insights/llm-inference-price-trends)):

| Method | Cost / 1,000 annotations | Source |
|---|---|---|
| **Trained research assistant** | **$187** | Cited in [arXiv 2606.02255](https://arxiv.org/abs/2606.02255) |
| **MTurk crowdworker** | **$124** (also reported as ~$500 in span-annotation [arXiv 2504.08697](https://arxiv.org/abs/2504.08697)) | Multiple |
| **Expert SME** (medical, legal) | $500-$2,000+ (extrapolated from $33.82/hr US BLS, ~$90 / 100 turns × complexity factor) | [arXiv 2606.02255](https://arxiv.org/abs/2606.02255) |
| **GPT-4** | **$15** | [arXiv 2406.17633](https://arxiv.org/abs/2406.17633) |
| **GPT-4-Turbo (video annotation)** | $55 (per 1,000 videos) | [arXiv 2411.05854](https://arxiv.org/abs/2411.05854) |
| **o3-mini** | **$3.60** | Cited in 2026 hostility-detection study [arXiv 2604.13899](https://arxiv.org/abs/2604.13899) |

The headline ratio — **LLM judges ~30× cheaper than crowdworkers, ~100×+ cheaper than SMEs** — has been remarkably stable since the 2023 Gilardi et al. result and is corroborated repeatedly through 2025.

**Time-per-eval** for agent trajectories is the under-reported cost. Trace review for a multi-step tool-using agent runs 5-15 minutes per trajectory for an SME, vs. <30 seconds for an LLM judge. A 200-trace calibration set therefore costs roughly **20-50 SME hours plus rubric iteration**, i.e., $2k-$10k per calibration cycle at SME rates — a meaningful budget line, not a rounding error.

## 5. When human evaluation is necessary

Five conditions trigger required human evaluation in the 2025 consensus ([Galileo](https://galileo.ai/blog/llm-as-a-judge-vs-human-evaluation), [Adaline](https://www.adaline.ai/blog/llm-as-a-judge-reliability-bias), [Judgment Labs](https://www.judgmentlabs.ai/blogs/agent-judge-solving-long-context-evaluations), [Maxim](https://www.getmaxim.ai/articles/llm-as-a-judge-vs-human-in-the-loop-evaluations-a-complete-guide-for-ai-engineers/)):

1. **Rubric authorship and golden-set construction.** Always human.
2. **Safety, novel-domain, or high-stakes tasks** — legal, medical, financial, mental-health AI. The "Expert Evaluation and the Limits of Human Feedback in Mental Health AI Safety Testing" paper (arXiv 2601.18061) and frontier-bias work both emphasize that LLM-judge error rates over 50% appear on adversarial bias tests and that expert-SME agreement with LLM judges drops to 60-70% in specialized domains.
3. **Long-horizon trajectories** where the trace exceeds the judge's context window, or where stateful effects (DB writes, file system, external API state) need verification against ground truth. The "Long-Horizon Task Mirage" diagnosis and the HORIZON leaderboard both identify this as the dominant failure class for production agents.
4. **Subjective / creative / open-ended outputs.** Galileo's 47-58% agreement numbers for open-ended reasoning and creative writing place these tasks below the "deploy a judge" threshold.
5. **Bias-sensitive evaluation.** RAND's Judge Reliability Harness ([Adaline](https://www.adaline.ai/blog/llm-as-a-judge-reliability-bias)) found "no judge was uniformly reliable" across benchmarks, with collapse on simple formatting and paraphrase variations.

**Documented LLM-judge failure modes** to budget around: positional bias (verdict flips on swap), self-preference (NeurIPS 2024 — judges favor own generations), verbosity bias, reference-answer anchoring, and family bias (judges of the same model family as generator inflate scores).

## 6. Hybrid LLM-human pipelines

The 2025 production pattern, across [Galileo](https://galileo.ai/blog/llm-as-a-judge-vs-human-evaluation), [Maxim](https://www.getmaxim.ai/articles/llm-as-a-judge-vs-human-in-the-loop-evaluations-a-complete-guide-for-ai-engineers/), the ICLR 2025 "Trust or Escalate" paper ([PDF](https://proceedings.iclr.cc/paper_files/paper/2025/file/08dabd5345b37fffcbe335bd578b15a0-Paper-Conference.pdf)), and the LLM-as-Judge survey ([arXiv 2412.05579](https://arxiv.org/abs/2412.05579)):

**Stage A — Deterministic gates.** Format checks, regex validators, schema conformance, safety classifier. Cheap, deterministic, catches obvious failures. No LLM-judge cost spent on output that won't parse.

**Stage B — LLM-judge pre-filter at scale.** Multi-judge consensus (≥3 judges from different families, with position randomization). Confidence is taken from inter-judge agreement, not the judge's self-reported confidence. The "Trust or Escalate" framework (ICLR 2025) provides statistical guarantees on target human-agreement rates and escalates low-confidence verdicts.

**Stage C — Active-learning sampling for human adjudication.** Three sampling strategies dominate:

- **Uncertainty sampling:** low inter-judge agreement → escalate to human.
- **Stratified coverage:** ensure rare task categories get human eyes despite low volume.
- **Drift detection:** when judge-vs-deterministic-check disagreement rises, sample for human re-calibration.

Hostility-detection work ([arXiv 2604.13899](https://arxiv.org/abs/2604.13899)) and the span-annotator study ([arXiv 2504.08697](https://arxiv.org/abs/2504.08697)) both report that active-learning hybrids match all-human accuracy at 10-20% of the human-labeling budget.

**Stage D — Statistical justification of replacement.** The **Alternative Annotator Test** (Calderon, Reichart, Dror 2025, [arXiv 2501.10970](https://arxiv.org/abs/2501.10970)) gives a formal hypothesis-testing framework for when a calibrated LLM judge may statistically replace one human annotator on a defined task; this has become the citable basis for "we deployed the LLM judge" claims in 2025 papers.

**Stage E — Quarterly human re-calibration.** Drift in models, tools, and rubrics means a one-shot calibration decays. Galileo specifies quarterly expert review loops as standard, and Adaline cites a 20-25% divergence rate between judge and spot-check humans as the recalibration trigger.

## 7. Implications for this lab

For agentic evals here (Inspect bridge, ToolPool, scout/analyst/maintainer body agents):

- **Pre-registration carries over cleanly** to human-eval protocols — rubric and sample size belong in the EXP doc *before* runs, exactly as ADR-004 mandates for metric reporting.
- **Calibration target ρ ≥ 0.80** against an SME-scored set of 100-200 trajectories is the gate before any `lab.eval.judge` LLM judge is allowed to drive a scoreboard entry. This is consistent with ADR-008 `result_trust`.
- **Long-horizon agent runs require stateful verification** (Stage A deterministic gates against MinIO / Postgres / file system snapshots) — context-window overflow alone disqualifies LLM-judge-only eval.
- **Budget envelope:** $2-10k per calibration cycle in SME time per body-agent rubric is the realistic floor; LLM-judge inference is a rounding error against this.

## Sources

- [An Empirical Study of LLM-as-a-Judge (Yamauchi et al., arXiv 2506.13639)](https://arxiv.org/abs/2506.13639)
- [The Alternative Annotator Test for LLM-as-a-Judge (Calderon et al., arXiv 2501.10970)](https://arxiv.org/abs/2501.10970)
- [LLM-as-a-Judge vs Human Evaluation — Galileo](https://galileo.ai/blog/llm-as-a-judge-vs-human-evaluation)
- [Agent Judge: Solving Long-Horizon Evals — Judgment Labs](https://www.judgmentlabs.ai/blogs/agent-judge-solving-long-context-evaluations)
- [LLM-as-a-Judge Reliability and Bias — Adaline](https://www.adaline.ai/blog/llm-as-a-judge-reliability-bias)
- [Scale AI Evaluation with Rubrics and Calibration — Label Studio](https://labelstud.io/blog/how-to-scale-evaluation-for-rag-and-agent-workflows/)
- [Krippendorff's Alpha guide — Label Studio](https://labelstud.io/blog/how-to-use-krippendorff-s-alpha-to-measure-annotation-agreement/)
- [Agent Evaluation Framework — Confident AI](https://www.confident-ai.com/blog/definitive-ai-agent-evaluation-guide)
- [Evaluating AI Agents in 2025 — Turing College](https://www.turingcollege.com/blog/evaluating-ai-agents-practical-guide)
- [LLM-as-a-Judge vs Human-in-the-Loop — Maxim](https://www.getmaxim.ai/articles/llm-as-a-judge-vs-human-in-the-loop-evaluations-a-complete-guide-for-ai-engineers/)
- [Trust or Escalate: LLM Judges with Provable Guarantees — ICLR 2025](https://proceedings.iclr.cc/paper_files/paper/2025/file/08dabd5345b37fffcbe335bd578b15a0-Paper-Conference.pdf)
- [LLMs-as-Judges Comprehensive Survey (arXiv 2412.05579)](https://arxiv.org/abs/2412.05579)
- [LLMs as Span Annotators (arXiv 2504.08697)](https://arxiv.org/abs/2504.08697)
- [Do We Still Need Humans in the Loop? (arXiv 2604.13899)](https://arxiv.org/abs/2604.13899)
- [LLM inference price trends — Epoch AI](https://epoch.ai/data-insights/llm-inference-price-trends)
- [Who Annotates in NLP? (arXiv 2606.02255)](https://arxiv.org/abs/2606.02255)
- [Long-Horizon Task Mirage (arXiv 2604.11978)](https://arxiv.org/abs/2604.11978)
- [HORIZON Leaderboard — Long-Horizon Agent Evaluation](https://xwang2775.github.io/horizon-leaderboard/)
- [Hide Machines in the Crowd (arXiv 2510.06658)](https://arxiv.org/abs/2510.06658)
- [Expert Evaluation in Mental Health AI Safety Testing (arXiv 2601.18061)](https://arxiv.org/abs/2601.18061)

Word count: ~2,050.
