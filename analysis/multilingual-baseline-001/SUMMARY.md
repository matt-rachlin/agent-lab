# MULTILINGUAL-BASELINE-001 analysis (retro-readout 2026-07-08)

Sweep completed 2026-06-18 (experiment_id 106, 60/60 cells `done`) but was
never scored or read out. This analysis was computed 2026-07-08 from the
Postgres cell index + MinIO traces. **Scoring had never run: `eval_results`
has 0 rows for all 60 runs, and no MLflow experiment/run was ever created**
(`experiments.mlflow_experiment_id` empty, all `mlflow_run_id` empty). The
deterministic axes were recomputed mechanically here using the repo's own
evaluators (`multilingual_substring`, `citation_url_check`,
`forbidden_inventions_check`); the `llm_judge_research_grounded` axis was
NOT run (analysis-only pass; no model loaded). The pre-registered pass
definition (all deterministic axes + judge >= 0.7) is therefore **not
computable**; mechanical pass is an upper bound on it.

## Headline (pre-registered gates, mechanical scoring, 30 matched cells)

| H | Metric | Gate | Value | CI 95% (Wilson) | Verdict |
|---|---|---|---|---|---|
| H1 | mean pass-rate | >= 0.30 AND Wilson lo >= 0.20 | **0/30 = 0.00** | [0.000, 0.114] | FAIL — but see INVALID below |
| H2 | var(per-language means) | <= 0.20 | 0.00 (all langs 0.00) | — | vacuous PASS (meaningless at all-zero) |
| H3 | \|tool-use − reasoning\| | <= 0.10 | 0.00 − 0.00 = 0.00 | — | vacuous PASS (meaningless at all-zero) |

**The pre-registered kill criterion "0/30 cells pass → the wiring is broken
end-to-end; stop and amend" fired.** The correct reading is **RUN INVALID**,
not REFUTED: cell-level inspection attributes the zero to infrastructure and
rubric defects, not to the model (per the F-032 lesson — the cell-level data
refutes the headline verdict).

## Root causes of the 0/30 (all four verified in traces / rubrics)

1. **Sandbox egress was dead for the whole sweep.** All 14 tool invocations
   across the 15 matched tool-use cells failed: `web_search` →
   `[Errno 101] Network is unreachable`; `fetch_url` → `blocked url
   (non-public host or bad scheme)` even for `https://en.wikipedia.org/...`.
   4 cells made no tool call at all. 0 tool calls succeeded, so
   `citation_url_check` could not pass except from parametric memory.
2. **Reasoning rubrics are self-contradictory.** `forbidden_inventions` for
   the 5 stepwise-reasoning tasks contain numbers from the prompt itself
   and/or the *correct intermediate steps* the prompt explicitly demands be
   shown. Examples: reason-de forbids "50" (in the prompt) and "24"/"96"
   (the correct per-day and 4-day totals); reason-es forbids "120"
   (60 km/h x 2 h — required working); reason-fr forbids "120" and "103"
   (both correct intermediates). A correct, instruction-following answer
   cannot pass this axis.
3. **Scorer digit-anchoring bug in CJK context.** `multilingual_substring`
   anchors Latin/digit needles with `(?<!\w)...(?!\w)`; the Japanese counter
   `冊` is a `\w` character, so the correct `121冊` never matches needle
   "121". All 3 reason-ja cells contain the correct answer `121冊` and were
   scored 0.5. (The same anchoring quirk is why forbidden "150"/"183"
   *didn't* fire on ja — `150冊` doesn't match either.)
4. **Thousands-separator brittleness.** tooluse-ja seed 1 answered
   `3,776メートル` **with a correct ja.wikipedia.org citation from memory**
   (0 tool calls) — needle "3776" fails on the comma.

## Salvageable mechanical signal — answer-substring axis only

Final-answer correctness (all `answer_substrings` matched), 30 matched cells:

| Slice | Pass | Rate | Wilson 95% |
|---|---|---|---|
| Overall | 16/30 | 0.533 | [0.361, 0.698] |
| Stepwise-reasoning | 12/15 | 0.800 | [0.548, 0.930] |
| — corrected for scorer bug #3 (ja = 121冊 correct, verified all 3 seeds) | 15/15 | 1.000 | — |
| Tool-use (with dead tools; parametric memory only) | 4/15 | 0.267 | [0.109, 0.520] |

