# EXP-020 / RAG-HELD-OUT-001 analysis

Analyzed 2026-07-08. 1344/1344 cells (12 held-out tasks × 7 models × with/without-kb
× N=8), 0 errors. Verdict: **PARTIAL (H1-pending)** — H1's alpha matrix not computable
on the agent path (2026-07-08 amendment). Pass read from agent_logs end_state (binary,
pass@1 = mean); eval_results empty + cost_usd NULL (F-032 operational gaps).

## Hypothesis verdicts
- **H1** — PENDING (alpha matrix not computable on agent path).
- **H2** — FAIL as-gated: held-out with-kb 0.619 [0.575,0.663] vs v0.1 0.760 = −14.1pp
  (>10pp gate). BUT mis-specified for this all-stock cohort: the drop lives ENTIRELY in
  never-fine-tuned cloud gpt-oss regressing on harder held-out topics (gpt-oss-120b
  −0.708, gpt-oss-20b −0.417); locals all IMPROVED (qwen3-14b +0.117, llama3.1 +0.240).
  Not contamination.
- **H3** — MIXED. Dependence reading (F-006 §3 headline) CONFIRMED & sharper:
  delta_local−delta_cloud = +0.649 (F-006 was +0.483). Invocation-rate reading REFUTED
  (cloud calls kb_query more: 2.90 vs 1.71 calls/cell).
- **Contamination KILL** — did NOT / cannot fire: qwen3-4b-ft-toolcall was never run on
  pbs-agent-rag-v0.1, so the >30pp within-model delta is uncomputable. Surrogate is
  contamination-NEGATIVE: ft held-out with-kb 0.781 (2nd-highest of 7, above cohort mean),
  without-kb 0.000 (full kb_query dependence) — genuine retrieval, not slug memorization.

## F-006 disposition
- Core local-first claim (locals depend on kb_query): RE-CONFIRMED on disjoint held-out
  slugs, stronger. Rules out audit-A4 slug-memorization for the dependence finding.
- Cohort absolute with-kb effect-size corrected 0.760 → 0.619 (cloud regression only).
- NOT contamination-flagged. "Hybrid beats endpoints" (EXP-003a recall@5) untouched (H1-pending).

## Load-bearing anomalies
1. Cloud gpt-oss collapse + kb_query-HURTS-cloud inversion (all 3 cloud models score
   higher WITHOUT kb_query on held-out; CI excludes 0) — sole H2-fail driver.
2. trajectory_judge NON-DISCRIMINATING (F-035): pass=1.0 on 669/671 cells (mean 0.997)
   vs true end_state 0.614 = 38.9% disagreement, r=−0.043. Any judge headline = Illusion
   of Progress; end_state is the only trustworthy signal.
3. cost_usd NULL all cells; eval_results empty (scoreboard mirror unreliable).

## Recommended follow-ups (NOT a single aggregate finding — H1-pending)
(a) Amend F-006: re-confirm local-kb_query-dependence on held-out + corrected cohort effect-size.
(b) New pre-registered probe: the cloud-kb_query-hurts inversion + the non-discriminating
    trajectory_judge — before any RAG deployability claim.

## Artifacts
per-cell.csv (1344 rows). Pre-reg docs/exp/EXP-020-rag-held-out.md (Results appended).
db lab experiment_id 135, pueue 49. Baseline F-006. Config conf/sweep/rag-held-out-v0.1.yaml.
