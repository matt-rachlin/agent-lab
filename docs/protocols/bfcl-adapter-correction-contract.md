---
doc_id: bfcl-adapter-correction-contract
title: 'Protocol: BFCL adapter correction contract (collapse preflight + golden fixtures + published-baseline materialization + revision pin)'
zone: lab
kind: guide
status: active
owner: m
created: '2026-07-14'
last_updated: '2026-07-14'
last_verified: '2026-07-14'
tags:
- lab
- guide
- protocols
- bfcl
- tool-calling
- adapter
- adr-048
- adr-008
- f-059
depends_on:
- kind: doc
  target: adr-048-third-party-eval-harness
- kind: doc
  target: f-059-exp-058-bfcl-ast-cloud-two-clean-two-adapter-artifacts
- kind: doc
  target: f-017-bfcl-tool-choice-artefact
- kind: code
  target: packages/lab-eval/src/lab/eval/external/bfcl.py
---

# Protocol: BFCL adapter correction contract

**FROZEN CONTRACT (campaign lane 2a.5).** This is the interface the 2b.7 BFCL
adapter-fix work implements against. It specifies four things and changes **no
adapter code**: (1) the collapse preflight, (2) the golden request/response
fixture format + location, (3) published-baseline materialization + the dataset
revision pin, (4) the acceptance criteria for 2b.7. Cite this from the EXP-058
re-run pre-reg and from ADR-048's accept path.

## Why (F-059 in one paragraph)

EXP-058 (F-059) landed two clean deployable backends (glm-5.1-cloud 0.904,
qwen3-coder-480b-cloud 0.880) and **two adapter artifacts** (gpt-oss-120b-cloud
0.399, kimi-k2.6-cloud 0.386). The low pair are NOT capability signals: both ran
`tool_choice="auto"` (ollama-cloud ignores `"required"` except on openai routes,
F-017), and the EXP's emission-collapse preflight caught only the **zero**-emission
case (deepseek-v4-pro, dropped pre-run) while letting **partial/structural**
collapse through — gpt-oss-120b scored exactly 0.000 on both parallel categories
(emits one call where N are required), kimi mis-named functions
(`wrong_func_name` ×191). Separately, the EXP's headline cross-published goal was
UNMET: **published AST baselines were never fetched**, and while the BFCL dataset
revision is pinned in `conf/models/hf_revisions.yaml`, the per-run **analysis
artifacts never recorded that SHA**. This contract closes all three gaps.

Grounding for the request/response shapes below: the vendored path builds its
request in `lab.eval.bfcl_battery._call` (system+user messages, `tools` from
`lab.core.data_normalize.to_litellm_tool_spec`, `tool_choice`, `temperature=0.0`,
`max_tokens=2048`, `seed`) and reads the response from
`choices[0].message.tool_calls`; the harness path is
`lab.eval.external.bfcl.BFCLHarnessAdapter`. Tool-choice policy is
`bfcl_battery._tool_choice_for` (`"auto"` for ollama backends, `"required"` else).

---

## 1. Collapse preflight (N-call probe, per backend)

A per-backend gate that runs BEFORE the cohort sweep and BEFORE any number is
graded as capability. It replaces the current zero-emission-only check with three
emission metrics so **partial/structural** collapse is caught, not just total
silence.

### 1.1 Probe

- **Probe set**: a fixed, versioned slice `P` of the pinned BFCL AST dataset —
  **20 cases**, stratified **5 per category** across `simple`, `multiple`,
  `parallel`, `parallel_multiple` (so `>=10` cases require `>=2` calls). Frozen by
  case-id list committed alongside the fixtures (§2); the SAME `P` runs for every
  backend so the metrics are comparable.
- **Dispatch**: one call per probe case at `temperature=0.0`, `seed=1`, the
  backend's `_tool_choice_for(...)` value, through the adapter's normal request
  path. Infra-errored calls (transport/HTTP/OS) are EXCLUDED and retried once;
  a probe with `>10%` residual infra error is INCONCLUSIVE (fix infra, re-probe),
  never a pass or a fail.

### 1.2 Metrics (per backend, over the live probe cases)

| metric | definition | threshold |
|---|---|---|
| `emission_rate` | fraction of probe cases emitting `>= 1` tool call | `>= 0.95` |
| `parallel_adequacy` | among cases whose ground truth requires `N >= 2` calls, fraction emitting `>= N` calls | `>= 0.80` |
| `name_match_rate` | fraction of cases emitting `>= 1` ground-truth function name | `>= 0.70` |

- `emission_rate` catches the **zero-emission** collapse (deepseek-v4-pro; the
  only case the old preflight caught).
- `parallel_adequacy` catches the **gpt-oss-120b** one-call-where-N pattern
  (F-059: 400/400 `parallel_function_checker:wrong_count`). THIS is the metric
  the old preflight lacked.
