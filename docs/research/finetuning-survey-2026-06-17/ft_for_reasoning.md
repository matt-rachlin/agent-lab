---
doc_id: finetuning-survey-2026-06-17-ft-for-reasoning
title: 'ft_for_reasoning'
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

# ft_for_reasoning

I have rich, multi-source evidence with one important contested claim flagged (the "aha moment" critique). Now I'll synthesize the report. ~2000 words target.

---

# Fine-Tuning for Reasoning: State of the Art (2024–2026)

Over the past two years, "teaching an LLM to think" has crystallized from a grab-bag of prompt tricks into a small, well-characterized stack of post-training techniques. The arc runs from **STaR** (self-generated rationales, 2022) through **rejection fine-tuning** and **process reward models** in 2023–24, into **R1-style RL with verifiable rewards** in 2025, and finally into **open distillation pipelines** that put serious reasoning capability on consumer hardware in 2025–26. Below is a synthesis of methodology, results, failure modes, single-GPU feasibility, and the current consensus recipe.

## 1. The STaR family: self-generated rationales as the seed

STaR (Zelikman et al., 2022) established the loop that nearly everything since extends: sample chain-of-thought solutions, keep the ones that reach the right answer, fine-tune on them, repeat. The 2024–25 successors generalize the idea along nearly every axis:

