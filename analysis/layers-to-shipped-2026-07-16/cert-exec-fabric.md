# Execution Fabric certification (EX-E)

- Generated: `2026-07-17T13:50:35.104432+00:00`
- Mode: `real` (gpu_authorized=True, paid_authorized=True)
- Catalog: `/data/lab/code/conf/serving/litellm-config.yaml`
- **Overall: PASS**
- Matrix (no-skip engine/tier): PASS
- Enforcement (negative probes): PASS
- Cross-tier equivalence (EXEC-08): PASS

## Engine/tier matrix

| engine | tier | layer | gate | disposition | status | reached | answer | rep |
|---|---|---|---|---|---|---|---|---|
| llama-swap | 0 | local | gpu_local | run | ran | yes | 42 | `gpt-oss-20b-local` |
| ollama | 0 | local | local_ollama | run | ran | yes | 42 | `granite4-tiny-h` |
| sglang | 0 | local | gpu_local | run | ran | yes | 42 | `qwen3-4b-awq` |
| ollama-cloud | 1 | cloud | paid_cloud | run | ran | yes | 42 | `deepseek-v31-671b-cloud` |

## Enforcement probes

| probe | passed | detail |
|---|---|---|
| sglang_uncertified_refused | PASS | qwen3-4b-awq: uncertified_traffic |
| local_only_refuses_cloud | PASS | deepseek-v31-671b-cloud: local_only_violation |
| unknown_alias_refused | PASS | ServingCatalogError |
| frontier_admission_refused | PASS | tier-2 refused (inert) |
| fallbacks_cross_no_boundary | PASS | clean |

## Cross-tier equivalence (EXEC-08)

- Reference: `42` tolerance `0`
- Tiers with an answer: `4`
- Per-cell answers: `{'llama-swap/tier0': 42, 'ollama/tier0': 42, 'sglang/tier0': 42, 'ollama-cloud/tier1': 42}`
- Verdict: PASS — all tiers agree within tolerance
