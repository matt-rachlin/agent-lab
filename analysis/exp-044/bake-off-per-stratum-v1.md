# EXP-044 per-stratum re-analysis (F-035 trust gates)

Source cells: analysis/exp-044/rag-bakeoff.json
Arms: a-naive, b-contextual, c-contextual-rerank, d-contextual-rerank-hyde
Queries: 209

## Per-arm overall + per-stratum

### a-naive
- recall@10 mean: 0.9330
- precision@10 mean: 0.1684

| stratum | n | recall@10 | precision@10 |
|---|---|---|---|
| adr-lookup | 27 | 0.9630 | 0.2926 |
| exp-lookup | 49 | 0.8776 | 0.1367 |
| finding-lookup | 27 | 0.9259 | 0.1333 |
| howto | 15 | 0.9333 | 0.3133 |
| protocol | 8 | 0.7500 | 0.1250 |
| sop | 8 | 1.0000 | 0.2000 |
| dataset | 16 | 0.9375 | 0.1625 |
| model-card | 33 | 1.0000 | 0.1333 |
| structure | 5 | 0.8000 | 0.0800 |
| postmortem | 5 | 1.0000 | 0.1200 |
| reference | 8 | 1.0000 | 0.1000 |
| report | 4 | 1.0000 | 0.1000 |
| scout | 2 | 1.0000 | 0.1000 |
| writeup | 2 | 1.0000 | 0.1500 |

### b-contextual
- recall@10 mean: 0.9665
- precision@10 mean: 0.2967

| stratum | n | recall@10 | precision@10 |
|---|---|---|---|
| adr-lookup | 27 | 0.9259 | 0.3741 |
| exp-lookup | 49 | 0.9592 | 0.2939 |
| finding-lookup | 27 | 0.9630 | 0.3370 |
| howto | 15 | 1.0000 | 0.4000 |
| protocol | 8 | 0.8750 | 0.2750 |
| sop | 8 | 1.0000 | 0.3125 |
| dataset | 16 | 0.9375 | 0.3063 |
| model-card | 33 | 1.0000 | 0.2333 |
| structure | 5 | 1.0000 | 0.2000 |
| postmortem | 5 | 1.0000 | 0.2600 |
| reference | 8 | 1.0000 | 0.1375 |
| report | 4 | 1.0000 | 0.2000 |
| scout | 2 | 1.0000 | 0.3000 |
| writeup | 2 | 1.0000 | 0.1500 |

### c-contextual-rerank
- recall@10 mean: 0.9665
- precision@10 mean: 0.2952

| stratum | n | recall@10 | precision@10 |
|---|---|---|---|
| adr-lookup | 27 | 0.9259 | 0.3741 |
| exp-lookup | 49 | 0.9796 | 0.2959 |
| finding-lookup | 27 | 0.9630 | 0.3296 |
| howto | 15 | 1.0000 | 0.3933 |
| protocol | 8 | 0.8750 | 0.2750 |
| sop | 8 | 1.0000 | 0.3125 |
| dataset | 16 | 0.9375 | 0.3063 |
| model-card | 33 | 0.9697 | 0.2303 |
| structure | 5 | 1.0000 | 0.2000 |
| postmortem | 5 | 1.0000 | 0.2600 |
| reference | 8 | 1.0000 | 0.1375 |
| report | 4 | 1.0000 | 0.2000 |
| scout | 2 | 1.0000 | 0.3000 |
| writeup | 2 | 1.0000 | 0.1500 |

### d-contextual-rerank-hyde
- recall@10 mean: 0.9809
- precision@10 mean: 0.3464

| stratum | n | recall@10 | precision@10 |
|---|---|---|---|
| adr-lookup | 27 | 1.0000 | 0.4333 |
| exp-lookup | 49 | 0.9592 | 0.3367 |
| finding-lookup | 27 | 0.9630 | 0.3741 |
| howto | 15 | 1.0000 | 0.4067 |
| protocol | 8 | 0.8750 | 0.3625 |
| sop | 8 | 1.0000 | 0.3625 |
| dataset | 16 | 1.0000 | 0.3750 |
| model-card | 33 | 1.0000 | 0.2848 |
| structure | 5 | 1.0000 | 0.3400 |
| postmortem | 5 | 1.0000 | 0.3600 |
| reference | 8 | 1.0000 | 0.1875 |
| report | 4 | 1.0000 | 0.1500 |
| scout | 2 | 1.0000 | 0.2500 |
| writeup | 2 | 1.0000 | 0.3500 |

## All-pair paired-bootstrap delta-recall@10

| arm_a | arm_b | mean delta | CI_lo | CI_hi |
|---|---|---|---|---|
| a-naive | b-contextual | 0.0335 | 0.0048 | 0.0670 |
| a-naive | c-contextual-rerank | 0.0335 | 0.0000 | 0.0670 |
| a-naive | d-contextual-rerank-hyde | 0.0478 | 0.0096 | 0.0861 |
| b-contextual | c-contextual-rerank | 0.0000 | -0.0144 | 0.0144 |
| b-contextual | d-contextual-rerank-hyde | 0.0144 | -0.0096 | 0.0383 |
| c-contextual-rerank | d-contextual-rerank-hyde | 0.0144 | -0.0096 | 0.0383 |
