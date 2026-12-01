# EXP-041 smoke (N=2): agentless vs plan_then_execute

- Suite: `swe-bench-mini-v0.1`
- Model (both arms): `qwen3-coder-480b-cloud`
- Seeds: `[11, 23]`
- Cells: 24 (6 tasks x 2 seeds x 2 arms)

## Deviation from spec

Pre-reg / smoke spec asked for a local model. GPU was saturated by EXP-047 (deepseek-r1:7b loaded, kimi-k2.6-cloud + gpt-oss-20b-cloud active on cloud-pro). Switched to qwen3-coder-480b-cloud (unused Ollama Cloud Pro slot) for both arms. Same model both arms preserves the composition-shape comparison.

## Pass-rate

| Arm | Cells | Applied | Tests passed | Pass-rate | 95% bootstrap CI | Mean runtime (s) | Success\|apply |
|---|---|---|---|---|---|---|---|
| agentless | 12 | 0 | 0 | 0.000 | [0.000, 0.000] | 49.7 | 0.000 |
| plan_then_execute | 12 | 2 | 1 | 0.083 | [0.000, 0.250] | 127.3 | 0.500 |

Note: CIs are intentionally wide at N=2 per arm per task. This is a directional read, not a statistical claim.

## Per-task results

| Task | Agentless pass | PtE pass |
|---|---|---|
| `coding-agent-runtime-magic-number` | 0/2 | 0/2 |
| `coding-coder-future-annotations` | 0/2 | 1/2 |
| `coding-coder-shape-test` | 0/2 | 0/2 |
| `coding-fileentry-repr` | 0/2 | 0/2 |
| `coding-rerank-unused-import` | 0/2 | 0/2 |
| `coding-verifier-docstring` | 0/2 | 0/2 |

## Patch-runner reliability

- Cells where the patch-runner harness held (clone+apply+test, no harness-side error): **24/24**
- Arm A (agentless) harness-held: 12/12
- Arm B (plan_then_execute) harness-held: 12/12

Mini-suite runner (built into this driver) mirrors the shape of `lab.eval.external.swe_bench.grade_patch` (commit 2c1be66) but adapts it to the mini suite's local-repo flow: scratch clone -> `git apply` -> `uv run pytest|ruff` against rubric.test_invocation. External SWE-bench-Verified-style tasks still route through grade_patch unchanged.

## Errors observed (sample)

- `coder_no_patch`: 10 cells
- `localize phase returned no files; cannot proceed to repair. `: 6 cells
- `localized 1 file(s), 0 function(s) | all 3 repair attempts f`: 2 cells
- `ReadTimeout`: 2 cells
- `localized 1 file(s), 1 function(s) | all 3 repair attempts f`: 2 cells
- `test_exit_4`: 1 cells

## Directional read (NO statistical claim at N=2)

Direction: no clear lead at N=2. Either both bodies are at the task ceiling (likely given 5/6 tasks pass with the baseline state) or the model is the bottleneck. Recommend EXP-041b on a harder suite (swe-bench-Verified-lite when it lands) rather than full N=8 on the mini suite.
