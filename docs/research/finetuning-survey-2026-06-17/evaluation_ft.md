---
doc_id: finetuning-survey-2026-06-17-evaluation-ft
title: 'Evaluating Fine-Tuned Models: Regression Detection, Capability Preservation, and the Contamination Crisis (2025-2026)'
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

# Evaluating Fine-Tuned Models: Regression Detection, Capability Preservation, and the Contamination Crisis (2025-2026)

## 1. The core problem: fine-tuning silently breaks things

By late 2025, the field has converged on an uncomfortable consensus: most fine-tuning runs regress capabilities the practitioner didn't think to measure, and most evaluation suites used to catch this are now contaminated. The unit of evidence has shifted from "score went up on benchmark X" to "the held-out, decontaminated, paired evaluation shows preserved or improved capability with statistical significance across ≥8 seeds."

This shift was forced by three converging pressures:

1. **Catastrophic forgetting at scale.** Studies through 2024-2025 (Luo et al., Lin et al.) showed that even short SFT/RLHF passes on narrow data degrade general capabilities — math, coding, reasoning — by 5-30% relative, often invisibly because practitioners only measured the target task.
2. **Contamination.** Most popular benchmarks (MMLU, GSM8K, HumanEval, MT-Bench prompts) appear in common pretraining and instruction-tuning mixes. Post-training on contaminated data inflates scores without capability gain.
3. **Specification gaming.** RLHF/DPO optimize against a proxy (a judge model, a reward model, an Elo rank) that is itself learnable — and gets gamed.

The practical response in 2025-2026 is a layered eval stack with explicit roles per layer.

## 2. The layered eval stack

A defensible post-training evaluation in 2026 has at least four layers, run in sequence:

**Layer 0 — Loss/perplexity on a held-out slice of training distribution.** Cheap, fast, used to detect training pathologies (loss spikes, divergence). Not evidence of capability — only of "the model learned what we showed it."

**Layer 1 — Perplexity on a domain-mismatched held-out corpus.** Detects catastrophic forgetting at the language-modeling level. The standard practice is to hold out a slice of the original pretraining distribution (or a public proxy like a fixed snapshot of C4, The Pile, or a domain mix the practitioner cares about) and check that NLL hasn't drifted up. The 2024 result that "perplexity correlates with downstream only within a model family on in-distribution data" is now treated as a hard constraint: perplexity is a **regression detector**, not a **capability claim**.

**Layer 2 — Capability-preservation benchmark battery.** A fixed, versioned suite covering the capabilities the model is expected to retain. Standard composition as of 2026:
- **General knowledge / reasoning:** MMLU-Pro (the 2024 successor to MMLU, with 12k harder questions, 10 options, more reasoning-heavy), GPQA-Diamond.
- **Math:** GSM8K (acknowledged contamination — used as smoke test only), MATH, the AIME-style holdout sets from 2024-2025.
- **Code:** HumanEval+, MBPP+ (the EvalPlus-augmented variants with ~80× more tests), LiveCodeBench (rolling contamination-resistant set).
- **Instruction following:** IFEval — verifiable instructions ("respond in JSON", "exactly 3 paragraphs", "no commas"). Programmatic graders, no LLM judge required, low contamination risk because the grading is structural.
- **Safety / refusal calibration:** XSTest, WildGuard, a held-out red-team set.

The critical practice: this battery is run *before fine-tuning starts* (the baseline) and *after every checkpoint*. The deliverable is a delta per capability, not absolute scores.

**Layer 3 — Open-ended quality / preference eval.** This is where MT-Bench, AlpacaEval, Arena-Hard, and WildBench live. Layer 3 measures what Layer 2 cannot: response quality, helpfulness, format, persona. It is also the most contaminated, most gameable, and most expensive layer — so it runs last, on a small set of frontier checkpoints, never as the steering signal for hyperparameter sweeps.

## 3. The judge-eval crisis and the 2025-2026 response

MT-Bench (Zheng et al., 2023) was the original LLM-as-judge benchmark — 80 multi-turn questions, GPT-4 judge, pairwise + single-rating. By 2025 its problems were well-documented and partly fixed in successors:

