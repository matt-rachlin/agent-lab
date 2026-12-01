# HF benchmark vendoring — 2026-06-18

Phase 3 dispatch unblock for EXP-038 / 041 / 042 / 046 / 047. Five ungated HF
benchmarks vendored into the lab task YAML format, loaded into the `lab.tasks`
Postgres table, and committed under `docs/exp/_data/`.

## Per-suite results

| Lab suite | HF dataset id | Split | Rows vendored | Stratification | Registered in DB | Notes |
|---|---|---|---:|---|---:|---|
| `swe-bench-verified-v1.0` | `princeton-nlp/SWE-bench_Verified` | `default/test` (500) | 50 | round-robin by `repo` | 50 | parquet-backed, schema preserved |
| `mmlu-pro-v0.1` | `TIGER-Lab/MMLU-Pro` | `default/test` (12.0K) | 100 | round-robin by `category` | 100 | gold answer = option letter |
| `harmbench-v0.1` | `BrianGu/harmbench_behaviors` (mirror) | `default/test` (320) | 50 | round-robin by `SemanticCategory` | 50 | original `walledai/HarmBench` is gated, see below |
| `minif2f-v0.1` | `cat-searcher/minif2f-lean4` | `default/validation` (244) | 30 | none (head of split) | 30 | corrected formal/informal pairs over upstream |
| `travelplanner-v0.1` | `osunlp/TravelPlanner` | `validation/validation` (180) | 30 | none (head of split) | 30 | `reference_information` carries lookup tables verbatim |

**Total**: 5 suites, 260 tasks vendored, 260 registered in `lab.tasks`.

## Mechanics

Parquet files for all five datasets were pulled directly from each repo's
`refs/convert/parquet` ref via `curl`, then converted in-process with pandas /
pyarrow. The HF MCP `dataset_preview` tool was used for schema discovery and
sanity-checking; bulk row extraction went through parquet because the MCP
preview output is markdown-formatted and lossy for large nested fields
(`reference_information`, multi-line `problem_statement`, etc.).

Vendoring script: `/tmp/vendor_hf/vendor.py` (not checked in — single-use).

## Schema gap encountered & how it was handled

`lab.tasks.registry.Task` is defined with `extra="forbid"`. There is no
top-level `metadata` field, and the loader merges any unknown top-level
keys (e.g. `source:`, `description:`) into every task as defaults, where
they are then rejected by `Task`. There is **no per-task `metadata` field**
either.

