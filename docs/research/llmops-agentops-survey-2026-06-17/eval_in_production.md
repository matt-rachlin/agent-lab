---
doc_id: llmops-agentops-survey-2026-06-17-eval-in-production
title: 'Continuous Evaluation in Production: Online Eval, Shadow Eval, and Drift Detection (2024-2026)'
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

# Continuous Evaluation in Production: Online Eval, Shadow Eval, and Drift Detection (2024-2026)

## The Shift From Pre-Deployment Benchmarks to Continuous Eval

Between 2024 and 2026, production LLM evaluation moved decisively from one-shot pre-deployment benchmarks to continuous, in-production measurement. The driving recognition: model behavior drifts not because weights change (they typically don't post-deployment), but because the input distribution, retrieval corpus, tool surfaces, and downstream user behavior all change continuously. A system that scored 0.92 on a golden set in March can ship a quietly broken experience in September with no model update at all.

The mature stack now treats evaluation as a streaming system, not a batch job. Four primitives dominate: online eval, shadow eval, LLM-as-judge in production, and drift detection over both inputs and response-quality signals. Golden datasets remain the anchor but are reframed as one stratum in a larger evidence pyramid.

## Online Evaluation

Online eval scores live production traffic — either every request or a sampled fraction — and emits metrics in near-real-time. The 2024-2025 wave of platforms (Arize Phoenix, Langfuse, Braintrust, LangSmith, Comet Opik, Confident AI's DeepEval observability mode, Weights & Biases Weave) converged on a similar pattern: a tracing layer captures the request/response/intermediate spans, an async worker pulls sampled traces, runs judge prompts or programmatic scorers against them, and writes results back as span attributes that feed dashboards and alerts.

The architectural lessons hardened by 2026:

- **Sampling is mandatory.** Judging 100% of traffic with a frontier model is cost-prohibitive at any real scale. Stratified sampling (by user segment, latency bucket, tool path, retrieval source) beats uniform random because the interesting failures cluster.
- **Async-only.** Online eval must never sit on the user's critical path. The judge runs after the response is delivered; if it fails, the user never knows.
- **Score-then-route, not route-then-score** for safety-critical paths is the exception — guardrails (Llama Guard 3/4, NeMo Guardrails, OpenAI's moderation, Anthropic's prompt classifier patterns) run synchronously, but they are classifiers, not full evals.
- **Cohort metrics, not request metrics.** A single low-scored response is noise; a 3-sigma shift in the rolling distribution over a cohort is signal. Aggregation windows of 15 min / 1 hr / 24 hr are typical.

The 2025 Arize/Phoenix and Braintrust docs both crystallized a useful taxonomy: *task-level* metrics (faithfulness, answer relevance, instruction-following) vs *system-level* metrics (latency-quality Pareto, retrieval precision@k, tool-call success rate). Online eval ideally covers both strata.

## Shadow Evaluation

Shadow eval — sometimes called dark-launch eval or A/A/B eval — runs a candidate model, prompt, or pipeline on production traffic in parallel with the live system, **without serving its output to users**. The candidate's responses are scored, logged, and compared against the live system's responses on the same inputs. This is the single highest-leverage technique to land in mainstream use over 2024-2025.

Why it works: it eliminates the dataset-curation bottleneck. Instead of asking "does the new prompt do better on our 500 golden examples?", you ask "does the new prompt do better on the actual queries users sent in the last 24 hours?" The distribution matches deployment by construction.

The typical implementation:

1. Mirror a sampled fraction (often 1-10%) of production requests to a shadow endpoint.
2. The shadow system runs the candidate pipeline end-to-end. Outputs are not returned to the user.
3. A judge — usually an LLM, sometimes a programmatic scorer, sometimes pairwise human review on a subsample — compares the live vs shadow response.
4. Aggregate win-rate, tie-rate, and loss-rate by cohort. Promote when win-rate clears a pre-registered threshold with a statistically meaningful CI.

The 2025 best-practice version pairs shadow eval with **paired bootstrap CIs** rather than naive win/loss percentages, because the per-request scores are correlated (same input, different system) and naive z-tests overstate significance. The same statistical hygiene the lab applies to ADR-004 sweeps applies here.

Shadow eval has become the standard pre-deployment gate for prompt changes, RAG re-indexes, model upgrades, and retrieval-config changes. The cost: you pay 2× inference on the shadowed fraction. The payoff: deploy decisions stop being based on stale golden sets.

## LLM-as-Judge in Production

The judge pattern — using a (usually stronger) LLM to score outputs — moved from a research curiosity in 2023 to a production primitive in 2024 to a hardened, instrumented capability in 2025-2026. The key 2024-2026 advances:

- **G-Eval and rubric-decomposed judges.** Rather than asking a single "is this good 1-5?" prompt, decompose the rubric into independent dimensions (faithfulness, completeness, conciseness, tone), score each, and aggregate. This reduces variance and makes failures interpretable.
- **Pairwise > pointwise.** The 2024 MT-Bench and Chatbot Arena work generalized: judges are better at "A vs B" than "absolute 1-10". Most production deployments now use pairwise where possible.
- **Position-bias mitigation.** Judges prefer the first option. The fix — score (A,B) and (B,A) and average, or randomize — is now table stakes.
- **Judge-of-judges calibration.** The 2025 mature pattern: periodically sample N=100-400 production judgments, have humans re-judge, compute the judge's agreement with human ground truth (Cohen's kappa or Krippendorff's alpha), and re-calibrate the prompt or switch judge models when agreement degrades. Confident AI, Patronus AI, and Braintrust all shipped tooling for this calibration loop in 2024-2025.
- **Specialized judge models.** Prometheus 2 (2024), Patronus's Lynx (hallucination detection), and various fine-tuned RoBERTa/DeBERTa scorers (RAGAS faithfulness, BERTScore variants) are used where they match or beat frontier-model judges at 1-2 orders of magnitude lower cost. The 2026 architecture often runs a cheap classifier on 100% of traffic and escalates uncertain cases to an LLM judge.

The known failure modes — judges favoring verbose outputs, judges favoring their own family's outputs, judges blind to subtle factual errors — are now widely documented. The lab's own pre-registration discipline applies here: a judge prompt is a measurement instrument; if you change it, your historical comparisons break.

## Golden Dataset Evaluation

Golden sets — curated, labeled, version-controlled eval datasets — have not gone away; they have been demoted from "the eval" to "the regression suite." Their 2026 role:

- **Regression guard.** Run on every prompt change, model upgrade, or RAG re-index. A drop here is a hard block on deployment.
- **Stratified by failure mode.** The 2024-2025 pattern is to grow the golden set by **mining production failures** — low-judge-scored responses, user thumbs-down, support tickets — and adding stratified examples per failure category. This makes the set adversarial to your specific deployment rather than generic.
- **Held-out vs training.** Sets used to tune prompts must be separated from sets used to gate deployment. The lab's contamination probe (n≥100 paired orig/perturbed, raised from PaCoST's n≥50) reflects the same concern.
- **Versioned with the system.** A golden set is a measurement instrument; reproducible comparisons require the set version to be pinned alongside the model and prompt version.

The 2025 platforms (Braintrust, Langfuse, LangSmith) all converged on first-class dataset versioning with diff views — you can see exactly which examples changed between v17 and v18 of your golden set, and re-run historical evals against the new set to detect retrospective drift.

## Drift Detection on Response Quality

Drift detection is the connective tissue. Three layers:

**Input drift.** Are the requests we're seeing today statistically similar to the requests we trained/tuned on? Embedding-based drift detectors (KS test on PCA'd embeddings, MMD, embedding-space density estimation via methods like the 2024 Evidently AI and NannyML implementations) are now standard. Categorical drift on intent classifications (using a cheap intent classifier on requests) is often more interpretable than embedding drift.

