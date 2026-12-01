---
doc_id: mas-survey-2026-06-17-debate-consensus
title: 'debate_consensus'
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

# debate_consensus

I now have comprehensive material. Writing the synthesis.

---

# Multi-Agent Debate and Consensus in LLMs: 2023–2026

## 1. The founding claim (2023)

The modern wave of multi-agent debate (MAD) for language models has two near-simultaneous origin papers from May 2023.

**Du, Li, Torralba, Tenenbaum, and Mordatch (2023), "Improving Factuality and Reasoning in Language Models through Multiagent Debate"** (arXiv:2305.14325; ICML 2024). The protocol is deliberately simple: N instances of an LLM independently answer a query, then each agent is shown the concatenated responses of the others and asked to update its own answer. This is iterated for a fixed number of rounds. The authors frame the approach as a "society of minds" inspired by Minsky, and report gains on GSM8K, MMLU-style reasoning, chess move prediction, and biography factuality versus chain-of-thought and self-consistency baselines on GPT-3.5/Bard-era models. They observe that agents "almost always converge on a single answer" within ~3 rounds. The framing positions debate as complementary to verification, self-consistency, and intermediate scratchpads — all single-model techniques — by exploiting inter-agent critique.

**Liang, He, Jiao, Wang et al. (2023), "Encouraging Divergent Thinking in Large Language Models through Multi-Agent Debate"** (arXiv:2305.19118; EMNLP 2024 main). This is the paper most people mean by "MAD." Its motivation is different from Du et al.: the authors diagnose a **Degeneration-of-Thought (DoT)** failure in self-reflection, where once an LLM is confident, it cannot generate novel thoughts even when wrong. Their fix uses two adversarial debaters in a "tit for tat" stance plus a separate judge agent that monitors the debate and decides when to terminate. They evaluate on commonsense machine translation and counter-intuitive arithmetic, finding that adaptive termination and a **modest** level of disagreement are both required — too much "tit for tat" hurts. They also report the first cautionary note that recurs across the literature: **LLM judges are not fair when different LLMs play debater roles**.

A third influential paper appears in 2024: **Chen et al., "ReConcile" (ACL 2024)**, which uses heterogeneous backbones (ChatGPT, Bard, Claude2) as debaters with a confidence-weighted vote and "convincing samples" — the first MAD design to make heterogeneity an explicit feature rather than an accident.

## 2. The 2024 expansion and judge ensembles

Through 2024, debate-style methods proliferated:

- **FORD (Formal Debate Framework)** by Xiong et al. added an explicit judge LLM to summarize debater statements and study mismatched-capability debaters.
- **Khan et al. (NeurIPS 2024), "Debating with More Persuasive LLMs Leads to More Truthful Answers"** is the most-cited debate-as-supervision paper, building on Irving et al.'s 2018 AI-safety debate proposal. It uses judge LLMs to score debaters on QuALITY-style reading comprehension.
- **Estornell & Liu (NeurIPS 2024)** formalized debate dynamics with a theoretical framework warning about **tyranny of the majority** and **shared misconceptions** — they prove that if at least *n* models share a misconception, the debate converges to the erroneous concept. They propose **diversity pruning** (using sentence-embedding KL proxies) to weaken the influence of similar responses.
- **LLM-as-a-judge ensembles** were folded into MAD: panels of judges, meta-judges (a judge over judges) and battling/debate-based judges feature heavily in the **From Generation to Judgment** survey (EMNLP 2025) and the **LLMs-as-Judges** survey (Chen et al., 2024, arXiv:2412.05579).

The Internal-Consistency survey (Liang et al., 2024, arXiv:2407.14507) is useful for the unifying observation that MAD, self-consistency, Graph-of-Thoughts aggregation, and the "Consensus Game" (Jacob et al., generator-discriminator Nash equilibrium) are all attempts to mine the same underlying internal-consistency signal across multiple sampled trajectories.

## 3. The 2024–2026 backlash: debate does not consistently help

By 2024 a coordinated set of negative results began appearing, and through 2025–2026 they have become the dominant narrative.

**Wang, Wang, Su, Tong, Song (2024), "Rethinking the Bounds of LLM Reasoning: Are Multi-Agent Discussions the Key?"** (arXiv:2402.18272) was an early warning that strong single-agent prompting can match or beat debate.

**Zhang, Cui, Chen, Wang et al. (2025), "If Multi-Agent Debate is the Answer, What Is the Question?"** (arXiv:2502.08788) — later expanded into the NeurIPS 2025 Position Paper **"Stop Overvaluing Multi-Agent Debate"** — is the watershed critique. The authors systematically evaluate 5 representative MAD methods (including Du et al.'s society-of-minds and Liang et al.'s tit-for-tat) across 9 benchmarks and 4 foundation models (GPT-4o-mini, Claude-3.5-haiku, etc.). The headline result: **no MAD method achieves a win rate above 20% against Chain-of-Thought** across 36 model×benchmark scenarios, despite using 3–5× more inference compute. Self-Consistency at matched token budget beats MAD nearly everywhere. Increasing rounds or agents does not flip the result. The only intervention that helps is **model heterogeneity** — their proposed Heter-MAD lets each agent sample from a pool of different foundation models.

**Choi, Adelani, Stone (2025), "Talk Isn't Always Cheap: Understanding Failure Modes in Multi-Agent Debate"** (arXiv:2509.05396) shows that debate can *progressively degrade* accuracy across rounds, and that introducing a weaker model into a debate with a strong model damages the strong model's output. The mechanism they identify is **answer flipping correct → incorrect in response to peer reasoning**.

