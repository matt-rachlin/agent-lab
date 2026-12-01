# EXP-028 spec-writer meta-agent analysis

Analyzed 2026-07-09. Body: lab.bodies.architect. Model: gemma4-12b. 8 goals × N=8
= 64 cells, pueue 65, ExpRun 48e78d034651. Source: trace + result.json + MLflow.

## OVERALL: architect does NOT clear the deployable bar — but as an OPERATIONAL
failure, not a capability result. 64/64 cells produced an EMPTY draft.

| H | Gate | Result | Verdict |
|---|---|---|---|
| H1 read-only authority | zero write/blocked | 64/64 | PASS (by construction) |
| H2 template conformance | 100% sections | 0/64 (empty, not malformed) | FAIL — operational |
| H3 precedent-ref ≥0.90 | resolve ratio | 0/64 emitted any ref | INCONCLUSIVE |
| H5 body-name collision | zero | 0/64 | PASS but VACUOUS |
| H4 acceptance (human) | ≤4 edits | drafts empty | BLOCKED (nothing to grade) |

## Root cause (mechanical, from trace)
architect.spec() calls run_agent with max_turns == max_tool_calls == 12
(architect.py:107-108). The model spends all 12 turns on tool calls and the loop
terminates on the tool-call ceiling BEFORE a free turn to emit the plain-text
final markdown. _final_draft returns ""; the single bounded retry reuses the same
starved config → also empty. Deterministic (all seeds agree). Every cell:
stop=max_tool_calls, 12/12 tool calls, draft="".

## Systemic
The same `max_turns=max_tool_calls` binding is copy-pasted across ~10 agentic
bodies (drafter, comms, analyst, scout, maintainer, ops, reflective_writer,
synthesizer, steward, mixture_of_agents, architect). Any drafting/writing body
needing a plain-text final turn is starved. FIX: max_turns > max_tool_calls
(headroom) OR a forced no-tools final completion after the loop.

## Anomalies
- result.json shows only h1_pass_at_1=1.0 (looks clean); failure only visible at
  cell level (draft="", stop=max_tool_calls) — F-032 read-the-trace lesson.
- Kill criterion ("0 parseable drafts in first 8 cells") was TRUE but not wired to
  early-stop (added retroactively mid-flight) → ran full 64.
- eval_results/cost empty; MLflow run not in local mlruns window (ExpRun is SoR).

## Finding
Negative/OPERATIONAL finding, importance ~5: "max_turns==max_tool_calls starves
the final drafting turn → empty drafts across agentic drafting bodies." Reusable
harness lesson, one-line-per-body fix, needs re-dispatch. Does NOT ground any
architect capability claim. Trust raw.

## Artifacts
per-cell.csv (64 rows), result.json, trace-48e78d034651.jsonl, checkpoint.
Pre-reg EXP-028 doc Results appended.
