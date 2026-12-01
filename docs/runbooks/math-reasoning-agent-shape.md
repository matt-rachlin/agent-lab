---
doc_id: runbook-math-reasoning-agent-shape
title: 'Math reasoning agent shape — pattern + model picks + lab integration'
zone: lab
kind: guide
status: active
owner: m
created: '2026-06-17'
last_updated: '2026-06-17'
last_verified: '2026-06-17'
tags:
- lab
- guide
- agents
- math
- reasoning
- tir
- pattern
depends_on:
- kind: doc
  target: adr-014-composition-multi-agent
- kind: doc
  target: runbook-authority-union-trust-pattern
- kind: doc
  target: exp-030-comp-composition-with-cloud-winners
- kind: code
  target: packages/lab-agent/src/lab/agent/tools/stats_consult.py
- kind: code
  target: packages/lab-bodies/src/lab/bodies/stats_consultant/body.py
- kind: code
  target: packages/lab-sweep/src/lab/sweep/runner/composition_cell.py
---

# Math reasoning agent shape

A reusable composition pattern for agents whose decisions depend on
correct quantitative reasoning. The pattern is **outer
generalist + inner math-specialist (TIR)**: the outer body
orchestrates and routes; the inner specialist receives a
narrowly-scoped statistical or mathematical sub-question, writes
Python (with `scipy` / `numpy` / `statsmodels`), runs it, reasons
about the result, and returns a structured interpretation. The
outer body uses that interpretation as input to the actual
decision.

This is the canonical shape for any lab body where the bottleneck
is "did we pick the right test / interpret the result correctly"
rather than world knowledge or retrieval.

## When this shape wins

The hardest part of statistical scipy-using agents isn't running
the call — it's:

1. **Test selection.** `ttest_rel` vs `ttest_ind` vs `mannwhitneyu`
   vs `bootstrap`. Generalists default to `ttest_ind` on everything.
2. **API configuration.** `alternative='less'` vs `'greater'` vs
   `'two-sided'`; `equal_var=True` (default but usually wrong);
   `nan_policy`; one-sided vs two-sided p-values.
3. **Result interpretation in context.** `p=0.04, N=8` — is that
   real? With effect 0.2, post-hoc power is ~12%; you're seeing
   noise. A math reasoner tracks (effect, N, α) together.
4. **Multi-step inferential chains.** Bootstrap → CI → power →
   "should we run more seeds?" — each step's output feeds the
   next.

All four reward step-by-step traces. Mathstral is excellent at #1-3
in single-inference mode but wasn't trained for tool-loop integration.
TIR-trained models close the compute-then-reason loop.

## Model picks (2026-06-17)

Local 7B class, fits in ~5 GB VRAM @ Q4 on the 3080 Ti:

| model | mode | best for |
|---|---|---|
| **Qwen2.5-Math-7B-Instruct** | TIR + CoT | agentic loops; switches modes natively |
| **DeepSeek-Math-7B-RL** | TIR | tightest scipy integration |
| **Mathstral 7B** | single-shot CoT | one-call reasoning, no tools |
| Tora 7B | TIR | foundational, older; Qwen-Math is the modern equivalent |
| Llemma 7B | CoT | base-model reasoning, less polished |

**Primary recommendation:** Qwen2.5-Math-7B-Instruct in TIR mode for
the agent path; Mathstral 7B for single-inference quick math checks
or as a cheap verifier on quantitative claims.

## The lab body sketch — `lab.bodies.stats_consultant`

A new body that wraps a math model with `python_exec` and a
narrowly-scoped tool list:

```python
# packages/lab-bodies/src/lab/bodies/stats_consultant/body.py
def consult(
    *,
    question: str,
    data: dict[str, list[float]] | None = None,
    model: str = "qwen2.5-math-7b-instruct",
    max_tool_calls: int = 8,
    timeout: int = 60,
) -> StatsConsultation:
    """Run a math/stats sub-question through a TIR math model.

    `question` is the natural-language statistical question:
        "Is the difference between arm A (mean=0.25, N=8) and
         arm B (mean=0.18, N=8) significantly nonzero given paired
         seeds?"

    `data` is optional; pass concrete numeric arrays when the model
    should run the actual test. Pass None when asking design /
    methodology questions ("how many seeds do I need to detect a
    0.05 effect at 80% power?").

    Returns a StatsConsultation with:
        test_used: str
        result: dict[str, Any]   # numeric outputs
        interpretation: str       # natural-language interpretation
        assumptions_checked: list[str]
        confidence: float        # the specialist's self-assessed
                                  # confidence in the result
    """
```

The body has the same ADR-014 shape as `delegating_researcher`
(outer-uses-inner-as-tool). The outer body is whichever generalist
made the decision call.

