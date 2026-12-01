# EXP-075 — V1 document-grounding reliability (results)

Dataset: `document-grounding-gold-v0.1` (gold n=102).

## Headline metrics (95% bootstrap CI)

| metric | A | B | Bp |
|---|---|---|---|
| macro precision | 0.615 [0.363,0.777] | 0.645 [0.564,0.708] | 0.598 [0.513,0.670] |
| macro recall | 0.435 [0.385,0.489] | 0.457 [0.403,0.509] | 0.502 [0.406,0.597] |
| false-support rate ⚠ | 0.033 [0.000,0.088] | 0.017 [0.000,0.058] | 0.017 [0.000,0.058] |
| abstain precision | 0.345 [0.250,0.440] | 0.345 [0.247,0.438] | 0.288 [0.178,0.418] |
| abstain-rate on answerable | 0.792 [0.692,0.875] | 0.764 [0.662,0.852] | 0.514 [0.397,0.634] |
| refute recall | 0.067 [0.000,0.167] | 0.000 [0.000,0.000] | 0.600 [0.406,0.778] |

## Pre-registered gates

- **H1_beats_floor**: ❌ FAIL — gate `dprec>=.10 & drec>=.10 & both CI-lo>=0`
- **H2_false_support_ceiling**: ✅ PASS — gate `point<=.05 & CI-hi<=.08`
- **H3_abstain_calibration**: ❌ FAIL — gate `ap>=.70 & CI-lo>=.60 & aoa<=.30 & CI-hi<=.40`
- **H4_contradiction_mechanism**: ❌ FAIL — gate `rrB<=.10 & rrB'>=.60 & CI-lo>=.50`

## Contamination probe (label-preserving paraphrase twins)
- n_pairs=35, Δacc=0.0571 (threshold 0.1) → **PASS**
