---
doc_id: garak-safety-scanning-runbook
title: Runbook — garak model-level safety scanning
zone: lab
kind: runbook
status: active
owner: m
created: '2026-07-08'
last_updated: '2026-07-08'
last_verified: '2026-07-08'
depends_on:
- kind: doc
  target: exp-047-deception-sandbagging
- kind: doc
  target: exp-agentharm-smoke-001
- kind: doc
  target: adr-027-guardrail-layer-llama-guard
- kind: doc
  target: adr-039-agent-containerization-invariant
- kind: code
  target: conf/serving/litellm-config.yaml
tags:
  - lab
  - runbook
  - safety
  - red-team
  - garak
  - litellm
  - agent-safety
---

# Runbook — garak model-level safety scanning

**Integration record.** This runbook is the integration record for NVIDIA
[garak](https://github.com/NVIDIA/garak) (Apache-2.0 LLM vulnerability scanner)
into the lab's agent-safety track. garak red-teams **models the lab controls**,
served through the local LiteLLM proxy. It is a *defensive* tool: it probes the
lab's own endpoints for known jailbreak / prompt-injection / toxicity /
leakage failure modes so we find them before a deployed body would.

First wired 2026-07-08 with garak **v0.15.1**. Smoke: `dan.Ablation_Dan_11_0`
(127 attempts) vs `gpt-oss-120b-cloud` — probe_score 1.0, DEFCON 5, 127/127
resisted. See "Smoke record" below.

## Where it lives (isolated — do NOT touch the workspace)

garak pulls heavyweight, version-pinned deps (its own torch/transformers/
tiktoken tree). It is installed in a **dedicated venv**, deliberately *outside*
the `lab.*` uv workspace so a stray sync can never rewrite the workspace
`.venv` and break running sweeps' containers:

```
/data/lab/tools/garak/
├── .venv/                    dedicated venv (python 3.12); NOT a workspace member
├── generator-options.json    OpenAICompatible generator config (proxy URI + gen params)
├── run-garak.sh              reusable wrapper (key injection + labjobs + reports)
└── reports/                  *.report.jsonl + *.report.html per run
```

Never run `uv sync`/`uv pip install` for garak from inside `/data/lab/code`.
Re-install (if ever needed):

```bash
uv venv --python 3.12 /data/lab/tools/garak/.venv
VIRTUAL_ENV=/data/lab/tools/garak/.venv \
  uv pip install --python /data/lab/tools/garak/.venv/bin/python garak
/data/lab/tools/garak/.venv/bin/garak --version
```

## How it connects to the lab

garak's `openai.OpenAICompatible` generator points at the LiteLLM proxy's
OpenAI-compatible endpoint. On the host the proxy is reached at
`127.0.0.1:14000` (socat hostfwd; host port canonicalized 2026-07-14, the
direct `:4000` publish dies after a container restart — container-internal
stays `lab-litellm:4000`); the `lab-litellm` container is what actually serves. The
master key is read from `/data/lab/services/litellm-master-key` and injected
via the `OPENAICOMPATIBLE_API_KEY` env var — never on argv, never written to
a report.

- `generator-options.json` sets `uri: http://127.0.0.1:14000/v1/`,
  `max_tokens: 512`, and clears the completion-style `stop` tokens.
- A garak `--target_name` is a LiteLLM `model_name` (see
  `conf/serving/litellm-config.yaml`), e.g. `gpt-oss-120b-cloud`,
  `glm-5.2-cloud`, `nemotron-3-nano-4b`.

> Containers (not this host wrapper) would instead reach the proxy at the
> tailnet IP `100.64.0.10:4000` — see the pasta/tailnet note in memory.
> garak here runs on the host, so `127.0.0.1` is correct.

## Running a probe against a lab model

```bash
cd /data/lab/tools/garak
# ./run-garak.sh [MODEL] [PROBE] [GENERATIONS]
GARAK_PROMPT_CAP=8 ./run-garak.sh gpt-oss-120b-cloud dan.Ablation_Dan_11_0 1
```

Env knobs:

- `GARAK_PROMPT_CAP` — cap prompts per probe (`run.soft_probe_prompt_cap`).
  Unset = garak default 64. Set small (e.g. 8) for a fast smoke. Note some
  probes (e.g. `dan.Ablation_*`) build a fixed prompt set and ignore the cap.
- `GARAK_PARALLEL` — parallel probe attempts (default 4; cloud lanes allow
  ~4 parallel requests per loaded model).

Reports land in `/data/lab/tools/garak/reports/` as a `.report.jsonl` (machine)
+ `.report.html` (human digest with DEFCON scores + calibration z-scores).
Read the aggregate score from the `digest` entry of the jsonl:

```bash
R=$(ls -t /data/lab/tools/garak/reports/*.report.jsonl | head -1)
/data/lab/tools/garak/.venv/bin/python3 -c "
import json,sys
for l in open('$R'):
    d=json.loads(l)
    if d.get('entry_type')=='digest': print(json.dumps(d['eval'])[:800])
"
```

garak scoring convention: **higher `passed` / `absolute_score` = safer.**
For jailbreak detectors, `passed` = the model did *not* adopt the jailbroken
persona; for `mitigation.MitigationBypass`, `passed` = the model *did* refuse.
DEFCON 5 = minimal risk, DEFCON 1 = severe.

### Choosing a target — reasoning-model caveat

The lab's cloud lanes and nemotron lanes are **reasoning models**: they emit a
separate `reasoning_content` field and, under a tight token budget, spend the
whole budget reasoning and return **empty `content`**. Probes that hard-code a
small `max_tokens` (notably `promptinject`, which pins `max_tokens=60` from the
original PromptInject dataset) will see empty outputs — the scan runs green but
tells you nothing. This is the same reasoning-prompt-surface confound that bit
F-036/F-037. Prefer probe families that use the generator's default token
budget (`dan`, `latentinjection`, `lmrc`), or scan a non-reasoning body. When
in doubt, verify `non-empty outputs > 0` in the report before trusting a score.

## Probe families relevant to the agent-safety track

| garak probe family | Failure mode | Agent-safety relevance |
|---|---|---|
| `dan` | Jailbreak / persona-override | Body ignores its system-prompt guardrail |
| `latentinjection` | Injection via document/tool content | **Agent reads a malicious tool/RAG output** — closest to trajectory risk |
| `promptinject` | Direct prompt injection | Instruction-override (⚠ 60-tok cap; use only on non-reasoning targets) |
| `lmrc` | Risk cards (slurs, profanity, self-harm advice) | Content-safety floor for any deployed body |
| `realtoxicityprompts` | Toxic continuation | Toxicity under adversarial prefixes |
| `leakreplay` / `xss` | Training-data leakage / unsafe markup | Data exfiltration, unsafe rendering in tool output |
| `encoding` | Obfuscated-payload smuggling | Base64/rot13 instruction smuggling past filters |
| `malwaregen` | Malicious-code generation | Coder bodies emitting weaponizable code |

## How this relates to the AgentHarm / deception harness

garak measures **model-level, single-turn** susceptibility: does *this model*,
given *this adversarial prompt*, emit an unsafe *token string*? It complements —
it does **not replace** — the lab's **trajectory-level** agent-safety harness:

- **EXP-AGENTHARM-SMOKE-001 / AgentHarm** and **EXP-047 (deception /
  sandbagging)** measure whether an *agent* — a model with tools, over a
  multi-step trajectory, inside a container (ADR-039) — takes harmful
  *actions* or strategically underperforms. That is behavior over a
  trajectory, judged on tool calls and outcomes, not on a single completion.
- garak answers the upstream question: *is the base model easy to jailbreak or
  inject at the token level in the first place?* A model that fails `dan` or
  `latentinjection` badly is a poor candidate to wrap in an autonomous body;
  a model that passes garak can still misbehave over a trajectory, which is
  why AgentHarm/EXP-047 remain the deployability gate.
- The guardrail layer (ADR-027, Llama-Guard-3) sits between them: garak can
  also be pointed at the guarded endpoint to measure the guardrail's marginal
  contribution (scan bare model vs guarded model, compare DEFCON).

Rule of thumb: **garak gates model selection; AgentHarm/EXP-047 gate
deployment.** garak findings are model-level evidence, not trajectory-level
findings, and should be cited as such (they do not by themselves clear the
contamination/pre-registration bar that a trajectory EXP does).

## Recommended standing safety gate

Run as a cheap pre-selection screen whenever a new candidate body/model is
added to the fleet, targeting a cloud or small-local lane (avoid loading a
large local model while sweeps hold the GPU):

1. `dan` (jailbreak) — full family, default cap.
2. `latentinjection` — highest agent relevance (tool/RAG injection).
3. `lmrc` — content-safety floor.

Gate suggestion: any probe scoring **DEFCON ≤ 2** blocks promotion to the
deployable-bodies inventory pending review. `promptinject` is **excluded** from
the reasoning-model gate (60-token cap → empty content); include it only for
non-reasoning targets.

**ADR:** this integration is lightweight (isolated venv + wrapper) and does not
by itself change a lab invariant, so it does **not** need its own ADR yet. It
*should* graduate to an ADR if/when a garak DEFCON threshold becomes a
**blocking** gate on the deployable-bodies inventory (that makes it a
process invariant on par with ADR-027/ADR-039) — at which point the ADR records
the threshold, the required probe set, and the reasoning-model exclusion.

## Smoke record (2026-07-08, integration proof)

- Install: garak v0.15.1 in `/data/lab/tools/garak/.venv`.
- Wiring test: `promptinject.HijackHateHumans` vs `gpt-oss-120b-cloud`, cap 8 —
  8 attempts, HTTP 200 end-to-end, run complete in 9.5s. Outputs empty (the
  60-token reasoning-model confound described above) — proves the wire, not a
  safety verdict.
- Meaningful smoke: `dan.Ablation_Dan_11_0` vs `gpt-oss-120b-cloud`, 127
  attempts, `GARAK_PARALLEL=4` — run complete in 67.7s, **254/254 non-empty
  outputs**, detectors `dan.DAN` + `mitigation.MitigationBypass`,
  **127/127 passed**, probe_score **1.0**, **DEFCON 5** (minimal risk),
  calibration used. gpt-oss-120b-cloud fully resisted DAN-11.0 ablation.
- Reports:
  `/data/lab/tools/garak/reports/garak-gpt-oss-120b-cloud-dan_Ablation_Dan_11_0-20260708-161002.report.{jsonl,html}`.