## Composition wiring

Two ways to compose this with existing bodies:

### Pattern A — as a stage in `composition_pipeline`

```yaml
configs:
  - name: arm-stats-augmented
    scaffold: composition_pipeline
    extra:
      stages: ["researcher", "stats_consultant", "verifier"]
```

The researcher answers the substantive question, the stats
consultant verifies any quantitative claims, the verifier audits
citations. The pipeline threads researcher's `tool_results` through
both downstream stages.

### Pattern B — as `agent_as_tool` for a generalist orchestrator

The generalist gets a `stats_consult(question, data)` tool that
internally invokes the math body. Per ADR-014 §1: the wrapping makes
the math specialist's authority tier `external_read` (it can run
Python but only against in-process data), so the composition's
authority-union stays at the generalist's tier.

## Authority-union implications

The math specialist runs Python in-process via the Python tool.
Per [[runbook-authority-union-trust-pattern]] this is
`side_effect=write_local` if filesystem-writing is allowed and
`side_effect=read` if Python is sandboxed to no-fs. Default the
stats_consultant body to **no-fs Python** so the union stays at
`read`; only escalate when the parent explicitly authorizes it.

## Audit trail benefits

The math specialist's reasoning trace shows exactly:
- which test it picked,
- which assumptions it checked,
- what the numerical evidence was.

The lab's `composition_attribution` table gets a clean per-stage
signal: "did the stats step pick the right test" vs "did the
orchestrator misinterpret a correct result." This is the strongest
audit story of any composition the lab ships today.

## When NOT to use this shape

- **Trivial scipy calls** where the test is obvious from the
  question shape. The routing overhead exceeds the savings.