**Output drift.** Are the responses statistically similar? Length distribution, refusal rate, tool-call frequency, retrieval-source distribution, language/tone classifier outputs, toxicity classifier rate. These cheap features detect a surprising fraction of real regressions — a 10-percentage-point jump in refusal rate after a prompt change almost always means something broke.

**Quality drift.** Has the judge score distribution shifted? This is the highest-signal but most expensive layer. The 2025 practice: track rolling median + IQR of judge scores per cohort, and alert on shifts that exceed the cohort's historical variance. Pair with **concept drift** detection — when ground truth labels are available (delayed user feedback, downstream conversion, support-ticket reopen rates), monitor model performance against those labels over time.

The 2024 NannyML work on **performance estimation without ground truth** — CBPE (Confidence-Based Performance Estimation) and DLE (Direct Loss Estimation) — extended this to LLM settings via uncertainty proxies (entropy of token distributions, judge-score variance across multiple judge runs, ensemble disagreement).

Alerting follows the standard SRE pattern: alert on cohort-level metrics with sufficient sample size, page on multi-window violations, suppress on known-bad cohorts under investigation.

## The Synthesized Stack, Circa 2026

A representative production stack pulls these together:

1. **Tracing** captures every request, response, intermediate span, retrieval, and tool call (OpenTelemetry + GenAI semantic conventions, finalized 2024-2025).
2. **Guardrails** run synchronously on safety-critical paths (Llama Guard, NeMo, Prompt-Guard).
3. **Cheap classifiers** run on 100% of traffic for output features (refusal, language, toxicity, intent).
4. **LLM judges** run asynchronously on a stratified sample (1-10%), decomposed by rubric dimension, with pairwise comparisons when comparing variants.
5. **Shadow eval** runs candidate changes on 1-10% of live traffic before promotion, gated by paired bootstrap CIs.
6. **Golden-set regression** runs in CI on every change, with the set version pinned and grown from mined production failures.
7. **Drift detectors** run on inputs (embedding + intent), outputs (length, refusal, tool-call), and judge scores (median + IQR shifts).
8. **Judge calibration** runs weekly or monthly: human re-judge a sample, compute agreement, re-tune prompts or rotate judge models when agreement degrades.
9. **Delayed-feedback loop** wires user signals (thumbs, conversion, ticket reopen) back to per-trace ground truth labels for true performance tracking.

The throughline: continuous eval treats the production system as a measurement instrument as much as a service. Every layer above is instrumentation that, when reliable, lets you ship faster — because the gate becomes "did the metric move?" rather than "did we manually re-check 500 golden examples?". When the instrumentation is unreliable, you ship blind. The 2024-2026 investment has overwhelmingly been in making the instrumentation trustworthy: calibrated judges, statistically-sound shadow comparisons, drift detectors with controlled false-positive rates, and golden sets that reflect real-world failure modes rather than the prompts the team happened to think of first.