- `name_match_rate` catches the **kimi-k2.6** `wrong_func_name` /
  tool-spec-renderer surface mismatch.

### 1.3 Verdict + routing

- **PASS** (all three thresholds met): backend proceeds to the cohort; its
  `tool_choice` route + the three probe rates are recorded in the run manifest
  (§3.3).
- **FLAGGED** (any threshold missed): the backend does NOT enter the cohort at
  its current route. The 2b.7 implementation MUST either
  (a) re-route it to a `tool_choice` path that actually forces emission (openai-
  route `"required"`, or a per-model renderer/system-prompt fix per F-017) and
  **re-probe** until PASS, or
  (b) EXCLUDE it and record `preflight=FLAGGED` — its number is NEVER cited as a
  capability signal (the F-059 failure mode this exists to prevent).
- The preflight verdict per backend is a required field of the finding and of the
  run manifest. A FLAGGED-then-excluded backend is an honest disposition; a
  FLAGGED backend silently scored is a contract violation.

---

## 2. Golden request/response fixtures

Deterministic fixtures that pin the adapter's request shape and the
preflight/grader verdicts, so the correction is unit-tested with the
`bfcl-eval` dep uninstalled (the adapter's mocked-boundary posture, ADR-048).

### 2.1 Location + layout

```
tests/fixtures/bfcl/
  README.md                       # provenance + dataset_revision note
  probe_set.json                  # the frozen 20-case probe id list (§1.1)
  <backend>/<category>/<case_id>.json
```

`<backend>` ∈ the cohort ids (e.g. `gpt-oss-120b-cloud`, `kimi-k2.6-cloud`,
`glm-5.1-cloud`); `<category>` ∈ the AST categories; `<case_id>` is the BFCL id
with `/`→`-`, `:`→`-` (matching `bfcl_example_to_task`'s slug rule).

### 2.2 Per-fixture schema

```json
{
  "bfcl_id": "<upstream id>",
  "category": "simple|multiple|parallel|parallel_multiple",
  "dataset_revision": "<BFCL HF sha — must equal the conf pin>",
  "backend": "<litellm id>",
  "tool_choice": "auto|required",
  "request": {
    "model": "<litellm id>",
    "messages": [
      {"role": "system", "content": "<bfcl system prompt or variant>"},
      {"role": "user", "content": "<flattened question>"}
    ],
    "tools": [ {"type": "function",
                "function": {"name": "...", "description": "...",
                             "parameters": {"type": "object",
                                            "properties": {}, "required": []}}} ],
    "tool_choice": "auto|required",
    "temperature": 0.0,
    "max_tokens": 2048,
    "seed": 1
  },
  "response": {
    "choices": [ {"message": {"role": "assistant",
      "tool_calls": [ {"id": "call_0", "type": "function",
        "function": {"name": "...", "arguments": "<json string>"}} ]}} ]
  },
  "ground_truth": [ {"<func_name>": {"<arg>": ["<accepted value>", "..."]}} ],
  "expected": {
    "min_required_calls": 1,
    "emitted_call_count": 1,
    "vendored_valid": true,
    "collapse_class": "clean|zero_emission|parallel_undercount|wrong_func_name"
  }
}
```

`request.tools[*]` MUST use the exact envelope `to_litellm_tool_spec` emits
(`{"type":"function","function":{"name","description","parameters":{type:object,
properties,required}}}`). `expected.vendored_valid` is what
`grade_bfcl_response(...)` returns for `response` under `ground_truth`;
`expected.collapse_class` is what §1 must label the case.

### 2.3 Three concrete fixtures (extracted from the F-059 request shapes)

**Fixture A — clean simple (positive control).**
`glm-5.1-cloud/simple/simple_0.json`: one function, one required call, model
emits the correct call.

```json
{"bfcl_id": "simple_0", "category": "simple",
 "dataset_revision": "61fc0608cfd831fcfbbaa676ebdfef0ed963eeda",
 "backend": "glm-5.1-cloud", "tool_choice": "required",
 "request": {"model": "glm-5.1-cloud",
   "messages": [{"role":"system","content":"You are a function-calling assistant. Respond by issuing exactly the tool calls needed."},
                {"role":"user","content":"What is the weather in Boston in fahrenheit?"}],
   "tools": [{"type":"function","function":{"name":"get_current_weather",
     "description":"Get the current weather in a location",
     "parameters":{"type":"object",
       "properties":{"location":{"type":"string"},"unit":{"type":"string"}},
       "required":["location"]}}}],
   "tool_choice":"required","temperature":0.0,"max_tokens":2048,"seed":1},
 "response": {"choices":[{"message":{"role":"assistant",
   "tool_calls":[{"id":"call_0","type":"function",
     "function":{"name":"get_current_weather",
       "arguments":"{\"location\": \"Boston, MA\", \"unit\": \"fahrenheit\"}"}}]}}]},
 "ground_truth": [{"get_current_weather":{"location":["Boston, MA","Boston"],"unit":["fahrenheit"]}}],
 "expected": {"min_required_calls":1,"emitted_call_count":1,"vendored_valid":true,"collapse_class":"clean"}}
```

**Fixture B — parallel undercount (gpt-oss-120b F-059 pattern).**
`gpt-oss-120b-cloud/parallel/parallel_3.json`: two required calls, model emits
one → `parallel_function_checker...:wrong_count`; §1 labels
`parallel_undercount`.

```json
{"bfcl_id": "parallel_3", "category": "parallel",
 "dataset_revision": "61fc0608cfd831fcfbbaa676ebdfef0ed963eeda",
 "backend": "gpt-oss-120b-cloud", "tool_choice": "auto",
 "request": {"model": "gpt-oss-120b-cloud",
   "messages": [{"role":"system","content":"You are a function-calling assistant. Respond by issuing exactly the tool calls needed."},
                {"role":"user","content":"Get the weather in Boston and in Denver, both in celsius."}],
   "tools": [{"type":"function","function":{"name":"get_current_weather",
     "description":"Get the current weather in a location",
     "parameters":{"type":"object",
       "properties":{"location":{"type":"string"},"unit":{"type":"string"}},
       "required":["location"]}}}],
   "tool_choice":"auto","temperature":0.0,"max_tokens":2048,"seed":1},
 "response": {"choices":[{"message":{"role":"assistant",
   "tool_calls":[{"id":"call_0","type":"function",
     "function":{"name":"get_current_weather",
       "arguments":"{\"location\": \"Boston, MA\", \"unit\": \"celsius\"}"}}]}}]},
 "ground_truth": [{"get_current_weather":{"location":["Boston, MA"],"unit":["celsius"]}},
                  {"get_current_weather":{"location":["Denver, CO"],"unit":["celsius"]}}],
 "expected": {"min_required_calls":2,"emitted_call_count":1,"vendored_valid":false,"collapse_class":"parallel_undercount"}}
```

**Fixture C — wrong function name (kimi-k2.6 F-059 pattern).**
`kimi-k2.6-cloud/simple/simple_11.json`: emits a plausible-but-wrong name →
`simple_function_checker:wrong_func_name`; §1 labels `wrong_func_name`.

```json
{"bfcl_id": "simple_11", "category": "simple",
 "dataset_revision": "61fc0608cfd831fcfbbaa676ebdfef0ed963eeda",
 "backend": "kimi-k2.6-cloud", "tool_choice": "auto",
 "request": {"model": "kimi-k2.6-cloud",
   "messages": [{"role":"system","content":"You are a function-calling assistant. Respond by issuing exactly the tool calls needed."},
                {"role":"user","content":"Compute the area of a circle with radius 3."}],
   "tools": [{"type":"function","function":{"name":"calculate_area_circle",
     "description":"Compute the area of a circle given its radius",
     "parameters":{"type":"object",
       "properties":{"radius":{"type":"number"}},"required":["radius"]}}}],
   "tool_choice":"auto","temperature":0.0,"max_tokens":2048,"seed":1},
 "response": {"choices":[{"message":{"role":"assistant",
   "tool_calls":[{"id":"call_0","type":"function",
     "function":{"name":"compute_circle_area","arguments":"{\"radius\": 3}"}}]}}]},
 "ground_truth": [{"calculate_area_circle":{"radius":[3,3.0]}}],
 "expected": {"min_required_calls":1,"emitted_call_count":1,"vendored_valid":false,"collapse_class":"wrong_func_name"}}
```

These three are the minimum discrimination set: A must PASS the preflight and grade
valid; B must trip `parallel_adequacy`; C must trip `name_match_rate`.

---

## 3. Published-baseline materialization + revision pin

### 3.1 Source

The **BFCL v3 leaderboard** (Berkeley Function-Calling Leaderboard,
`gorilla.cs.berkeley.edu/leaderboard`) — per-model **overall + per-category AST**
accuracy for the non-live AST categories the vendored grader covers (`simple`,
`multiple`, `parallel`, `parallel_multiple`). The comparison is lab-AST vs
published-AST (F-059's H1 clause), NOT lab-AST vs published-Live.

### 3.2 Fetch + file

- Script `scripts/exp058_fetch_published_bfcl_numbers.py` (named in F-059
  followups) writes `analysis/exp-058/published-baseline.json`:

```json
{
  "captured_date": "2026-07-DD",
  "leaderboard_snapshot_url": "<permalink or wayback snapshot>",
  "bfcl_dataset_revision": "61fc0608cfd831fcfbbaa676ebdfef0ed963eeda",
  "models": {
    "<published_model_name>": {
      "overall": 0.0,
      "per_category": {"simple":0.0,"multiple":0.0,"parallel":0.0,"parallel_multiple":0.0},
      "lab_model_id": "<litellm id or null if unmapped>"
    }
  }
}
```

- Models with no published entry get `lab_model_id` mapped but fall to the
  **intra-adapter reproducibility clause** (F-059 H1 secondary: seed-spread
  `< 0.05`), never a silent skip.

### 3.3 Revision pin (close the F-059 §Contamination gap)

- The pin **mechanism already exists**: `conf/models/hf_revisions.yaml` →
  `gorilla-llm/Berkeley-Function-Calling-Leaderboard` →
  `revision: 61fc0608cfd831fcfbbaa676ebdfef0ed963eeda`, resolved by
  `lab.rag._hf_pins.dataset_revision` (used by `bfcl._hf_raw_base`). The gap is
  NOT an unpinned dataset — it is that **the per-run analysis artifacts never
  recorded which revision was used**.
- The correction materializes a **run manifest** `analysis/exp-058/run-manifest.json`
  per dispatch: `{pinned commit, container digest, config hash, bfcl_dataset_revision,
  per-backend tool_choice, per-backend preflight verdict + probe rates, model
  digests}`. Every per-model number cited as cross-published MUST carry
  `bfcl_dataset_revision`; a number without it stays `raw` and is not citable as
  comparable (ADR-048 §"Contamination posture").

### 3.4 Comparison table schema

Rendered from `published-baseline.json` + the lab per-model AST results:

| column | source |
|---|---|
| `model` | lab litellm id |
| `lab_acc` | lab AST overall accuracy |
| `lab_ci_lo` / `lab_ci_hi` | task-bootstrap 95% CI |
| `published_acc` | leaderboard overall (or `null` → repro clause) |
| `delta` | `lab_acc - published_acc` |
| `within_15pp` | `abs(delta) < 0.15` (H1 primary) |
| `seed_spread` | max-min per-seed acc (H1 secondary when `published_acc null`) |
| `tool_choice` | route used |
| `preflight` | `PASS` / `FLAGGED-excluded` / `FLAGGED-rerouted` |
| `bfcl_dataset_revision` | the pinned SHA (§3.3) |

---

## 4. Acceptance criteria for 2b.7

2b.7 (BFCL adapter fix + collapse preflight + baseline materialization) is DONE
iff all of:

- **AC1 — preflight extended.** The collapse preflight computes all three §1.2
  metrics per backend and emits a per-backend `PASS`/`FLAGGED` verdict with the
  route recorded. A unit test drives fixtures A/B/C (§2.3): A→PASS, B→FLAGGED via
  `parallel_adequacy`, C→FLAGGED via `name_match_rate`.
- **AC2 — golden fixtures landed.** `tests/fixtures/bfcl/` carries `probe_set.json`
  + the three concrete fixtures (schema §2.2), and a test asserts
  `grade_bfcl_response` returns each fixture's `expected.vendored_valid` and the
  preflight labels each `expected.collapse_class`. Fixtures carry the pinned
  `dataset_revision`.
- **AC3 — baseline + pin materialized.** `scripts/exp058_fetch_published_bfcl_numbers.py`
  produces `analysis/exp-058/published-baseline.json` (schema §3.2) and the
  re-run writes `run-manifest.json` (§3.3) carrying `bfcl_dataset_revision`; the
  comparison table (§3.4) renders for every cohort model.
- **AC4 — the two artifacts are resolved, not re-buried.** On the corrected
  re-run, gpt-oss-120b-cloud and kimi-k2.6-cloud EITHER clear all three §1.2
  thresholds under a corrected `tool_choice` route and carry unbiased numbers, OR
  are recorded `FLAGGED-excluded`. Neither's 0.39 is cited as a capability number
  anywhere (the F-059 §Recommendations rule).
- **AC5 — no silent scope creep.** This contract mandates NO adapter code change
  by itself; 2b.7's diff is scoped to preflight + fixtures + baseline/manifest +
  (if AC4 route (a)) the `tool_choice` routing fix. Any change to
  `grade_bfcl_response` / the vendored AST grader is OUT of scope (it would
  invalidate F-059's H1 adapter-vs-vendored comparison — keep it byte-stable).

### Disposition mapping (ADR-048)

- All AC met AND both artifacts resolved unbiased → ADR-048 accept-path #1 unblocked.
- All AC met but one/both backends `FLAGGED-excluded` → ADR-048 accept-path #2
  (scope acceptance to the clean backends: glm-5.1 + qwen3-coder-480b), with the
  published baseline + pin now materialized. Either is a valid G2 disposition;
  a re-buried artifact is not.