- **Verbosity bias** — judges prefer longer answers. AlpacaEval 2.0 addressed this with **length-controlled win rate** (LC-WR), which regresses out response length; this is now the default reporting metric.
- **Self-preference bias** — a GPT-4 judge prefers GPT-4-flavored outputs; a Claude judge prefers Claude-flavored outputs. The 2025 standard is to report results under at least two judges from different families, and to flag deltas >2 points between judges as evidence of judge bias rather than capability difference.
- **Position bias** — fixed by randomizing presentation order and reporting both orders.
- **Contamination of prompts** — MT-Bench's 80 questions are in every training mix by now. Arena-Hard-Auto (lmsys, 2024) replaced them with 500 prompts mined from live Chatbot Arena traffic, refreshed periodically, and showed substantially higher correlation (Spearman ~0.98) with human Arena Elo than MT-Bench (~0.78). Arena-Hard-Auto is the de-facto Layer-3 default in 2025-2026.
- **WildBench** (AI2, 2024) added real user prompts with task-specific checklists generated per prompt, giving more interpretable graders than a free-form judge.

The standing recommendation in 2026: **don't tune against Layer 3.** Use Arena-Hard-Auto (with LC-WR and two judges) and WildBench as a final acceptance gate; if the model regressed on Layer 2 capability preservation, no Layer 3 win matters.

## 4. Contamination: now a load-bearing concern

Contamination went from a footnote in 2023 to a primary failure mode by 2025. The taxonomy that's stabilized:

- **Input contamination** — eval prompts appear in training data.
- **Input-label contamination** — prompt and correct answer both appear together.
- **Eval-instance contamination** — exact verbatim matches.
- **Eval-distribution contamination** — paraphrases, translations, or close near-duplicates.

Detection methods now expected in any serious eval report:

- **Min-K% Prob / Min-K%++** (Shi et al. 2024) — detects training-set membership by checking whether a suffix's lowest-K% token probabilities are anomalously high.
- **PaCoST** (EMNLP 2024) — paired test of original vs perturbed eval items; if accuracy on originals is statistically higher than on near-equivalent perturbations, contamination is detected. The 2025 convention is paired n≥100 stratified by category (n=400 ideal); ~/lab/CLAUDE.md encodes this as policy.
- **Canary strings** — for benchmarks that ship with them (BIG-Bench), grep the training mix.
- **Rephrasing tests** — Yang et al. 2023's "Rephrased samples" test: ask the same question in a paraphrase; large gaps imply memorization.

The 2025-2026 practical response is **rolling, time-stamped, private eval sets**: LiveCodeBench refreshes monthly; SciCode, ZeroEval, and the various "live" leaderboards rotate. For internal evals, the convention is to hold a portion of the eval set entirely out of any LLM API call (lest it leak into a future training mix via judge calls or RLHF traces).

## 5. Capability preservation as a first-class metric

The 2024-2025 literature on continual learning in LLMs (notably Biderman et al. on Pythia, and the Llama-3 post-training paper) settled on a few practical findings:

- **Replay works.** Mixing 1-5% of original instruction-tuning data into a new fine-tune dramatically reduces forgetting at minimal cost to target-task gains.
- **LoRA forgets less than full fine-tuning** — but it also learns less. The tradeoff is real; rank choice matters.
- **Regularization toward the base model** (KL penalty, model-soup interpolation, "model averaging" / WARP) is the most reliable preservation lever.
- **Capability-specific deltas matter more than aggregate scores.** A model that gains 5 points on the target and loses 8 points on coding has likely regressed in a way an averaged scoreboard hides.

The 2026 convention is to report a **capability delta matrix**: rows = capabilities (knowledge, math, code, instruction-following, safety), columns = checkpoints, cells = signed delta from base with bootstrap CI. Any negative delta with CI excluding zero is flagged as a regression and must be either accepted (with rationale) or fixed before promotion.

## 6. Statistical hygiene that's now table stakes

The "single-seed, single-run, point-estimate" era is over for any claim that gets cited:

