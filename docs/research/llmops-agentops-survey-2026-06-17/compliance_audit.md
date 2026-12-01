---
doc_id: llmops-agentops-survey-2026-06-17-compliance-audit
title: 'Compliance and Audit for LLM Systems (2024–2026)'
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

# Compliance and Audit for LLM Systems (2024–2026)

Modern LLM deployment has entered a regulated phase. Where 2023 conversations were dominated by capability and safety research, 2024–2026 has been defined by enforceable obligations: the EU AI Act's staged application, NIST's Generative AI Profile, SOC 2 audits scoped explicitly to AI processing, and the maturation of model and system cards as compliance artifacts rather than marketing collateral. This survey covers the regulatory framing, the practical audit-grade logging stack, and the documentation conventions that have crystallized.

## EU AI Act — staged application

Regulation (EU) 2024/1689 entered into force 1 August 2024, with obligations phased in:

- **2 February 2025** — prohibited AI practices (social scoring, untargeted facial-image scraping, emotion inference at work/school, certain biometric categorization) and AI-literacy obligations for providers and deployers became applicable.
- **2 August 2025** — general-purpose AI (GPAI) model obligations applied to models placed on the EU market after that date. Pre-existing GPAI models had until 2 August 2027 to comply.
- **2 August 2026** — most high-risk system obligations (Annex III categories) apply.
- **2 August 2027** — high-risk obligations for AI as a safety component of regulated products (Annex I).

For LLM providers the central document is the **GPAI Code of Practice**, finalized 10 July 2025 by the Commission's independent chairs after multi-stakeholder drafting. It is structured in three chapters: Transparency, Copyright, and Safety & Security. Signatories include OpenAI, Anthropic, Google, Microsoft, Mistral, and others (Meta declined). The Code is voluntary but signing creates a presumption of conformity; non-signatories must demonstrate equivalent compliance and face a higher scrutiny burden from the AI Office.

Key GPAI obligations under Article 53:
- Maintain up-to-date **technical documentation** (Annex XI) covering training process, design, evaluation results, intended/foreseeable misuse, energy consumption.
- Publish a **sufficiently detailed summary** of training data using the AI Office's mandatory template (published July 2025).
- Put in place a policy to comply with EU copyright law (Article 4(3) DSM Directive opt-outs).
- Provide downstream-deployer documentation enabling them to meet their own obligations.

**Systemic-risk GPAI** (training compute >10^25 FLOP, or designated by the Commission) carries Article 55 obligations: model evaluations including adversarial testing, systemic-risk assessment and mitigation, serious-incident reporting to the AI Office within prescribed timelines, and cybersecurity protection of model weights.

Penalties are tiered: up to €35M or 7% of worldwide turnover for prohibited-practice violations, €15M or 3% for most other provider obligations, €7.5M or 1% for supplying incorrect information.

## NIST AI RMF and the Generative AI Profile

NIST AI 600-1, **"Artificial Intelligence Risk Management Framework: Generative AI Profile,"** was published 26 July 2024. It is a companion to AI RMF 1.0 (January 2023) and operationalizes the GOVERN-MAP-MEASURE-MANAGE functions for generative systems.

The profile enumerates 12 risks unique to or exacerbated by GenAI:
1. CBRN information or capabilities
2. Confabulation (hallucination)
3. Dangerous, violent, or hateful content
4. Data privacy
5. Environmental impacts
6. Harmful bias and homogenization
7. Human-AI configuration (over-reliance, anthropomorphism)
8. Information integrity
9. Information security
10. Intellectual property
11. Obscene, degrading, abusive content (CSAM, NCII)
12. Value chain and component integration

For each risk the profile maps ~200 actions across the four RMF functions. The actions are referenced by US federal procurement (OMB M-24-10 successor guidance), state legislation (Colorado SB24-205, California SB 53), and increasingly cited in EU AI Act conformity assessments as evidence of "state of the art" risk management under Article 9.

In November 2024 NIST also released the **Dioptra** testbed (open-source) and the AISI's pre-deployment evaluation framework. The combination — RMF for governance, Dioptra for measurement — is becoming the de facto US compliance baseline now that EO 14110 has been rescinded (January 2025) and the AI Action Plan of July 2025 leans on voluntary NIST-aligned standards rather than executive mandate.

