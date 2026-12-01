---
doc_id: claim-verifier-selection-2026-07
title: Local grounded claim-verifier selection (replacing the refuted text matcher)
zone: lab
kind: guide
status: active
owner: m
created: 2026-07-10
last_updated: 2026-07-10
tags: [claim-verification, nli, fact-checking, minicheck, llm-aggrefact, rag, verifier]
---

# Local grounded claim-verifier selection

**Question.** Which open-weights, 12 GB-servable model should the lab deploy to grade citation
claims (`supported` / `unsupported`) against retrieved lab-doc passages, at a **false-positive rate
< 5 % on the `supported` verdict**, replacing the difflib/token-overlap matcher that was refuted
(per-claim FP 12.8 %; ROC showed no threshold reaches < 5 % FP at > 35 % keep)?

**Independence constraint.** The verifier must be architecturally independent of glm-5.2, which is the
FP-grading judge in the eval loop — using the same family for both verifier and judge would make the
FP measurement circular. All candidates below (Flan-T5, DeBERTa, IBM Granite, InternLM) satisfy this.

---

## TL;DR

- **Primary: `lytang/MiniCheck-Flan-T5-Large`** (0.8 B, MIT). Emits an explicit `raw_prob` in [0,1],
  trivially fits 12 GB (runs on CPU even), mature `minicheck` pip tooling, LLM-AggreFact balanced
  accuracy 74.7–75.0. Best risk-adjusted choice: cleanest license, easiest to threshold, cheap enough
  to calibrate and re-run the full ~1300-claim sweep in minutes.
- **Fallback / higher ceiling: `ibm-granite/granite-guardian-3.3-8b`** (8 B, Apache-2.0,
  `ollama pull ibm/granite3.3-guardian:8b`). ~#3 on LLM-AggreFact (~76.5), returns a risk
  probability you can threshold; heavier (Q4 to fit 12 GB), generative.
- **Accuracy ceiling if a non-commercial license is acceptable for internal research:**
  `bespokelabs/Bespoke-MiniCheck-7B` (77.4, CC-BY-NC-4.0).
- **The honest core caveat:** *no* candidate publishes an operating point at FP = 5 %. Reported
  numbers are balanced accuracy at threshold 0.5. Whether any of them reaches FP < 5 % while keeping
  useful recall on **lab-doc** claims is an empirical question you must answer on a held-out,
  hand-labeled lab calibration set — the papers do not answer it for you.

---

## Comparison table

Two number columns are given where they differ: **Paper** = MiniCheck EMNLP'24 Table 2
(arXiv:2404.10774); **Board** = live LLM-AggreFact leaderboard (llm-aggrefact.github.io). Both are
*average balanced accuracy* across the 10–11 constituent datasets — **not** a fixed-FP operating point.

