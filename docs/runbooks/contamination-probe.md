---
doc_id: runbook-contamination-probe
title: 'Contamination probe: lab eval contam harness usage'
zone: lab
kind: guide
status: active
owner: m
created: '2026-06-18'
last_updated: '2026-07-10'
last_verified: '2026-06-18'
tags:
- lab
- guide
- contamination
- adr-004
- pacost
- harness
depends_on:
- kind: doc
  target: adr-004-reliability-discipline
- kind: doc
  target: runbook-contamination-probe-methodology
- kind: code
  target: scripts/bfcl_perturbed_twin.py
---

# Contamination probe: `lab eval contam` harness

> **Split-doc pair.** This is the *harness usage* half. The *methodology*
> half (why paired orig/perturbed, n, stratification, decision rules) is
> [contamination-probe-methodology.md](contamination-probe-methodology.md).

Operationalizes the 2026-06-17 ADR-004 amendment. Run a paired
orig/perturbed PaCoST probe before grounding any finding at importance
>= 5 against a fine-tuned model whose training mix may overlap the
eval suite.

The deeper "why this protocol exists" lives in
[contamination-probe-methodology.md](contamination-probe-methodology.md);
this page is just "how to run it".

## How to run

```bash
lab eval contam <suite> --model <litellm_id> \
  --strategy paraphrase --n 100 --stratify category
```

Strategies (`--strategy`):

| Strategy        | Description                                                 | LLM in loop? |
|-----------------|-------------------------------------------------------------|--------------|
| `synonym`       | Deterministic word-level swap over the built-in lexicon.    | No           |
| `reorder`       | Shuffle sentence order with a seeded permutation.           | No           |
| `code_rename`   | Rename code identifiers to `x_<5char>` slugs.               | No           |
| `paraphrase`    | LLM paraphrase via LiteLLM. Falls back to synonym offline.  | Yes          |

Default `--n 100` matches the amendment floor; pass `--n 400` for the
publication-grade run, `--n 200` to land between. Below 100 the harness
warns; below 50 the finding can't ground importance >= 5.

Stratification: pass `--stratify category` when items carry a category
field (BFCL: simple / multiple / parallel / parallel_multiple; tau2:
airline / retail / telecom). Without stratification the sample is
uniform across the whole suite.

## What counts as contamination

The probe flags `contaminated=True` iff the lower bound of the
bootstrap CI on `mean(orig) - mean(perturbed)` is strictly above 0 at
`--alpha 0.05`.

Reading the table the CLI prints:

* `drop_in_accuracy` — positive means orig > perturbed (the
  contamination signal). Magnitudes above `+0.10` (10 pp) are the
  threshold the existing `scripts/bfcl_perturbed_twin.py` flags hard.
* `CI[95%]` — bootstrap interval on the same delta. If `ci_lower > 0`
  the harness exits 2 and writes `verdict: CONTAMINATED`.

## What to do if a sweep is flagged

1. **Don't ship the finding above importance 4.** Per ADR-004 §F12
   amendment the importance ceiling for a contaminated probe is 4.
2. **Attach the probe to the finding doc.** Record the suite, model,
   strategy, n, drop, CI, and seed in the finding's
   `contamination_check:` frontmatter block.
3. **Investigate the training mix.** A flag means a measurable share
   of the eval signal rode on surface form that did not survive
   perturbation. The natural follow-ups are: (a) audit the training
   set for near-duplicates of the eval, (b) re-train with the
   overlapping fraction held out, (c) accept the contamination and
   downgrade the claim's scope.
4. **Re-run with a different strategy as a triangulation check.** If
   `synonym` flags but `reorder` does not, the memorization is
   word-level; if both flag, structural memorization is implicated.

## Programmatic API

```python
from lab.eval.contamination import (
    PerturbStrategy,
    perturb_item,
    pacost,
    run_pacost,
)

# Single-item perturbation:
twin = perturb_item({"input": "..."}, PerturbStrategy.SYNONYM)

# Paired bootstrap on pre-computed scores:
result = pacost(orig_scores, perturbed_scores, alpha=0.05, seed=0)
print(result.contaminated, result.drop_in_accuracy, result.ci_lower)

# End-to-end with injected loader/scorer (tests, custom suites):
result = run_pacost(
    eval_suite="bfcl-v3-ast",
    model="qwen3-4b-ft-toolcall-q4-latest",
    strategy=PerturbStrategy.PARAPHRASE_LLM,
    n=100,
    stratify_by="category",
)
```

The BFCL-specific deterministic-renaming probe at
`scripts/bfcl_perturbed_twin.py` is still the right tool for BFCL
because it rewrites the `ground_truth` AST in lockstep with the
prompt. This harness is the cross-suite generalization for suites
without that bespoke surgery.