## SOC 2 for LLM products

AICPA TSP-100 has not changed, but two adaptations matter for LLM SaaS:

**AICPA AI risk-management considerations (2024)** — supplementary guidance on extending Trust Services Criteria to AI/ML systems. The five TSC categories (Security, Availability, Processing Integrity, Confidentiality, Privacy) map cleanly onto LLM concerns:
- **Processing Integrity (PI1.4, PI1.5)** is the criterion auditors now stretch hardest. For an LLM product it covers: output quality monitoring, regression testing on model swaps, prompt-injection defense, RAG-source freshness, evaluation cadence.
- **Confidentiality (C1.1, C1.2)** covers training-data exclusion (do customer inputs train models?), prompt logging retention, and vector-store access control.
- **Privacy** is where the LLM-specific carve-out lives — most vendors include explicit attestations that customer data is not used for model training without opt-in, with technical controls evidenced (tenant-isolated KV cache, request-tagged "do-not-train" flags propagated through inference).

**HITRUST AI Security Assessment** (October 2024) layered on top of HITRUST CSF, with 44 AI-specific control requirements covering model lifecycle, prompt management, and inference observability. Many enterprises now require HITRUST-AI for healthcare-adjacent LLM deployments where SOC 2 alone is no longer accepted.

**ISO/IEC 42001:2023** — the AI Management System standard — saw rapid adoption through 2025. Anthropic, Microsoft, AWS, and Workday all published certifications. Auditors treat 42001 as a parallel track to SOC 2: 42001 covers AI-specific governance (policy, lifecycle, supplier management, impact assessment), SOC 2 covers operational controls. Together they form what is informally called the "AI assurance pair."

## Audit-grade logging

The technical core of all of the above is logging that can withstand adversarial review. Patterns that became standard in 2024–2026:

**Per-request structured records.** Each inference call records: request ID, tenant ID, user ID (or pseudonymized subject ID), model ID + version hash, prompt template ID + version, retrieved-document IDs + similarity scores, sampling parameters, token counts (input/output/cached), latency stages, safety-classifier outputs, tool calls made, and a content hash of the response. The OpenTelemetry **GenAI semantic conventions** (stabilized in OTel 1.31, 2025) codify the span attribute names — `gen_ai.request.model`, `gen_ai.usage.input_tokens`, `gen_ai.prompt`, `gen_ai.completion` — so cross-vendor tooling (Langfuse, Arize Phoenix, Datadog LLM Observability, Honeycomb) interoperates.

**Content handling.** Three regimes coexist:
1. **Full content retention** with encryption at rest, access logged, retention bounded (typically 30–90 days), customer-controlled deletion. Required for incident investigation, fine-tuning data audit, copyright defense.
2. **Hashed content** with optional rehydration via key escrow. Used where privacy regimes (GDPR Article 17, CCPA deletion) require demonstrable purge while preserving the ability to prove what happened.
3. **Redacted content** — PII detected and tokenized inline before storage. The original is held in a separate vault with shorter retention.

**Immutable append-only stores.** Auditors increasingly want tamper-evidence. The common pattern: write logs to an append-only store (S3 Object Lock with compliance retention, Azure Blob immutable policies, or a Merkle-tree-backed log such as Sigstore Rekor for high-assurance use). Some safety-critical deployments (financial advice, medical triage) use Trillian or AWS QLDB for cryptographic verification.

**Decision provenance.** For any LLM output reaching a regulated decision (loan, hire, medical, legal), the audit trail must show: which model, which prompt template, which retrieved sources, which tool calls, which safety overrides, and whether a human reviewed before action. EU AI Act Article 12 requires this **automatic logging** of "events" over the system lifetime for high-risk systems, retained for at least six months unless other Union law specifies longer.

**Eval-on-production.** A class of "shadow eval" infrastructure emerged: sampling ~1% of production traffic into a held-aside store, running evaluator models (LLM-as-judge plus rule-based scorers) against it asynchronously, and emitting rolling quality metrics. This is now SOC 2 PI1.4 evidence in roughly every LLM-vendor audit.

## Model cards

