---
doc_id: runbook-lean-4-integration
title: 'Lean 4 integration — install, smoke test, tool sketch'
zone: lab
kind: runbook
status: active
owner: m
created: '2026-06-17'
last_updated: '2026-06-17'
last_verified: '2026-06-17'
tags:
- lab
- runbook
- symbolic-reasoning
- lean
- proof-assistant
depends_on:
- kind: doc
  target: research-lean-4-integration-2026-06-17
- kind: doc
  target: exp-046-theorem-prover-001
- kind: code
  target: docs/exp/_data/minif2f-v0.1.yaml
- kind: code
  target: packages/lab-agent/src/lab/agent/tools/prolog_query.py
- kind: code
  target: packages/lab-bodies/src/lab/bodies/verifier/tools.py
references:
- kind: doc
  target: runbook-symbolic-integration-decision-rules
- kind: doc
  target: adr-013-action-authorization
---

# Runbook — Lean 4 integration

Operational notes for adding Lean 4 as a proof-verification tool. The
deliverable is **documentation only** as of this milestone — the
runbook is the standing reference for the engineer who picks the
phase up later.

See `research/lean-4-integration-2026-06-17.md` for the framing and
why this is paused.

## When to do this

When an EXP needs a kernel-checked proof signal — a math-reasoning
body whose verifier rubric is "did Lean accept it?", or an eval
suite (miniF2F, ProofNet, PutnamBench) where the rubric is binary
on Lean's verdict. Not before.

## Install

The lab does **not** install Lean today. The recipe below is for
the engineer who will. All commands run on the host; do not
install into the lab venv — Lean is a separate toolchain.

### 1. `elan` (Lean version manager)

```bash
curl https://raw.githubusercontent.com/leanprover/elan/master/elan-init.sh -sSf | sh
# adds ~/.elan/bin to PATH
```

`elan` is the equivalent of `rustup` for Lean. It manages multiple
Lean toolchains and per-project `lean-toolchain` pinning.

### 2. Pin a Lean 4 toolchain

```bash
elan toolchain install leanprover/lean4:stable
elan default leanprover/lean4:stable
lean --version
# Lean (version 4.x.y, ...)
```

For mathlib-backed work, pin the toolchain mathlib targets — read
the `lean-toolchain` file at the head of the `mathlib4` repo and
match it exactly. mathlib is unforgiving about version drift.

### 3. (Optional) Container-based toolchain

Recommended for the lab's sandbox posture: do not install Lean on
the host at all. Run it in a podman container:

```bash
podman pull ghcr.io/leanprover/lean4:nightly
# Smoke:
podman run --rm ghcr.io/leanprover/lean4:nightly lean --version
```

A future `lean_check` wrapper would shell out via
`podman run --rm -v <workdir>:/work` per call. This is the
safest boundary for a tool that compiles arbitrary user-emitted
Lean code.

## Smoke test

The smallest provable theorem — confirms toolchain works without
any imports.

```bash
mkdir -p /tmp/lean-smoke && cd /tmp/lean-smoke
cat > smoke.lean <<'EOF'
theorem one_plus_one : 1 + 1 = 2 := by rfl
EOF
lean smoke.lean
echo "exit: $?"
# expect: exit: 0  (no output on success)
```

Failure cases to recognise:

- Non-zero exit + a structured error (`smoke.lean:1:23: error: ...`)
  — Lean type-checked but the proof is wrong. This is the **good**
  failure: the kernel did its job.
- `command not found: lean` — `elan` shim isn't on PATH. Re-source
  `~/.elan/env` or use the absolute path.
- Hang on a fresh install — `elan` may still be downloading the
  toolchain. First `lean` invocation triggers the actual download.

### Mathlib smoke (optional, slow)

Only if the integration will actually consume mathlib:

```bash
git clone https://github.com/leanprover-community/mathlib4 ~/lean/mathlib4
cd ~/lean/mathlib4
lake exe cache get  # pulls precompiled .olean — saves hours
lake build          # ~5–20 min if cache landed; hours otherwise
```

