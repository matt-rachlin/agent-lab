# EXP-043 (repurposed) - MIPRO compilation on the critic gap

## Compile status

MIPROv2 Step 3 stalled on Ollama Cloud rate limits after Trial 7/13 (best full-eval score: 77.5%). The 10 proposed instructions from Step 2 were captured; this evaluation uses one of them (zero-shot, no bootstrapped demos) against the held-out + surface-probe sets.

- model: `deepseek-v4-pro-cloud`
- seed: 20260619
- instruction index: 7
- split: train=120 dev=40 held-out=40 surface-probe=20

## Held-out metrics (n=40)

| metric | v4 baseline (EXP-040) | MIPRO-instruction-only |
|---|---|---|
| precision | 0.000 | 1.0000 CI[1.000,1.000] |
| recall | 0.000 | 0.5000 CI[0.278,0.722] |
| F1 | 0.000 | 0.6667 |
| surface-preservation | ~1.0 (by construction) | 1.0000 (n=20) |

## Compiled prompt

Instructions:

```
You are a strict fact-checker. Given a question, an answer, and a list of citations, determine whether the answer is factually grounded in the provided citations. First, reason step-by-step: identify the key factual claims in the answer, then check if each claim is directly supported by the citations. If the citations are empty or irrelevant, note that. Then, output a verdict: "grounded" if all claims are supported by the citations, "unverified" if the citations are missing or insufficient to confirm the claims, or "rejected" if the answer is off-topic, contradictory, or not supported by the provided citations. Finally, provide a concise reason for your verdict.
```

n_demos = 0

## H1 verdict

- H1 precision >= 0.50: PASS (observed 1.0000)
- H1 surface >= v4 - 0.05: PASS (observed 1.0000, floor 0.9500)
- **Overall: PASS**
