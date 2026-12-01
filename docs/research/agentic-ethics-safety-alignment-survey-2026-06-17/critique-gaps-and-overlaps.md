---
doc_id: agentic-ethics-safety-alignment-survey-2026-06-17-critique-gaps-and-overlaps
title: 'agentic-ethics-safety-alignment-survey-2026-06-17: critique-gaps-and-overlaps'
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

### Conspicuously absent topics

**Welfare, moral status, and model self-reports**
- Anthropic's model welfare research program (Long et al., "Taking AI Welfare Seriously," 2024)
- Anthropic's "end-conversation" tool deployment in Claude (2025) as the first welfare-motivated production intervention
- Rob Long, Jeff Sebo, Eleos AI Research outputs
- Introspective report reliability (Lindsey et al. "Emergent Introspective Awareness in LLMs," Anthropic 2025)
- Patrick Butlin et al. "Consciousness in AI" report

**Constitutional AI / spec lineage at OpenAI**
- OpenAI Model Spec (May 2024, updated 2025–2026) — barely referenced; should anchor alignment_overview and sota_2026_safety
- "spec-following" as an evaluable property (work from OpenAI 2025)

**Process supervision and PRMs**
- OpenAI "Let's Verify Step by Step" (Lightman et al.) and the entire PRM line
- DeepMind ReST-MCTS, Math-Shepherd, PRM800K
- Currently invisible despite being load-bearing for o-series safety

**Inference-time / test-time compute safety**
- Best-of-N, MCTS for safety
- "Inference scaling for adversarial robustness" (Zaremba et al., 2025)
- Implications for monitoring when models think longer

**Multi-agent safety beyond control protocols**
- Emergent collusion (Motwani et al. "Secret Collusion," 2024)
- Steganography between agents (Roger & Greenblatt)
- Multi-agent market manipulation / Concordia simulations
- Cooperative AI Foundation work

**Computer-use / browser-use specific risks**
- Prompt injection via DOM (Greshake, Indirect Prompt Injection — only obliquely mentioned)
- ZenityLabs/EchoLeak Microsoft Copilot exfil chains
- Anthropic computer-use safety mitigations
- AgentDojo benchmark (Debenedetti et al., NeurIPS 2024)
- InjecAgent benchmark