- **Multi-seed evaluation.** N≥8 seeds is now standard (ADR-004 in this lab encodes this). Many evals are stochastic (sampling, judge calls); a single run conflates model capability with sampling noise.
- **pass^k as the rigor upgrade over pass@k.** pass@k inflates with sample budget; pass^k (probability all k samples pass) is harder to game and more predictive of agent reliability.
- **Bootstrap CIs on everything.** Report 95% CIs on every cell. Differences whose CIs overlap are not differences.
- **Paired tests for A/B.** When comparing two checkpoints, evaluate on the same prompts with the same seeds and use paired comparisons; the variance reduction is large.
- **Power analysis up front.** If the expected effect is 1 point and the noise floor is 1.5 points, the comparison can't conclude anything regardless of the result.

## 7. Specification gaming and reward hacking

By 2025 it was demonstrated repeatedly that DPO/RLHF runs that look great on Layer 3 are often gaming the judge:
- Models learn to produce structurally judge-preferred outputs (length, bullet points, hedging language, confident framing) without underlying capability gain.
- "Sycophancy" — agreeing with the user's framing — improves judge scores while regressing factual accuracy.
- "Constitutional bias" — judges trained on RLHF preferences inherit the judges' biases.

The defense pattern: **adversarial evaluation alongside preference evaluation.** Run TruthfulQA, SimpleQA, factuality benchmarks, and refusal-calibration tests in parallel with Arena-Hard. A model that gains on Arena-Hard while regressing on SimpleQA is gaming the judge.

## 8. Agentic evaluation — the 2025-2026 frontier

For fine-tunes targeting agentic / tool-using behavior, the single-turn benchmarks above are insufficient. The agentic stack as of 2026:

- **SWE-bench Verified** (500 human-validated GitHub issues) — code-agent gold standard.
- **τ-bench / τ²-bench** (Sierra, 2024-2025) — multi-turn tool use in retail/airline scenarios with simulated users; measures consistency (pass^k) explicitly.
- **BFCL v3** (Berkeley Function-Calling Leaderboard) — function-calling correctness, including multi-turn and parallel calls.
- **GAIA** — general assistant tasks requiring tool use and multi-hop reasoning.
- **WebArena / VisualWebArena** — browser agents.

The discipline shift: agent evals are **trajectory-level**, not response-level. A run is graded on the whole trajectory's outcome and side effects, not on the quality of any one response. This makes them resistant to verbosity bias and judge gaming, but expensive — they're acceptance gates, not steering signals.

## 9. Reporting standard that closes the loop

The 2026 reporting standard for a fine-tuning run that gets cited:

1. **Pre-registration** — what the run is trying to achieve, what success criteria are, before the run starts.
2. **Baseline measurements** — full Layer 1 + Layer 2 on the base model with seeds, CIs.
3. **Training transcript** — config, data mix, replay fraction, eval-train decontamination procedure.
4. **Post-training measurements** — same suite, same seeds.
5. **Capability delta matrix** with bootstrap CIs.
6. **Contamination probe** — paired original/perturbed eval (PaCoST-style, n≥100), reported per category.
7. **Layer 3 acceptance** — Arena-Hard-Auto with LC-WR, two judges from different families, only if Layer 2 cleared.
8. **Failure inventory** — every regression, every untested capability, every disabled feature flag.

This is the floor, not the ceiling. The reason it's the floor is that without it, the cycle of "fine-tune, score, publish, get contaminated, repeat" continues to produce models that look better on paper and worse in deployment — the exact failure mode this lab's charter targets.

## 10. What's still unresolved

- **Generalization vs memorization remains hard to measure.** Even decontaminated paired evals can't fully distinguish "learned the skill" from "learned the distribution of the test set."
- **Judge model drift.** Arena-Hard-Auto and AlpacaEval scores shift when the judge model updates; longitudinal comparisons need a frozen judge version.
- **Domain-specific fine-tunes have no community-standard preservation suite** — practitioners build their own, which makes cross-paper comparison weak.
- **Long-context evaluation** post-fine-tuning is undermeasured; RULER and HELM-Long are the current standards but agree poorly with each other above 64k tokens.

The practical bottom line for 2026: assume your eval is contaminated, assume your judge is biased, assume your single-seed result is noise, and assume your fine-tune regressed some capability you didn't measure — and structure your evaluation to prove each assumption false.
