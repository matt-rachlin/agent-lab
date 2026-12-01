---
doc_id: exp-044-probe-001-lab-self-contamination-probe
title: 'EXP-044-PROBE-001: LAB-SELF-CONTAMINATION-PROBE — does the naive
  dense-retrieval arm (the F-035 load-bearing arm) hold its recall@10 on
  perturbed twins of lab-self-queries-v0.1 within |Δ| ≤ 0.05 absolute?
  Probe unblocks F-035 promotion above importance 5.'
zone: lab
kind: exp
status: complete
owner: m
created: '2026-07-08'
last_updated: '2026-07-14'
last_verified: '2026-07-14'
tags:
- lab
- exp
- contamination-probe
- rag
- contextual-retrieval
- lab-self-kb
- adr-004
- adr-008
- follow-up-of-exp-044
- supports-f-035
- pre-registered
- dispatch-gated
depends_on:
- kind: doc
  target: exp-044-contextual-retrieval-bakeoff
- kind: doc
  target: f-035-exp-044-contextual-retrieval-ceiling
- kind: doc
  target: adr-004-reliability-discipline
- kind: doc
  target: adr-008-result-trust-lifecycle
- kind: code
  target: scripts/exp044_probe.py
- kind: code
  target: scripts/exp044_rag_bakeoff.py
- kind: code
  target: scripts/lab_self_queries_perturbed_twin.py
- kind: code
  target: docs/exp/_data/lab-self-queries-v0.1.yaml
- kind: artifact
  target: analysis/exp-044/probe-corpus.jsonl
---

# EXP-044-PROBE-001: LAB-SELF-CONTAMINATION-PROBE

Date created: 2026-07-08
Status: complete — Complete 2026-07-14 — verdict in F-035.
Pre-registered: this commit

## Background

F-035 (2026-06-19) reported the EXP-044 Contextual-Retrieval bake-off on
the **lab-self KB**: H1 (≥30% relative recall@10 lift from Anthropic
chunk-context prepending) was **refuted** because the naive arm already
sits at a **recall@10 = 0.933 ceiling**, leaving no room for the gate.
The finding still records a real, small **+3.3pp absolute** contextual
lift (CI excludes 0), a rerank no-op, and a +1.4pp HyDE increment.

Under the 2026-06-17 contamination amendment (PaCoST-style paired
orig/perturbed probe, n ≥ 100 stratified), any EXP/Finding whose eval
suite may overlap a driver's training mix is **capped at importance 5**
until the probe passes. EXP-044 §"Contamination posture" declared the
probe **in scope** and named its load-bearing target:

