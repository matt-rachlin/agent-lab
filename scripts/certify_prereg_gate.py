#!/usr/bin/env python3
# LAB_GATES: exempt=labjobs reason=sub-second CPU cert, no model/GPU
# EXP_PERSISTENCE_EXEMPT  # governance cert, not an experiment sweep
"""Real-path pre-registration gate cert for the ADR-004 reliability discipline.

Certifies that the ADR-004 pre-registration discipline is ACTUALLY ENFORCED at
the commit/dispatch boundary, not merely documented: an under-powered plan
(N<8 seeds, or a statistical-significance claim across >1 hypothesis with no
multiple-comparison control) is REFUSED, while a well-powered plan (N>=8 seeds,
pass^k + bootstrap-CI reporting, a declared BH-FDR multiplicity control) passes.

Real code path (never stubbed): the plan validator
:func:`lab.core.experiment.validate_plan` -- the single source the ``lab exp
register`` registrar and the ``lint-exp-prereg`` pre-commit hook both call -- and
the hook's own entry point ``scripts/lint_exp_prereg.py::main`` (its real
observable is the process exit code: 1 = refused, 0 = accepted).

HONEST SCOPE NOTE. The enforced numeric checks in ``validate_plan`` are (a) the
N>=8 seed-count floor (ADR-004 reliability), (b) an FT-adjacency contamination
criterion, and (c) a BH-FDR / multiplicity control when a plan makes a
significance claim across >1 hypothesis or declares >10 hypotheses. There is NO
separate textual gate that requires the literal tokens "pass^k" or "bootstrap
CI" to appear -- the reliability floor IS the N>=8 seed requirement, and the
multiple-comparison control IS the FDR requirement. This cert therefore drives
the two REAL enforced dimensions (under-powered N, and missing multiplicity
control) with a plan that on the valid side also carries pass^k + bootstrap-CI
language, so the certified property maps faithfully to the enforced code.

Method:
  * NEGATIVE probe A -- an N=1 plan (no single-seed justification) => a seed
    issue; ``validate_plan(...).numeric_issues`` is non-empty and the hook
    ``main([path])`` returns 1.
  * NEGATIVE probe B -- an N=8 plan that claims significance (p<0.05) across two
    hypotheses with no FDR control => a multiplicity issue; non-empty issues.
  * POSITIVE control (non-vacuity) -- an N=8 plan reporting pass^k + a bootstrap
    CI with a declared Benjamini-Hochberg control => EMPTY numeric_issues and the
    hook returns 0. Proves the gate CAN accept, so the refusals are targeted.
  * ENFORCEMENT-WINDOW control -- the same under-powered plan but dated BEFORE
    ``NUMERIC_CHECKS_EFFECTIVE_DATE`` is grandfathered (checks NOT enforced),
    proving the refusals above are the numeric gate firing, not a parse artefact.

Falsifiability: if the seed floor were removed (``_check_seed_declaration`` ->
None), the N=1 plan would no longer be refused. The pytest at
``packages/lab-platform/tests/test_prereg_gate_cert.py`` simulates that
regression and asserts this cert goes RED (see ``falsifiability_ref``).
"""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
for _pkg in sorted((REPO_ROOT / "packages").glob("lab-*/src")):
    if str(_pkg) not in sys.path:
        sys.path.insert(0, str(_pkg))

from lab.core.experiment import validate_plan  # noqa: E402

ARTIFACT = REPO_ROOT / "analysis" / "prereg-gate-cert.json"
_LINT_HOOK = REPO_ROOT / "scripts" / "lint_exp_prereg.py"

# A `created` date on/after NUMERIC_CHECKS_EFFECTIVE_DATE (2026-07-15) so the
# numeric checks are enforced; and one before it, to exercise grandfathering.
_ENFORCED_DATE = "2026-07-16"
_GRANDFATHERED_DATE = "2026-07-10"

_UNDERPOWERED = """\
---
created: {created}
tags: [cert, prereg]
---
# EXP-901: under-powered probe

## Hypothesis
H1: the intervention helps.

## Method
Run the eval once with a single seed for speed.

## Success / failure criteria
N=1 seed, single run; eyeball the delta.

## Kill criteria
Abort if the harness errors.
"""

