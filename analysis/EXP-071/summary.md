# EXP-071-BFCL (Arm A) analysis

Analyzed: 2026-07-11 00:15 EDT, immediately after pueue 160 completed (2026-07-11 00:11:23).
Pre-reg: `docs/exp/EXP-071-nemotron-toolcall-battery.md` (commit 4247d2f).
Sweep config: `conf/sweep/exp-071-nemotron-toolcall-battery.yaml` (slug `EXP-071-BFCL`).
Convention: pass@1 = mean over task×seed cells, 95% bootstrap CI, 10,000 resamples (per pre-reg;
rng seed 71); pass^8 = fraction of tasks passing all 8 seeds; paired deltas paired by (task, seed).
PRIMARY scoring counts the 12 transport-error cells as FAIL (the 500s are a lane property);
sensitivity excluding them is reported where it matters.

## Headline (per hypothesis)

| H | Gate | Result | Verdict |
|---|---|---|---|
| H1 | best-Nemotron >= 0.85 overall AND paired delta vs qwen3-14b-q4 CI-upper >= 0; refuted iff CI entirely < -0.05 | best = `nemotron-nano-9b-v2-ollama` 0.870 [0.846, 0.893] (floor met); paired delta **-0.070 [-0.099, -0.043]** (CI-upper < 0, but not entirely < -0.05) | **DID NOT PASS — formally INCONCLUSIVE** by the pre-registered trichotomy. Practically: qwen3-14b-q4 is reliably better by 7.0 pp (CI excludes 0); the miss of "refuted" is by 0.7 pp of CI-upper. |
| H2 | ollama-lane pooled parallel cats pass@1 >= 0.60 with CI-lo >= 0.40 AND lane delta vs llama-server >= +0.30 with CI-lo > 0 | pooled **0.8175 [0.7775, 0.855]** (0.843 excl. the 12 error cells); lane delta **+0.8175 [+0.78, +0.855]** (llama-server = 0.000 on both parallel cats at N=8) | **PASS** |
| H3 | exploratory Q6-lane latency vs qwen3-14b-q4 | **NOT EVALUABLE** — subject lane `nemotron-nano-9b-v2-q6-ollama` dropped at smoke (runner crash on any tools-schema request, both substrates) | n/a (exploratory context below) |
| H4 | Arm B (pbs-agent-hard-v0.1) | **PENDING** — Arm B staged on this readout. Per the pre-authorized staging rule, the Arm B 9B slot should be `nemotron-nano-9b-v2-ollama` (Q6 dropped; Q4-Ollama is best-by-Arm-A) | pending dispatch |

## Per-arm (overall)

| Model | N cells | Err | pass@1 | 95% CI | pass^8 | median lat (ms) | Cost (USD) |
|---|---|---|---|---|---|---|---|
| qwen3-14b-q4 (anchor) | 800 | 0 | **0.940** | [0.924, 0.956] | 0.940 | 6497 | 0 (local) |
| gemma4-12b (anchor) | 800 | 0 | 0.915 | [0.895, 0.934] | 0.910 | 9849 | 0 (local) |
| nemotron-nano-9b-v2-ollama | 800 | 12 | 0.870 | [0.846, 0.893] | 0.860 | 5083 | 0 (local) |
| nemotron-3-nano-4b-official | 800 | 0 | 0.711 | [0.680, 0.741] | 0.710 | 1422 | 0 (pod 756 / local 44) |
| nemotron-nano-9b-v2 (llama-server) | 800 | 0 | 0.489 | [0.454, 0.523] | 0.485¹ | 8976 | 0 (local) |

¹ pass^8 over 99 tasks — `multiple_61` excluded for this model (seed-8 cell `done` but no
`eval_results` row; the single missing eval of the sweep).

## Per-category pass@1 (pass^8 in parens)

| Model | simple | multiple | parallel | parallel_multiple |
|---|---|---|---|---|
| qwen3-14b-q4 | 0.920 (0.92) | 1.000 (1.00) | 0.880 (0.88) | 0.960 (0.96) |
| gemma4-12b | 0.940 (0.92) | 0.960 (0.96) | 0.840 (0.84) | 0.920 (0.92) |
| nemotron-nano-9b-v2-ollama | 0.960 (0.96) | 0.885 (0.88) | 0.835 (0.80) | 0.800 (0.80) |
| nemotron-3-nano-4b-official | 0.925 (0.92) | 1.000 (1.00) | 0.440 (0.44) | 0.480 (0.48) |
| nemotron-nano-9b-v2 (llama-server) | 0.960 (0.96) | 1.000 (1.00) | 0.000 (0.00) | 0.000 (0.00) |