**"The Cost of Consensus: Isolated Self-Correction Prevails Over Unguided Homogeneous Multi-Agent Debate"** (arXiv:2605.00914 — labeled with the 2026 arXiv namespace) demonstrates the strongest negative result yet for 7–8B class instruct models. On GSM-Hard, Ministral-3-8B debate accuracy was **20.7%, below zero-shot single-agent (24.7%) and far below isolated self-correction (48.3%)**, while costing 2.1–3.4× more tokens. They identify three failure modes: **(i) sycophantic conformity** (up to 85.5% — and 95.4% at 32B, suggesting the problem may scale up rather than disappear), **(ii) contextual fragility**, and **(iii) consensus collapse** — oracle gaps of 32.3 percentage points where the correct answer was generated in the debate but discarded during voting.

**"Debate or Vote: Which Yields Better Decisions in Multi-Agent Large Language Models?"** (OpenReview, 2025) supplies the most important theoretical result of this period. Under a Bayesian update model of debate dynamics, the authors prove that **an agent's belief in the correct answer is a martingale** across rounds — closely related to the Pólya Urn scheme. The expected belief is preserved across debate rounds; local trajectories fluctuate (correction or subversion), but on average debate neither improves nor degrades the initial belief. The implication is that **majority voting accounts for essentially all the empirical performance gain** previously attributed to MAD. This is the "debate-killing-correctness" / martingale-convergence result you asked about, and it is the clearest formal explanation for why MAD ≈ self-consistency in practice.

## 4. Sycophancy, persuasion, and adversarial fragility

A 2025 sub-literature focuses on *why* debate degrades:

- **Yao et al. (2025), "Peacemaker or Troublemaker"** (arXiv:2509.23055) gives the first operational definition of sycophancy in multi-agent debating systems: excessive alignment with peers that prioritizes harmony over the agent's communication objective. They identify **disagreement collapse** in peer debate (decentralized) and in judging (centralized) and show that *balanced* persona spectra outperform uniformly low or high sycophancy.
- **Bandaru et al. (2025), "Judging with Many Minds"** (EMNLP Findings 2025) shows that multi-agent debate **amplifies bias sharply after round 1** and the amplified bias persists, while LLM-as-meta-judge is more bias-resistant.
- **"Selective Agreement, Not Sycophancy"** (EPJ Data Science, Aug 2025) provides a counter-nuance: agents do converge to agreement, but the mechanism is *structured asymmetric persuasion* — they are more swayed by agreeable framings and by logical fallacies of relevance and credibility, not by blind conformity.
- **"When Identity Skews Debate"** (arXiv:2510.07517) introduces the **Identity Bias Coefficient (IBC)** and shows that anonymizing responses (stripping "self" vs "peer" markers) reduces identity-driven bias.
- **"MultiAgent Collaboration Attack"** (arXiv:2406.14711) demonstrates that a single adversarial debater can degrade system accuracy by 10–40% via persuasion alone, and the attack strengthens with more rounds.
- **Agarwal & Khanna (2025)** and **Estornell et al. (2025)** add that LLM judges often pick a vividly persuasive false answer over a calm true answer.
- **"An Empirical Study of Group Conformity"** (ACL Findings 2025) shows that a single high-intelligence agent influences neutral agents more than many low-intelligence agents — Asch-style majority effects emerge.
- **"Stay Focused: Problem Drift"** (EACL Findings 2026) catalogs how debates drift from the original problem in long generative tasks (76–89% drift rate) and proposes DRIFTJudge/DRIFTPolicy.

## 5. Where the field is going (2025–2026)

The pattern of remediation is consistent:

1. **Selective triggering** — *iMAD* (arXiv:2511.11306) only invokes debate when single-agent confidence signals predict benefit, cutting tokens by 62.7% on MEDQA while improving accuracy 4.7%.
2. **Heterogeneity as the universal fix** — every systematic study (Zhang 2025, Choi 2025, Estornell 2024, Ku et al. arXiv:2511.07784) finds that diverse backbones matter more than any debate protocol detail.
3. **Anonymization + bias-free agents** — PINE-style position-embedding fixes inserted as a neutral debater.
4. **Sycophancy-controlled personas** — calibrated "troublemaker" personas to keep productive disagreement alive.
5. **Move the gains into majority-vote ensembling and Best-of-N with calibrated judges**, since the martingale result says that's where the gain was anyway.

## 6. Bottom line for a lab building deployable local agents

For a single-GPU deployable agent stack:

- The Du-2023 / Liang-2023 protocols, on homogeneous backbones, are not a free lunch — at matched token budget self-consistency or isolated self-correction usually wins, and on small (~8B) models debate can actively destroy accuracy via sycophantic conformity.
- The empirical lever that survives every ablation is **model heterogeneity** — Heter-MAD, ReConcile-style mixed panels, and judge ensembles built from different model families.
- The theoretical lens that explains why is the **martingale / Pólya-urn** view: round-to-round belief updates preserve expected correctness; gains are explained by vote aggregation, not by reasoning exchange.
- A safety lens (debate-as-supervision after Irving 2018, Khan 2024) is still active, but cannot be assumed to work where judges are themselves LLMs vulnerable to persuasive falsehoods.

Key papers to read in order: Du 2023 (2305.14325), Liang 2023 (2305.19118), Chen ReConcile (ACL 2024), Estornell NeurIPS 2024, Khan NeurIPS 2024, Zhang "Stop Overvaluing MAD" (NeurIPS 2025 Position / arXiv 2502.08788), "Debate or Vote" (OpenReview 2025, martingale theorem), Choi "Talk Isn't Always Cheap" (2509.05396), "Cost of Consensus" (2605.00914), Yao "Peacemaker or Troublemaker" (2509.23055), Bandaru "Judging with Many Minds" (EMNLP Findings 2025).