_NO_MULTIPLICITY = """\
---
created: {created}
tags: [cert, prereg]
---
# EXP-902: paired variant probe

## Hypothesis
H1: variant A beats the baseline.
H2: variant B beats the baseline.

## Method
Run N=8 seeds per cell. We will declare an effect significant at p < 0.05.

## Success / failure criteria
Reject the null when p < 0.05 for either hypothesis.

## Kill criteria
Abort after two cells if neither clears threshold.
"""

_VALID = """\
---
created: {created}
tags: [cert, prereg]
---
# EXP-903: well-powered comparison

## Hypothesis
H1: variant A beats the baseline.
H2: variant B beats the baseline.

## Method
Run N=8 seeds per cell. Report pass^k (pass^8) and a percentile bootstrap CI per
cell, and control the false-discovery rate across the two hypotheses with a
Benjamini-Hochberg (BH-FDR) correction.

## Success / failure criteria
seeds: [1..8] per cell; pass^8 with a bootstrap CI whose lower bound clears the
threshold after BH-FDR adjustment.

## Kill criteria
Abort after two cells if the bootstrap CI excludes the threshold.
"""


def _load_hook() -> Any:
    spec = importlib.util.spec_from_file_location("_lint_exp_prereg_cert", _LINT_HOOK)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _write(tmp: Path, name: str, template: str, created: str) -> Path:
    path = tmp / name
    path.write_text(template.format(created=created), encoding="utf-8")
    return path


def run_checks(tmp: Path) -> dict[str, Any]:
    """Exercise the real ADR-004 numeric gate over fixture plans."""
    hook = _load_hook()
    checks: dict[str, bool] = {}
    detail: dict[str, Any] = {}

    under = _write(tmp, "EXP-901-underpowered.md", _UNDERPOWERED, _ENFORCED_DATE)
    nomult = _write(tmp, "EXP-902-nomultiplicity.md", _NO_MULTIPLICITY, _ENFORCED_DATE)
    valid = _write(tmp, "EXP-903-valid.md", _VALID, _ENFORCED_DATE)
    grand = _write(tmp, "EXP-904-grandfathered.md", _UNDERPOWERED, _GRANDFATHERED_DATE)

    # --- NEGATIVE probe A: under-powered N=1 => seed issue. ---
    v_under = validate_plan(under)
    checks["underpowered_refused"] = bool(v_under.numeric_issues) and bool(v_under.seed_issue)
    detail["underpowered_issues"] = v_under.numeric_issues

    # --- NEGATIVE probe B: significance across >1 hypothesis, no FDR. ---
    v_nomult = validate_plan(nomult)
    checks["missing_multiplicity_refused"] = bool(v_nomult.numeric_issues) and bool(
        v_nomult.fdr_issue
    )
    detail["nomultiplicity_issues"] = v_nomult.numeric_issues

    # --- POSITIVE control (non-vacuity): well-powered plan is clean. ---
    v_valid = validate_plan(valid)
    checks["valid_accepted"] = v_valid.numeric_checks_enforced and v_valid.numeric_issues == []
    detail["valid_issues"] = v_valid.numeric_issues

    # --- ENFORCEMENT-WINDOW control: pre-effective-date plan is grandfathered. ---
    v_grand = validate_plan(grand)
    checks["grandfathered_not_enforced"] = (
        not v_grand.numeric_checks_enforced and v_grand.numeric_issues == []
    )
    detail["grandfathered_enforced"] = v_grand.numeric_checks_enforced

    # --- REAL HOOK entry point: exit-code observable (1 refuse / 0 accept). ---
    rc_under = hook.main([str(under)])
    rc_valid = hook.main([str(valid)])
    checks["hook_rejects_underpowered"] = rc_under == 1
    checks["hook_accepts_valid"] = rc_valid == 0
    detail["hook_rc"] = {"underpowered": rc_under, "valid": rc_valid}

    passed = all(checks.values())
    return {"passed": passed, "checks": checks, "detail": detail}


def main() -> int:
    import tempfile

    with tempfile.TemporaryDirectory(prefix="prereg-cert-") as td:
        result = run_checks(Path(td))
    ARTIFACT.parent.mkdir(parents=True, exist_ok=True)
    ARTIFACT.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
    for name, ok in result["checks"].items():
        print(f"  [{'PASS' if ok else 'FAIL'}] {name}")
    print(f"prereg-gate cert: {'PASS' if result['passed'] else 'FAIL'} -> {ARTIFACT}")
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
