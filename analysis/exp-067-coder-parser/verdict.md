# EXP-067 coder-arm parser abort — root-cause verdict

**Date:** 2026-07-14
**Lane:** audit-remediation campaign 2b.5 (diagnose-first)
**Status:** DIAGNOSED. Root cause proven by direct reproduction. No repo code written.

## The symptom (from EXP-067 doc)

Coder arm (`qwen3-coder-30b` via Ollama) reliably aborts mid-loop on real
SWE-bench tasks with:

> `Ollama_chatException: XML syntax error ... element <function> closed by </parameter>`

## ROOT CAUSE (proven, falsifiable)

**Ollama's built-in `qwen3-coder` tool-call PARSER (compiled into ollama
0.30.7) XML-parses the model's tool-call output and returns HTTP 500 whenever
any tool-argument VALUE contains a token that collides with the tool-call
grammar's own XML-ish delimiters (`</parameter>`, `<function=...>`,
`<parameter=...>`, `</function>`).**

Evidence chain:

1. `ollama show qwen3-coder:30b --modelfile` reveals the model uses Ollama's
   **named Go components**, not a GGUF chat template:
   ```
   TEMPLATE {{ .Prompt }}      # inert — no rendering logic here
   RENDERER qwen3-coder        # Ollama-internal Go renderer (prompt+tools)
   PARSER   qwen3-coder        # Ollama-internal Go parser (model output -> tool_calls)
   ```
   So tool-call parsing is **server-side in the Ollama binary** — not in the
   GGUF, not in lab repo code, not in the litellm adapter.

2. The error string `XML syntax error on line N: element <function> closed by
   </parameter>` is the signature of Go `encoding/xml` — i.e. the qwen3-coder
   PARSER decodes the model's `<tool_call><function=..><parameter=..>..` output
   as XML. A value that emits a stray `</parameter>` (or opens a nested
   `<function=..>`) desynchronizes the XML tag stack → 500.

3. **Direct reproduction against Ollama with NO litellm and NO lab code in the
   path** (raw `/api/chat`, well-formed OpenAI tool schema):
   - Benign single-line arg  → HTTP 200, parsed (`fs_read`, `path=...`).
   - Multi-line code arg with `if x < lo:` / `if x > hi:` → HTTP 200, parsed
     (plain `<`/`>` in values does NOT break it — parser is delimiter-based,
     not naive-XML-on-values).
   - Arg value containing literal **`</parameter>`** → **HTTP 500**
     `{"error":"XML syntax error on line 11: element <function> closed by </parameter>"}`
   - Arg value containing literal **`<function=oops>`** → **HTTP 500**, same error.

   The 500 body is byte-identical to the EXP-067 symptom. litellm's
   `ollama_chat` provider merely re-raises this upstream 500 as the
   `Ollama_chatException: ...` the doc recorded.

Why it fires on real SWE-bench tasks: the coder body's tools (`propose_patch`,
`fs_read`, `fs_grep`, `git_diff`) carry **source code** in their arguments.
Source code routinely contains `<`/`>` sequences that the qwen3-coder XML
parser can misread as grammar tags (HTML/XML fixtures, C++/generics, doctest
snippets, or — worst case — patches that touch tool-grammar-like text). With
up to 16 tool calls/task (`max_tool_calls=16`) the probability of hitting one
poison value approaches 1, which matches the observed 0/3 instances producing
a patch. EXP-066's coder 1.00 was a toy task whose few tool calls happened to
carry parser-safe values.

## RULED OUT

- **(a) model emits malformed XML** — No. The model's format is the *intended*
  qwen3-coder tool syntax; the values are legitimate. The parser, not the
  model, is brittle.
