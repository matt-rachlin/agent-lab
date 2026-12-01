---
doc_id: finetuning-survey-2026-06-17-critique-gaps-and-overlaps
title: 'finetuning-survey-2026-06-17: critique-gaps-and-overlaps'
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

### Major missing topics

1. **Multimodal fine-tuning** — No coverage of vision-language (LLaVA, Qwen2-VL, InternVL), audio (Whisper FT, Qwen-Audio), or any-to-any models. Adapter strategies for cross-modal alignment (Q-Former, projection layers, vision encoder freezing vs joint FT) entirely absent.

2. **Long-context fine-tuning** — Missing: position interpolation (PI, NTK-aware, YaRN), LongLoRA / shifted-sparse attention, ProLong, ChunkLlama, Easy-Context. RingAttention / sequence parallelism for >128k context FT. PoSE (Positional Skip-wisE). No discussion of needle-in-haystack regression during context extension.

3. **Reasoning-specific RL details** — `ft_for_reasoning` covers STaR/RFT but `sota_2026` doesn't cross-reference; missing: **PRM800K**, **Math-Shepherd**, **OmegaPRM**, **REBASE**, **TTRL** (test-time RL), **Absolute Zero Reasoner**, **Process Reward Models** vs ORMs head-to-head, **MCTS-distillation** (rStar-Math details, AlphaMath). No coverage of **inference-time scaling** interaction with FT (s1's budget forcing, o1-style training data shape).

4. **Distillation** — Mentioned in passing in `full_finetune` only. Missing as dedicated topic: response-based vs feature-based vs relation-based, on-policy distillation (GKD, MiniLLM), DistiLLM, sequence-level KD, speculative-decoding-aware distillation, white-box vs black-box, Phi-series methodology, MiniMax/Gemini-flash distillation pipelines.

5. **Model merging / souping** — `sota_2026` mentions "principled model merging" but truncated. No dedicated doc on: Task Arithmetic, TIES-Merging, DARE, Model Stock, SLERP, DELLA, EvoMerge, **MergeKit** ecosystem, breadcrumbs, fisher-weighted merging. Mergoo for MoE-from-FT-experts. Critical for 2026 SOTA.

6. **MoE fine-tuning** — Completely absent. Mixtral, DeepSeek-V3, Qwen-MoE fine-tuning specifics: expert routing freezing, upcycling dense → MoE, expert dropout during FT, load balancing loss in FT, sparse adapter methods (MoLA, MoLoRA, LoRA-MoE).

