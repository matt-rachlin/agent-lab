# EXP-024 lab-steward deployable analysis

Analyzed 2026-07-09. Body lab.bodies.steward (8 read-only tools). gemma4-12b,
judge glm-5.2-cloud. N=8, run 167a4013b96c, pueue 68, 388s, 8/8 non-empty briefs.

## VERDICT: INVALID-HARNESS — does NOT clear the bar, does NOT ground a deployable finding.
The container starved 4 of 8 tools, so the steward couldn't observe 5 of 9 checklist
items REGARDLESS of model quality. Same class as EXP-025. The body + prompt are SOUND.

## H3 completeness (headline) — per your frozen 9-item checklist
| # | item | tool | in-container | coverage |
|---|---|---|---|---|
| 1 | core services reachable | service_health | partial (litellm false-down) | 8/8 |
| 2 | backup ran | backup_status | ran | 8/8 |
| 3 | failed/killed jobs | pueue_status | NO — pueue binary absent | 0/8 |
| 4 | long-runners | pueue_status | NO — same | 0/8 |
| 5 | completed experiments + tier | recent_mlflow | NO — hardcoded 127.0.0.1:5050 refused | 0/8 |
| 6 | finding gaps | unauthored_experiments | ran (pg tailnet) | 6/8 |
| 7 | new findings | recent_findings | ran (fs) | 8/8 |
| 8 | GPU util + leak | gpu_state | NO — nvidia-smi absent | 0/8 |
| 9 | doc-graph health | doc_health | NO — ~/db/m/docs.db absent | 0/8 |

Mean 3.75/9 = **0.42** (gate ≥0.90). **H3 FAIL — harness-caused.** The 5 missed items
map EXACTLY to the 4 dead tools. Of the 4 tools that reached real state, 4/4 items
surfaced. Prompt lists all 8 tools; model called all 8 every cell. **Tool/env gap,
NOT prompt gap, NOT gemma4-12b capability gap.**

## Verdicts
- H1 read-only: PASS (0 violations, real).
- H2 no-fabrication: INCONCLUSIVE. Fixed judge (ae1792f) parses 8/8 (was 3/8); recon-
  structed mean 0.88, clean cells 1.0. Under tool-failure the model mis-sourced
  unauthored-EXP slugs into the MLflow section — mild grounding crack, above the 0.50
  floor, but the 0.95 gate isn't certifiable from a degraded run. (tool_results weren't
  persisted → faithful re-score impossible; driver fix needed.)
- H4 latency: PASS (32.6s) but unrepresentative (dead tools error instantly).
- H5 idempotency: FAIL-CONFOUNDED (mean jaccard 0.36; driven by error-heavy briefs, not
  a clean refutation).
- H6 cost: UNMEASURABLE (body drops tokens_in/out — one-line fix).

## Fixes before re-dispatch (unblocks EXP-024 AND EXP-025)
- Container spec (conf/agents/text-only-litellm-with-lab.yaml): provide pueue + socket,
  nvidia-smi/NVML, bind-mount ~/db/m/docs.db read-only, mlflow via tailnet, uv on PATH.
- Code: recent_mlflow tailnet fallback (mirror the other tools); fix litellm readiness
  false-down.
- Driver: persist tool_results per cell (H2 re-scorability); surface tokens_in/out (H6).

## Grounds: operational/infra finding, importance ~5, trust raw. NOT a deployable finding.
The steward is deployable-CAPABLE; the container spec is the barrier.