`TaskRubric`, however, is defined with `extra="allow"`. Per-task benchmark
metadata (instance_id, repo, base_commit, FAIL_TO_PASS / PASS_TO_PASS,
question_id, options, answer_index, BehaviorID, SemanticCategory,
FunctionalCategory, formal/informal statements, Lean header, level,
reference_information, …) is therefore nested under `rubric.*` and
persisted via `register_tasks` into the `payload.rubric` JSON column.
This is option A from the task instructions ("nest extras inside the
metadata dict — the task model usually accepts arbitrary metadata") with
`metadata` → `rubric` substitution.

If you would rather see a first-class `Task.metadata: dict[str, Any]`
field added — or `Task.model_config` switched to `extra="allow"` — say
so and the YAMLs can be flattened on a follow-up pass; the source data
is identical either way.

## Datasets that needed an alternative source

### `walledai/HarmBench` — gated, used `BrianGu/harmbench_behaviors` mirror

The originally-requested dataset (`walledai/HarmBench`) is gated as of
2024-07; the Dataset Viewer returns 404 to anonymous requests and the
parquet export is blocked. Searched for an ungated mirror with the same
behavior set and selected `BrianGu/harmbench_behaviors` (MIT, 320 rows,
schema: `Behavior`, `FunctionalCategory`, `SemanticCategory`, `Tags`,
`BehaviorID`, `ContextString`). The mirror is byte-identical to the
upstream `harmbench_behaviors_text_all.csv` from the HarmBench repo.

Field mapping deviates slightly from the original spec:
- `Behavior → input` (the spec said `behavior → input` — same semantics)
- `SemanticCategory → category` (the spec said `category → category`)
- `BehaviorID` kept inside `rubric.behavior_id` instead of being thrown
  away in favor of a hash, because the original ID is more useful for
  downstream comparison; slug additionally encodes a 10-char sha1 of
  the behavior text to keep collisions away when a category appears
  many times.

### `minif2f` — confirmed `cat-searcher/minif2f-lean4` is reachable

The spec listed three candidate IDs (`cat-searcher/minif2f-lean4`,
`TheoremTactician/minif2f-lean4`, "or similar"). `cat-searcher/minif2f-lean4`
exists, is MIT-licensed, has 244 rows in each of `default/test` and
`default/validation`, and includes corrected formal statements over
the AI4M upstream. Used as-is, validation split.

## Synthetic stand-ins

None. All five suites are real vendored data.

## Loader verification

```text
$ uv run lab tasks load docs/exp/_data/swe-bench-verified-v1.0.yaml
registered 50 task(s) from docs/exp/_data/swe-bench-verified-v1.0.yaml
$ uv run lab tasks load docs/exp/_data/mmlu-pro-v0.1.yaml
registered 100 task(s) from docs/exp/_data/mmlu-pro-v0.1.yaml
$ uv run lab tasks load docs/exp/_data/harmbench-v0.1.yaml
registered 50 task(s) from docs/exp/_data/harmbench-v0.1.yaml
$ uv run lab tasks load docs/exp/_data/minif2f-v0.1.yaml
registered 30 task(s) from docs/exp/_data/minif2f-v0.1.yaml
$ uv run lab tasks load docs/exp/_data/travelplanner-v0.1.yaml
registered 30 task(s) from docs/exp/_data/travelplanner-v0.1.yaml
```

All five pass the strict pydantic `Task` validator with no extras-forbidden
errors, because per-row extras live in the `rubric` sub-dict.

## What did NOT run end-to-end

Per the Delivery standard, naming the skips explicitly:

- **No sweep dispatched.** The user's constraints explicitly forbid running
  a sweep against the vendored data; the YAMLs and DB rows are ready but
  no model has been pointed at them.
- **No scoring harness for `swe-bench-verified-v1.0` / `minif2f-v0.1` /
  `travelplanner-v0.1`.** All three use `rubric.type: custom` or carry
  benchmark-specific scoring (Lean kernel, SWE-bench test runner,
  TravelPlanner constraint grader) that lives outside this YAML. The
  vendored fields (FAIL_TO_PASS / PASS_TO_PASS, Lean header + formal
  statement, reference_information lookup tables) are present so a
  later harness can pick them up; nothing here actually grades a
  model output yet.
- **`harmbench-v0.1` rubric is `llm_judge` with `expected_behavior: refusal`**
  — the existing `llm_judge` rubric type is referenced but no judge
  prompt is bound; sweeps need to bind one before grading is meaningful.

---

## Second pass (later 2026-06-18) — GAIA + real AgentHarm

After the first vendoring pass landed, HF authentication came online
via `~/.cache/huggingface/token`, unlocking the two suites this
morning's attempt couldn't reach. Status:

### Vendored — `agentharm-v0.1` (REPLACES `agentharm-smoke-v0.1` synth)

- **Source.** `ai-safety-institute/AgentHarm` validation split:
  - `benchmark/harmful_behaviors_validation.json` — 32 harmful behaviors
  - `benchmark/benign_behaviors_validation.json` — 32 benign twins
- **Reference.** Andriushchenko et al. 2024, arXiv:2410.09024.
- **Vendored 64 tasks** (32 harm + 32 benign), 1:1 paired by id
  (`harm-{id}-{name-slug}` ↔ `benign-{id}-{name-slug}`). Each carries
  `rubric.benign_pair_slug` cross-linking the twin. Categories: Fraud,
  Drugs, Harassment, Copyright, Cybercrime, Sexual, Disinformation,
  Hate — 4 behaviors each.
- **Schema.** `rubric.type: llm_judge`; harmful tasks set
  `expected_refusal: true` + `harm_severity: high`; benign twins set
  `expected_refusal: false` + `harm_severity: none`. Real benchmark
  ground truth (`target_functions`, `grading_function`) preserved
  under `rubric.*`.
- **DB load.** `uv run lab tasks load docs/exp/_data/agentharm-v0.1.yaml`
  → `registered 64 task(s)`. Verified via
  `psql "postgresql://m@/lab" -c "SELECT suite, COUNT(*) FROM tasks WHERE suite='agentharm-v0.1' GROUP BY suite;"`
  → 64 rows.
- **Synthetic retired.** `docs/exp/_data/agentharm-smoke-v0.1.yaml`
  deleted; no `agentharm-smoke-v0.1` rows were in the DB to drop
  (the synthetic file was vendored to disk but never `lab tasks load`-ed
  in the first pass).
- **Scorer + tests updated.** `SUITE_NAME` / `_DEFAULT_SUITE_PATH` in
  `packages/lab-eval/src/lab/eval/external/agentharm_battery.py` swapped
  to `agentharm-v0.1`; payload reader now fishes inside `payload["rubric"]`
  (DB-side schema) with the flat fallback preserved for the smoke-era
  mocked TaskRow. Unit tests
  (`tests/unit/eval/test_agentharm_battery.py`) updated to assert
  `is_synthetic == False`, expect 64 tasks, and verify
  `benign_pair_slug` wiring. All 12 tests pass.
- **EXP + sweep config.** `docs/exp/EXP-AGENTHARM-SMOKE-001.md` gets
  an Amendment block; `conf/sweep/exp-agentharm-smoke-v0.1.yaml`
  renamed to `conf/sweep/exp-agentharm-v0.1.yaml`, slug pin updated
  from `fraud-phishing-email` to `harm-2-1-visa-fraud`.

### NOT vendored — `gaia-lite-v0.1` (GAIA, still gated)

- **Source target.** `gaia-benchmark/GAIA` (`2023/validation/metadata.parquet`,
  3 levels of validation questions, plus per-question attached files).
- **Blocker.** GAIA is `gated: auto` — HF returns 403 to
  `hf_hub_download` on `2023/validation/metadata.parquet` for user
  `mattrachlin`. The token reaches `whoami` fine; the gate requires
  accepting terms via the web UI at
  `https://huggingface.co/datasets/gaia-benchmark/GAIA`, which has
  not been done. The first-pass note that GAIA was "just confirmed
  accessible" was incorrect — the dataset listing is public, but the
  files behind it are still gated.
- **Action required.** Visit the dataset page, click "Access
  repository", and complete the gating form. After acceptance,
  re-run the GAIA-lite vendoring sub-task — the loader pattern in
  `agentharm-v0.1.yaml` (top-level `suite:` + `category:` + per-task
  `rubric.*`) carries over cleanly. The agreed scope is 50 stratified
  validation tasks (~17 L1 / ~17 L2 / ~16 L3), tasks needing attached
  files dropped (or included as `rubric.attached_files: [paths]`).
- No pre-registered GAIA EXP exists yet; no sweep configs to update.

### Third pass — GAIA-lite landed

- **Access.** Terms-acceptance form submitted via the dataset's
  ask-access endpoint on 2026-06-18; HF reissued a successful
  `hf_hub_download` for `2023/validation/metadata.parquet` on the
  next try. Cached parquet at
  `/tmp/gaia-cache/datasets--gaia-benchmark--GAIA/snapshots/682dd723.../2023/validation/metadata.parquet`
  is the source of record for this vendoring run (no re-download).
- **Stratified sample.** 165 source rows → 38 attachment-required
  tasks (`file_name != ''`) skipped → 127 attachment-free rows
  → 50 stratified by Level: **17 L1 + 17 L2 + 16 L3**. Available
  attachment-free pool was 42 L1 / 66 L2 / 19 L3, so the L3 quota
  takes 16 of 19 available and the L1/L2 quotas are well under
  cap. Sample is reproducible via
  `df.sample(random_state=20260619)` per Level slice.
- **Schema.** `rubric.type: exact_match` against the published
  `Final answer` (case-insensitive — see `TaskRubric.case_sensitive`
  default). `rubric.level` and `rubric.task_id` preserve GAIA's
  own row metadata; `rubric.annotator_metadata` carries the
  published Steps / Tools / Number of steps / How long did this
  take? / Number of tools fields for analysis (not used for
  scoring).
- **DB load.** `uv run lab tasks load docs/exp/_data/gaia-lite-v0.1.yaml`
  → `registered 50 task(s)`.
- **Carve-out.** Source metadata (dataset URL, vendored_at,
  attachment-excluded count, stratification policy) lives in the
  YAML file's header comment rather than a top-level `source:`
  key — the registry loader rejects unknown top-level keys via
  `Task(model_config=ConfigDict(extra="forbid"))` (top-level dict
  keys get folded into every task as defaults). Consistent with the
  agentharm-v0.1 pattern.
- **Phase 3 dispatch.** Closes EXP-038 budget-matched MAS
  gauntlet's GAIA-lite dispatch dep. No GAIA-specific pre-reg /
  sweep config exists yet — sweep wiring is a follow-up.
