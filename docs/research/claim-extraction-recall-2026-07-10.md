---
doc_id: claim-extraction-recall-2026-07
title: "Raising claim-extraction recall to >=0.80 for the research-assistant body"
zone: lab
kind: guide
status: active
owner: m
created: '2026-07-10'
last_updated: '2026-07-10'
last_verified: '2026-07-10'
tags: [lab, research, claim-extraction, decompose-then-verify, factuality, recall]
---

# Raising claim-extraction recall to >=0.80 (research-assistant body)

## TL;DR

The current extractor (whole-answer, single prompted pass, temp 0) is
a precision-tuned, verifiability-filtered single-pass extractor — the
exact configuration the literature shows produces low coverage recall
(~0.55; VeriScore measures 56.1% element recall under the same design,
Claimify Table 2, arXiv:2502.10855). Four levers, by effect size:
(1) sentence-by-sentence processing with a sliding context window,
(2) separating recall-oriented extraction from the verifiability/
typing filter (the 56->87-92 jump between VeriScore and DnD/SAFE),
(3) multi-sample union, (4) a fine-tuned extractor (VeriFastScore
reaches extraction P 0.83 / R 0.86 with a Llama-3.1-8B FT,
arXiv:2505.16973). Metric caveat RESOLVED for this lab: our H5
matcher is already semantic (LLM-judge "same fact, ignore wording"),
so 0.55 is a real coverage gap, not the exact-match artifact
VeriFastScore warns about (23.7% vs 71.6%).

## Evidence per lever

1. **Sentence-wise + window** — FActScore (arXiv:2305.14251) and
   VeriScore (arXiv:2406.19276) both decompose per-sentence;
   VeriScore's window: up to 3 preceding sentences + focus + 1
   following, question prepended in QA settings. MedScore
   (arXiv:2505.18452) appends full-response context per sentence and
   extracts ~3.5x more valid claims than VeriScore (13.62 vs 3.87 per
   response).
2. **Defer the type/verifiability gate** — Claimify (arXiv:2502.10855,
   ACL 2025) element-level recall of verifiable content: DnD 92.2,
   SAFE 87.4, Claimify 87.6 vs VeriScore 56.1 — the difference is the
   early verifiability filter. Our five-way type schema acts as such a
   filter; typing must move to stage 2 (mis-typing then costs
   precision, never recall).
3. **Decontextualize minimally** — Molecular Facts (arXiv:2406.20079):
   claims must stand alone with the LEAST added context; MedScore's
   rules: resolve pronouns from the window, imperatives -> declaratives,
   PRESERVE conditional modifiers. Claimify's bracket notation marks
   inferred-from-question content.
4. **Multi-sample union** — temp 0.4-0.7, N=3-5 samples, dedup;
   temp-0 gives one deterministic trajectory with no diversity to
   union over. Claimify's staged ablation (Table 4) shows multi-pass
   beats single-prompt on coverage.
5. **Fine-tuned extractor** (later, if prompting plateaus < 0.80):
   VeriFastScore weights: hf.co/rishanthrajendhran/VeriFastScore —
   right recall ceiling (0.86) but WRONG output space for our typed
   routing (emits fact:Supported/Unsupported, not typed claims);
   reference prior art only. Dynamic decomposition (arXiv:2503.15354)
   needs RL infra — skip; use its granularity-per-verifier insight as
   a profiling diagnostic.

## Recommended design (two-stage extraction)

Stage 1 (recall): sentence-split the draft; per focus sentence build
question + up-to-3-preceding + focus + 1-following window; prompt:
"extract every checkable statement as a short standalone declarative
claim; decontextualize minimally; imperatives->declaratives; preserve
conditionals; DO NOT filter by verifiability or type." Optionally
multi-sample union (N=3, temp 0.5, dedup).
Stage 2 (precision): classify each stage-1 claim into
{citation, arithmetic, algebraic, ..., prose} + payload synthesis —
the existing v2 decision rules — dropping nothing at stage 1.

Measure recall exactly as now (semantic LLM-judge coverage vs
annotated claims — matches Claimify §5.1's finding that LLM entailment
judging beats off-the-shelf NLI for this), keeping precision and the
verifier-FP contract as guardrails.

## Sources

- FActScore — arXiv:2305.14251
- VeriScore — arXiv:2406.19276 (EMNLP-Findings 2024)
- VeriFastScore — arXiv:2505.16973; weights hf.co/rishanthrajendhran/VeriFastScore
- Optimizing Decomposition for Optimal Claim Verification — arXiv:2503.15354
- MedScore — arXiv:2505.18452
- Molecular Facts (Gunjal & Durrett) — arXiv:2406.20079 (EMNLP-Findings 2024)
- Claimify (Metropolitansky & Larson) — arXiv:2502.10855 (ACL 2025)
- FinGround — arXiv:2604.23588