- **(c) GGUF chat template** — No. `TEMPLATE` is `{{ .Prompt }}`; the GGUF ships
  no tool-call template that lab could edit. (Contrast the earlier
  qwen3.5-template GGUF fix — that class of fix does NOT apply here; this model
  is driven by Ollama's named RENDERER/PARSER, not a Jinja/Go template.)
- **(d) lab adapter / request shape** — No. The reproduction uses a raw,
  well-formed OpenAI-style `tools=` request; Ollama accepts the request and
  500s only while parsing the *model's* output. `run_agent` / litellm are not
  in the failing path.
- **repo-owned Modelfile/parser** — No. `grep -rln 'PARSER qwen3-coder'` across
  `/data/lab/code` returns nothing; the parser is in the Ollama install.

## FIX LOCATION

**Serving / ops layer — NOT lab repo code. This is (b): Ollama's parser.**
Per the campaign plan's routing rule, a serving/template fix re-routes to
Claude / ml-engineer. **It is NOT codex-able** (there is no repo diff that
fixes the compiled Ollama parser).

Ranked fix options (all serving/ops):

1. **Upgrade Ollama** and re-test the repro. The qwen3-coder XML-parser
   fragility is an upstream defect in the built-in parser; check whether a
   release newer than 0.30.7 hardens it (escape/CDATA-wrap parameter values, or
   switch to JSON tool-call parsing). Cheapest if upstream has fixed it — gate
   on re-running `repro_qwen3coder_parser_500.py` returning 200 on both poison
   variants. **Lowest effort, verify first.**

2. **Custom Modelfile that drops the built-in parser.** Build a derived model
   (`FROM /data/models/ollama/blobs/sha256-1194192...`) with an explicit
   Hermes/JSON tool-call `TEMPLATE` and **no `PARSER qwen3-coder` line**, so
   tool calls are emitted+parsed as `<tool_call>{json}</tool_call>` (JSON
   values are `<`/`>`-safe). Ops change: author Modelfile, `ollama create
   qwen3-coder:30b-jsontools`, repoint the litellm `qwen3-coder-30b` lane.
   Robust but needs the model to reliably follow the JSON format under the new
   render.

3. **Serve qwen3-coder off Ollama** (vLLM / SGLang / llama.cpp server) with a
   tool-call parser that JSON-encodes arguments. Lab already has SGLang
   plumbing (ADR-015). Heaviest, but removes the Ollama parser entirely and is
   the most production-robust.

4. **(fallback, changes EXP-067 feasibility)** If the coder arm must run *now*
   and options 1-3 slip, the only Ollama-native path left is the cloud
   `qwen3-coder:480b-cloud` lane — but that is a **different model + different
   serve** (Ollama Cloud), so it would answer a different question than
   "qwen3-coder-30b harness tax". Note for the EXP owner: the **local coder arm
   (qwen3-coder-30b) is blocked until a serving fix lands**; it is not a code
   bug the coder body can work around.

### Note on a *possible* repo-side path (documented, not recommended)

`run_agent` could bypass Ollama native tool-calling for qwen3-coder — send
tool schemas in the prompt and parse `<tool_call>` client-side. This IS a repo
change, but it fights the RENDERER too, re-implements tool-calling for one
model, and is fragile. The serving fix (1-3) is cleaner and is the recommended
route. Do not codex the adapter rewrite as "the fix".

## REPRODUCTION

Ollama live at `http://100.64.0.10:11434` (v0.30.7), model `qwen3-coder:30b`
(30.5B Q4_K_M) present locally.

```
python3 analysis/exp-067-coder-parser/repro_qwen3coder_parser_500.py
# A_close_token  -> HTTP 500  XML syntax error ... <function> closed by </parameter>
# B_func_token   -> HTTP 500  (same)
# (control) benign/multi-line-code args -> HTTP 200, tool_calls parsed
```

Each call is ~90-140 s (cold model load + generate on the shared GPU box).

## BLAST RADIUS / follow-ups for the EXP owner

- Fix touches only the serving of `qwen3-coder-30b` (litellm lane
  `qwen3-coder-30b` -> `ollama_chat/qwen3-coder:30b`). No other body depends on
  this model except sweeps in `conf/sweep/*bench*` that name `qwen3-coder-30b`
  — those inherit the same parser fragility on any tool-carrying task and
  should be re-validated after the serving fix.
- `devstral-24b` (agentless arm) is unaffected — it uses direct-completion
  repair, no Ollama function-calling — consistent with the doc.

## Instrumentation

None in repo code. Zero edits to lab source. Only artifacts written:
`analysis/exp-067-coder-parser/verdict.md` and the repro script beside it.