The prior single-seed signals replicate at N=8: llama-server parallel ceiling 0.000 exactly
(AB-NEMOTRON-NANO2-BFCL-001), Ollama-lane parallel ~0.8 (SANITY-NEMOTRON-OLLAMA 0.778/0.900).

## Pairwise paired deltas (overall, A - B, paired by task×seed)

| A - B | Mean delta | 95% CI | Excludes 0? |
|---|---|---|---|
| nemotron-nano-9b-v2-ollama - qwen3-14b-q4 | -0.070 | [-0.099, -0.043] | yes (qwen better) |
| gemma4-12b - qwen3-14b-q4 | -0.025 | [-0.048, -0.003] | yes (qwen better) |
| gemma4-12b - nemotron-nano-9b-v2-ollama | +0.045 | [+0.023, +0.068] | yes |
| nemotron-nano-9b-v2-ollama - nemotron-nano-9b-v2 (lane pair) | +0.381 | [+0.342, +0.419] | yes |
| nemotron-3-nano-4b-official - qwen3-14b-q4 | -0.229 | [-0.261, -0.196] | yes |
| nemotron-3-nano-4b-official - nemotron-nano-9b-v2-ollama | -0.159 | [-0.194, -0.124] | yes |
| gemma4-12b - nemotron-3-nano-4b-official | +0.204 | [+0.173, +0.236] | yes |
| gemma4-12b - nemotron-nano-9b-v2 | +0.426 | [+0.388, +0.463] | yes |
| nemotron-nano-9b-v2 - nemotron-nano-9b-v2-ollama | -0.381 | [-0.419, -0.342] | yes |
| nemotron-nano-9b-v2 - qwen3-14b-q4 | -0.451 | [-0.486, -0.414] | yes |

## H2 lane comparison per category (same model, two serving lanes)

| Category | Ollama lane | llama-server lane |
|---|---|---|
| simple | 0.960 | 0.960 |
| multiple | 0.885 | **1.000** |
| parallel | 0.835 | 0.000 |
| parallel_multiple | 0.800 | 0.000 |

The Ollama renderer fixes parallel calls but **costs 11.5 pp on `multiple`** (0.885 vs 1.000)
— the lane fix is not free; see Surprises.

## Exploratory latency (H3 context — Q6 subject absent)

| Model | coverage | median lat (ms) | median ms/tok-out | median tok-out |
|---|---|---|---|---|
| nemotron-3-nano-4b-official | 1.000 | 1422 | 7.4 | 177 |
| nemotron-nano-9b-v2-ollama | 0.985 | 5083 | 11.9 | 362 |
| qwen3-14b-q4 | 1.000 | 6497 | 64.3 | 62 |
| nemotron-nano-9b-v2 | 1.000 | 8976 | 28.2 | 320 |
| gemma4-12b | 1.000 | 9849 | 35.7 | 207 |