7. **Quantization-aware FT (post-training)** — QLoRA covered in PEFT, but missing: **GPTQ + LoRA**, **AWQ + LoRA**, **LoftQ**, **LQ-LoRA**, **QA-LoRA**, **ApiQ**, 1.58-bit / **BitNet** fine-tuning, 2-bit (HQQ, QuIP#) compatibility with adapters. FP8 training (TransformerEngine).

8. **Synthetic data generation pipelines** — `data_curation` mentions Phi/Nemotron briefly. Missing dedicated treatment: **Evol-Instruct** mechanics, **Self-Rewarding** loop, **Magpie** details, **WizardMath** pipeline, **Persona Hub**, **Genstruct**, **Nemotron-4 reward-model-filtered synth**, **AgentInstruct** (Orca-3), **Source2Synth**, contamination risks of synthetic data.

9. **RL infrastructure / frameworks** — `hardware_infra` covers parallelism but no doc on **OpenRLHF**, **TRL**, **verl** (Volcano Engine), **NeMo-Aligner**, **veRL**, **HuggingFace TRL GRPO**, **Unsloth RL**, **slime**, **AReaL**. Rollout/training separation, vLLM-as-actor, async RL.

10. **Federated / privacy-preserving FT** — No coverage. DP-SGD for LLMs, FedLoRA, FlexLoRA, OpenFedLLM. Increasingly relevant for enterprise.

11. **Continual / lifelong FT** — `catastrophic_forgetting` covers mitigation but not the broader continual-learning paradigm: SeqRehearsal, IDBR, O-LoRA, LoRA-Hub composition for sequential tasks, expansion-based methods (Progressive Networks for LLMs).

12. **Reward modeling specifics** — Despite extensive RLHF/DPO coverage, no dedicated doc on RM training: **Skywork-Reward**, **ArmoRM**, **Nemotron-4-340B-Reward**, **PairRM**, **Generative RMs** (GenRM), **Process RMs** vs ORMs, **RewardBench** / **RM-Bench**, length bias in RMs, RM ensembling, **Self-Consistency RMs**.

13. **Tokenizer / embedding adaptation** — Missing for non-English CPT: vocabulary expansion, **Chinese-LLaMA** methodology, **Sailor**, **Aya** project, tokenizer transplantation (zett, **TokenAdapt**), embedding initialization strategies (mean-init, OFA, FOCUS).

14. **Code-specific FT** — Despite many code references, no dedicated coverage of CodeLlama recipe, DeepSeek-Coder CPT mix, repo-level FT (RepoCoder, LongCoder), execution-feedback RL (CodeRL, RLEF), commit-level data, fill-in-the-middle objectives during FT.

15. **Safety / jailbreak-robust FT** — `when_not_finetune` flags the danger; no dedicated doc on mitigations: **Vaccine**, **RepNoise**, **Booster**, **LISA** (Lazy Safety Alignment), **Safe LoRA**, **constrained DPO**, **circuit breakers**, **representation engineering** for safety preservation, **DeepMind's antidotes**.

16. **Tool/function-calling data schemas** — `ft_for_agents` covers training but not schema specifics: **Hermes XML**, **OpenAI function-calling JSON**, **Llama-3 ipython**, **xLAM ReAct envelope**, **Qwen Hermes-style**, parallel tool calls, streaming tool calls during FT.

17. **Evaluation gaps** — `evaluation_ft` strong but missing: **LiveBench**, **SimpleBench**, **ZeroBench**, **HLE (Humanity's Last Exam)**, **SWE-Bench Verified** as FT eval, **τ-bench** for agents, **BFCL V4** details, **Arena-Hard-Auto v2.0**, judge calibration (PoLL, multi-judge ensembles).

18. **Training stability / hyperparameter recipes** — No doc on: learning-rate schedules for FT (WSD, cosine vs constant for SFT), warmup ratios, packing vs padding, NEFTune noise, sample packing best practices, micro-batch tuning, gradient clipping norms, loss masking for instruction tuning (system/user mask).

19. **Open-source training stacks** — `hardware_infra` covers FSDP/DeepSpeed but no comparison of: **Axolotl**, **LLaMA-Factory**, **Unsloth** (2-5× speedup mechanics), **torchtune**, **Megatron-LM**, **NeMo**, **OpenRLHF**, **Liger Kernel**, **Flash Attention 3**.

20. **Mid-training / annealing** — Distinct from CPT and SFT. The Llama-3 "annealing on high-quality" phase, Nemotron mid-training, DeepSeek-V3 fill-in-the-middle mid-training. Absent.

21. **Self-play / self-improvement** — **SPIN** (Self-Play Fine-Tuning), **SPPO**, **Self-Rewarding LLMs**, **Meta-Rewarding**, **CRINGE**, **rStar-Math** self-evolution. Touched briefly in preference doc but no dedicated treatment.

22. **Inference-aligned FT** — Speculative-decoding-friendly FT, Medusa heads training, EAGLE-2/3 draft model training, lookahead decoding compatibility.

## Overlaps

1. **`when_finetune` ↔ `when_not_finetune`** — Heavy overlap on decision criteria, RAG-vs-FT framing, behavior-vs-knowledge distinction. Merge into single "Decision Framework" doc with sections "When to FT" / "When not to FT" / "Failure modes."

2. **`parameter_efficient` ↔ `full_finetune`** — Both cover the FFT-vs-PEFT trade-off matrix and memory math. The full-FT decision rubric in `full_finetune` duplicates PEFT framing in `parameter_efficient`. Consolidate the comparative table into one canonical place; have `full_finetune` link out.

3. **`catastrophic_forgetting` ↔ `continued_pretraining` (replay section)** — Replay-ratio discussion appears in both with overlapping Tulu-3 / Scialom citations. CPT's §3 "replay question" and CF's "Replay Buffers" section largely restate each other. Merge replay treatment into CF; CPT links to it.

4. **`catastrophic_forgetting` ↔ `when_not_finetune` (§1.3)** — Both cite Luo et al. 2024 forgetting rates, model-size scaling of forgetting. The `when_not_finetune` antipattern section is a condensed version of CF's framing. De-dupe by having `when_not_finetune` link to CF.

5. **`when_not_finetune` (§1.1 emergent misalignment, §1.2 safety jailbreak) ↔ `preference_alignment`** — Safety regression from FT is alignment-adjacent. Preference doc should reference, not restate.

6. **`instruction_tuning` ↔ `data_curation`** — Both cover LIMA, Tulu-3 mix, Magpie, dedup, contamination. `data_curation` is the general treatment; `instruction_tuning` repeats the same lineage with SFT framing. Merge dataset-lineage section into `data_curation`; keep `instruction_tuning` focused on the SFT-specific recipe (loss masking, multi-turn formatting, system-prompt strategies).

7. **`preference_alignment` ↔ `sota_2026` (§1 RLVR/GRPO, §2 DPO variants)** — `sota_2026` recaps DPO/SimPO/KTO/IPO/ORPO that `preference_alignment` already covers. `sota_2026` should be a "what's new in 2026" delta doc that links to `preference_alignment` for fundamentals.

8. **`ft_for_reasoning` ↔ `sota_2026` (§1 RLVR)** — DeepSeek-R1/GRPO/RLVR appears in both with overlapping framing. Reasoning doc should own the technique deep-dive; SOTA doc should reference.

9. **`ft_for_agents` ↔ `ft_for_reasoning`** — Multi-turn RL with verifiable rewards (BFCL V3 multi-turn, tool-use RL) overlaps reasoning RL methodology. Cross-link rather than duplicate the GRPO/RLVR mechanics.

10. **`hardware_infra` ↔ `parameter_efficient` (memory tables)** — Both contain "what fits on what GPU" matrices for LoRA/QLoRA/FFT. Make `hardware_infra` the canonical source; `parameter_efficient` links to it.

11. **`evaluation_ft` ↔ `catastrophic_forgetting` (eval-paired-against-base)** — Both argue for held-out general-capability eval batteries. Consolidate the eval-suite composition recommendation into `evaluation_ft`; CF links out.

12. **`data_curation` ↔ `evaluation_ft` (contamination)** — Contamination/decontamination treated in both. `data_curation` owns the data side (dedup, n-gram overlap, decon pipelines); `evaluation_ft` owns the eval side (contamination-resistant benchmarks). Make the split explicit and cross-link.
