# Fixture: integ-enum-event-handler

- **suite**: pbs-agent-integration-v0.1
- **category**: enum
- **difficulty**: medium

## Coupling

An enum member added in one module (types.py) that a dispatch table in another (handlers.py) must register, or an exhaustiveness check (audit.py + a hidden test) fails. Adding ARCHIVED to the enum but leaving the dispatch table unchanged makes handle(ARCHIVED) raise KeyError and coverage() return False.

## Layout

- `src/` - pre-change source the agent starts from (mirrors the task YAML `sandbox.workspace_files`).
- `tests/test_contract.py` - the AGENT-INVISIBLE deterministic pytest gate (the end-state predicate). Applied by the harness outside the agent's editable workspace.
- `solution_correct/` - the globally-coherent change (overlay onto a copy of `src/`, tests PASS).
- `solution_wrong/` - a locally-plausible but globally-WRONG change to a single file (overlay onto a copy of `src/`, tests FAIL). This is the naive-fan-out failure mode.

## Reproduce the discrimination proof

```bash
# correct -> pass
d=$(mktemp -d); cp -r src/* "$d"; cp -r solution_correct/* "$d"; cp -r tests "$d"; (cd "$d" && python -m pytest -q)
# wrong -> fail
d=$(mktemp -d); cp -r src/* "$d"; cp -r solution_wrong/* "$d"; cp -r tests "$d"; (cd "$d" && python -m pytest -q)
```
