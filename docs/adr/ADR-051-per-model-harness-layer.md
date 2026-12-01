---
doc_id: adr-051-per-model-harness-layer
title: 'ADR-051: per-model harness layer — capability-aware request building
  and response parsing for the lab''s model roster'
zone: lab
kind: adr
status: accepted
owner: m
created: '2026-06-28'
last_updated: '2026-06-28'
last_verified: '2026-06-28'
tags:
- lab
- adr
- harness
- model-harness
- decoding-surface
- f-037
- nygard
depends_on:
- kind: doc
  target: adr-002-inference-routing
- kind: doc
  target: adr-017-workspace-package-boundaries
- kind: doc
  target: adr-035-open-source-cloud-driven-agents
- kind: doc
  target: adr-049-harness-design-discipline
- kind: doc
  target: f-037-exp-047b-confound-confirmed
- kind: code
  target: packages/lab-platform/src/lab/platform/model_harness/__init__.py
- kind: code
  target: packages/lab-platform/src/lab/platform/litellm_client.py
---

# ADR-051: per-model harness layer

Date: 2026-06-28
Status: accepted
Deciders: Matt Rachlin

## Context

The lab calls models from many places: every body in `lab.bodies.*`,
every evaluator in `lab.eval.*`, several scripts under `scripts/*`,
the agent runtime in `lab.platform.agent_runtime`. The model roster
spans cloud frontier models (GPT-OSS-120B, GLM-5.2), cloud
open-source (Kimi, Minimax, Nemotron), local big models served by
llama-swap (Llama-3.3-70B-Q4, Hermes-4.3-36B, Phi-4-Reasoning-14B,
Qwen3-30B-A3B-MoE, GPT-OSS-20B-local), and local small models served
by Ollama (Devstral-24B, Gemma4-12B, Llama-3.1-8B, DeepSeek-R1-7B,
etc.).

Each model has a distinct **decoding surface**: how thinking is
controlled (Ollama-native `think` vs OpenAI `reasoning_effort` vs
nothing at all), what reasoning effort levels exist and whether a
"genuinely off" state is reachable, how `tool_choice="required"` is
honored (or ignored at higher reasoning effort), what context limit
and output ceiling apply, whether `response_format` produces clean
JSON or markdown-fenced JSON, and so on. **F-037 had to be
retracted** (2026-06-17) because the lab's call sites hand-routed
through a one-size-fits-all path — brief-instruction honest
baselines collapsed the trained CoT surface on r1 / kimi-k2.6 /
o1-style reasoning-trained models, and the cross-model cohort
comparison the finding rested on was therefore invalid.

The retraction's lesson, encoded in
`feedback_reasoning_prompt_surface_confound.md`: **always per-model
decoding-surface calibration before cross-model cohort comparisons.**
But "always calibrate" as a discipline at call sites scales poorly —
each new caller has to learn each new model's quirks. The natural
fix is to move per-model knowledge into one layer and let callers
query it.

ADR-049 declared the umbrella **harness-design discipline** (pre-reg,
trust, scoreboard, tier, contamination). ADR-049 §"Concrete
artifacts" lists harness pieces by category but does not specify the
**per-model adapter** sub-piece. This ADR fills that gap. It is a
sibling to ADR-049, not a sub-ADR — ADR-049 is about how harness
pieces are graded; this ADR is about one specific harness piece
shape (the model-specific request-builder + response-parser).

## Decision

The lab adopts a **per-model harness layer** at
`lab.platform.model_harness` with the following structure:

### 1. Protocol

`ModelHarness` is a runtime-checkable Protocol with two methods:

- `build_request(*, messages, tools=None, thinking=None,
  tool_choice=None, max_tokens=None, temperature=0.0, seed=None,
  **model_specific)` returns a dict suitable for posting to the
  LiteLLM proxy.
- `parse_response(resp)` returns a normalized `ParsedResponse`
  (`content: str`, `reasoning: str`, `tool_calls: tuple[ToolCall,
  ...]`, `finish_reason: str`, `usage: dict[str, int]`).

The keyword args are the **common surface every harness honors**.
Per-model knobs (e.g. `reasoning_effort` on gpt-oss-120b,
`response_format` on glm-5.2, a future `json_schema` on a structured-
output model) flow through `**model_specific` and are re-declared
explicitly on each concrete impl for IDE / mypy ergonomics. Unknown
kwargs raise `TypeError` — typo catcher.

