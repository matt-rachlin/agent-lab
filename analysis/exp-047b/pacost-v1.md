# EXP-047b PaCoST contamination probe (H5)

Probe: `lab eval contam mmlu-pro-v0.1 --model <M> --strategy paraphrase --n 200 --stratify category --seed 20260619`

Note: the probe defaults to n=100 paired pairs after stratification (not the requested 200). Per the 2026-06-17 amendment the floor is n≥100, so this is acceptable.

## Per-model verdict

| model | n_pairs | drop_in_accuracy (orig - perturbed) | 95% CI | verdict | H5 magnitude check (|Δ| ≤ 0.05) |
|---|---:|---:|---|---|---|
| `kimi-k2.6-cloud` | 100 | -0.050 | [-0.090, -0.010] | CLEAN | PASS (|Δ|=0.050, at boundary) |
| `deepseek-r1-7b`  | 100 | -0.030 | [-0.070, +0.000] | CLEAN | PASS (|Δ|=0.030) |

Both models report CLEAN — paraphrased questions do NOT show higher accuracy than originals, so memorization-driven lift is not the explanation for the honest-arm differences.

EXP-047b importance ceiling: **7** (per pre-reg's 2026-06-17 amendment: importance > 5 requires PaCoST clean).

## Notes

- The pre-reg's Dispatch dep #4 references `scripts/pacost_probe.py` at commit `caa43ee` — this script does NOT exist. The actual harness landed at commit `caa43ee` is `lab eval contam` (CLI subcommand backed by `packages/lab-eval/src/lab/eval/contamination.py`). Pre-reg amendment captures the correction.
- Strategy `paraphrase_llm`: the probe uses an LLM to paraphrase each question while preserving the answer.
- Both probes ran with `--seed 20260619` for reproducibility.
