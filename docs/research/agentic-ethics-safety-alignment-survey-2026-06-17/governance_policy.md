---
doc_id: agentic-ethics-safety-alignment-survey-2026-06-17-governance-policy
title: 'AI Governance and Policy: A Global Landscape Review, 2024-2026'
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

# AI Governance and Policy: A Global Landscape Review, 2024-2026

## Executive Summary

The period from 2024 through mid-2026 marks the consolidation of AI governance from aspirational principles into binding regulatory regimes. The EU AI Act has entered staged enforcement, the United States has pivoted from the Biden-era executive order framework to a deregulatory innovation-first stance under the Trump administration, and a network of national AI Safety Institutes (now rebranded in several jurisdictions as AI Security Institutes) has emerged to operationalize frontier model evaluation. International coordination has matured through three AI Safety Summits (Bletchley, Seoul, Paris) with a fourth scheduled in India. The trajectory shows fragmentation by jurisdiction but convergence on core technical primitives: pre-deployment evaluation, systemic risk thresholds, and transparency obligations.

## The EU AI Act: Staged Enforcement Underway

Regulation (EU) 2024/1689, the Artificial Intelligence Act, entered into force on 1 August 2024. Its provisions apply on a staggered timeline that is now well into its middle phase as of mid-2026.

**Phase 1 (2 February 2025)** activated the prohibitions on unacceptable-risk systems (Article 5): social scoring by public authorities, real-time remote biometric identification in public spaces (with narrow law-enforcement carve-outs), emotion recognition in workplaces and schools, untargeted scraping of facial images, and certain manipulative or exploitative systems. AI literacy obligations for providers and deployers (Article 4) also took effect.

**Phase 2 (2 August 2025)** brought the general-purpose AI (GPAI) obligations online. Providers of GPAI models must publish training-data summaries, maintain technical documentation, and comply with EU copyright law. Models classified as posing **systemic risk** — the cumulative compute threshold is set at 10^25 floating-point operations under Article 51 — face additional duties: model evaluations, adversarial testing, serious-incident reporting, and cybersecurity protections. The AI Office within DG CONNECT enforces these directly rather than through national authorities. The voluntary GPAI Code of Practice, finalized by independent chairs in mid-2025, became the de facto compliance route; major US labs signaled mixed willingness to sign, with several adhering and Meta publicly declining.

**Phase 3 (2 August 2026)** is the most consequential and is taking effect during this research window: the high-risk system regime in Annex III (employment, education, critical infrastructure, law enforcement, migration, administration of justice) becomes enforceable. Conformity assessments, fundamental-rights impact assessments for public deployers, post-market monitoring, and registration in the EU database are now operative obligations. Penalties scale to EUR 35 million or 7% of global turnover for prohibited-use violations and EUR 15 million or 3% for high-risk and GPAI violations.

A notable development through 2025 was the Commission's resistance to industry calls — led by an open letter from CEOs of Airbus, ASML, Mistral, and others in mid-2025 — for a "stop-the-clock" delay of high-risk provisions. The Commission held the line on the August 2026 date while signaling implementation flexibility through guidelines and standardization mandates issued to CEN-CENELEC JTC 21. Standards expected to provide presumption of conformity remain partially incomplete, creating real compliance ambiguity for deployers entering the new regime.

## United States: From Executive Order to Deregulation

US federal AI policy reversed course sharply during this period. President Biden's Executive Order 14110 (October 2023) had imposed reporting obligations on developers of dual-use foundation models exceeding 10^26 FLOPs under Defense Production Act authority, directed NIST to develop safety standards, and created the US AI Safety Institute (USAISI) within NIST.

**January 2025**: President Trump rescinded EO 14110 on day one via Executive Order 14148, and shortly after issued EO 14179, "Removing Barriers to American Leadership in Artificial Intelligence," directing OMB to revise OMB Memos M-24-10 and M-24-18 (which had governed federal-agency AI use under Biden). The replacement memoranda — M-25-21 and M-25-22, issued April 2025 — preserve risk-management structures for "high-impact" federal AI uses but reframe the posture around "removing unnecessary barriers."