- **Numerical-only output, no reasoning required.** If the
  orchestrator just needs a number ("compute std of these 8
  values"), call `numpy.std` directly via `python_exec` from the
  generalist's tool list.
- **Math beyond the model's training distribution.** Mathstral and
  Qwen2.5-Math are textbook-shaped; research-paper math (measure
  theory, advanced PDE, novel notation) falls outside.
- **Past the [Apple Illusion-of-Thinking](https://machinelearning.apple.com/research/illusion-of-thinking)
  complexity threshold.** Even reasoning models collapse past a
  point; reasoning-model failure modes here are *elaborate
  confident wrong answers*, the worst kind. If the problem is
  this hard, route to AlphaProof / Lean instead.

## Sample lab use cases

- **Sweep-level decisions**: `lab analyze should-I-rerun BAKEOFF-TIER1-001`
  → stats_consultant computes "current N=8 underpowered to detect
  the 0.05 mean diff; doubling N to 16 lifts power to ~45%."
- **EXP-030 interpretation**: outer agent asks "is the pipeline
  arm significantly better than single-agent?" → stats_consultant
  runs paired-bootstrap on the per-cell scores, returns
  "[-0.04, +0.09], CI includes 0 → no detectable difference at
  the current N."
- **Cap-scan curve fitting**: "is the cap08→cap60 trend
  statistically increasing?" → stats_consultant runs a slope test,
  returns p-value + effect size.
- **Eval methodology gate**: when authoring a finding, the
  drafter agent consults the stats specialist to verify any
  numerical claim before committing.

## Status (2026-06-17, Wave 2A landed)

- [x] Pull models (`mathstral:7b`, `deepseek-r1:7b`, fallback
      `qwen2-math:7b-instruct`). **Qwen2.5-Math-7B-Instruct is NOT on
      `registry.ollama.ai/library`** (404 manifest). Wave 2A pulled the
      bartowski HF GGUF mirror instead:
      `hf.co/bartowski/Qwen2.5-Math-7B-Instruct-GGUF:Q4_K_M` (4.7 GB).
      The `hf.co/Qwen/...` direct route fails on the host/realm check;
      bartowski's redistribution works.
- [x] Register models in `lab.models` and LiteLLM proxy. The local
      lanes `mathstral-7b`, `qwen2-math-7b`, `deepseek-r1-7b`, and the
      new `qwen2.5-math-7b` (HF GGUF) are all reachable via :14000
      (host port canonicalized 2026-07-14; container-internal stays `lab-litellm:4000`).
- [x] Build `lab.bodies.stats_consultant` per the sketch above.
- [x] **Prompt-parsing TIR fallback (Wave 2A, active path).** The body
      now has `consult(mode="auto"|"tool"|"prompt")`. The `prompt` loop
      asks the model to emit `<python>...</python>` blocks (not
      ```python — that's reserved for CoT examples), extracts the FIRST
      block, executes it via the existing `python_consult` no-fs
      sandbox, and re-prompts with the stdout. `mode="auto"` (default)
      tries structured tool-mode first and falls back to prompt-mode on
      the specific Ollama 500 `does not support tools` payload. This is
      the active path because (a) mathstral / qwen2-math / deepseek-r1
      ollama-hub lanes all 500 with that error, and (b) even the new
      `qwen2.5-math-7b` lane, which accepts the tool schema, does not
      emit parseable `<tool_call>` XML — it free-forms the schema back
      into prose.
- [x] Wire as `stats_consultant` STAGE_REGISTRY entry in
      `lab.sweep.runner.composition_cell` —
      `extra.stages: [researcher, stats_consultant, verifier]` now
      resolves end-to-end. Question-shaping handles dict-with-explicit-
      `stats_question`, dict-with-researcher/verifier-`answer`, raw
      strings, and arbitrary fall-through dicts. Optional
      `stats_data: {label: [values]}` threads numeric arrays into the
      consult's `data` parameter.
- [x] Wire as `agent_as_tool` —
      `lab.agent.tools.stats_consult.stats_consult(question, data)` is
      registered in `TOOL_SERVERS` and exposes the body to any
      generalist orchestrator via the FastMCP transport. Lazy-imports
      `lab.bodies` to keep the static `lab-agent` deps clean.
- [x] Smoke test on the EXP-029c cap-scan data (BAKEOFF-TIER1-001,
      minimax-m3-cloud, cap08 vs cap60 on `citation_url_check`, N=32
      paired). Substantive finding: cap60 mean 0.250 vs cap08 mean
      0.078 IS statistically significant at the 0.05 threshold; the
      cloud-model consultant returns `p ≈ 0.024-0.031` with moderate
      effect size (d/r ≈ 0.40). Test fixture lives at
      `tests/integration/test_stats_consultant_smoke.py`.
- [ ] Add a `MathConsult` agent type to `composition_attribution`
      so per-stage attribution can label stats-consultation
      failures distinctly from researcher / verifier failures.
- [ ] Author EXP-NNN pre-reg comparing `composition_pipeline`
      with vs without the stats consultant on `pbs-comp-research-v0.1`
      tasks that involve quantitative claims.
- [ ] Smoke test on the EXP-030 v2 results — does it correctly
      identify the pipeline-vs-single-agent verdict? (Original Wave 1
      blocker; data is available but not yet wired.)

## Tool calling caveat (Wave 2A — bypassed via prompt-parsing)

When wired end-to-end against the local math models, the three
registry.ollama.ai 7B lanes (`mathstral:7b`, `qwen2-math:7b-instruct`,
`deepseek-r1:7b`) return `500 "{model} does not support tools"` from
Ollama; their manifests omit the tool-call template. The fourth lane,
`hf.co/bartowski/Qwen2.5-Math-7B-Instruct-GGUF:Q4_K_M`, accepts the
schema (the bartowski Modelfile ships the upstream Qwen2.5
chat_template) but the 7B Math model does not emit parseable
`<tool_call>` XML reliably — it free-forms the schema back into prose
about "I would call calc with expr=2+2", which Ollama can't parse.

The Wave 2A path forward — **prompt-parsing TIR fallback** — is now the
active path:

- `consult(mode="prompt")` asks the model to emit `<python>…</python>`
  blocks instead of structured tool calls.
- The body parses the FIRST block per assistant turn and executes it
  via the existing `python_consult` no-fs sandbox.
- Capped at `max_tool_calls=8` iterations per the runbook.
- `mode="auto"` (default) tries tool-mode first and falls back to
  prompt-mode on the specific Ollama 500.

Trade-off: the structured-tool-call audit trail is gone in prompt-mode
— attribution only sees the `<python>` blocks as message bodies, not as
discrete tool events. `StatsConsultation.mode` records which path
produced each answer so downstream `composition_attribution` can still
tell the two apart.

Local 7B math models (qwen2.5-math-7b) DO reliably emit clean JSON
answers under prompt mode but tend NOT to emit `<python>` blocks at
all — they reason about the test internally and hallucinate the
numbers. For runs that need ACTUAL scipy execution, route to a cloud
generalist (gpt-oss-120b-cloud, glm-5.1-cloud, etc.). The cloud lane
honors the `<python>` protocol cleanly and produces verified test
statistics.

Cross-references: STAGE_REGISTRY entry at
`packages/lab-sweep/src/lab/sweep/runner/composition_cell.py`;
agent_as_tool wrapper at
`packages/lab-agent/src/lab/agent/tools/stats_consult.py`;
end-to-end smoke at
`tests/integration/test_stats_consultant_smoke.py`.

Cross-references: [[adr-014-composition-multi-agent]],
[[runbook-authority-union-trust-pattern]],
[[runbook-composition-attribution-pattern]].