- **V-STaR** (Hosseini et al., 2024) trains a DPO verifier on both correct and incorrect self-generated solutions and reports 4–17 point gains on code/math benchmarks for LLaMA-2 — the key insight is that the "discarded" wrong rollouts are themselves training signal for a verifier.
- **Quiet-STaR** (Zelikman et al., 2024) pushes rationale generation into pretraining, with `<startofthought>`/`<endofthought>` tokens producing latent rationales over arbitrary text.
- Other branches cover adaptive sampling (AdaSTaR), exploration–exploitation balance (B-STaR), formal theorem proving (Lean-STaR), SQL (STaR-SQL), and verifier co-evolution (rStar-Math). ([Emergent Mind summary](https://www.emergentmind.com/topics/self-taught-reasoners-star))

The STaR loop is also the conceptual ancestor of every "rejection sampling → SFT" pipeline that followed.

## 2. Rejection fine-tuning (RFT): the workhorse SFT recipe

RFT formalizes STaR's filter step into a clean SFT pipeline: for each prompt, sample M candidate solutions (often from a stronger teacher), keep only those whose final answer matches ground truth, and fine-tune on the survivors. It requires no architecture changes, no RL infra, and no reward model — only a verifier (often deterministic, like a math grader or a unit test). ([Emergent Mind: RFT](https://www.emergentmind.com/topics/rejection-fine-tuning-rft))

Key empirical points from the 2024–25 literature:

- RFT delivers large GSM8K/MATH improvements over vanilla SFT, especially on weaker base models, with no extra serving cost.
- **Online RFT** initializes from an SFT model and refines using rollouts from the live policy, narrowing the gap with on-policy RL while staying inside SFT infrastructure. DeepSeekMath used online RFT as a baseline against GRPO ([DeepSeekMath paper](https://arxiv.org/html/2402.03300)).
- Variants like **RIFT** explicitly repurpose the rejected (incorrect) samples through a reward-informed loss, outperforming vanilla RFT on Qwen2.5-Math and DeepSeek-R1-Distill-Qwen base models, and remaining stable on weaker base models where RFT degenerates ([RIFT paper](https://arxiv.org/pdf/2601.09253)).

Practically, RFT remains the cheapest reliable lever — it's where most teams start, and where many stop.

## 3. Process vs outcome reward models

The PRM-vs-ORM debate sharpened considerably in 2024 with **Math-Shepherd** (Wang et al., ACL 2024), which produced step-level supervision without human annotation by treating the empirical probability that a continuation reaches a correct answer as the step's label. Using Math-Shepherd as a PRM, Mistral-7B improved from 77.9 → 84.1% on GSM8K and 28.6 → 33.0% on MATH; combining PRM-based RL with PRM verification at inference reached 89.1% and 43.5% respectively ([Math-Shepherd, arXiv 2312.08935](https://arxiv.org/abs/2312.08935)). On MATH, PRM-based best-of-N reached **78.2%**, vs **72.4%** for ORM-based best-of-N and **69.6%** for majority voting ([Stephen Diehl: Process Reward Models](https://www.stephendiehl.com/posts/process_reward/)).

But the 2025 picture is more sobering. Recent surveys and ablations note that:

- **PRMs are heavily susceptible to reward hacking** — on out-of-distribution or boundary problems they misjudge confidently, and outcome-only training reliably saturates them at reward = 1.0 within 50–100 RL steps ([Beyond Correctness, arXiv 2509.03403](https://arxiv.org/html/2509.03403v1)).
- **ORMs are too coarse** — they can't distinguish correct answers reached by faulty reasoning from incorrect answers reached by valid reasoning, injecting noisy gradients.
- The 2025 frontier is **rule-based + verifiable rewards** (RLVR), often combined with hybrid schemes (e.g., gated reward accumulation that only credits step rewards when outcome rewards clear a threshold).

The TL;DR: PRMs help most for **inference-time verification and best-of-N**, but as the training signal for large-scale RL they are now widely regarded as fragile compared to simple, verifiable outcome rewards.

## 4. R1-style RL: GRPO and verifiable rewards

DeepSeek-R1 (DeepSeek-AI, Jan 2025) is the reference recipe of this generation. Two things made it influential:

1. **GRPO** (Group Relative Policy Optimization) — a PPO variant that drops the value/critic network entirely. For each prompt, GRPO samples a *group* of G rollouts, scores them, and uses the **mean group reward as the baseline**. This roughly halves memory vs PPO (no critic that's as big as the policy) and makes RL tractable for groups of long reasoning rollouts ([Cameron Wolfe: GRPO](https://cameronrwolfe.substack.com/p/grpo); [Hugging Face DeepSeek-R1 chapter](https://huggingface.co/learn/llm-course/chapter12/3)).
2. **Pure outcome rewards on R1-Zero** — the first stage skipped SFT entirely. Rewards were strictly rule-based: correctness of the final answer against ground truth, plus a format reward for using the `<think>...</think>` schema. No PRM, no human preference, no reasoning-process constraints. R1-Zero developed long multi-step solutions, self-correction, and the much-discussed "aha moment" reflections purely from this signal ([DeepSeek-R1 paper, arXiv 2501.12948](https://arxiv.org/pdf/2501.12948)).

Reported training hyperparameters: lr 3e-6, KL coefficient 0.001, GRPO clip 10, temperature 1.0, 16 rollouts per prompt, max length 32,768, batch 32 prompts × 16 rollouts = 512 per step.

**Caveats that matter.** R1-Zero exhibited two well-documented failure modes: degraded readability and language mixing in long CoT, which is why the production R1 added a small SFT cold-start before RL. And the much-cited "aha moment" itself is contested — Sea AI Lab's [pilot study](https://sail.sea.com/blog/articles/62) found self-reflection patterns already present in Qwen base models at epoch 0, suggesting the increasing response length is RL reward-shaping working as designed rather than the emergence of new reasoning structure. **I'm flagging this as a contested claim, not killing it** — both readings are consistent with the loss curves, and "aha moment" should be treated as a vivid description, not evidence of a phase transition.

Open reproductions (**SimpleRL-Zoo**, **Open-R1**, the GRPO recipes in TRL and Unsloth) have replicated the qualitative pattern: pure RLVR on a strong base model, with rule-based rewards on math/code, robustly produces long CoT and large benchmark gains. The dependence on base-model strength is significant; weak bases plateau early.

## 5. Distillation: how reasoning actually reaches small models

The single biggest practical lesson of 2025 is that **distillation from a strong reasoner beats running RL on a weak base.** DeepSeek's own ablations distilled 800K R1 traces into Qwen and Llama bases via plain SFT, with results that embarrassed most contemporary open RL pipelines:

| Model | AIME 2024 | MATH-500 |
|---|---|---|
| DeepSeek-R1-Distill-Qwen-1.5B | 28.9% | 83.9% |
| DeepSeek-R1-Distill-Qwen-7B | 55.5% | 92.8% |
| DeepSeek-R1-Distill-Qwen-32B | 72.6% | 94.3% |

The 1.5B distill beats GPT-4o and Claude-3.5-Sonnet on these math benchmarks — from SFT alone ([DeepSeek-R1 paper](https://arxiv.org/html/2501.12948v1)).

This kicked off a wave of fully-open reproductions:

- **Sky-T1** (UC Berkeley/NovaSky, Jan 2025) trained a 32B reasoning model for ~$450 on distilled QwQ-32B traces, validating that public infrastructure suffices.
- **OpenThoughts** (Stanford/UW/Bespoke/Toyota Research/UC Berkeley + 12 others) scaled this into a 3-iteration data pipeline: OpenThoughts-114K → OpenThoughts2-1M → **OpenThoughts3-1.2M** (850K math, 250K code, 100K science) ([OpenThoughts paper, arXiv 2506.04178](https://arxiv.org/abs/2506.04178)). Fine-tuning Qwen2.5-7B-Instruct on this dataset yielded **OpenThinker3-7B**: 53.3% AIME 2025, 51% LiveCodeBench, 54% GPQA Diamond — gains of +15, +17, +20 points over DeepSeek-R1-Distill-Qwen-7B ([OpenThinker3-7B on Hugging Face](https://huggingface.co/open-thoughts/OpenThinker3-7B)).
- **OpenR1** is the broader open replication of the full DeepSeek-R1 pipeline (data collection from public math/code competitions plus RL), maintained by Hugging Face.

The implication is clear: **for any model up to ~7B, SFT distillation on a well-curated reasoning corpus dominates ground-up RL** on accuracy-per-dollar and is far easier to run.

## 6. What works on a single 12 GB GPU

For a 12 GB Ampere (RTX 3080 Ti), the feasibility envelope as of mid-2026:

- **Distillation SFT (the safest bet).** Fine-tune a 1.5B–7B base on R1-style or OpenThoughts traces. QLoRA + Unsloth, full bf16 base on 1.5B, 4-bit base on 7B. Unsloth claims ~70% VRAM reduction vs full fine-tune and ~2× speed vs vanilla LoRA ([Unsloth docs](https://unsloth.ai/docs/models/qwen3.5/fine-tune)). This is what most lab-scale teams should do first.
- **GRPO on small models.** Unsloth reports GRPO on Qwen3-1.7B running in ~5 GB VRAM with their inference path (vLLM disabled). 1.5B and 3B variants fit on 12 GB with plenty of headroom; 7B GRPO is borderline and depends on rollout length ([Unsloth GRPO notes](https://unsloth.ai/docs/models/qwen3.5/fine-tune)).
- **Tina** (USC, ICLR 2026) is the cleanest existence proof: LoRA + GRPO on the **DeepSeek-R1-Distill-Qwen-1.5B** base, trained for **~$9 on two L40S GPUs**, reaching **43.33% AIME 2024 / 86.2% MATH-500 / 37.88% GPQA**, a >20 point gain over the base distill at a claimed ~260× cost reduction ([Tina, arXiv 2504.15777](https://arxiv.org/pdf/2504.15777)). The compute fits comfortably below a single L40S, and the recipe is reproducible on a 3080 Ti for math (long-context code/proof rollouts are tighter).

**Watch out for:** very long rollouts (R1 used 32K context — that is *not* fitting on 12 GB at training time even with QLoRA), and the Qwen3.5 family which Unsloth specifically warns against QLoRA-4-bit on due to high quantization error.

## 7. The 2026 consensus recipe

Synthesizing across DeepSeek-R1, Math-Shepherd's caveats, OpenThoughts, Tina, and the RFT/RIFT literature, the consensus stack for a deployable local reasoner is roughly:

1. **Start from a distilled reasoning base.** DeepSeek-R1-Distill-Qwen-1.5B or -7B, or an OpenThinker3 checkpoint. Don't try to do "zero" RL on a non-reasoning base unless the base is already strong (≥7B and well-trained).
2. **Curate a domain SFT corpus by rejection sampling.** Use a stronger reasoner as teacher (QwQ-32B, R1, or a hosted model), generate 8–32 candidates per problem, keep only those that pass a deterministic verifier, fine-tune with QLoRA. This is RFT and it is the highest-ROI step.
3. **Add a thin RL pass with GRPO + verifiable rewards.** Outcome rewards (graders, unit tests, format checks) — avoid PRMs as the *training* signal. Tina-scale (LoRA on a 1.5B distill, a few hundred GRPO steps) is enough to push AIME-class benchmarks by 10–20 points.
4. **Use PRMs only at inference,** for best-of-N selection where their fragility on OOD examples matters less.
5. **Verify with the contamination protocol.** As the lab CLAUDE.md notes, any reasoning fine-tune whose eval suite may overlap the training mix needs a paired orig/perturbed eval at n≥100 stratified — a contamination probe is now a basic hygiene gate.

What is *not* part of the consensus, and worth treating skeptically when you see it: claims of large gains from PRM-based RL without a hybrid outcome anchor; claims of emergent "aha moments" as evidence of phase transitions; and "we replicated R1-Zero on a weak base" results that don't report base-model strength controls.

---

## Sources

- [Self-Taught Reasoners (STaR) — Emergent Mind](https://www.emergentmind.com/topics/self-taught-reasoners-star)
- [DeepSeekMath: Pushing the Limits of Mathematical Reasoning](https://arxiv.org/html/2402.03300)
- [Rejection Fine-Tuning — Emergent Mind](https://www.emergentmind.com/topics/rejection-fine-tuning-rft)
- [RIFT: Repurposing Negative Samples via Reward-Informed Fine-Tuning](https://arxiv.org/pdf/2601.09253)
- [Math-Shepherd: Verify and Reinforce LLMs Step-by-step](https://arxiv.org/abs/2312.08935)
- [Process Reward Models — Stephen Diehl](https://www.stephendiehl.com/posts/process_reward/)
- [Beyond Correctness: Harmonizing Process and Outcome Rewards](https://arxiv.org/html/2509.03403v1)
- [DeepSeek-R1 — arXiv 2501.12948](https://arxiv.org/pdf/2501.12948)
- [DeepSeek-R1 explained — Hugging Face course](https://huggingface.co/learn/llm-course/chapter12/3)
- [GRPO — Cameron R. Wolfe](https://cameronrwolfe.substack.com/p/grpo)
- [There May Not Be an Aha Moment in R1-Zero-like Training — Sea AI Lab](https://sail.sea.com/blog/articles/62)
- [SimpleRL-Zoo — arXiv 2503.18892](https://arxiv.org/pdf/2503.18892)
- [OpenThoughts: Data Recipes for Reasoning Models — arXiv 2506.04178](https://arxiv.org/abs/2506.04178)
- [OpenThinker3-7B — Hugging Face](https://huggingface.co/open-thoughts/OpenThinker3-7B)
- [Tina: Tiny Reasoning Models via LoRA — arXiv 2504.15777](https://arxiv.org/pdf/2504.15777)
- [Unsloth Qwen3.5 Fine-tuning Guide](https://unsloth.ai/docs/models/qwen3.5/fine-tune)
- [DeepSeek-R1-Distill-Qwen-1.5B — Emergent Mind](https://www.emergentmind.com/topics/deepseek-r1-distill-qwen-1-5b)