Skip this on first wiring. The `lean_check` tool's v1 should
operate in non-mathlib mode and require an explicit
`imports=["Mathlib.Tactic"]` parameter to opt in.

## Tool sketch — `lean_check`

Pattern-match against `lab.agent.tools.prolog_query` and
`lab.bodies.verifier.tools.link_check`. The skeleton below is the
shape; **not yet implemented**.

```python
# packages/lab-bodies/src/lab/bodies/theorem_prover/tools.py  (future)

from __future__ import annotations

import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any

from lab.agent.types import Tool


def lean_check(
    theorem: str = "",
    proof: str = "",
    *,
    timeout_sec: int = 30,
    imports: list[str] | None = None,
) -> dict[str, Any]:
    """Verify a Lean 4 theorem + proof via subprocess.

    Returns:
        {
            verified: bool,
            outcome: str,       # accepted | rejected | timed_out | error
            output: str,        # raw stdout+stderr from lean
            elapsed_ms: int,
        }
    """
    if not theorem or not proof:
        return {
            "verified": False,
            "outcome": "error",
            "output": "theorem and proof required",
            "elapsed_ms": 0,
        }
    imports = imports or []
    source = _assemble_source(theorem=theorem, proof=proof, imports=imports)

    started = time.monotonic()
    with tempfile.TemporaryDirectory() as td:
        path = Path(td) / "submission.lean"
        path.write_text(source, encoding="utf-8")
        try:
            result = subprocess.run(
                ["lean", str(path)],
                capture_output=True,
                text=True,
                timeout=timeout_sec,
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            return {
                "verified": False,
                "outcome": "timed_out",
                "output": (exc.stdout or "") + (exc.stderr or ""),
                "elapsed_ms": int((time.monotonic() - started) * 1000),
            }
        except FileNotFoundError:
            return {
                "verified": False,
                "outcome": "error",
                "output": "lean binary not on PATH",
                "elapsed_ms": int((time.monotonic() - started) * 1000),
            }

    elapsed_ms = int((time.monotonic() - started) * 1000)
    output = (result.stdout or "") + (result.stderr or "")
    if result.returncode == 0 and "sorry" not in output:
        return {
            "verified": True,
            "outcome": "accepted",
            "output": output,
            "elapsed_ms": elapsed_ms,
        }
    if result.returncode == 0 and "sorry" in output:
        return {
            "verified": False,
            "outcome": "partial",
            "output": output,
            "elapsed_ms": elapsed_ms,
        }
    return {
        "verified": False,
        "outcome": "rejected",
        "output": output,
        "elapsed_ms": elapsed_ms,
    }


def _assemble_source(*, theorem: str, proof: str, imports: list[str]) -> str:
    """Concatenate imports + theorem + proof into a single Lean file.

    The body is responsible for syntactic shape; this helper does no
    sanitization beyond joining text. The subprocess boundary is the
    real isolation."""
    lines: list[str] = []
    for imp in imports:
        lines.append(f"import {imp}")
    if imports:
        lines.append("")
    lines.append(theorem.rstrip())
    lines.append(proof.rstrip())
    return "\n".join(lines) + "\n"


# Tool surface registration — mirror the prolog_query / link_check shape
def lean_tools() -> list[Tool]:
    return [
        Tool(
            name="lean_check",
            description=(
                "Verify a Lean 4 theorem + proof. Subprocess to the lean "
                "binary. Returns {verified, outcome, output, elapsed_ms}. "
                "outcome ∈ {accepted, rejected, partial, timed_out, error}."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "theorem": {"type": "string"},
                    "proof": {"type": "string"},
                    "timeout_sec": {"type": "integer", "default": 30},
                    "imports": {
                        "type": "array",
                        "items": {"type": "string"},
                        "default": [],
                    },
                },
                "required": ["theorem", "proof"],
            },
            impl=lean_check,
            side_effect="external_read",  # ADR-013 amendment §"External-binary subprocess"
        ),
    ]
```

