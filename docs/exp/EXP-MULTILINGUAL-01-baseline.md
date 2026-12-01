---
doc_id: exp-multilingual-01-baseline
title: 'EXP-MULTILINGUAL-01: MULTILINGUAL-BASELINE-001 — qwen3-14b-q4 baseline on pbs-multilingual-v0.1'
zone: lab
kind: exp
status: complete
owner: m
created: '2026-06-17'
last_updated: '2026-07-10'
last_verified: '2026-06-17'
tags:
- lab
- exp
- multilingual
- baseline
- tool-use
- stepwise-reasoning
- adr-004
- pre-registered
depends_on:
- kind: doc
  target: adr-004-reliability-discipline
- kind: doc
  target: adr-009-scoreboard-objective
- kind: code
  target: docs/exp/_data/pbs-multilingual-v0.1.yaml
- kind: code
  target: packages/lab-eval/src/lab/eval/builtin/multilingual_substring.py
- kind: code
  target: conf/sweep/multilingual-baseline-v0.1.yaml
- kind: doc
  target: exp-035-stats-consultant-vs-baseline
- kind: doc
  target: f-015-judge-calibration
---

# EXP-MULTILINGUAL-01: qwen3-14b-q4 baseline on pbs-multilingual-v0.1

Date created: 2026-06-17
Pre-registered: this commit
Status: ran 2026-06-18 (60/60 cells done); retro-readout 2026-07-08 —
**RUN INVALID** (pre-registered kill criterion "0/30 cells pass" fired;
see Results below)

## Background

The lab's task suites to date — `pbs-comp-research-v0.1`, `pbs-stats-v0.1`,
`bfcl-v3-ast`, `swe-bench-mini` — are English-only. Local generalists
trained with multilingual data (qwen3-14b-q4, gpt-oss-120b-cloud) plausibly
generalize to non-English inputs without prompt translation, but no
lab evidence exists. EXP-MULTILINGUAL-01 lays down the floor measurement:
**does qwen3-14b-q4 keep working when the user's question is in a non-English
language?**

This is a *baseline* experiment, not a comparison. We are not yet asking
"is model A better than model B at multilingual." We are asking:

- (H1) Does qwen3-14b-q4 cross the 30% pass threshold at all on
  hand-curated multilingual prompts?
- (H2) Is performance uniform across languages, or does some single
  language collapse (a sign of training-data imbalance)?
- (H3) Is the model equally usable across task *types* (tool-use vs
  stepwise reasoning) when the input is multilingual?

A negative result here informs the deployable agent boundary: if H1
fails, the lab's `react` scaffold cannot ship as a multilingual front
door without a translation layer.

## Implementation prerequisites

- [x] Task suite frozen at `docs/exp/_data/pbs-multilingual-v0.1.yaml`
      (10 hand-curated tasks; landed with this pre-reg commit).
- [x] Scorer `multilingual_substring` (NFKC-normalising deterministic
      substring check) landed at
      `packages/lab-eval/src/lab/eval/builtin/multilingual_substring.py`.
- [x] Sweep YAML `conf/sweep/multilingual-baseline-v0.1.yaml` (dispatch-gated).
- [ ] Pre-reg row registered in the `experiments` table
      (`plan_git_sha` populated from this commit).
- [ ] 1-cell smoke per config before full dispatch.

## Hypothesis

- **H1 (cross-language floor)**: qwen3-14b-q4 mean pass-rate across the
  full 10-task `pbs-multilingual-v0.1` suite is ≥ **0.30**. This is a
  modest floor — well below the model's English performance on
  `pbs-stats-v0.1` (~0.45 in EXP-035 baselines) but above random
  chance — chosen so that *passing* H1 still leaves room for a real
  improvement story in follow-up experiments.
- **H2 (language uniformity)**: the variance of per-language mean
  pass-rates is ≤ **0.20** across {English, Spanish, French, German,
  Japanese}. Operationally this rules out the failure mode "the model
  passes English fine but completely collapses on Japanese (or
  any single language)." Computed as
  `var({mean(language_i) for i in 5})` over the 5-language vector
  of per-language means.
