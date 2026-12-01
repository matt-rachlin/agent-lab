# Fixture: integ-bugfix-pagination

- **suite**: pbs-agent-integration-v0.1
- **category**: bugfix
- **difficulty**: hard

## Coupling

An off-by-one/rounding bug spanning three modules that must agree on 1-indexed pages + ceil division: page_count (ceil), page_slice ((page-1)*per_page offset), and has_next (compare against the shared page_count). Fixing any one in isolation leaves the trio inconsistent.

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
