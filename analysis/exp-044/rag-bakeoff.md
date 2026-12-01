# EXP-044 — Contextual Retrieval bake-off on lab-self KB

- Suite: `lab-self-queries-v0.1` (209 queries)
- Naive KB: `/home/user/db/kb/lab-self`
- Contextual KB: `/home/user/db/kb/lab-self-contextual`
- Wall-clock: 1134.1 s
- HyDE fallbacks (gen failed → original query): 0 / 209

## Per-arm recall@10

| Arm | n | recall@10 | 95% CI |
| --- | --- | --- | --- |
| `a-naive` | 209 | 0.9330 | [0.8947, 0.9665] |
| `b-contextual` | 209 | 0.9665 | [0.9426, 0.9904] |
| `c-contextual-rerank` | 209 | 0.9665 | [0.9426, 0.9904] |
| `d-contextual-rerank-hyde` | 209 | 0.9809 | [0.9617, 0.9952] |

## H1 verdict

H1: arm-b recall@10 >= arm-a recall@10 x 1.3 with CI lower bound > 0.

- Ratio (b/a) point: **1.0359** (CI95 [1.005, 1.0733])
- Absolute diff (b-a) point: **0.0335** (CI95 [0.0048, 0.0670])

**Verdict: FAIL**