- **H3 (task-type parity)**: |mean(tool-use) − mean(stepwise-reasoning)|
  ≤ **0.10**. If reasoning tasks pass at 0.6 but tool-use at 0.1 (or
  vice-versa), the model's multilingual ability is task-shape-fragile;
  the deployable agent would need separate routing per task type.

## Method

### Task suite — `pbs-multilingual-v0.1`

10 hand-curated tasks at `docs/exp/_data/pbs-multilingual-v0.1.yaml`,
frozen at this pre-reg commit. Shape:

- 5 languages × 2 task types = 10 cells of unique (language, type).
- Tool-use tasks (5): citation-required questions; rubric checks
  language-specific answer substrings + `wikipedia.org` citation
  (subdomain match handles per-language Wikipedia editions).
- Stepwise-reasoning tasks (5): small-integer arithmetic word
  problems; rubric checks the exact integer answer + a couple of
  common-mistake `forbidden_inventions`.

Pre-registered scope clarification: the suite is intentionally
*small and easy by design*. EXP-MULTILINGUAL-01 establishes the floor
under hand-verified conditions; harder suites (idiom translation,
technical terminology, longer-form citation) are EXP-MULTILINGUAL-02+
*if* H1 lands.

### Arms

Single arm: **qwen3-14b-q4** with `extra.think=False`.

- For the 5 tool-use tasks: `scaffold=react`, `max_turns=6`,
  `tool_budget=8`, tools = `{web_search, fetch_url}`.
- For the 5 stepwise-reasoning tasks: `scaffold=single_turn` (no
  tools needed; small-integer arithmetic).

The runner's `_is_agent_cell()` triage routes each task to the
correct scaffold from the task's `max_turns` + `tools` payload, so
both configs share the same model.

### Model picks

`qwen3-14b-q4` — the lab's local 14B headline generalist (Q4_K_M GGUF
via llama-swap). Justification: this is the largest local model whose
multilingual capacity has been informally observed
but never quantified on a frozen suite. The 14B size lets a single
GPU lease serve the full sweep without `--lowvram`.

GPT-oss-120b-cloud is *out of scope this turn* per the pre-reg
boundary — that's EXP-MULTILINGUAL-02. Adding it here would conflate
a baseline question with a cloud-vs-local comparison.

### Seeds and N