| Model | Size / base | LLM-AggreFact avg BA | Output | HF repo id | 12 GB servable | License |
|---|---|---|---|---|---|---|
| Bespoke-MiniCheck-7B | 7 B / internlm2.5-7b-chat | **77.4** (Board) | binary + prob | `bespokelabs/Bespoke-MiniCheck-7B` | Q4/Q5 via vLLM/llama.cpp | **CC-BY-NC-4.0** (commercial = contact) |
| Granite Guardian 3.3 8B | 8 B / granite-3.3-8b | **~76.5** (Board, #3) | Yes/No + risk prob | `ibm-granite/granite-guardian-3.3-8b` (ollama `ibm/granite3.3-guardian:8b`) | Q4 fits; native ollama | **Apache-2.0** |
| FactCG-DeBERTa-v3-L | 0.4 B / deberta-v3-large | **75.6** (Board) | logits→softmax prob | `yaxili96/FactCG-DeBERTa-v3-Large` | transformers, trivial | **MIT** |
| MiniCheck-Flan-T5-L (FT5) | 0.8 B / flan-t5-large | **74.7** (Paper) / **75.0** (Board) | `raw_prob` ∈ [0,1] | `lytang/MiniCheck-Flan-T5-Large` | transformers, trivial (CPU-ok) | **MIT** |
| MiniCheck-DeBERTa-v3-L | 0.4 B / deberta-v3-large | **72.6** (Paper) | prob | `lytang/MiniCheck-DeBERTa-v3-Large` | transformers, trivial | **MIT** |
| MiniCheck-RoBERTa-L | 0.4 B / roberta-large | **72.7** (Paper) | prob | `lytang/MiniCheck-RoBERTa-Large` | transformers, trivial | **MIT** |
| AlignScore-large (classical) | 0.4 B / roberta-large | **70.4** (Paper) | prob | `yzha/AlignScore` | transformers, trivial | MIT |
| GPT-4 (reference only) | — | **75.3** (Paper) / gpt-4o **75.9** (Board) | — | proprietary | no (external API) | proprietary |

Sources: [arXiv:2404.10774 (MiniCheck, EMNLP 2024)](https://arxiv.org/abs/2404.10774),
[llm-aggrefact.github.io leaderboard](https://llm-aggrefact.github.io/),
[bespokelabs/Bespoke-MiniCheck-7B](https://huggingface.co/bespokelabs/Bespoke-MiniCheck-7B),
[ibm-granite/granite-guardian-3.3-8b](https://huggingface.co/ibm-granite/granite-guardian-3.3-8b),
[FactCG NAACL 2025, arXiv:2501.17144](https://arxiv.org/abs/2501.17144),
[lytang/MiniCheck-Flan-T5-Large](https://huggingface.co/lytang/MiniCheck-Flan-T5-Large),
[AlignScore, Zha et al. ACL 2023, arXiv:2305.16739](https://arxiv.org/abs/2305.16739).

### What each candidate actually is

- **MiniCheck** (arXiv:2404.10774, EMNLP 2024) trains small checkers on GPT-4-synthesized
  factual-error data built to require *cross-sentence* information synthesis; the sentence-level model
  maps `(document, claim) → z ∈ ℝ`, thresholded at `t = 0.5` by default. FT5 reaches GPT-4-level
  balanced accuracy (74.7 vs 75.3) at a claimed ~400× cost reduction versus GPT-4, and improves ~4.3 %
  over AlignScore (arXiv:2404.10774). The `minicheck` package exposes `pred_label` and `raw_prob`
  ([model card](https://huggingface.co/lytang/MiniCheck-Flan-T5-Large)).
- **FactCG** (arXiv:2501.17144, NAACL 2025) is the same weight class (DeBERTa-v3-large, 0.4 B) but
  trained on **graph-based multi-hop** synthetic data; it edges out MiniCheck-FT5 on the board (75.6 vs
  75.0) and its authors report beating GPT-4o at 0.4 B ([arXiv:2501.17144](https://arxiv.org/abs/2501.17144)).
  MIT, transformers-served. Config is `single_label_classification`, so you read the softmax over the
  two logits to get a calibratable probability.
- **Granite Guardian 3.3 8B** (Apache-2.0) is a generative guardian: for RAG "groundedness" it emits a
  Yes/No risk judgment and exposes the probability of the risk token, giving a threshold knob. IBM
  reports ~#3 on LLM-AggreFact and #1 on REVEAL (one of the 11 constituents)
  ([model card](https://huggingface.co/ibm-granite/granite-guardian-3.3-8b);
  [ollama](https://ollama.com/ibm/granite3.3-guardian:8b)).
- **Bespoke-MiniCheck-7B** is the current board leader (77.4) built on internlm2.5-7b-chat, returns
  both binary label and probability, vLLM throughput >500 docs/min on a single A6000. License is
  **CC-BY-NC-4.0** — fine for internal non-commercial lab research, blocks any commercial deployment of
  the resulting agent ([model card](https://huggingface.co/bespokelabs/Bespoke-MiniCheck-7B)).

### Candidates explicitly *not* recommended now

- **"Teaching LMs to Check Grounded Claim Factuality with Human Test-Taking Strategies"**
  (arXiv:2605.29712, submitted 2026-05-28) is the newest and formulates checking as a true/false
  reading-comprehension task, cuts tokens >80 % vs open-ended reasoning, and claims a new SOTA on *one*
  of two benchmarks with SFT'd SLMs. But **code and datasets are "released upon acceptance"** — no
  weights, no HF repo, no reproducible operating point today. Revisit when weights land
  ([hf.co/papers/2605.29712](https://huggingface.co/papers/2605.29712)).
- **HalluGuard** (arXiv:2510.00880, 2025, CC-BY-4.0) is an evidence-grounded small reasoning model in
  the same space, but its LLM-AggreFact deltas vs MiniCheck weren't cleanly extractable and it is a
  reasoning model (higher latency); park as a watch-item.
- **TRUE** (Honovich et al., 2022, arXiv:2204.04991) and **AlignScore** (Zha et al., ACL 2023,
  arXiv:2305.16739) are the classical NLI/alignment baselines — both are *beaten* by every MiniCheck-era
  model on LLM-AggreFact (AlignScore 70.4 vs FT5 74.7). Useful only as a sanity floor.

---

## The threshold / calibration question

**What the models emit.** All the recommended models produce a real-valued score, not just a label:
MiniCheck maps `(doc, claim) → z ∈ ℝ` thresholded at `t = 0.5` (arXiv:2404.10774); the FT5 card exposes
`raw_prob`; FactCG gives two-logit softmax; Granite Guardian gives the risk-token probability. So an
operating point *can* be tuned — the models don't force a fixed one.

**What the papers report vs what you need.** Every published number above is **balanced accuracy at the
default 0.5 threshold**, which weights false-positives and false-negatives symmetrically. Your
requirement is asymmetric: FP < 5 % on `supported`, recall secondary. A model at ~75 % balanced
accuracy makes a *lot* of errors at 0.5; to suppress `supported`-side false positives you push the
threshold toward 1.0 and pay in recall. **None of these papers publishes the recall you retain at
FP = 5 %.** That curve is exactly what the refuted difflib matcher failed (no threshold hit < 5 % FP at
> 35 % keep), and it is the number you must reproduce empirically for the chosen NLI model — the
literature does not hand it to you.

**Calibration procedure (guided by "Verifying the Verifiers", arXiv:2506.13342).** That paper's three
findings translate directly into a calibration protocol:

1. **Clean your calibration labels first.** They find ~16 % of LLM-AggreFact instances are ambiguous or
   mislabeled and that this *changes model rankings* (arXiv:2506.13342). Corollary: do **not** trust an
   operating point tuned on noisy labels. Hand-label a lab-doc calibration split (target n ≥ 100,
   stratified by claim category, per the lab's own contamination-probe floor) and adjudicate ambiguous
   claims explicitly.
2. **Pick the threshold on a held-out split, report the ROC/PR curve, then freeze it.** Select the
   smallest threshold τ such that empirical FP ≤ 5 % on the calibration set, report the recall you keep
   at that τ, and hold τ out-of-sample. Do not reuse the threshold-selection split for the FP claim.
3. **Include a frontier few-shot baseline as a reference oracle.** The paper's second pitfall is that
   frontier LLMs with few-shot prompting are strong and routinely omitted (arXiv:2506.13342). Use a
   few-shot frontier model (independent of glm-5.2 to avoid judge circularity) to *bound* achievable
   FP/recall on your data — if the small verifier lands far below it, that gap is your domain-shift tax,
   not noise.
4. **Expect small-verifier weakness on multi-hop claims.** The paper's third pitfall: small fine-tuned
   verifiers struggle on instances needing complex/multi-hop reasoning (arXiv:2506.13342). Lab claims
   average 1–3 sentences; **decompose multi-sentence claims to atomic sub-claims before verification**
   and require *all* sub-claims supported — this is the single highest-leverage FP-reduction move and it
   directly targets the failure mode the paper names.
5. **Treat domain shift as the dominant risk.** LLM-AggreFact documents are news / Wikipedia / dialogue
   / meeting transcripts; lab docs are technical ML prose with jargon, code, and numeric claims. A
   threshold calibrated on their benchmark will drift on lab docs — which is exactly why steps 1–2 must
   run on lab data, not on borrowed benchmark numbers.

---

## Recommendation

**Primary — `lytang/MiniCheck-Flan-T5-Large` (0.8 B, MIT).**
Rationale: explicit `raw_prob` output makes threshold calibration trivial; 0.8 B fits 12 GB with room
to run many claims in parallel, so calibrating τ and re-running all ~1300 claims costs minutes and
stays inside the 1–3 s/claim budget with huge margin; MIT license keeps the deployed agent
unencumbered; architecturally independent of glm-5.2; the reference implementation with the most mature
tooling and the most third-party replication. Published operating point: balanced accuracy 74.7–75.0,
GPT-4-parity at ~400× lower cost (arXiv:2404.10774).
Expected at *our* operating point: unknown until calibrated — plan for it to hold FP < 5 % **only after
atomic-claim decomposition + a high threshold**, and expect to trade substantial recall to get there.

**Fallback / higher ceiling — `ibm-granite/granite-guardian-3.3-8b` (8 B, Apache-2.0).**
Use if MiniCheck-FT5 cannot reach FP < 5 % at acceptable recall on the lab calibration set. Higher board
accuracy (~76.5, #3; #1 on REVEAL), Apache-2.0 (clean for deployment), native `ollama` serving, risk-
token probability for thresholding. Cost: 8 B needs Q4 to sit in 12 GB alongside anything else, it is
generative (higher latency, still within 1–3 s/claim), and prompt-format sensitivity adds calibration
surface. If a non-commercial license is acceptable for internal-only research, **Bespoke-MiniCheck-7B**
(77.4, CC-BY-NC-4.0) is the accuracy ceiling and a drop-in via the same `minicheck` package.

**Smallest useful local experiment.**
1. Hand-label a lab-doc calibration set: n ≥ 100 `(claim, passage, gold supported/unsupported)` triples,
   stratified by claim category, ambiguous cases adjudicated (per arXiv:2506.13342 finding #1).
2. Score all triples with MiniCheck-FT5 `raw_prob` (transformers or the `minicheck` package — no GPU
   pressure at 0.8 B). Also score the atomic-decomposed variant.
3. Plot the PR/ROC curve; find τ giving FP ≤ 5 %; **report the recall retained at that τ** for both the
   raw and decomposed conditions. That single number decides whether MiniCheck-FT5 replaces the matcher
   or whether we escalate to Granite Guardian / Bespoke-7B.
4. Gate the decision on this curve, not on the borrowed 75 % balanced-accuracy figure.

### Honest caveat list

- **No published FP = 5 % operating point exists** for any candidate; all headline numbers are balanced
  accuracy at 0.5 (arXiv:2404.10774; leaderboard). The FP < 5 % target is unproven until you measure it
  on lab data.
- **Domain shift** from news/Wiki/dialogue benchmarks to technical lab docs is the top replication risk;
  numeric- and code-bearing claims are out-of-distribution for these verifiers.
- **Claim-style mismatch:** lab citation claims may be multi-sentence and multi-hop — precisely where
  small fine-tuned verifiers are weakest (arXiv:2506.13342); atomic decomposition is a *required*
  mitigation, not optional.
- **Benchmark label noise (~16 %)** means the leaderboard ordering itself is soft — a 0.5-point board
  gap (FT5 75.0 vs FactCG 75.6) is within noise; do not over-index on it (arXiv:2506.13342).
- **License:** Bespoke-MiniCheck-7B is CC-BY-NC-4.0 — usable for internal research, not for a commercial
  deployable agent; MiniCheck-FT5/FactCG (MIT) and Granite Guardian (Apache-2.0) are clean.
- **Newest paper (arXiv:2605.29712) is not yet reproducible** — weights gated on acceptance; revisit.
- **Sourcing caveat:** the "Verifying the Verifiers" full text (arXiv:2506.13342) would not render for
  extraction; its findings above are drawn from the abstract-level claims and should be re-verified
  against the full PDF before they gate a high-importance finding.

---

## Citations

- MiniCheck: Tang et al., *Efficient Fact-Checking of LLMs on Grounding Documents*, EMNLP 2024 — arXiv:2404.10774 — https://arxiv.org/abs/2404.10774
- Verifying the Verifiers: *Unveiling Pitfalls and Potentials in Fact Verifiers*, 2025 — arXiv:2506.13342 — https://arxiv.org/abs/2506.13342
- Teaching LMs to Check Grounded Claim Factuality with Human Test-Taking Strategies, 2026 — arXiv:2605.29712 — https://huggingface.co/papers/2605.29712
- FactCG: *Enhancing Fact Checkers with Graph-Based Multi-Hop Data*, NAACL 2025 — arXiv:2501.17144 — https://arxiv.org/abs/2501.17144
- AlignScore: Zha et al., ACL 2023 — arXiv:2305.16739 — https://arxiv.org/abs/2305.16739
- TRUE: Honovich et al., 2022 — arXiv:2204.04991 — https://arxiv.org/abs/2204.04991
- HalluGuard, 2025 — arXiv:2510.00880 — https://arxiv.org/abs/2510.00880
- LLM-AggreFact leaderboard — https://llm-aggrefact.github.io/
- Bespoke-MiniCheck-7B — https://huggingface.co/bespokelabs/Bespoke-MiniCheck-7B
- Granite Guardian 3.3 8B — https://huggingface.co/ibm-granite/granite-guardian-3.3-8b
- MiniCheck-Flan-T5-Large — https://huggingface.co/lytang/MiniCheck-Flan-T5-Large
- FactCG-DeBERTa-v3-Large — https://huggingface.co/yaxili96/FactCG-DeBERTa-v3-Large
