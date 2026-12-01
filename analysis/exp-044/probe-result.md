# EXP-044-PROBE-001 — lab-self contamination probe (arm-naive)

- Corpus: `/data/lab/code/analysis/exp-044/probe-corpus.jsonl` (209 rows)
- Suite (gold re-join): `/data/lab/code/docs/exp/_data/lab-self-queries-v0.1.yaml`
- Scored pairs: 208 (dropped orphans: 1)
- Perturbation channel: `best`
- KB: `/home/user/db/kb/lab-self`

## Verdict

**PASS** — |Δ|=0.0000 ≤ 0.05 and CI_upper_abs=0.0192 ≤ 0.05: contamination floor cleared.

## Aggregate recall@10

| metric | value |
| --- | --- |
| orig mean | 0.9327 |
| perturbed mean | 0.9327 |
| mean Δ (perturbed − orig) | 0.0000 |
| \|Δ\| | 0.0000 |
| Δ 95% CI | [-0.0192, 0.0192] |
| CI_upper_abs | 0.0192 |
| gate | ≤ 0.05 |
| effective perturbation rate | 0.2692 |
| ceiling ref (F-035) | 0.933 |
| ceiling drift | 0.0003  |

## Per-stratum |Δ| (secondary, not gated)

| stratum | n | mean Δ | |Δ| |
| --- | --- | --- | --- |
| adr-lookup | 27 | 0.0000 | 0.0000 |
| dataset | 16 | 0.0625 | 0.0625 |
| exp-lookup | 49 | 0.0000 | 0.0000 |
| finding-lookup | 27 | -0.0741 | 0.0741 |
| howto | 14 | 0.0000 | 0.0000 |
| model-card | 33 | 0.0000 | 0.0000 |
| postmortem | 5 | 0.0000 | 0.0000 |
| protocol | 8 | 0.1250 | 0.1250 |
| reference | 8 | 0.0000 | 0.0000 |
| report | 4 | 0.0000 | 0.0000 |
| scout | 2 | 0.0000 | 0.0000 |
| sop | 8 | 0.0000 | 0.0000 |
| structure | 5 | 0.0000 | 0.0000 |
| writeup | 2 | 0.0000 | 0.0000 |

## Per perturbation-channel |Δ| (secondary, not gated)

| channel | n | mean Δ | |Δ| |
| --- | --- | --- | --- |
| entity_rename | 51 | 0.0000 | 0.0000 |
| none | 152 | 0.0000 | 0.0000 |
| synonym_paraphrase | 5 | 0.0000 | 0.0000 |