- 10 tasks × 3 seeds × 2 configs (but each task only runs in 1
  config matching its scaffold) = 10 × 3 = **30 cells effective**.
  (60 if we wrote a literal cross-product; the runner skips
  config × task pairs whose scaffold doesn't match the task shape.)
- Seeds [1, 2, 3]. Pre-reg discipline normally requires N≥8 (ADR-004);
  N=3 is justified as a *floor-measurement run* — we are not yet
  bootstrapping CI claims about precise differences, only checking
  whether the floor exists. If H1 passes at N=3, EXP-MULTILINGUAL-02
  re-runs with N=8 seeds before publishing a finding.
- Expected wall-clock: ~30-40 min on local (tool-use cells dominate
  via web_search latency).

### Scoring

Per task: rubric `type=llm_judge` with `answer_substrings`,
`required_citation_domains` (tool-use), `forbidden_inventions`. The
runner fans these axes into three deterministic scorers
(`multilingual_substring`, `citation_url_check`,
`forbidden_inventions_check`) plus the
`llm_judge_research_grounded` axis for prose quality.

Pass threshold: all three deterministic axes hit + judge prose
quality ≥ 0.7 = pass for that cell.

Pass-rate per task = `mean({pass | seed in [1,2,3]})`. Per-language
mean = mean of 2 task-rates (one tool-use + one reasoning). Suite
mean = mean of 10 task-rates.

### Judge

`kimi-k2.6-cloud` (alt-family per F-015 — avoids qwen-judging-qwen
bias). The judge is given the prompt and rubric in the target
language; the judge itself is multilingual-capable per Moonshot's
public model card.

### Statistical analysis

- H1: report `mean ± SE` over the 30 cells. H1 confirms iff
  point estimate ≥ 0.30 AND lower bound of 95% Wilson CI ≥ 0.20.
  (Wilson over a Bernoulli-aggregated pass count, not bootstrap;
  the N is too small for a meaningful paired bootstrap here.)
- H2: report `var(per-language means)`. H2 confirms iff variance
  ≤ 0.20. (Sample variance over 5 means; no inferential test —
  this is a descriptive guardrail.)
- H3: report `|mean(tool-use) − mean(reasoning)|`. H3 confirms
  iff |diff| ≤ 0.10.
- No multiple-comparison correction (3 hypotheses, distinct
  claims, descriptive guardrails not significance tests).

## Success / failure criteria

- **CONFIRMED**: H1 + H2 + H3 all pass. → qwen3-14b-q4 ships as the
  lab's first measured multilingual baseline. Finding F-NNN records
  the floor; EXP-MULTILINGUAL-02 layers in gpt-oss-120b-cloud and a
  harder suite.
- **PARTIAL (H1 + H2, H3 fail)**: floor exists but task-type matters.
  → finding documents that the multilingual shape is reasoning-OK but
  tool-use-fragile (or vice-versa); deployable routes per task type.
- **PARTIAL (H1 + H3, H2 fail)**: floor exists but one language
  collapses. → finding identifies the weak language; deployable
  excludes that language or routes it to cloud.
- **REFUTED (H1 fail)**: the floor doesn't exist. → finding documents
  that multilingual `react` is not deployable from qwen3-14b-q4 alone;
  next step is a translation layer or a stronger model.

## Kill criteria

- **Sweep wall-clock > 4 hours** (well beyond the 30-40 min budget):
  kill, investigate. Likely a web_search timeout cascade.
- **0/30 cells pass**: the wiring is broken end-to-end (tool dispatch,
  scorer, judge, or task-payload bug). Stop and amend.
- **Judge refusal rate > 30%**: kimi-k2.6 refusing to judge
  non-English prose invalidates the scoring axis; re-pick judge
  (consider glm-5.1-cloud) and amend.

## Out of scope

- **Cloud vs local comparison**. EXP-MULTILINGUAL-02 if H1 lands.
- **Harder multilingual suites**. Idiom, technical-terminology,
  long-form citation, transliteration — all gated on H1 passing.
- **More than 5 languages**. Arabic, Chinese, Hindi, Portuguese,
  Russian are explicit out-of-scope; the 5 chosen here are the
  broadest-supported set per qwen3 public model card.
- **N≥8 seeds**. ADR-004 amendment for "floor-measurement runs" not
  yet authored; this exp's findings will not be cited above
  importance 5 until N≥8 follow-up lands.
- **Contamination probe**. The 10 prompts are common-knowledge
  questions; any leading model will have seen Wikipedia content on
  Eiffel-Tower-height and Berliner-Mauer-Fall. This is acceptable
  for a *floor* measurement (we want the model to know these
  things); for a competence claim above importance 5, a paired
  orig/perturbed run with novel facts is required.

## Followups gated on this result

- **CONFIRMED → EXP-MULTILINGUAL-02**: add gpt-oss-120b-cloud as a
  second arm; add a harder suite (idiom + technical terminology);
  re-run at N=8 seeds. Goal is to identify whether the deployable
  multilingual agent should ship at 14B local or cloud-tier-1.
- **PARTIAL → EXP-MULTILINGUAL-01b**: a targeted re-run isolating
  the failing axis (single language or single task type), to
  determine whether the failure is model-side or rubric-side.
- **REFUTED → ADR amendment**: the lab's deployable scope is
  English-only at the current local stack; cloud routing is
  required for non-English questions.

## Results — retro-readout 2026-07-08 (sweep ran 2026-06-18): RUN INVALID

The sweep ran to completion on 2026-06-18 (experiment_id 106, 60/60 cells
`done`, 20:03–20:20 ET) but was never scored: **`eval_results` has 0 rows
for all 60 runs — neither the deterministic axes nor the kimi-k2.6 judge
were ever applied — and no MLflow experiment or run ids were ever created**
(the mirror row's `mlflow_experiment_id` is empty; there are no MLflow
run ids to cite). This readout was computed 2026-07-08 by re-running the
three deterministic evaluators mechanically over the MinIO traces (no
model loaded, judge axis deliberately not run). Full analysis:
`analysis/multilingual-baseline-001/SUMMARY.md` (+ `per-cell.csv`,
`summary-stats.json`).

### Verdicts (mechanical scoring, 30 matched cells)

| H | Gate | Value | Verdict |
|---|---|---|---|
| H1 | mean ≥ 0.30 AND Wilson lo ≥ 0.20 | 0/30 = 0.00, Wilson [0.000, 0.114] | FAIL mechanically → **INVALID** (kill criterion) |
| H2 | var(per-lang means) ≤ 0.20 | 0.00 (all-zero vector) | vacuous — **NOT EVALUABLE** |
| H3 | \|tool − reasoning\| ≤ 0.10 | 0.00 (all-zero) | vacuous — **NOT EVALUABLE** |

The pre-registered kill criterion **"0/30 cells pass: the wiring is broken
end-to-end… Stop and amend"** fired. Cell-level inspection confirms the
zero is infrastructure- and rubric-side, not model-side, so the run is
**INVALID as a measurement of H1–H3** (not REFUTED):

1. **Dead sandbox egress**: all 14 tool invocations across the 15 matched
   tool-use cells failed (`web_search` → `[Errno 101] Network is
   unreachable`; `fetch_url` → egress-blocked even for en.wikipedia.org).
   No citation was ever fetchable.
2. **Self-contradictory reasoning rubrics**: `forbidden_inventions` on all
   5 reasoning tasks include prompt numbers and/or correct intermediate
   steps the prompt requires be shown (e.g. reason-es forbids "120" =
   60 km/h × 2 h).
3. **Scorer digit-anchoring bug (CJK)**: `multilingual_substring` needle
   "121" cannot match the correct `121冊` (counter 冊 is `\w`); all 3
   reason-ja cells actually contain the correct answer.
4. **Thousands-separator brittleness**: tooluse-ja seed 1 gave the correct
   `3,776メートル` with a correct ja.wikipedia.org citation from memory;
   needle "3776" missed on the comma.

### Salvageable directional signal (NOT pre-registered, NOT citable)

Answer-substring axis alone: 16/30 overall (Wilson [0.361, 0.698]);
stepwise-reasoning 12/15 mechanical and **15/15 after correcting scorer
bug #3 by hand-inspection** — the model solved multilingual arithmetic in
all 5 languages at every seed; tool-use 4/15 under dead tools (parametric
memory only, un-attributable).

### Additional flags

- 60 cells ran, not the 30 the pre-reg expected — the runner did NOT skip
  mismatched config × task pairs; the extra 30 cross-product cells are
  excluded from the headline.
- Trajectory footer `score: 1.0` on all 60 cells is a placeholder that
  disagrees with mechanical scoring 60/60 — do not trust it.
- Seeds near-degenerate at temperature 0.0: 9/10 tasks scored identically
  across all 3 seeds (effective replication ~1, below even the declared
  N=3, which itself is below the ADR-004 N≥8 bar).
- All cells remain `trust_level: raw`. **No finding may be grounded on
  this run.**

### Disposition

Per the kill-criterion clause: stop and amend. Before any re-dispatch
(EXP-MULTILINGUAL-01 amendment or -01b): fix sandbox egress for
`web_search`/`fetch_url` (verify with a 1-cell smoke), re-author the
reasoning `forbidden_inventions`, fix the `multilingual_substring`
CJK-adjacent digit anchoring, apply (or explicitly drop) the judge axis,
and re-dispatch at N=8 with temperature > 0.

## Amendment 2026-07-08 — four fixes + MULTILINGUAL-BASELINE-002 re-dispatch design

This amendment records the code/task/config fixes for the four defects the
retro-readout attributed the invalid 0/30 to, and pre-registers the corrected
re-dispatch as **MULTILINGUAL-BASELINE-002** (001 stays on the record as the
invalidated run). No new hypotheses; H1–H3 and their gates are unchanged. The
only *scoring* change is the judge-axis drop (below), which the pre-reg's
kill-criterion clause explicitly invited ("apply (or explicitly drop) the
judge axis").

### Fix #1 — `multilingual_substring` CJK-adjacent digit anchoring (scorer)

`packages/lab-eval/src/lab/eval/builtin/multilingual_substring.py`. The
whole-word anchor used `(?<!\w)…(?!\w)`; Python's `\w` includes CJK
ideographs and kana, so needle `121` could not match the correct `121冊`
(counter 冊 is `\w`) and `3776` could not match `3776メートル`. The anchor now
uses an ASCII-only word class `[A-Za-z0-9_]`, so a Latin/digit needle is still
blocked inside a longer Latin/digit token (`Mauer` in `Mauerwerk`, `121` in
`1210`) but a CJK/kana neighbour no longer counts as a boundary. Pure-digit
needles additionally get a separator-tolerant retry that folds thousands
separators sitting between two digits (comma, thin/narrow/figure no-break
space, apostrophe, U+066C) — so `3776` matches `3,776メートル` / `3 776` /
`3'776`. `'.'` is deliberately NOT folded (decimal-ambiguous). Regression tests
cover the exact readout failures (reason-ja `121冊`, tooluse-ja `3,776メートル`)
at `tests/unit/test_multilingual_substring.py`.

### Fix #2 — reasoning `forbidden_inventions` re-authored (rubrics)

`tasks/pbs-multilingual-v0.1/multilingual.yaml` (now the canonical suite; see
Fix #3 note on suite location). The forbidden lists on all 5 stepwise-reasoning
tasks contained prompt numbers and/or the correct intermediate steps the prompt
demands be shown, so any correct instruction-following answer failed the
forbidden axis (`forbidden_inventions_check` anchors with `(?<!\w)…(?!\w)` and
plain-lowercases). Re-authored to forbid only genuine wrong final answers absent
from both the prompt and the correct working. Old → new:

| task | old forbidden | new forbidden | reason |
|---|---|---|---|
| reason-en | `11, 9, 12` | `24, 17` | 12 = prompt; 9 = intermediate (12−3); 11 replaced by wrong-op finals |
| reason-es | `120, 180, 300` | `150, 180, 300` | 120 = intermediate (60×2); +150 = wrong add (60+90) |
| reason-fr | `120, 152, 103` | `152, 88` | 120 & 103 = intermediates; +88 = wrong op (120−32) |
| reason-de | `50, 96, 24` | `146, 22` | all three invalid (50 = prompt; 96, 24 = intermediates); new = add-instead-of-subtract (96+50), 3-day off-by-one (8×3×3−50) |
| reason-ja | `150, 100, 183` | `245, 41` | 150 = prompt; 183 = intermediate (103+80); 100 arbitrary; new = 183+62, 103−62 |

Verified mechanically: a correct step-by-step answer (restating the problem and
showing intermediates) now passes BOTH the answer-substring and forbidden axes
in all 5 languages, while the invented wrong finals still fire the forbidden
gate.

### Fix #3 — sandbox egress (tasks + one reported out-of-scope change)

Root cause (traced through the code, not just the traces): the agent cell
derives its egress allowlist from the **task's** `sandbox.network`
(`lab.sweep.runner.agent_cell` → `lab.agent.sandbox.Sandbox`). The 001 suite set
no `network` field, so it defaulted to `"none"` and nothing resolved inside the
container. Consequently:

- `fetch_url` → `_safe_http.safe_get` → `is_public_host(host)` calls
  `socket.getaddrinfo`, which failed for `en.wikipedia.org` (no DNS route),
  returning `False` → the tool raised `blocked url (non-public host or bad
  scheme)` — the exact readout string, and **not** an SSRF misconfig.
- `web_search` hit its default `LAB_SEARXNG_URL=http://localhost:8888`, which
  inside the container is the container's own loopback → `[Errno 101] Network
  is unreachable`.

Task-side fix (in scope, applied): each tool-use task now lists the five
Wikipedia edition hosts in `sandbox.network`. `lab.agent.sandbox` host-resolves
each at container start and pins it into `/etc/hosts` (`--add-host`) over the
default rootless bridge, with DNS pinned to a dead loopback — so
`fetch_url("https://<lang>.wikipedia.org/…")` now succeeds and the
`citation_url_check` axis is reachable (the model constructs + fetches the
article URL directly). This is the load-bearing egress fix for the citation
requirement.

Out-of-scope change (REPORTED, not applied): `web_search` needs a reachable
SearXNG. The `lab-searxng` container listens on `:8080` on the
`services_default` podman network, but `lab.agent.sandbox` hard-codes
`--network=podman` (the default rootless bridge), so `lab-searxng` is not
reachable by name and its host publish is `127.0.0.1:8888` (host-loopback,
unreachable from the container). **The runner-side change required is: join the
agent-cell sandbox to `services_default` (or otherwise make SearXNG reachable)
so `LAB_SEARXNG_URL=http://lab-searxng:8080` resolves.** The task env is already
set to that value in anticipation; until the runner change lands, `web_search`
fails gracefully (`[{error}]`) and `fetch_url` carries the citation axis. Note:
this is NOT the WEB_EGRESS_PROXY_TOKEN/squid path — the 407s in
`podman logs lab-web-egress` belong to a different (web-operator/ADR-052)
experiment; the multilingual tools do not route through the squid proxy at all.
Ship gate for the re-run: a 1-cell tool-use smoke that confirms a live Wikipedia
fetch returns HTTP 200 before the full dispatch.

Suite-location note: the corrected suite is authored at
`tasks/pbs-multilingual-v0.1/multilingual.yaml` (what the registry loads;
upserts by `(suite, slug)`). The frozen `docs/exp/_data/pbs-multilingual-v0.1.yaml`
snapshot is left untouched as the 001 pre-registration artifact.

### Fix #4 — judge axis dropped; N=8, temperature 0.7

- **Judge axis dropped for MULTILINGUAL-BASELINE-002.** The pass definition for
  the re-run is **all deterministic axes only** (`multilingual_substring` +
  `citation_url_check` + `forbidden_inventions_check`); the
  `llm_judge_research_grounded` prose axis is removed. Rationale: H1–H3 are
  claims about correctness / citation / task-type parity, all mechanically
  scorable; the prose-quality gate was never central to any hypothesis, never
  ran in 001, and adding a cloud judge reintroduces the F-015 /
  reasoning-prompt-surface calibration burden for no hypothesis-level gain. If a
  future *competence* claim above importance 5 needs prose quality, use
  `glm-5.2-cloud` as the judge **with a per-model decoding-surface calibration
  caveat** (calibrate the judge's honest-prose surface before trusting its
  scores cross-language) — that is an EXP-MULTILINGUAL-02 concern, not this
  baseline.
- **N=8 seeds** (ADR-004), up from the 001 floor-run N=3.
- **temperature 0.7** (house precedent for agent sweeps: `smoke.yaml`,
  `exp-036`, `exp-047`). 001 ran at temperature 0.0 where 9/10 tasks were
  seed-degenerate (effective replication ~1); 0.7 gives the 8 seeds genuine
  variation so the Wilson CI is meaningful.
- Config: `conf/sweep/multilingual-baseline-v0.1.yaml`, slug
  `MULTILINGUAL-BASELINE-002`.

### Re-dispatch readiness

Ready to dispatch after: (1) register the amendment pre-reg row / `plan_git_sha`;
(2) the reported runner-side SearXNG network join (or an explicit decision to run
fetch_url-only); (3) a 1-cell tool-use smoke confirming a live Wikipedia HTTP-200
fetch. Do NOT dispatch as part of this amendment.