Mitchell et al.'s 2019 proposal hardened into a regulatory artifact. The structure converged on:
- Model details (developer, dates, version, type, paper/citation, license, contact).
- Intended use (primary use cases, primary users, out-of-scope uses).
- Factors (relevant subgroups, instrumentation, environment).
- Metrics (performance measures, decision thresholds, variation approaches).
- Evaluation data (datasets, motivation, preprocessing).
- Training data (same fields; for LLMs increasingly a *summary* per EU AI Act Article 53(1)(d)).
- Quantitative analyses (unitary and intersectional results).
- Ethical considerations.
- Caveats and recommendations.

Hugging Face's model-card schema is now the *de facto* template, with EU AI Act-aligned extensions (training data summary template, energy/compute disclosures). Llama 3 (April 2024), Llama 3.1 (July 2024), Mistral Large 2, Claude 3.5 / Claude 4 family, GPT-4o, Gemini 1.5 / 2.0 / 2.5 all shipped cards in this shape. The frontier-lab variant is consistently richer than the regulatory minimum — they publish dangerous-capability eval results, refusal-rate breakdowns, and red-team summaries.

## System cards

A model card describes a model; a **system card** describes a deployed system — model plus scaffolding (system prompt, tool access, retrieval, safety classifiers, refusal policies, post-deployment monitoring). The form was popularized by OpenAI for GPT-4 (March 2023) and o1 (September 2024); Anthropic adopted it formally with Claude 3 (March 2024) and has shipped a system card with every frontier release since.

A modern system card includes:
- The wrapped model(s) and any inference-time changes (system prompt, RAG corpus, tool catalog).
- Pre-deployment evaluation — capability benchmarks, dangerous-capability evaluations (cyber, bio, autonomy), bias/fairness sweeps, agentic-task evaluations.
- Red-team summary — methodology, participants, findings categorized by severity, mitigations applied.
- **Responsible Scaling Policy / Preparedness Framework status** — Anthropic's ASL level (Claude 4 is ASL-3 under the 2024 RSP), OpenAI's Preparedness scores (cybersecurity / CBRN / persuasion / model autonomy), Google DeepMind's Frontier Safety Framework critical capability levels.
- Misuse mitigations (classifiers, refusal training, monitoring).
- Known limitations and ongoing risks.

The UK AI Safety Institute (renamed UK AI Security Institute in February 2025) and the US AI Safety Institute have published joint pre-deployment evaluations on Claude 3.5 Sonnet (October 2024), o1 (December 2024), and Claude 3.7 Sonnet (March 2025). These third-party evaluations are increasingly cited inside system cards as independent assurance.

## What an auditor wants to see in 2026

Synthesizing from EU notified-body guidance (issued through 2025–2026 in preparation for August 2026 high-risk applicability), SOC 2 / 42001 audit experience, and NIST GenAI Profile alignment, a deployment-ready LLM product typically needs:

1. **Inventory** — every model in production, with version, training-data summary, evaluation results, intended use, model + system card URLs.
2. **Risk register** — mapped to NIST GenAI Profile's 12 risks, with mitigations and owners.
3. **Pre-deployment evaluation** — capability + safety + bias, with results retained.
4. **Continuous monitoring** — drift detection, quality metrics, safety-classifier rates, incident counts, with thresholds and on-call.
5. **Logging stack** — structured, OTel-conformant, retention-policy-driven, immutable for the regulated subset, with documented access controls.
6. **Incident response** — playbook including AI Office notification (systemic-risk GPAI) and customer notification within contractual SLAs.
7. **Change management** — model swaps, prompt-template edits, RAG-corpus updates all gated by regression eval and recorded.
8. **Supplier management** — upstream model providers' SOC 2 / 42001 reports collected; data-processing addenda signed; training-data flags propagated.
9. **Human oversight** — documented review for any regulated-decision output, with reviewer identity, decision, and rationale logged per AI Act Article 14.
10. **Data subject rights** — deletion paths that reach training, fine-tuning, eval, logging, and vector stores.

The throughline across EU AI Act, NIST RMF, SOC 2, 42001, HITRUST-AI, and the model/system-card practice is the same: **evidence beats assertion**. The technical artifacts — structured logs, eval reports, signed system cards, immutable incident records — are the compliance substrate. Documentation that cannot be reproduced from primary records is no longer sufficient. For a lab building deployable local agents, this is also the operational substrate: the same logging and evaluation infrastructure that proves "deployable" to ADR-009's scoreboard is what proves "compliant" to an auditor.