Per-language (substring axis, matched cells, n=6 each): en 0.50, es 0.67,
fr 1.00, de 0.50, ja 0.00 (ja is entirely scorer-bug #3/#4; corrected ja is
3/6 with the reasoning half perfect). Variance of the 5 uncorrected language
means: 0.131 (<= 0.20).

Directional (NOT pre-registered, NOT citable): the model solved multilingual
stepwise arithmetic essentially perfectly in all 5 languages, and the
tool-use failures are un-attributable because the tools never worked.

## Surprises / flags

1. **Judge gap** — `kimi-k2.6-cloud` judge axis never applied; 0
   `eval_results` rows for the sweep. Deliberately not run in this
   retro-analysis (no dispatch / no model load); pre-registered pass
   definition remains uncomputed.
2. **No MLflow record exists** for this sweep at all (no experiment, no run
   ids) — nothing to cite from the scoreboard side.
3. **60 cells ran, not 30.** The pre-reg assumed the runner skips
   config x task pairs whose scaffold doesn't match; it ran the full
   cross-product instead. The 30 mismatched cells (react-on-reasoning,
   single_turn-on-tool-use) are excluded from the headline per the pre-reg
   analysis population and also scored 0/30 mechanically.
4. **Trajectory footer `score: 1.0` on all 60 cells** — disagrees with the
   mechanical verdict on 60/60. It is not an eval score; treat the footer
   score field as meaningless for this sweep.
5. **Seeds are near-degenerate at temperature 0.0** — 9/10 tasks produced
   identical axis scores across all 3 seeds (exception:
   tooluse-es, 0/1/0). Effective replication is ~1, below even the
   pre-registered N=3.

## Trust / citability

- N=3 pre-registered (below ADR-004 N>=8, declared); all cells
  `trust_level: raw`; kill criterion fired → **no hypothesis verdict from
  this run may ground a finding**. Importance cap per pre-reg (<=5) is moot:
  the run is invalid as a measurement.

## Recommended amendment before re-dispatch (EXP-MULTILINGUAL-01 amend or -01b)

1. Fix sandbox egress for `web_search`/`fetch_url` (route via lab-web-egress;
   verify with a 1-cell smoke that a wikipedia fetch succeeds).
2. Re-author reasoning `forbidden_inventions` to contain only *wrong* final
   answers absent from prompt and correct working.
3. Fix `multilingual_substring` digit-needle anchoring adjacent to CJK
   word-chars (and consider separator-tolerant digit matching).
4. Apply the judge axis (or drop it from the pass definition explicitly).
5. Re-dispatch at N=8 (ADR-004) with temperature > 0, or drop the seed
   dimension honestly at temp 0.

## Source artifacts

- Sweep slug: MULTILINGUAL-BASELINE-001 (experiment_id 106)
- Pre-reg: `docs/exp/EXP-MULTILINGUAL-01-baseline.md`
  (plan_git_sha `31586cb331528ddf2c625f5d0d554fe0cf03bff9`)
- Sweep config: `conf/sweep/multilingual-baseline-v0.1.yaml`
- Cell records: 60 `done` rows in `experiment_runs` (Postgres db `lab`),
  ran 2026-06-18 20:03–20:20 ET
- Traces: MinIO `s3://lab/runs/2026-06/19/<run_id>/trajectory.jsonl`
- MLflow run_ids: none exist (see flag #2)
- Per-cell axis table: `analysis/multilingual-baseline-001/per-cell.csv`
- Machine-readable stats: `analysis/multilingual-baseline-001/summary-stats.json`
- Example evidence run_ids: tooluse-en seed1 `ace98ea0e34ad4b10c399b5b`
  (both tool calls errored, no answer); tooluse-ja seed1
  `446e2e24b3f59a1ca2d54552` (correct cited answer, failed on comma);
  reason-ja seed1 (correct 121冊, failed on anchor bug).