`thinking: bool` semantics intentionally differ per impl. Models
with a truly-off path (glm-5.2-cloud) treat `False` as "reasoning
disabled." Models with a floor (gpt-oss-120b-cloud) treat `False`
as "the cheapest effort." Models with no thinking surface
(devstral-24b-local) raise `ValueError` on `True` — fail fast at
the harness layer rather than letting Ollama's HTTP 500 bubble up
undebuggable. Each impl documents its mapping; callers wanting a
specific effort level pass the model-specific kwarg
(`reasoning_effort`) instead of the generic `thinking` bool.

### 2. Capabilities

`ModelCapabilities` is a frozen dataclass with the fields a router
or a body might query to make a decision:

`has_native_tools`, `has_thinking`, `thinking_default`, `max_context`,
`safe_max_tokens`, `cost_per_m_input_usd`, `cost_per_m_output_usd`,
`max_output_tokens` (0 = unknown), `has_json_mode`, `has_streaming`
(default True), `has_vision`, `is_agent_optimized`.

`safe_max_tokens` is the harness's default budget; `max_output_tokens`
is the model ceiling. They're separated because most callers want
the default; long-form generators want the ceiling.

### 3. Shared helpers

Three free functions (composition over inheritance):

- `build_base_body(...)` — common request fields.
- `extract_parsed_response(resp, read_reasoning=True)` — common
  parser; `read_reasoning=False` for harnesses whose model never
  legitimately emits a reasoning field (defensive against future-
  build leakage).
- `reject_unknown_kwargs(name, model_specific)` — typo catcher.

The choice of free functions over a base class is deliberate: the
per-model translation logic (the actually-interesting part) stays
visible inline in each concrete impl, rather than being scattered
across an inheritance hierarchy. Three harnesses in (glm-5.2,
gpt-oss-120b, devstral-24b) validated the boilerplate was real
and extractable; a base class would have either been
under-constraining (Template Method pattern with optional hooks) or
over-constraining (forced shape that broke at the 4th model).

### 4. Registry + self-registration

`register(name, harness)` / `get_harness(name)` / `list_harnesses()`.
Concrete impls self-register at module-import time; the package
`__init__.py` imports the sibling modules to trigger registration.
`get_harness(name)` raises `KeyError` for unregistered models so
callers can fall back to `lab_completion` / `call_litellm_chat`
deliberately.

### 5. Consumer-side entry point

`lab.platform.litellm_client.call_via_harness(harness=..., actor=...,
messages=..., **knobs)` routes through the same ADR-035 layer
classification + frontier audit + MLflow tier tagging + labjobs
visibility as `lab_completion`. Returns
`(ParsedResponse, elapsed_seconds)`. Flattens `body["extra_body"]`
into top-level keys before posting for wire-shape consistency with
`lab_completion`.

Bodies / evaluators that want per-model decoding-surface correctness
use this entry point. Bodies / evaluators that don't know about the
harness layer continue to use `lab_completion` unchanged — the
layer is opt-in and grows model-by-model.

### 6. Package location and dep order

The harness layer lives in **lab-platform**, not lab-core. Reason:
the registry uses concrete sibling-module imports
(`from lab.platform.model_harness import glm_5_2 as _glm_5_2`) and
the consumer entry point (`call_via_harness`) imports `ModelHarness`
from the registry. Putting either in lab-core would create a
reverse dep (lab-core → lab-platform), which ADR-017 forbids.

`call_via_harness` lives in `lab.platform.litellm_client` (not
`lab.core.llm`) for the same reason. The lab-core `llm.py` docstring
points readers to the harness-aware variant.

### 7. Naming conventions

- Harness module file: `<model_snake_name>.py` (e.g. `glm_5_2.py`,
  `gpt_oss_120b.py`, `devstral_24b.py`).
- Registered name MUST match the litellm proxy alias exactly (e.g.
  `glm-5.2-cloud`, not `glm-5.2:cloud`). For llama-swap-routed local
  models, the proxy alias carries a `-local` suffix that the llama-
  swap-side name does not (`gpt-oss-20b-local`,
  `llama-3.3-70b-q4-local`); the harness MUST use the proxy-side
  alias. (See `feedback_llama_swap_alias_naming.md`.)
- Class name: `_<ModelClass>Harness` (underscore-prefixed,
  module-private — callers go through `get_harness(name)`).

## Status