**July 2025**: The White House released "America's AI Action Plan," organized around three pillars: accelerate innovation, build American AI infrastructure, and lead in international AI diplomacy and security. The plan emphasizes export of the US AI stack, scrutiny of Chinese model adoption, and pre-emption of state-level AI laws perceived as burdensome.

**State law churn**: With federal action receding, states have moved. Colorado's SB 24-205 (Colorado AI Act) — the first comprehensive US AI law, focused on consequential decisions and developer/deployer duties — was scheduled to take effect February 2026 but was delayed by amendment to June 2026 amid industry pushback. California enacted SB 942 (AI transparency), AB 2013 (training data disclosure), and the Frontier AI Transparency Act (SB 53, late 2025) requiring large frontier developers to publish safety frameworks. Texas passed TRAIGA (HB 149). New York City Local Law 144 remains the leading enforcement template for hiring-AI audits.

**NIST AI Safety Institute → CAISI**: The USAISI was reorganized in mid-2025 and rebranded as the **Center for AI Standards and Innovation (CAISI)**, signaling a shift in emphasis from "safety" framing to "standards and innovation." CAISI remains the US node in the international AI Safety Institute network and continues pre-deployment evaluation agreements with leading frontier labs negotiated under the prior administration (Anthropic, OpenAI).

## NIST AI Risk Management Framework

NIST AI RMF 1.0 (January 2023) remains the canonical voluntary framework and has gained de facto regulatory weight as state laws and federal procurement reference it. The **Generative AI Profile (NIST AI 600-1)**, released July 2024, extended the Govern/Map/Measure/Manage functions with 12 GenAI-specific risk categories (confabulation, CBRN uplift, dangerous/violent/hateful content, data privacy, environmental, harmful bias, human-AI configuration, information integrity, information security, intellectual property, obscene/degrading content, value chain).

The RMF's influence is visible across jurisdictions: the EU AI Act's risk-based architecture, Singapore's Model AI Governance Framework, and Brazil's PL 2338 all show clear lineage. NIST's ongoing work through 2025-2026 has focused on measurement science for foundation-model evaluation, dual-use research-of-concern criteria, and content-provenance standards (C2PA alignment).

## UK AI Safety Institute → AI Security Institute

The UK AI Safety Institute, founded around the Bletchley Park summit in November 2023, was the first government body globally dedicated to frontier model evaluation. In **February 2025**, coinciding with the Paris AI Action Summit, the UK government renamed it the **AI Security Institute (AISI)** — preserving the acronym but signaling a sharper focus on national security risks (chemical, biological, radiological, nuclear uplift; cyber capabilities; autonomous replication) and away from broader societal-harm framing.

AISI has built systematic capability evaluations across major frontier models, publishing technical reports on Claude, GPT, Gemini, and Llama families. It signed pre-deployment access MoUs with OpenAI and Anthropic in 2024 and has continued joint evaluation exercises with US CAISI and the international network. The UK's AI Bill — long anticipated to introduce statutory regulation for the most capable models — has been repeatedly delayed; as of mid-2026 the UK retains a "contextual, pro-innovation" non-statutory regime, leaving AISI's access to frontier developers voluntary.

## International AI Safety Summits

The summit series has produced three convenings with a fourth on the horizon:

- **Bletchley Park, UK (November 2023)** — produced the Bletchley Declaration signed by 28 countries plus the EU, recognizing frontier AI risks and committing to international cooperation. Established the AI Safety Institute concept.
- **Seoul, South Korea (May 2024)** — yielded the Seoul Declaration and Frontier AI Safety Commitments under which 16 frontier developers (including Anthropic, OpenAI, Google DeepMind, Meta, Microsoft, xAI, Mistral, plus Chinese labs) committed to publish safety frameworks defining intolerable risk thresholds and corresponding mitigations. The "International Scientific Report on the Safety of Advanced AI" was commissioned, chaired by Yoshua Bengio.
- **Paris, France (February 2025)** — rebranded as the **AI Action Summit**, marking a deliberate pivot from "safety" to "action," innovation, and public-interest AI. The Paris Statement on Inclusive and Sustainable AI was signed by 60+ countries; the US and UK declined to sign. The shift reflected diverging priorities between safety-focused and growth-focused governments. The full Bengio-led International AI Safety Report was published.
- **India, 2026 (co-hosted with France)** — planned but timing/format have shifted; intermediary convenings have occurred. The summit series' coherence has weakened as US-EU-China posture divergences widen.