> **Pass criterion**: |Δ(orig − perturbed)| ≤ 0.05 absolute on
> recall@10 for **arm-naive** (the most exposed-to-memorization arm,
> since arm-naive's retrieval depends only on the embedder). If
> arm-naive fails, all arms run with importance cap ≤ 5.

The probe was gated on a script that was never implemented. The
corpus generator `scripts/lab_self_queries_perturbed_twin.py` produced
the paired corpus (`analysis/exp-044/probe-corpus.jsonl`, 209 pairs) but
**no runner** exists. `scripts/exp044_rag_bakeoff.py` holds the arms
(incl. `run_arm_naive` + doc-path recall scoring) but hardcodes its
query path and cannot read the paired-corpus schema.
`scripts/exp044b_bakeoff_per_stratum.py` is a JSON re-aggregator only.

**This EXP is that owed contamination probe for F-035.** The runner is
`scripts/exp044_probe.py` (new). It does NOT re-run the four-arm
bake-off — it runs **arm-naive only**, on both members of each paired
twin, and gates on the delta.

### Gold re-join (design — load-bearing)

The corpus rows carry `rubric.gold_chunk_ids = []` for all 209 pairs.
This is a **generator defect**, not a corpus with no ground truth: the
generator read `query.get("gold_chunk_ids")`, but the source suite's
ground truth lives at `rubric.expected_doc_path`
(`ground_truth_kind: by_document`). Every corpus row carries
`query_id` equal to the source-suite **slug**, so gold is re-joined at
runtime:

```
corpus_row.query_id  ==  lab-self-queries-v0.1 task.slug
gold(row)            :=  suite[query_id].rubric.expected_doc_path  (list[str])
```

Verified read-only at authoring time: **208 of 209** `query_id`s
resolve against the 208-task suite. The single unmatched id
(`how-is-nexus-cross-session-coordination-integrated-into-the-lab`,
stratum `howto`) has **no** suite entry and therefore no gold — it
cannot be scored. The runner **fails loud** on any unmatched id by
default; dispatch passes `--drop-unmatched` to drop the one known
orphan, yielding a scored n = 208 (`howto` stratum 15 → 14). The
dropped id is recorded in the result JSON.

### Perturbation-channel reality (load-bearing caveat)

The corpus stores two perturbation sub-fields per row:
`perturbed.entity_rename` and `perturbed.synonym_paraphrase`. Read-only
inspection at authoring time found the paraphrase channel largely
**degraded**:

- `synonym_paraphrase`: **204 / 209** rows are `empty-paraphrase-fallback`
  (paraphrase generation returned nothing; the query text is the
  original with a suffix). Only **5** rows carry a real paraphrase.
- `entity_rename`: **54 / 209** rows carry non-empty `applied_rules`
  (an actual rename); the remaining 155 are no-op renames.

A probe fed the degraded paraphrase channel would compare arm-naive
against a near-identical query on 204/209 rows and report a trivial
|Δ| ≈ 0 **PASS that measures nothing**. To make the probe informative,
the runner's default perturbation channel is `best`: per row it takes
the real paraphrase if present, else the applied entity-rename, else
the original text (a flagged no-op). The runner reports the
**effective perturbation rate** = fraction of scored rows whose
perturbed text actually differs from the original, and the verdict is
forced to INCONCLUSIVE below a floor (see §Kill criteria). Per-channel
deltas are reported in §Secondary for diagnostic value.

## Question

On the lab-self naive dense-retrieval arm (`arm-naive`, the F-035
load-bearing arm), does a paired orig/perturbed twin of
`lab-self-queries-v0.1` show **|Δ(orig − perturbed)| ≤ 0.05 absolute**
recall@10, with the 95% paired-bootstrap CI on |Δ| also within 0.05?

If yes: the contamination amendment is satisfied for F-035; its
importance cap of 5 lifts and the +3.3pp contextual-lift claim may be
carried above importance 5. If no: memorization signal confirmed; **all
EXP-044 arms are capped at importance ≤ 5 permanently**.

## Method

### Held fixed (mirrors the F-035 arm-naive path line-by-line)

- **Arm**: `arm-naive` only — 512-tok naive-chunked KB at
  `/home/user/db/kb/lab-self`, hybrid dense + BM25, **no rerank, no
  prepend, no HyDE**. Retrieval primitive reused from
  `scripts/exp044_rag_bakeoff.py::run_arm_naive` (imported/copied with
  attribution; the bake-off script is **not modified**).
- **Embedder**: `qwen3-embedding:8b-q8_0`, the same server F-035 used;
  digest verified at sweep start (Kill criteria).
- **Scoring**: `recall@10` = 1 if any `expected_doc_path` entry appears
  in the top-10 retrieved source paths, else 0 (the F-035 by-document
  metric, `recall_at_10` in the bake-off).
- **Corpus**: `analysis/exp-044/probe-corpus.jsonl` (209 pairs). Gold
  re-joined by `query_id → suite.slug → rubric.expected_doc_path` (see
  §Background). Scored n = 208 after dropping the single orphan.
- **Perturbation**: default channel `best` (see §Background); the
  runner records the effective perturbation rate.
- **Pairing unit**: the corpus row, keyed by `query_id`. Orig and
  perturbed use the **same** gold and are compared paired-by-row.
- **No container**: the probe issues **zero** tool-giving model calls
  (it is pure retrieval via the local embedder). It mirrors the bare
  posture of `scripts/exp044_rag_bakeoff.py`, which carries **no**
  `# CONTAINER_SPEC` header. ADR-039 does not apply — no
  `run_agent` / `shell_exec` / `python_eval` / `fs_write`.

### Models

| id | layer | role |
|---|---|---|
| `qwen3-embedding:8b-q8_0` | local | dense embedder (the only model in the loop) |

No LLM / driver / paraphrase call happens at probe runtime. The
paraphrase channel was an **offline corpus-build** step run by
`scripts/lab_self_queries_perturbed_twin.py`; the runner only reads its
output.

### Matrix

- **Pairs**: n = 208 scored (209 corpus rows − 1 orphan), stratified by
  the 14 `lab-self-queries-v0.1` query-type strata (adr-lookup=27,
  exp-lookup=49, model-card=33, finding-lookup=27, dataset=16,
  howto=14, protocol=8, sop=8, reference=8, structure=5, postmortem=5,
  report=4, scout=2, writeup=2).
- **Arms per pair**: 2 (orig, perturbed).
- **Seeds**: 1. Retrieval on a pinned index + pinned embedder is
  deterministic at the recall@10 grain (no sampling temperature); the
  paired-bootstrap CI supplies the uncertainty. This departs from the
  ADR-004 N≥8 default and is justified: the subject is a **deterministic
  retriever**, not a stochastic generator — seed variance is not the
  uncertainty source here; row-sampling variance is, and the bootstrap
  captures it.
- **Cells**: 208 pairs × 2 arms × 1 seed = **416 cells**.

### Floor

n ≥ 100 stratified per the 2026-06-17 amendment. n = 208 clears the
floor; the smallest strata (scout=2, writeup=2, report=4) are reported
but not individually gated (see §Secondary).

### Estimated cost

- **GPU**: embedder-bound; ~416 short retrieval calls. ~5-15 min wall on
  the 3080 Ti once the embedder is warm. Yields on `gpu_busy()` if a
  primary sweep holds the GPU.
- **Cloud**: $0 (no driver calls).

## Hypothesis (ADR-004 reliability discipline)

- **H1 (contamination floor — only hypothesis)**: the absolute
  difference of recall@10 between the orig and perturbed arm-naive is
  at or below 0.05:

  ```
  |recall@10(orig) − recall@10(perturbed)| ≤ 0.05
  ```

  with the 95% paired-bootstrap CI on the per-row delta bounded so its
  upper absolute edge (`CI_upper_abs = max(|CI_lo|, |CI_hi|)`) is also
  ≤ 0.05. B = 5000 bootstrap resamples over the paired-by-row grid.

  **PASS verdict**: F-035's contamination cap lifts; the +3.3pp
  contextual-lift claim and the ceiling result may be carried above
  importance 5. Trust may promote per ADR-008.

  **FAIL verdict (|Δ| > 0.05 OR CI_upper_abs > 0.05 with point > 0.05)**:
  memorization signal confirmed. **All EXP-044 arms capped at importance
  ≤ 5 permanently**; F-035 carries the contamination caveat.

  **INCONCLUSIVE verdict (point ≤ 0.05 but CI_upper_abs > 0.05, OR
  effective perturbation rate below floor)**: n or perturbation strength
  insufficient; re-dispatch with a repaired paraphrase channel OR accept
  the importance-5 cap.

### Secondary observational reports (NOT gates)

- **Per-stratum Δ**: `|recall@10(orig) − recall@10(perturbed)|` per
  query-type stratum. Reveals whether a single stratum drives the
  aggregate.
- **Per-perturbation-channel Δ**: `entity_rename` Δ and
  `synonym_paraphrase` Δ reported separately from the `best`-channel
  aggregate, to expose which channel (if either) carries signal given
  the degraded paraphrase field.
- **Effective perturbation rate**: fraction of scored rows whose
  perturbed text differs from the original. A low rate makes the probe
  weak rather than clean (see §Kill criteria).
- **Naive ceiling check**: orig-arm mean recall@10 vs F-035's reported
  0.933. A large gap flags embedder/index drift (Kill criteria).

## Success / failure criteria

H1 is the only gate. Verdict mechanics:

| verdict | rule | EXP-044 / F-035 consequence |
|---|---|---|
| **PASS** | \|Δ\| ≤ 0.05 AND 95% paired-bootstrap CI_upper_abs(Δ) ≤ 0.05 | contamination cap lifts; F-035 promotion above importance 5 unblocked; trust may promote per ADR-008 |
| **FAIL** | \|Δ\| > 0.05 OR CI_upper_abs > 0.05 with point > 0.05 | all EXP-044 arms capped importance ≤ 5 permanently; F-035 carries the contamination caveat |
| **INCONCLUSIVE** | point ≤ 0.05 but CI_upper_abs > 0.05, OR effective perturbation rate < floor | n / perturbation-strength insufficient; re-dispatch with a repaired paraphrase channel OR accept the cap |

This is the only success/failure criterion this EXP defines. Secondary
reports do not promote or demote the verdict.

## Kill criteria

- **Effective perturbation rate < 0.25**: the perturbed arm is a near
  no-op on too many rows; a |Δ| ≈ 0 PASS would be uninformative. The
  runner forces **INCONCLUSIVE** and names the degraded paraphrase
  channel as the cause. (Measured at authoring time on the `best`
  channel: **56 of 208** scored rows actually differ from the original
  — 51 applied entity-renames that change the text + 5 real paraphrases
  — an effective rate of **0.269**, just above the 0.25 floor. This
  probe is expected to run near the floor; the verdict text must state
  this explicitly.)
- **Unmatched `query_id`s without `--drop-unmatched`**: the runner
  halts and lists them (fail-loud gold-join). Dispatch clears the one
  known orphan with `--drop-unmatched`.
- **Naive ceiling drift**: orig-arm mean recall@10 deviates > 0.05
  absolute from F-035's 0.933 → halt; the embedder digest or the
  `/home/user/db/kb/lab-self` index has drifted and the comparison is not
  apples-to-apples with F-035.
- **KB index missing**: `/home/user/db/kb/lab-self/index` absent → halt
  before the loop (the runner checks up front).
- **Corpus shape error**: `probe-corpus.jsonl` < 100 scored pairs after
  the join/drop → halt; below the amendment floor.

## Confounders to control

- **Same gold, both arms**: orig and perturbed rows are scored against
  the identical `expected_doc_path`, so any Δ is attributable to the
  query-side perturbation, not a gold difference.
- **Deterministic retrieval**: pinned index + pinned embedder → the
  single-seed retrieval is reproducible; bootstrap over rows supplies
  the CI. Re-embedding to a new index invalidates the F-035 comparison.
- **Paired-by-row bootstrap**: the delta CI resamples paired rows, not
  arms independently, so the CI reflects the within-row correlation.
- **Perturbation attribution**: per-channel deltas are reported so a
  degraded paraphrase channel cannot masquerade as "no contamination".

## Reproduction

```bash
# 1. Register the plan (this file)
lab exp register docs/exp/EXP-044-PROBE-001-lab-self-contamination-probe.md

# 2. Corpus already on disk from the generator:
#    analysis/exp-044/probe-corpus.jsonl (209 pairs, 2026-06-26)

# 3. DISPATCH (bare — no container; pure retrieval via the local
#    embedder; yields on gpu_busy). --drop-unmatched clears the one
#    known orphan id; default perturbation channel = best.
~/scripts/lab-dispatch scripts/exp044_probe.py -- --drop-unmatched

# 4. Outputs:
#    analysis/exp-044/probe-result.json   per-pair + aggregate + verdict
#    analysis/exp-044/probe-result.md     human-readable verdict

# 5. F-035 update (post-verdict edit, not a new finding):
#    - PASS: contamination cap lifts; importance may exceed 5.
#    - FAIL: all EXP-044 arms capped importance <= 5 permanently.
#    - INCONCLUSIVE: repair the paraphrase channel + re-dispatch, or
#      accept the importance-5 cap.
```

## Pre-mortem

It's later and this probe was uninformative. Plausible reasons:

- **Risk (most likely)**: the paraphrase channel is 204/209 degraded, so
  the `best` channel's effective perturbation rate lands near 0.28 and
  the aggregate Δ is dominated by the 155 no-op rows → a trivial PASS.
  **Mitigation**: the effective-perturbation-rate floor forces
  INCONCLUSIVE below 0.25 and the verdict text names the cause; the
  proper fix is re-running `lab_self_queries_perturbed_twin.py` with a
  working paraphrase driver, then re-dispatching this runner unchanged.
- **Risk**: the naive arm is at the 0.933 ceiling, so recall@10 is 1 on
  almost every row for both arms and the perturbation cannot move it —
  a ceiling-masked PASS. **Mitigation**: report the orig-arm mean vs
  0.933; if both arms are at-ceiling, the verdict text states "probe
  cannot detect a delta at this ceiling" rather than claiming clean.
- **Risk**: embedder/index drift since F-035 → orig recall diverges
  from 0.933. **Mitigation**: the ceiling-drift Kill criterion halts.
- **Risk**: the single orphan id silently drops without notice.
  **Mitigation**: fail-loud by default; the drop is explicit
  (`--drop-unmatched`) and recorded in the result JSON.

## Out of scope

- The contextual / rerank / HyDE arms' own contamination — arm-naive is
  the declared load-bearing arm per EXP-044 §Contamination posture; the
  amendment gates on it.
- Repairing the corpus / paraphrase generator. This EXP does **not**
  modify `scripts/lab_self_queries_perturbed_twin.py`; a degraded
  channel is surfaced, not fixed here.
- N≥8 seed replication — retrieval is deterministic (see §Matrix).

## Followups gated on this result

- **PASS**: F-035 contamination cap lifts; the +3.3pp contextual lift
  and ceiling result may be carried above importance 5; trust may
  promote per ADR-008.
- **FAIL**: all EXP-044 arms capped importance ≤ 5 permanently; F-035's
  contamination caveat is made explicit.
- **INCONCLUSIVE**: repair the paraphrase channel in the corpus
  generator, re-run it, re-dispatch this runner unchanged; OR accept the
  importance-5 cap.

## Files

- `scripts/exp044_probe.py` — the runner (this EXP's deliverable).
- `scripts/exp044_rag_bakeoff.py` — source of `run_arm_naive` +
  doc-path recall scoring (reused, **not modified**).
- `scripts/lab_self_queries_perturbed_twin.py` — corpus generator
  (already landed; **not modified**).
- `docs/exp/_data/lab-self-queries-v0.1.yaml` — source suite (gold
  re-join origin).
- `analysis/exp-044/probe-corpus.jsonl` — paired corpus input.
- `analysis/exp-044/probe-result.json`, `analysis/exp-044/probe-result.md`
  — post-run outputs.

## Amendments

(none — pre-reg this commit)