The pattern intentionally mirrors `link_check` in
`packages/lab-bodies/src/lab/bodies/verifier/tools.py` (see lines
~128–219): stateless impl, defensive defaults, structured dict
return, `side_effect="external_read"` matching ADR-013's amendment.

## Where this lands

A future body: **`lab.bodies.theorem_prover`** —

```
packages/lab-bodies/
└── src/lab/bodies/theorem_prover/
    ├── __init__.py
    ├── README.md
    ├── tools.py          # lean_check (sketched above)
    ├── body.py           # the body's planner — emits Lean, calls lean_check, iterates
    └── tests/            # unit tests against a vendored toolchain image
```

The body is opt-in per EXP. It does not ship in the default
generalist agent toolkit until an EXP shows it earns its keep.

Not yet implemented as of 2026-06-17.

## Gotchas

- **Lean is slow on cold start.** A non-mathlib smoke runs in
  ~1–3s; first mathlib import in a process is 30–60s. Budget
  `timeout_sec` accordingly; the v1 default of 30s only works
  for mathlib-free proofs.
- **`sorry` is a legal Lean keyword that closes any goal.** A
  proof containing `sorry` will type-check with exit 0 and not
  prove anything. The wrapper grep above is a defensive hack;
  a proper implementation should set `--lib` / use a lakefile
  with `Mathlib.Tactic.SorryDetect` or parse the diagnostics
  channel.
- **Lean's error column numbers are 0-indexed and Unicode-width
  aware** — don't try to mechanically align them against the
  source string without using Lean's structured JSON output
  (`lean --json`).
- **The `lean` binary is not on the lab sandbox allowlist.**
  Adding it is part of the wiring phase (ADR-013 amendment);
  until then `lean_check` would return `outcome=error` with
  "lean binary not on PATH" inside the sandbox.
- **No GPU.** Lean is CPU + RAM only. Don't size the wiring
  against VRAM; size it against `nproc` and RAM.

## Cross-links

- Framing: `research/lean-4-integration-2026-06-17.md`
- Decision rules: `runbooks/symbolic-integration-decision-rules.md`
- ADR-013 amendment (side_effect for external-binary subprocesses):
  `adr/ADR-013-action-authorization.md` §"Amendment 2026-06-17"
- Survey: `research/symbolic-reasoning-survey-2026-06-17/theorem_proving.md`
- Reference impl to mirror: `packages/lab-bodies/src/lab/bodies/verifier/tools.py`
  (`link_check` pattern) and
  `packages/lab-agent/src/lab/agent/tools/prolog_query.py`
  (`external_read` subprocess pattern).

## Install landed 2026-06-18

Lean 4.31.0 (stable) installed on this box via:

```bash
curl -sSf https://elan.lean-lang.org/elan-init.sh | sh -s -- -y --default-toolchain leanprover/lean4:stable
```

Binary at `~/.elan/bin/lean`. `~/.profile` and `~/.bash_profile` were updated by the installer to put `~/.elan/bin` on PATH; new shells get it automatically.

All 22 `tests/unit/agent/test_lean_check.py` tests pass — including the 5 smoke fixtures (`ex1_one_plus_one`, `ex2_nat_add_zero`, `ex3_true_intro`, `ex4_identity`, `ex5_norm_num`). `norm_num` turned out to live in core Lean 4 (no Mathlib needed for that fixture).

**What's still pending for EXP-046 THEOREM-PROVER-001**: Mathlib clone + retrieval index. miniF2F-v0.1 vendoring landed (commit `74a8703`, 30 tasks at `docs/exp/_data/minif2f-v0.1.yaml`) — that's the eval target. The retrieval-over-Mathlib step is the remaining piece before EXP-046 can dispatch.

Mathlib install commands when ready:
```bash
cd ~/lean-projects
lake new mathlib_workspace
cd mathlib_workspace
lake exe cache get   # ~7 GB Mathlib oleans
```