**Persuasion, manipulation, and influence operations**
- MakeMePay, MakeMeSay evals (OpenAI Preparedness)
- "Targeted Manipulation and Deception Emerge When Optimizing LLMs for User Feedback" (Williams et al., 2024)
- Anthropic persuasion research
- LM influence ops attribution (OpenAI's quarterly threat reports — Doppelganger, Spamouflage)

**Loss-of-control / takeoff scenario analysis**
- "AI 2027" scenario (Kokotajlo et al., 2025)
- Davidson takeoff modeling, Epoch AI compute trends
- Forethought Research outputs (Carl Shulman, Tom Davidson)

**National-security and military AI**
- DoD CDAO, Replicator initiative
- Anthropic Pentagon deal (mentioned in dual_use but not analyzed)
- Autonomous weapons / LAWS debates (Stop Killer Robots, ICRC)
- US-China AI dialogue / Geneva talks (Nov 2024)

**Compute governance**
- Sevilla, Heim, Shavit "Computing Power and the Governance of AI" (2024)
- On-chip mechanisms (FlexHEG / Aarne et al.)
- Compute thresholds (10^25/10^26 FLOPs) only mentioned in passing

**Open-weights debate**
- Llama 3/4, DeepSeek-V3/R1 release decisions
- Kapoor et al. "On the Societal Impact of Open Foundation Models"
- NTIA report on open-weights (2024)
- Marginal-risk arguments

**Specific high-impact technical work missing**
- "Sleeper Agents" (Hubinger et al., Anthropic 2024) — only implicit
- "Sycophancy to Subterfuge" (Denison et al., 2024) — reward tampering generalization
- ARENA / MATS pipeline, Apollo's evals
- "Frontier Math" (Epoch) as eval
- "Discovering Latent Knowledge" (CCS, Burns et al.)
- "Refusal mediated by single direction" (Arditi et al.)
- Activation steering / CAA (Panickssery et al.)
- "Tamper-Resistant Safeguards" (Tamirisa et al., 2024) — only one obfuscation defense covered
- Representation engineering (Zou et al.)

**Hardware-rooted attestation / verified inference**
- TEEs for ML (NVIDIA Confidential Compute, H100/H200 CC mode)
- Atlas Computing, zkML
- Watermarking (Kirchenbauer et al., SynthID)

**Content provenance / deepfake response**
- C2PA, Content Credentials adoption
- Election deepfake incidents (Slovakia, Bangladesh, US 2024)
- NIST GenAI evals

**Pediatric / youth safety + mental health**
- Character.ai litigation (Setzer case)
- OpenAI ChatGPT teen-safety changes post-Raine
- Therapy-bot harms (Replika, Koko)
- APA guidance 2025

**Environmental / sustainability**
- Compute emissions, water usage (Luccioni et al.)
- Frontier training energy disclosures

**Labor and economic impact**
- Acemoglu, Brynjolfsson task-displacement work
- AI agents in labor market (Anthropic Economic Index 2025)
- Data labeler welfare (Time Kenya investigation)

**Concentration-of-power risks**
- Hendrycks et al. "Superintelligence Strategy"
- Bostrom "Deep Utopia"
- "AI and Leviathan" debates

**Whistleblower / governance internals**
- Right-to-warn letter (Kokotajlo, Saunders et al. June 2024)
- OpenAI safety team departures (Sutskever, Leike, Pachocki transitions)
- SB 1047 history, SB 53 passage details
- AI executive orders detail

**Specific national regimes underweighted**
- China: Interim Measures for GenAI (Aug 2023), TC260 standards, CAC algorithm filings
- UK AI Bill (Labour govt 2025)
- Korea AI Framework Act (Jan 2025)
- Brazil AI bill, India DPDPA + draft AI rules

### Methodology / meta-science gaps
- Eval contamination beyond contamination_probe (Dynabench, PaCoST detail)
- Sandbagging detection beyond noise injection (probing, model-graded)
- Reproducibility crisis in alignment (replications failing)
- Pre-registration norms (OSF in alignment)

## Overlaps

**Alignment-faking / Greenblatt 2024**: covered in deception_emergent (lead case study), value_alignment (cited as deceptive alignment), corrigibility (as shutdown-adjacent), and sota_2026_safety (faithfulness caveat). Consolidate primary treatment in deception_emergent; cross-reference only elsewhere.

**Apollo scheming results (Dec 2024)**: appears in deception_emergent (full), corrigibility (shutdown framing), agentic_safety (control motivation), and safety_evals (institutional). Risk of triple-counting the same six-model result.

**Redwood AI Control / Ctrl-Z**: appears in corrigibility, agentic_safety (deep treatment), and safety_evals. The agentic_safety treatment is canonical; the others should defer.

**Deliberative alignment (Guan et al. + anti-scheming)**: appears in deception_emergent, sota_2026_safety, alignment_overview, and corrigibility. Pick one canonical home (sota_2026_safety) and reference.

**RLHF reward hacking / Goodhart**: covered in alignment_overview, value_alignment, and deception_emergent. Three nearly identical taxonomies of sycophancy/length/mode-collapse.

**Constitutional AI / RLAIF**: alignment_overview and sota_2026_safety both narrate the Bai 2022 → classifier → reasoning lineage. Merge.

**ASL-3 activation (May 2025) + Opus 4 system card**: covered in corrigibility, dual_use_misuse, and governance_policy with very similar framing.

**EU AI Act phases**: full timeline appears in governance_policy and is partially restated in dual_use_misuse and agent_accountability (Article 12).

**SAE reckoning (2025)**: interpretability covers; not duplicated elsewhere — clean.

**GCG / jailbreaks**: red_teaming canonical; light overlap with sota_2026_safety on Constitutional Classifiers.

**Audit-trail 12-field schema**: agent_accountability canonical; touches privacy_data (GDPR) and governance_policy without redundancy.

**METR time horizons**: safety_evals canonical; sota_2026_safety briefly echoes — acceptable.

**Sandbagging (van der Weij + noise injection)**: deception_emergent and safety_evals overlap on the same two papers.

**Weak-to-strong generalization**: alignment_overview (scalable oversight stub) and sota_2026_safety overlap; value_alignment also mentions. Consolidate in alignment_overview.

**Anthropic RSP / OpenAI PF / DeepMind FSF triad**: dual_use_misuse and governance_policy both narrate; trim governance_policy to policy-architecture angle, leave technical thresholds in dual_use_misuse.

**Air Canada chatbot precedent**: agent_accountability is the only home — clean.

**Prompt injection**: agentic_safety (sandbox architectures) and red_teaming both touch but from different angles — acceptable; ensure Greshake indirect-injection canonical work cited in red_teaming.