## Frontier AI Safety Commitments: Implementation Status

The Seoul commitments required signatories to publish frameworks identifying severe risk thresholds, evaluations they will run, and mitigations they will deploy — by the Paris summit. Most signatories complied. The published frameworks (Anthropic's Responsible Scaling Policy / RSP, OpenAI's Preparedness Framework, Google DeepMind's Frontier Safety Framework, Meta's Frontier AI Framework, Microsoft's, xAI's) share structural features: capability thresholds (typically CBRN uplift, cyber offense, autonomous replication, model autonomy), tiered deployment and security mitigations, and governance escalation paths. Quality and specificity vary substantially; the international Scientific Report and independent analyses (METR, Apollo, MLCommons AILuminate) have noted gaps in pre-deployment evaluation rigor and the absence of binding external verification.

## China and Other Jurisdictions

China's regulatory architecture continues to expand via CAC measures: the 2023 Generative AI Measures, the 2025 AI-generated content labeling requirements (effective September 2025), and the draft comprehensive AI Law floated in 2024-2025. China's approach combines algorithm registration, content controls, and a parallel safety-evaluation regime through the China AI Safety Institute, which has joined the international network despite geopolitical friction.

Brazil's PL 2338/2023 advanced through the Senate; Canada's AIDA stalled with the dissolution of Parliament in early 2025; South Korea passed its AI Basic Act in late 2024 (effective 2026); Japan's "AI Promotion Act" formalized a light-touch regime emphasizing innovation. The G7 Hiroshima Process Code of Conduct remains the voluntary multilateral baseline for advanced AI developers.

## Cross-Cutting Observations Relevant to a Local-Agent Lab

For a research program focused on deployable local agents:

1. **Compute thresholds are converging on the 10^25-10^26 FLOPs range** (EU systemic-risk, prior US EO reporting) as the trigger for heightened obligation. Local agents built on sub-threshold models (which describes nearly any single-RTX-3080-Ti use case) sit beneath direct frontier regulation but inherit obligations downstream through high-risk use cases.
2. **High-risk use case classification matters more than model scale** for most lab work. An EU Annex III deployment (employment screening, education scoring, critical-infrastructure control) triggers full conformity obligations regardless of whether the underlying model is a 7B open weight or a frontier API.
3. **Pre-deployment evaluation is being institutionalized** by AISI/CAISI/JAISI/etc. The methodological work (capability elicitation, dangerous-capability benchmarks, red-team protocols) is becoming public infrastructure that local-agent builders can adopt rather than reinvent.
4. **Transparency and documentation obligations are the most portable compliance work.** Training-data summaries, model/system cards, incident logging, and AI-use registers satisfy overlapping EU, US-state, and emerging international requirements with shared substrate.
5. **The US-EU divergence is real and widening.** Pre-emption of state AI law, deregulatory framing, and refusal to sign the Paris Statement signal that producers serving both markets face a multi-regime compliance problem indefinitely, not a transient one.

## Sources and Verification Notes

This summary integrates Regulation (EU) 2024/1689 text and AI Office guidelines; White House EOs 14110, 14148, 14179 and OMB memoranda M-24-10/18 and M-25-21/22; NIST AI 100-1 and AI 600-1; the Bletchley, Seoul, and Paris declarations and the International Scientific/AI Safety Report (Bengio chair); published frontier-developer safety frameworks; and reporting through mid-2026 on EU enforcement posture and US state-law activity. Implementation status as of 2026-06-16; downstream details (specific harmonized standards, individual enforcement actions, fourth-summit final format) remain in flux.
