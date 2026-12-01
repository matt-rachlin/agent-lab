---
doc_id: runbook-counterfactual-replay-methodology
title: Counterfactual replay — methodology + lab implementation
zone: lab
kind: runbook
status: active
trust_level: verified
owner: lab
created: '2026-06-17'
last_updated: '2026-06-17'
owner: m
depends_on:
- kind: code
  target: packages/lab-cli/src/lab/cli.py
- kind: code
  target: packages/lab-sweep/src/lab/analyze/counterfactual.py
last_verified: '2026-07-09'
---

# Counterfactual replay — methodology + lab implementation

## Why this matters

The lab's default `composition_attribution` labeler is **correlational**: it
inspects each cell's `stage_outputs` plus the eval verdict and labels the
failing stage by rule. That gets you "the verifier emitted no
`verified_answer` and the eval flagged the cell," but not "would the cell
have succeeded if the researcher hadn't fed the verifier a bad citation?"

Counterfactual replay is the causal version: **swap one stage's output with
a substitute, re-execute everything downstream, and observe whether the
pipeline flips outcome.** A `fail_to_ok` flip is positive evidence that the
swapped stage caused the original failure; a `stayed_fail` flip rules it out.

This is the same primitive the literature calls "interventional attribution":

- **CAR — Causal Attribution Reasoning** (arXiv:2606.08275, 2026). Frames
  multi-step LLM pipelines as a SCM where each stage is a structural
  equation; computes attribution as the expected outcome delta under a
  `do(stage_i = substitute)` intervention. CAR proves attributions are
  identifiable when stage outputs are observed (lab condition: trace.jsonl
  captures them).
- **CausalFlow** (arXiv:2605.25338, 2026). Practical do-intervention runner
  for LangChain/MAS-style pipelines. Their "swap+replay" loop is the direct
  blueprint for `replay_run_with_swap`. Adds a Monte-Carlo step (averaging
  flips over N substitute samples) which we leave for v2.
- **Reflect** (arXiv:2606.09071, 2026). Self-reflective replay where the
  LLM picks its own substitutes; pairs counterfactual flips with rationales.
  Cited here as the "after a `fail_to_ok` flip, ask the model what it
  thinks happened" follow-up loop; not implemented in v1.

Also relevant (older lineage):

- **Counterfactual explanations for tabular ML** (Wachter et al. 2017,
  arXiv:1711.00399). Origin of the "minimal substitute that flips the
  outcome" framing.
- **PaCoST** (EMNLP 2024). Contamination-probe paired
  original/perturbed eval; same swap-and-rerun primitive but for input
  perturbations rather than mid-pipeline stage swaps.

## What the lab ships (B10 v1, 2026-06-17)

Module: `lab.analyze.counterfactual` at
`/data/lab/code/packages/lab-sweep/src/lab/analyze/counterfactual.py`.

| Layer | Function | Purpose |
|---|---|---|
| Pure | `replay_remaining_stages(stages, substitute, start_index)` | Run `stages[start_index:]` with `substitute` as initial input. |
| Pure | `diff_pipeline_results(original, replay)` | Classify the flip as `ok_to_fail` / `fail_to_ok` / `stayed_ok` / `stayed_fail`. |
| DB-driven | `rehydrate_stages_from_run(run_id)` | Read `experiment_runs`, rebuild the stage list via `STAGE_REGISTRY` and the cell's `extra.stages`, read original `stage_outputs` from the MinIO trace. |
| DB-driven | `replay_run_with_swap(run_id, stage_index, substitute)` | Glue: rehydrate + replay + diff. Reads `composition_attribution` to find the original outcome (no re-run needed). |
| DB-driven | `persist_counterfactual(result)` | Upsert one row into `composition_counterfactuals`. |

Migration: `011_composition_counterfactuals.sql` adds the sidecar table.
Schema:

```sql
CREATE TABLE composition_counterfactuals (
  replay_id            SERIAL PRIMARY KEY,
  run_id               TEXT NOT NULL REFERENCES experiment_runs(run_id),
  stage_index_swapped  INTEGER NOT NULL,
  substitute_summary   TEXT NOT NULL,
  flip                 TEXT NOT NULL CHECK (flip IN
                         ('ok_to_fail','fail_to_ok','stayed_ok','stayed_fail')),
  original_ok          BOOLEAN NOT NULL,
  replay_ok            BOOLEAN NOT NULL,
  original_error_stage TEXT,
  replay_error_stage   TEXT,
  diff                 JSONB,
  replay_at            TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  UNIQUE (run_id, stage_index_swapped, substitute_summary)
);
```