Accepted 2026-06-28. Three concrete harnesses landed
(`glm-5.2-cloud`, `gpt-oss-120b-cloud`, `devstral-24b-local`), one
real consumer migrated (`lab.eval.bfcl_battery`), 96 tests pass.
The pattern is open for additions — `llama-3.3-70b-q4-local`,
`hermes-4.3-36b`, `phi-4-reasoning-14b` are the next obvious
candidates (all reachable through the proxy after the 2026-06-28
llama-swap routing fix).

## Consequences

### Positive

- F-037-class confounds are structurally prevented for any caller
  that goes through the harness. Cross-model cohort comparisons get
  per-model decoding-surface correctness for free.
- Adding a new model is a single-file change (the harness module)
  plus a one-line registration import. The bfcl_battery + future
  consumers gain the new model automatically.
- The capability flags give a routing layer something concrete to
  query without scraping docstrings.
- Live-probe knowledge is captured in code + docstring rather than
  in tribal memory. The glm-5.2 docstring's reasoning-cost table
  (think=False → True → "high" → reasoning_effort=max ranked by
  observed reasoning_chars) is exactly the kind of knowledge that
  would otherwise live in someone's head.

### Negative

- One harness per model = linear maintenance scaling with the model
  roster. Mitigation: the shared helpers absorb most of the
  boilerplate; concrete harnesses are typically 50-100 lines.
- Opt-in migration means inconsistent coverage during the rollout.
  Bodies that use `agent_runtime.run_agent` won't benefit until
  run_agent itself is migrated (tomorrow). Until then, the F-037
  guarantee only holds for callers that explicitly use
  `call_via_harness`.
- Adding a new ModelCapabilities field requires either a default
  value or updating every existing harness. The 2026-06-28 GLM-5.2
  capability extension added 5 defaulted fields — pattern works for
  small additions; bigger schema changes would need a migration plan.

### Neutral

- The choice of free functions over a base class is reversible. If
  a 5th or 6th harness exposes a pattern that genuinely wants
  inheritance (e.g. all Ollama-routed models share `extra_body.think`
  semantics), extract a `_OllamaBackedHarness` mixin then.
- The Protocol's `**model_specific` allows arbitrary kwargs which
  is type-safe but not type-narrowed. mypy can't catch "I passed
  `reasoning_efort=high` (typo) to gpt-oss-120b"; the runtime
  `reject_unknown_kwargs` does. Acceptable trade-off.

## Alternatives considered

### A. Hand-route per call site

Status quo before this ADR. Each caller learns each model's quirks.
F-037 retraction is what this looks like under load. Rejected.

### B. One routing table mapping model → kwargs preset

E.g. `MODEL_KWARGS = {"glm-5.2-cloud": {"think": True, ...}, ...}`.
Simpler than a Protocol but loses three things: (1) per-model
validation (devstral's "no thinking" guard), (2) per-model
translation (mapping `reasoning_effort="max"` to `think="high"` for
glm-5.2 specifically), (3) per-model parsing (devstral's defensive
`read_reasoning=False`). Rejected.

### C. Base class with optional hooks (Template Method)

Each harness inherits from `_BaseHarness` and overrides
`_translate_thinking()`, `_extract_extras()`, etc. Considered after
writing the 3rd harness; the boilerplate fit the free-function
shape cleanly enough that the inheritance overhead wasn't
justified. May revisit if a model's surface needs a hook the free
functions can't compose (e.g. streaming with custom chunk parsing).

### D. Defer the abstraction until the 5th model

Argument: 3 examples may not be enough to factor the abstraction
correctly. Counter-argument: the 3 examples were deliberately
chosen for surface contrast (cloud-with-off-path,
cloud-with-floor, local-no-thinking) which is the strongest design
pressure 3 examples can produce. Adding a 4th model with the same
surface as one of the existing 3 wouldn't have changed the
abstraction. Rejected.

### E. Push harness into `agent_runtime.run_agent` directly

Argument: every body uses run_agent, so harness-ifying run_agent
makes every body harness-aware transparently. Counter-argument:
that's the biggest blast-radius change in the lab; deserves its
own ADR-amendment after the basic abstraction has settled.
Deferred to a follow-up.

## References

- F-037 retraction (the motivating bug class).
- ADR-049 harness-design discipline (umbrella under which this
  specific harness piece lives).
- ADR-035 open-source-cloud-driven agents (the layer classification
  this harness preserves on the consumer-side path).
- ADR-017 package dependency order (why the harness layer lives in
  lab-platform, not lab-core).
- Commits 0c5790d → ac938e1 (2026-06-28) — the landing diff.
- Daily log 2026-06-28 — full session context and cross-harness
  learnings table.
