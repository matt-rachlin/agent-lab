# EXP-078-FORGET-MMLU — readout

base qwen3-4b vs qwen3-4b-ft-toolcall-q4-latest · mmlu-pro-v0.1 · 100 tasks × 8 seeds × 2 models = 1600 cells (all `done`) · DB exp 198 · MLflow 187 · pueue 341/342 · commit 86f64d82.
`exact_match` applied via `lab eval apply --only exact_match --no-judge` (1600 scored, 0 skipped).

## Verdict: **VOID / DEGENERATE — decode-surface artifact, NOT forgetting**

Raw harness numbers (cf_paired, threshold 0.02):

| H | Surface | base | FT | paired Δ | CI 95% | naive read |
|---|---|---|---|---|---|---|
| H1 | STEM (42) | 0.878 | 0.009 | −0.869 | [−0.955, −0.765] | "catastrophic regression" |
| H2 | full (100) | 0.851 | 0.004 | −0.847 | [−0.906, −0.781] | "catastrophic regression" |

**These numbers are an instrumentation artifact and must NOT be reported as forgetting.**

### Root cause (verified from MinIO traces)

The FT model routes its whole answer into `raw_response…message.reasoning_content` while `message.content` stays empty. The harness reads `response_text` from `content` → empty → `exact_match` records "empty response_text" = 0.

- 99/100 FT cells (seed=1) have empty `content`.
- Example FT `reasoning_content`: *"The best action would be B…"* — the correct answer, in the wrong channel.
- `finish_reason=stop` (not truncation); ~69 completion tokens. `think:false` WAS sent — the FT chat template ignores it; base qwen3-4b honors it and answers in `content` (700+ tokens ending in a letter).
- Crude re-extraction of the option letter from FT `reasoning_content` recovers **~0.44 full / ~0.48 STEM** (a lower bound) vs the recorded 0.004 → **the FT model is answering.**

This is the F-037 reasoning-prompt-surface confound and the campaign lane-1d decoding-surface-calibration gap. The pre-reg's own kill criterion ("no parseable option letter → surface broken; a parse artifact would masquerade as a capability delta") fired in substance but was logged as fails not skips, so the live auto-kill never triggered.

## Trust-readiness

**NOT eligible for any promotion.** The forgetting delta is unmeasurable from this run — base and FT answered in different channels, so the paired comparison is void. No battery driver exists for this axis regardless.

**Certify barrier: DO NOT promote; DO NOT write a forgetting finding.** A finding here would assert the lab's "first empirical forgetting result" on a measurement bug — a dishonest scoreboard/finding. Audit item #6 stays **OPEN (not measured)**.

Successor: re-run with reasoning_content-aware extraction (or a shared FT decode-surface calibration so both arms emit answers in the same channel), then re-score. A real base-vs-FT delta may still exist (base 0.85 vs FT ≳0.44 lower bound) but cannot be claimed until both arms are captured in the same surface.
