# Fixture: integ-invariant-merge-order

- **suite**: pbs-agent-integration-v0.1
- **category**: invariant
- **difficulty**: hard

## Coupling

A global ascending-order invariant that a normalizer (producer, must sort each stream ascending) and a linear two-pointer merge (consumer, must merge - not concat - pre-sorted inputs) must BOTH respect. Fixing only one yields a non-monotonic result: sorted-then-concatenated is not globally sorted, and merging unsorted inputs is not either.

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