(qwen's high ms/tok is short-output arithmetic under think:false, not slowness. No gate here.)

## Surprises / things to flag

1. **12 deterministic-ish 500s on the H2 subject lane, confined to 2 parallel tasks**:
   `parallel_multiple_26` 500s on all 8 seeds, `parallel_167` on seeds 5-8 — all
   `nemotron-nano-9b-v2-ollama`, all "500 Internal Server Error" from the serving path.
   Same family as the Q6 "unexpected EOF on tools schema" smoke kill: the Ollama-lane
   renderer crashes on specific schemas. Counted as fails in the primary numbers
   (pooled parallel 0.8175; 0.843 excluding them — H2 passes either way).
2. **The Ollama renderer regresses `multiple`** (0.885 vs the llama-server lane's 1.000,
   same weights). Lane choice trades categories; a deployment pin should note this.
3. **Both anchors beat every Nemotron**, and gemma4-12b is itself reliably below
   qwen3-14b-q4 in-sweep (-0.025 [-0.048, -0.003]).
4. **First-ever BFCL number for nemotron-3-nano-4b-official: 0.711** — perfect 1.000 on
   `multiple` (200/200) yet 0.44/0.48 on parallel cats, and `simple` (0.925) < `multiple`.
5. **pass^8 ~= pass@1 for every model** — greedy-1024 at temp 0 is near-deterministic across
   seeds, so the seed dimension added robustness-to-nothing here; per-task determinism was
   effectively total. (Consistency check, not a flaw — ADR-004 N=8 satisfied.)
6. **Scoreboard mirror wrote tier fails** (`tier-0-measured: fail`, `tier-1-deployable: fail`)
   and the pueue task exited `Failed: 1` despite a complete 4000-cell matrix — the F-032
   operational-gap pattern; cell-level data is authoritative here.
7. **`pre_registered` flag is false on all 4000 rows** despite the committed pre-reg —
   bookkeeping mismatch worth a followup (register row vs sweep-runner flag plumbing).
8. **Contamination probe NOT yet run** — pre-reg requires n=100 paired orig/perturbed on the
   headline Nemotron lanes before the finding is drafted. The declared probe list
   (Q6 + 4B-official) needs an amendment since Q6 dropped: probe
   `nemotron-nano-9b-v2-ollama` + `nemotron-3-nano-4b-official`.

## Provenance

- Two pueue tasks: **143** (killed at 15:38 EDT 2026-07-10 for the RunPod loss, 1732 cells
  persisted) + **160** (per-cell resume, 2268 cells, Done 00:11 EDT 2026-07-11). ExpRun
  incremental persistence worked as designed; no image-hash drift
  (`cc1c365e19cb…` stable).
- **Substrate split (4B-official only)**: 756 cells served by the RunPod 4090 (ollama pinned
  0.30.7, same weights digest; litellm repoint commit 91687c6), 44 cells after teardown on
  the local 3080 Ti (restore commit f231cbc; local ollama also 0.30.7 — no version split).
  Matched-task check: 43/44 local cells agree exactly with the pod-era greedy outcome for the
  same task (single disagreement: `simple_267` seed 8, local pass vs pod 0/7) — GPU-substrate
  effect ~ negligible; the naive era split (0.72 vs 0.52) is pure task-mix bias in the resume
  set. All other 4 lanes ran locally end-to-end (the config comment's "Q4-lane+qwen3-14b →
  pod GPU1" repoint was never exercised: both lanes' cells all ran post-teardown).
- **Drop ledger** (pre-authorized smoke-gate re-scope, 2026-07-10, recorded in the sweep YAML +
  EXP-071 doc): `nemotron-nano-9b-v2-q6-ollama` (runner crash "unexpected EOF" on any tools
  request, both substrates), `deepseek-r1-7b` (0/4 parse, pre-authorized),
  `qwen3-4b-ft-toolcall-q4-latest` (3/4 parse < 80% floor, deterministic fail on simple_395 —
  regression vs FT-EVAL-BFCL-001-N8, owed its own followup). 8 → 5 models; 4000 cells.
- Cell records: 4000 (800 × 5, all 8 seeds complete); 12 error cells (above); 1 missing
  eval row (`nemotron-nano-9b-v2` / `multiple_61` / seed 8).
- Trust: 3987 `validity_passed`, 13 `raw` (the 12 transport errors + the missing-eval cell).
  Verification battery (spot re-run >=3 cells/model) still owed before `verified` / citable.
- MLflow: experiment **134** (`EXP-071-BFCL`, http://localhost:5050/#/experiments/134),
  per-cell run ids in `analysis/EXP-071/per-cell.csv` (`mlflow_run_id` column).
- Evaluator: `bfcl_ast_match` v1.0 (deterministic AST equality; no LLM judge anywhere).
- Repo state during sweep: git_sha 4848ab6 (dirty tree flagged in manifests).
- Analysis inputs/outputs: `analysis/EXP-071/{summary.md, per-cell.csv, analysis.json}`;
  cells pulled via experiment_runs JOIN experiments/models/tasks/eval_results/evaluators
  from db `lab`. Bootstrap: 10,000 resamples, percentile CI, rng seed 71.

## Verdict → outcome mapping (per pre-reg)

H1 did not pass → "incumbents hold": no Nemotron enters the scoreboard candidate slot from
Arm A. This EXP still delivers (a) the first N=8 per-category Nemotron numbers incl. the
first-ever 4B-official BFCL score, and (b) a clean H2 PASS — the Ollama-lane parallel fix is
real at N=8 (0.000 → 0.8175), with the `multiple`-regression caveat for the litellm-config
lane comment. Pre-reg maps this to finding importance 5-6. Arm B (H4) may still earn the
9B-v2-ollama a harness-side slot; contamination probe owed before any finding is drafted.
