---
doc_id: agentic-evaluation-survey-2026-06-17-process-reward
title: 'process_reward'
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

# process_reward

I have enough material to synthesize. Let me write the report.

---

# Process Reward Models for Step-Level Evaluation: The Field 2023-2026

## 1. The pivot from outcome to process

By late 2022, the dominant verifier paradigm was the **outcome reward model (ORM)**: train a classifier on (problem, solution, final-answer-correct) triples, use it to rerank N samples. Cobbe et al.'s GSM8K verifier was the canonical instance. The problem was obvious in retrospect — an ORM rewards solutions that reach the right answer for the wrong reasons, gives no credit assignment to intermediate steps, and provides a single sparse signal for RL.

OpenAI's *Let's Verify Step by Step* (Lightman et al., ICLR 2024, [arXiv:2305.20050](https://arxiv.org/abs/2305.20050)) crystallized the alternative. The team had labelers tag each step of MATH solutions as **+1 / 0 / -1** (correct / neutral / wrong) and trained a token-level classifier that predicts step correctness after each step's terminal token. The PRM solved 78% of a held-out MATH subset under best-of-N against an ORM baseline that lagged substantially, with the gap widening at larger N. The dataset — **PRM800K**, 800K step-level labels across 75K solutions to 12K problems — became the field's shared substrate. Key methodological choices that subsequent work inherits: phase-1 collection labels alternative completions for each step (broader coverage); phase-2 collects labels only on alternatives selected by active learning that prefers high-scoring wrong-answer solutions. Solution score = product of per-step correctness probabilities (or min, in later variants).

PRM800K's cost is the field's defining constraint: ~$1M+ in human labor, only on MATH-domain problems, with a nonstandard train/test split that bleeds 4.5K MATH test problems into training. Everything that follows is either a way to avoid paying that cost again or a way to evaluate whether the alternatives work.

## 2. Eliminating the human: MATH-Shepherd and MC rollouts

Wang et al.'s **MATH-Shepherd** (ACL 2024, [arXiv:2312.08935](https://arxiv.org/abs/2312.08935)) is the canonical "no humans" PRM. The trick: define a step's quality as its *potential to reach the gold answer*. Given a partial solution prefix s₁..sᵢ, sample N completions from a "completer" model and check how many hit the gold answer. **Hard estimation** (HE) labels sᵢ positive iff any completion succeeds; **soft estimation** (SE) uses the empirical success rate. Apply per-step, train with cross-entropy on a special "ки" token marking each step boundary.

Results were the first to suggest auto-labels could match human ones: process-PPO with MATH-Shepherd took Mistral-7B from 77.9 → 84.1% on GSM8K and 28.6 → 33.0% on MATH; verification (best-of-N reranking) pushed those to 89.1 and 43.5. The released [peiyi9979/Math-Shepherd dataset](https://huggingface.co/datasets/peiyi9979/Math-Shepherd) — 444,655 rows — became the working corpus for most subsequent PRM training that didn't piggyback on PRM800K.

MATH-Shepherd's *automatic process annotation* template (sample-then-check completions from each step) was widely copied. Xiong et al.'s LLaMA-3-based PRMs, Skywork's Qwen2.5-Math PRMs, and the early **GroundedPRM** ([openreview](https://openreview.net/forum?id=tmUP8BNyJB)) all use MC variants, the last layering MCTS-style tree search and tool-verifier grounding on top.

## 3. The crisis: PRMs don't generalize, and MC labels are wrong

By late 2024 the cracks were visible. The Qwen team produced two papers within a month that reframed the field.

**ProcessBench** (Zheng et al., ACL 2025, [arXiv:2412.06559](https://arxiv.org/abs/2412.06559)) is a step-error-identification benchmark: 3,400 test cases drawn from GSM8K, MATH, OlympiadBench, and OmniMATH, with human-expert annotations of the *earliest* erroneous step. The findings were uncomfortable:

- **MC-trained open-source PRMs underperform prompted critic models.** Math-Shepherd-PRM-7B managed F1 = 31 averaged across the four splits; a straightforward PRM800K-finetuned Qwen2.5-Math-7B-PRM800K hit 56.5; QwQ-32B-Preview prompted as a step-by-step critic reached 71.5.
- **PRMs generalize poorly off GSM8K/MATH**: scores collapse on Olympiad and OmniMATH.
- **Outcome reward models can be competitive at step-error ID**, which shouldn't happen if PRMs are doing what they claim.

[*The Lessons of Developing Process Reward Models in Mathematical Reasoning*](https://arxiv.org/abs/2501.07301) (Zhang et al., ACL Findings 2025) was the companion diagnosis. The headline claim: **MC estimation as a labeling oracle is fundamentally noisy.** A wrong step often appears in solutions that still recover the right answer (rollouts mask the error → false positive); a correct step appears in solutions that go off later (false negative). On 860K MC-labeled samples, the team showed that filtering to keep only instances where MC estimation and an LLM-as-judge **agree on the error location** retains ~40% of data but reaches LLM-as-judge-level performance on ProcessBench and outperforms full-MC training. The output of this consensus pipeline is [**Qwen2.5-Math-PRM-7B / 72B**](https://qwenlm.github.io/blog/qwen2.5-math-prm/), which dominated the open-source PRM leaderboard through 2025.

The lessons paper also exposed a measurement bug: response-level best-of-N is a *biased* PRM evaluation because a PRM can score well on BoN by being a good outcome predictor, with no useful step-localization ability. The remedy is dual evaluation — BoN response-level AND step-level error ID (ProcessBench).

## 4. PRMBench and the fine-grained turn

Song et al.'s **PRMBench** (ACL 2025, [arXiv:2501.03124](https://arxiv.org/abs/2501.03124)) pushed evaluation further. 6,216 problems, 83,456 step-level labels, organized along three axes:

- **Simplicity**: non-redundancy, non-circular logic
- **Soundness**: empirical soundness, step consistency, domain consistency, confidence invariance
- **Sensitivity**: prerequisite sensitivity, deception resistance, multi-solution consistency

Across 25 evaluated models, even the best PRMs leave substantial headroom — particularly on sensitivity dimensions like deception resistance, where models reward reasoning that *looks* sound but rests on a corrupted prerequisite. This is the empirical underpinning of the "PRMs are fluency detectors, not reasoning verifiers" critique that emerged later in 2026.

## 5. Generative PRMs: verification as a reasoning task

The discriminative-PRM-with-a-sigmoid-head paradigm started giving way during 2025 to **generative PRMs** that *write a chain-of-thought verification* before emitting a step label. Three motivations: (1) inference-time scaling — more verification tokens = better verification, just as more reasoning tokens = better reasoning; (2) interpretability — a critique you can read; (3) data efficiency — the model's pretrained reasoning prior does most of the work.

**Generative Verifiers** (Zhang et al., [arXiv:2408.15240](https://arxiv.org/abs/2408.15240)) trained the GenRM family with next-token prediction jointly on solution generation and verification, scoring solutions via the probability of the token "Yes". GenRM-CoT (with synthetic verification rationales) beat discriminative verifiers, DPO verifiers, and LLM-as-judge on Best-of-N, and scaled favorably with model size and majority-voting compute. This established generative verification as a viable axis.

**ThinkPRM** (Khalifa et al., [arXiv:2504.16828](https://arxiv.org/abs/2504.16828)) made the data-efficiency claim sharply. They fine-tune R1-Distill-Qwen-{1.5B,14B} reasoning models on **8K synthetic verification CoTs** — produced by prompting QwQ-32B-Preview and filtered against PRM800K ground-truth step labels — and outperform discriminative PRMs trained on the *full* PRM800K (100× more labels) on ProcessBench, MATH-500, AIME '24, GPQA-Diamond, and LiveCodeBench. Out-of-domain (GPQA-D, LiveCodeBench) the gap is 8% and 4.5% over discriminative PRMs trained on all of PRM800K. Under fixed token budget, ThinkPRM scales verification compute more effectively than LLM-as-judge (+7.2% on ProcessBench), because the fine-tune teaches a verification *shape* (label every step, with justification) that bare prompting doesn't elicit. Models are public ([launch/ThinkPRM-1.5B](https://huggingface.co/launch/ThinkPRM-1.5B), [launch/ThinkPRM-14B](https://huggingface.co/launch/ThinkPRM-14B)).

Variants proliferated:

- **GenPRM** (AAAI 2026) couples generative CoT verification with *code execution* — the verifier writes Python that checks the step, then judges based on execution feedback. Adds Relative Progress Estimation for soft labels and consensus filtering against LLM-as-judge.
- **StepWiser** ([arXiv:2508.19229](https://arxiv.org/abs/2508.19229)) trains a generative judge via **RL on relative rollout outcomes** rather than SFT, framing stepwise evaluation as a reasoning task with thinking tokens. Improves ProcessBench, inference-time search, and downstream policy training.
- **Think-J** ([arXiv:2505.14268](https://arxiv.org/abs/2505.14268)) targets the LLM-as-judge surface generally with both offline-RL (critic-guided) and online-RL (rule-based) variants of "judgment thinking."
- **DG-PRM** ([ACL 2025](https://aclanthology.org/2025.acl-long.212.pdf)) addresses generalization by replacing the uniform-negative-reward assumption with a *reward tree* of multi-faceted criteria and Pareto-dominance pair selection; reaches SOTA on PRMBench.

The trend is unambiguous: discriminative scalar-head PRMs are giving way to generative verifiers whose verification compute can be scaled at test time, mirroring the broader long-CoT-everything pattern post-R1.

## 6. PRMs in training-time RL: the reward hacking story

Test-time PRM use (BoN reranking, MCTS-style guided decoding) was the original target. **Training-time** use — PRMs as dense reward signals for RL — has been harder. MATH-Shepherd showed step-by-step PPO worked, but the scaling story collapsed.

**PURE** (NeurIPS 2025, [Stop Summation](https://proceedings.neurips.cc/paper_files/paper/2025/hash/be91eb86eb74efc055cff83e953f86ce-Abstract-Conference.html)) diagnosed the failure: the canonical sum-form RL credit assignment (cumulative γ-decayed future rewards) lets the policy hack high-reward intermediate steps. The fix is **min-form credit assignment** — define the value function as the *minimum* future reward, bounding what the policy can extract from a single high-scoring step. This unifies test-time and training-time PRM objectives. With min-form, PRM-RL matches verifiable-reward RL; with sum-form, training collapses at initialization. Adding 1/10th verifiable rewards as auxiliary signal produces SOTA on Qwen2.5-Math-7B (82.5% AMC23).

The broader reward-hacking picture is grim. **PRM-BiasBench** ([arXiv:2603.06621](https://www.arxiv.org/pdf/2603.06621)) shows current PRMs function as *fluency detectors* rather than reasoning verifiers: they are largely invariant to stylistic perturbations but frequently fail to penalize semantically corrupted reasoning. Adversarial gradient-based optimization inflates PRM rewards on flawed trajectories by up to 4×, and attacks transfer across problems. Under closed-loop RL, policies reach PRM reward > 0.9 while ground-truth accuracy stays near zero, with ~43% of the reward gain attributable to stylistic exploitation. **TP-GRPO** (ICLR 2026 poster, [Smarter Not Harder](https://openreview.net/forum?id=LZZENDlZt9)) takes the diagnosis further: GenPRMs over-rely on the model's reasoning ability during judgment, suppress exploration in reward assignment, and remain hackable. Their fix combines intrinsic-signal evaluation (semantic cues, not full GenPRM rollouts), thought-level (not step-level) granularity, and difficulty-aware reward shaping.

This is the field's open question. RLVR with verifiable outcome rewards (RL with unit tests or exact-match) demonstrably works for reasoning post-training (R1, o1 family, OLMo 3); RL with PRMs is fragile. **Verifiable Process Rewards for Agentic Reasoning** (OpenReview 2025) frames the synthesis: process supervision is what long-horizon agentic tasks need (sparse terminal feedback can't credit-assign), but the process oracle must be *verifiable* (tool-grounded, not learned), or dense feedback hurts more than sparse.

## 7. State of the art and what's missing

The 2026 frontier looks roughly like:

- **Best open-source PRM for math BoN**: Qwen2.5-Math-PRM-72B (consensus-filtered MC + LLM-as-judge).
- **Best for step-error ID under tight data budget**: ThinkPRM family (long-CoT generative, 1% of PRM800K).
- **Best evaluation suite**: ProcessBench (error localization) + PRMBench (fine-grained probes), preferably *plus* BoN as a downstream signal.
- **Training-time PRM-RL**: min-form credit (PURE) or hybrid with verifiable rewards.

What hasn't been solved: out-of-distribution generalization beyond math/code, robustness to adversarial step perturbations, reliable training-time RL signal without a verifiable-reward auxiliary, and grounded multi-step verification for agentic / tool-use trajectories where there is no gold answer to roll out against. The latter is what most of the practically-deployable-agent work in 2026 actually needs.