The composite `(run_id, stage_index_swapped, substitute_summary)` UNIQUE
key makes repeat invocations idempotent — re-running the same swap updates
the row's `flip` + `replay_at` instead of duplicating.

CLI:

```bash
lab analyze counterfactual <RUN_ID> --swap-stage <N> --substitute <STR>
```

- `--swap-stage N` (0-indexed) is the stage whose output gets replaced.
- `--substitute STR` is the value fed as input to `stages[N+1]`.
- Use `--swap-stage -1` to swap the cell's initial input (rare, but
  supported — equivalent to "what if the task prompt had been different").
- `--key-file PATH` supplies the LiteLLM master key (defaults to
  `<services>/litellm-master-key`). Replays need a key if downstream stages
  call LiteLLM bodies.

## Smoke-test recipe (the one this commit verified)

```bash
# Pick a successful composition_pipeline run from a recent sweep.
psql -d lab -c "
  SELECT er.run_id
  FROM experiment_runs er JOIN experiments e USING(experiment_id)
  WHERE e.slug = 'COMP-CLOUD-WINNERS-002'
    AND er.config->>'scaffold' = 'composition_pipeline'
    AND er.status = 'done' LIMIT 1
"

# Verify the verifier's dict-shape guard by feeding it a string.
lab analyze counterfactual <run_id> \
  --swap-stage 0 \
  --substitute "this is a bogus string instead of a dict"
```

Expected: `flip = ok_to_fail`, `replay_error_stage = verifier`,
`replay_error = TypeError: verifier expected researcher_output dict; got str`.

This proves the verifier's input contract is load-bearing (= the
researcher's dict shape is causally necessary for verifier success).

## When to use which flip

| `flip` | Interpretation | Use |
|---|---|---|
| `fail_to_ok` | Original failed; swap fixes it. The swapped stage's output was the cause (or a sufficient cause). | Strong evidence for that stage as the fault. |
| `stayed_fail` | Original failed; swap doesn't fix it. The fault is elsewhere or downstream. | Move attribution downstream. |
| `ok_to_fail` | Original succeeded; swap breaks it. Reveals the input contract of stage N+1. | Test stage robustness; useful for hardening. |
| `stayed_ok` | Original succeeded; swap still succeeds. Downstream is robust to that perturbation. | Negative evidence on a hypothesis; usually uninteresting. |

## v1 limitations (queued for v2)

1. **Single substitute per call.** CausalFlow's averaging over N substitutes
   isn't supported yet — a `fail_to_ok` from one substitute can be due to
   chance. Repeat with seed-varied substitutes for a tighter claim.
2. **No model-generated substitutes.** Reflect's "ask the model for a
   better output" loop is queued; v1 takes a literal string.
3. **String-only substitutes via CLI.** Programmatic callers can pass any
   `Any`-typed object to `replay_run_with_swap`; the CLI is string-only
   until we add a `--substitute-file path/to/dict.json` flag.
4. **No batched mode.** Replaying every failed cell in an experiment is
   currently a shell loop; a `lab analyze counterfactual-all SLUG`
   convenience is queued.
5. **Cost** — every replay re-executes the downstream stages, which
   triggers real LiteLLM calls for `researcher` / `verifier` / `blackboard`
   / `supervisor`. Budget accordingly; the lab's actor_spend table will
   reflect the spend under the calling actor.

## File map

- Code: `/data/lab/code/packages/lab-sweep/src/lab/analyze/counterfactual.py`
- Tests: `/data/lab/code/tests/unit/analyze/test_counterfactual.py`
- DB tests: `/data/lab/code/tests/unit/analyze/test_counterfactual_db.py`
- Migration: `/data/lab/code/packages/lab-core/src/lab/migrations/011_composition_counterfactuals.sql`
- CLI: `/data/lab/code/packages/lab-cli/src/lab/cli.py` — `analyze_counterfactual`

## References

- CAR — Causal Attribution Reasoning. arXiv:2606.08275 (2026).
- CausalFlow — Counterfactual interventions for LLM pipelines. arXiv:2605.25338 (2026).
- Reflect — Self-reflective counterfactual replay. arXiv:2606.09071 (2026).
- Wachter, Mittelstadt, Russell. *Counterfactual Explanations Without
  Opening the Black Box.* arXiv:1711.00399 (2017).
- PaCoST — Paired-perturbation contamination probe. EMNLP 2024.
